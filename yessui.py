"""
Crawford County IDX - Instrument Search & PDF Downloader
=========================================================
Flow:
  1. Open site
  2. Click dropdown → select "Instrument"
  3. Fill instrument number
  4. Click "Index Search"
  5. Click "Image" link → grab popup URL
  6. Extract control ID from URL
  7. Build the direct PDF download URL and download it using requests
     (cookies from Playwright session are reused so auth is preserved)

Install:
    pip install playwright requests
    playwright install chromium

Run:
    python crawford_download.py
"""

import os
import re
import requests
from playwright.sync_api import sync_playwright

# ─────────────────────────────────────────────────────────────────────────────
# CONFIG
# ─────────────────────────────────────────────────────────────────────────────
BASE_URL          = "https://crawfordoh.compiled-technologies.com"
OUTPUT_FOLDER     = "./downloads"
HEADLESS          = False
INSTRUMENT_NUMBER = "200400113194"

# XPath selectors
XPATH_DROPDOWN_ARROW    = '//*[@id="CallFormPanel_contentSplitter_CallToolPanel_cboKey_B-1Img"]'
XPATH_INSTRUMENT_OPTION = '//*[@id="CallFormPanel_contentSplitter_CallToolPanel_cboKey_DDD_L_LBI2T0"]'
XPATH_INSTRUMENT_INPUT  = '//*[@id="CallFormPanel_contentSplitter_CallToolPanel_txtInstrument_I"]'
XPATH_INDEX_SEARCH_BTN  = '//*[@id="CallFormPanel_contentSplitter_CallToolPanel_rc_T0G2I2"]'
XPATH_DATA_ROW          = '//*[@id="CallFormPanel_contentSplitter_grd_DXDataRow0"]'
XPATH_IMAGE_LINK        = '(//*[@class="dxbButton_Office2010Black dxbButtonSys"])[1]'


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────
def run(instrument_number: str = INSTRUMENT_NUMBER):
    os.makedirs(OUTPUT_FOLDER, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=HEADLESS)
        context = browser.new_context(
            viewport={"width": 1400, "height": 900},
            accept_downloads=True,
        )
        page = context.new_page()

        # ── STEP 1: Open website ──────────────────────────────────────────
        print("Step 1 | Opening website ...")
        page.goto(BASE_URL, wait_until="networkidle", timeout=60_000)
        page.wait_for_timeout(3000)

        # ── STEP 2: Click dropdown arrow ──────────────────────────────────
        print("Step 2 | Clicking dropdown arrow ...")
        page.locator(XPATH_DROPDOWN_ARROW).first.click()
        page.wait_for_timeout(1000)

        # ── STEP 3: Select "Instrument" ───────────────────────────────────
        print("Step 3 | Selecting 'Instrument' ...")
        page.locator(XPATH_INSTRUMENT_OPTION).click()
        page.wait_for_timeout(800)

        # ── STEP 4: Fill instrument number ────────────────────────────────
        print(f"Step 4 | Filling instrument number: {instrument_number} ...")
        page.locator(XPATH_INSTRUMENT_INPUT).click()
        # page.locator(XPATH_INSTRUMENT_INPUT).triple_click()
        page.locator(XPATH_INSTRUMENT_INPUT).fill(instrument_number)
        page.wait_for_timeout(500)

        # ── STEP 5: Click "Index Search" → wait for results ───────────────
        print("Step 5 | Clicking 'Index Search' ...")
        page.locator(XPATH_INDEX_SEARCH_BTN).first.click()
        print("       | Waiting for results ...")
        page.wait_for_selector(XPATH_DATA_ROW, timeout=30_000)
        page.wait_for_timeout(1500)

        # ── STEP 6: Click "Image" → capture popup URL ─────────────────────
        print("Step 6 | Clicking 'Image' link ...")
        with context.expect_page(timeout=15_000) as popup_info:
            page.locator(XPATH_IMAGE_LINK).click()

        popup = popup_info.value
        popup.wait_for_load_state("domcontentloaded", timeout=30_000)
        popup_url = popup.url
        print(f"       | Popup URL: {popup_url}")

        # ── STEP 7: Extract control ID from popup URL ─────────────────────
        # URL format: /Image.aspx?control=118193
        match = re.search(r"control=(\d+)", popup_url)
        if not match:
            raise ValueError(f"Could not extract control ID from URL: {popup_url}")
        control_id = match.group(1)
        print(f"       | Control ID: {control_id}")

        # ── STEP 8: Build direct PDF download URL ─────────────────────────
        # The site serves PDFs at /PrintImage.aspx or /GetImage.aspx
        # We try the most common patterns for this type of IDX system
        pdf_url = f"{BASE_URL}/PrintImage.aspx?control={control_id}&type=pdf"
        print(f"       | PDF URL: {pdf_url}")

        # ── STEP 9: Extract cookies from Playwright session ───────────────
        # Reuse browser cookies so the download request is authenticated
        cookies = context.cookies()
        session_cookies = {c["name"]: c["value"] for c in cookies}
        print(f"       | Reusing {len(session_cookies)} session cookie(s) ...")

        # ── STEP 10: Download PDF using requests ──────────────────────────
        output_path = os.path.join(OUTPUT_FOLDER, f"instrument_{instrument_number}.pdf")
        success = download_pdf(pdf_url, session_cookies, output_path)

        if not success:
            # Fallback: try alternate URL patterns used by this IDX system
            fallback_urls = [
                f"{BASE_URL}/GetImage.aspx?control={control_id}&format=pdf",
                f"{BASE_URL}/Image.aspx?control={control_id}&print=true",
                f"{BASE_URL}/PrintImage.aspx?control={control_id}",
            ]
            for url in fallback_urls:
                print(f"       | Trying fallback: {url}")
                success = download_pdf(url, session_cookies, output_path)
                if success:
                    break

        if not success:
            # Last resort: use Playwright CDP to print the popup as PDF
            print("       | Using Playwright CDP print as final fallback ...")
            import base64
            cdp = context.new_cdp_session(popup)
            result = cdp.send("Page.printToPDF", {
                "printBackground": True,
                "paperWidth":   8.5,
                "paperHeight":  11.0,
                "marginTop":    0.4,
                "marginBottom": 0.4,
                "marginLeft":   0.4,
                "marginRight":  0.4,
            })
            with open(output_path, "wb") as f:
                f.write(base64.b64decode(result["data"]))
            print(f"       | CDP PDF saved → {output_path}")

        print(f"\n✅  Done!  PDF saved → {output_path}")
        browser.close()
    return output_path


# ─────────────────────────────────────────────────────────────────────────────
# PDF DOWNLOAD HELPER
# ─────────────────────────────────────────────────────────────────────────────
def download_pdf(url: str, cookies: dict, output_path: str) -> bool:
    """
    Download a PDF from url using the given session cookies.
    Returns True if a valid PDF was saved, False otherwise.
    """
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        "Referer": "https://crawfordoh.compiled-technologies.com/",
    }
    try:
        response = requests.get(url, cookies=cookies, headers=headers, timeout=30)
        content_type = response.headers.get("Content-Type", "")
        print(f"       | Status: {response.status_code}  |  Content-Type: {content_type}")

        if response.status_code == 200 and "pdf" in content_type.lower():
            with open(output_path, "wb") as f:
                f.write(response.content)
            print(f"       | ✅ PDF downloaded ({len(response.content):,} bytes) → {output_path}")
            return True

        # Sometimes the server returns PDF bytes without the correct header
        # Check for the PDF magic bytes  %PDF
        if response.status_code == 200 and response.content[:4] == b"%PDF":
            with open(output_path, "wb") as f:
                f.write(response.content)
            print(f"       | ✅ PDF downloaded (magic bytes match) → {output_path}")
            return True

        print(f"       | ❌ Not a PDF response from {url}")
        return False

    except Exception as e:
        print(f"       | ❌ Request failed: {e}")
        return False


# ─────────────────────────────────────────────────────────────────────────────
# BATCH
# ─────────────────────────────────────────────────────────────────────────────
def run_batch(instrument_numbers: list):
    """
    Download PDFs for multiple instrument numbers.

    Example:
        run_batch(["200400113194", "200400113195"])
    """
    results = {}
    for number in instrument_numbers:
        print(f"\n{'='*55}")
        print(f"  Instrument: {number}")
        print(f"{'='*55}")
        try:
            path = run(number)
            results[number] = {"status": "ok", "path": path}
        except Exception as e:
            print(f"  ❌ Failed: {e}")
            results[number] = {"status": "error", "error": str(e)}

    print("\n── Batch Summary ──────────────────────────────────────")
    for num, info in results.items():
        detail = info.get("path") or info.get("error")
        print(f"  {num}  →  {info['status']}  |  {detail}")


# ─────────────────────────────────────────────────────────────────────────────
# ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":

    # Single
    run("200400113194")

    # Batch (uncomment to use)
    # run_batch(["200400113194", "200400113195"])
