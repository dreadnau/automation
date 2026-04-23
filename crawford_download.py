"""
Crawford County IDX - Instrument Search & PDF Downloader
=========================================================
Flow:
  1. Open site
  2. Click dropdown -> select "Instrument"
  3. Fill instrument number
  4. Click "Index Search"
  5. Click "Image" link -> popup opens at /Image.aspx?control=XXXXXX
  6. For each page in the popup:
       a. Extract the image src attribute (the high-quality original)
          Example: src="/E5A137A26E1B453D9CD7FF4F9D54D5EA.aspx?id=18e7f786-d05c-4874-89b4-6dc302be3726.jpg"
       b. Download that image URL directly (full quality, no screenshot degradation)
       c. Click Next Page
  7. Combine all downloaded images into one PDF

Install:
    pip install playwright pillow requests
    playwright install chromium

Run:
    python crawford_download.py
"""

import os
import re
import requests
from PIL import Image as PILImage
from playwright.sync_api import sync_playwright

# =============================================================================
# CONFIG
# =============================================================================
BASE_URL          = "https://crawfordoh.compiled-technologies.com"
OUTPUT_FOLDER     = "./downloads"
HEADLESS          = False
INSTRUMENT_NUMBER = "200400113194"

# =============================================================================
# SELECTORS
# =============================================================================

# -- Main search page --
XPATH_DROPDOWN_ARROW    = '//*[@id="CallFormPanel_contentSplitter_CallToolPanel_cboKey_B-1Img"]'
XPATH_INSTRUMENT_OPTION = '//*[@id="CallFormPanel_contentSplitter_CallToolPanel_cboKey_DDD_L_LBI2T0"]'
XPATH_INSTRUMENT_INPUT  = '//*[@id="CallFormPanel_contentSplitter_CallToolPanel_txtInstrument_I"]'
XPATH_INDEX_SEARCH_BTN  = '//*[@id="CallFormPanel_contentSplitter_CallToolPanel_rc_T0G2I2"]'
XPATH_DATA_ROW          = '//*[@id="CallFormPanel_contentSplitter_grd_DXDataRow0"]'
XPATH_IMAGE_LINK        = '(//*[@class="dxbButton_Office2010Black dxbButtonSys"])[1]'

# -- Popup image viewer (/Image.aspx?control=XXXXX) --

# The scanned document image element (this has the src we want to download)
XPATH_DOC_IMAGE = '//*[@id="cvNavigator"]'

# Next Page button
XPATH_NEXT_PAGE ='//*[@id="CallFormPanel_splitImage_CallToolPanel_rc_T0G0I4_LI"]'

XPATH_PAGE_COUNTER = '//*[@id="CallFormPanel_splitImage_CallToolPanel_rc_T0G0I3_ITC_PageLayout_PageofPages"]'


# =============================================================================
# MAIN
# =============================================================================
def run(instrument_number: str = INSTRUMENT_NUMBER):
    os.makedirs(OUTPUT_FOLDER, exist_ok=True)
    pages_folder = os.path.join(OUTPUT_FOLDER, f"pages_{instrument_number}")
    os.makedirs(pages_folder, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=HEADLESS)
        context = browser.new_context(
            viewport={"width": 1400, "height": 900},
            accept_downloads=True,
        )
        page = context.new_page()

        # STEP 1: Open website
        print("Step 1 | Opening website ...")
        page.goto(BASE_URL, wait_until="networkidle", timeout=60_000)
        page.wait_for_timeout(3000)

        # STEP 2: Click dropdown arrow
        print("Step 2 | Clicking dropdown arrow ...")
        page.locator(XPATH_DROPDOWN_ARROW).first.click()
        page.wait_for_timeout(1000)

        # STEP 3: Select "Instrument"
        print("Step 3 | Selecting 'Instrument' ...")
        page.locator(XPATH_INSTRUMENT_OPTION).click()
        page.wait_for_timeout(800)

        # STEP 4: Fill instrument number
        print(f"Step 4 | Filling instrument number: {instrument_number} ...")
        page.locator(XPATH_INSTRUMENT_INPUT).click()
        page.locator(XPATH_INSTRUMENT_INPUT).fill(instrument_number)
        page.wait_for_timeout(500)

        # STEP 5: Click "Index Search" and wait for results
        print("Step 5 | Clicking 'Index Search' ...")
        page.locator(XPATH_INDEX_SEARCH_BTN).first.click()
        print("       | Waiting for results ...")
        page.wait_for_selector(XPATH_DATA_ROW, timeout=30_000)
        page.wait_for_timeout(1500)

        # STEP 6: Click "Image" link -> popup
        print("Step 6 | Clicking 'Image' link ...")
        with context.expect_page(timeout=15_000) as popup_info:
            page.locator(XPATH_IMAGE_LINK).click()

        popup = popup_info.value
        popup.wait_for_load_state("networkidle", timeout=30_000)
        print(f"       | Popup URL: {popup.url}")
        popup.wait_for_timeout(2000)

        # Extract cookies for authenticated download requests
        cookies = context.cookies()
        session_cookies = {c["name"]: c["value"] for c in cookies}

        # STEP 7: Detect total pages
        total_pages = detect_total_pages(popup)
        print(f"       | Total pages: {total_pages}")

        # STEP 8: For each page -> extract image src -> download high-quality original
        image_paths = []

        for page_num in range(1, total_pages + 1):
            print(f"\nStep 8 | ---- Page {page_num} of {total_pages} ----")

            # Wait for image to load
            wait_for_image_load(popup)

            # Extract the img src attribute
            print(f"       | Extracting image src ...")
            img_src = extract_image_src(popup)
            if not img_src:
                print(f"       | ERROR: Could not find image src on page {page_num}")
                continue

            # Build full URL (src is relative like /E5A137A26E1B453D9CD7FF4F9D54D5EA.aspx?id=...)
            if img_src.startswith("http"):
                img_url = img_src
            else:
                img_url = BASE_URL + img_src

            print(f"       | Image URL: {img_url}")

            # Download the original high-quality image
            img_path = os.path.join(pages_folder, f"page_{page_num:03d}.jpg")
            print(f"       | Downloading -> {img_path}")
            success = download_image(img_url, session_cookies, img_path)

            if success:
                image_paths.append(img_path)
            else:
                print(f"       | WARNING: Download failed for page {page_num}")

            # Click Next Page (skip on last page)
            if page_num < total_pages:
                print(f"       | Clicking Next Page ...")
                click_next_page(popup)
                popup.wait_for_timeout(2500)

        # STEP 9: Combine all images into one PDF
        output_pdf = os.path.join(OUTPUT_FOLDER, f"instrument_{instrument_number}.pdf")
        print(f"\nStep 9 | Combining {len(image_paths)} pages into PDF ...")
        combine_to_pdf(image_paths, output_pdf)

        print(f"\n✅ Done!  PDF saved -> {output_pdf}")
        browser.close()

    return output_pdf


# =============================================================================
# DETECT TOTAL PAGES
# =============================================================================
def detect_total_pages(popup) -> int:
    """Reads the page counter text e.g. '1 of 10' and returns 10."""
    popup.wait_for_timeout(1500)

    # Try the counter element
    try:
        counter = popup.locator(f"xpath={XPATH_PAGE_COUNTER}").first
        if counter.count() > 0:
            text = counter.inner_text()
            match = re.search(r'of\s*(\d+)', text, re.IGNORECASE)
            if match:
                return int(match.group(1))
    except Exception:
        pass

    # Fallback: search raw page content
    try:
        content = popup.content()
        match = re.search(r'(\d+)\s+of\s+(\d+)', content)
        if match:
            return int(match.group(2))
    except Exception:
        pass

    # Fallback: no Next button = single page
    try:
        if popup.locator(f"xpath={XPATH_NEXT_PAGE}").count() == 0:
            return 1
    except Exception:
        pass

    print("       | WARNING: Could not detect total pages, defaulting to 1")
    return 1


# =============================================================================
# WAIT FOR IMAGE LOAD
# =============================================================================
def wait_for_image_load(popup):
    """Wait until the document image is fully rendered."""
    try:
        popup.wait_for_load_state("networkidle", timeout=10_000)
    except Exception:
        pass
    popup.wait_for_timeout(1000)


# =============================================================================
# EXTRACT IMAGE SRC
# =============================================================================
def extract_image_src(popup) -> str:
    """
    Extract the src attribute from the document image element.
    Returns the src string, or empty string if not found.

    Example src: "/E5A137A26E1B453D9CD7FF4F9D54D5EA.aspx?id=18e7f786-d05c-4874-89b4-6dc302be3726.jpg"
    """
    try:
        # Find the document image element
        img = popup.locator(f"xpath={XPATH_DOC_IMAGE}").first
        if img.count() > 0:
            src = img.get_attribute("src")
            if src:
                return src.strip()
    except Exception as e:
        print(f"       | Error extracting src: {e}")

    # Fallback: try to find any img with .aspx or .jpg in src
    try:
        all_imgs = popup.locator("//img").all()
        for img in all_imgs:
            src = img.get_attribute("src") or ""
            # Look for the high-quality image URL pattern
            if ".aspx" in src.lower() or (".jpg" in src.lower() and "icon" not in src.lower()):
                return src.strip()
    except Exception:
        pass

    return ""


# =============================================================================
# DOWNLOAD IMAGE
# =============================================================================
def download_image(url: str, cookies: dict, output_path: str) -> bool:
    """
    Download an image from url using session cookies.
    Returns True if successful, False otherwise.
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

        if response.status_code == 200:
            # Check if it's an image
            if "image" in content_type.lower() or len(response.content) > 1000:
                with open(output_path, "wb") as f:
                    f.write(response.content)
                print(f"       | ✅ Downloaded ({len(response.content):,} bytes)")
                return True
            else:
                print(f"       | ❌ Not an image (Content-Type: {content_type})")
                return False
        else:
            print(f"       | ❌ HTTP {response.status_code}")
            return False

    except Exception as e:
        print(f"       | ❌ Download error: {e}")
        return False


# =============================================================================
# CLICK NEXT PAGE
# =============================================================================
def click_next_page(popup):
    """Click the Next Page button."""
    try:
        btn = popup.locator(f"xpath={XPATH_NEXT_PAGE}").first
        if btn.count() > 0:
            btn.click()
            return
    except Exception:
        pass

    # Fallbacks
    fallbacks = [
        '[title="Next Page"]',
        '[alt="Next Page"]',
        'text=Next',
        '#btnNext',
        '#NextPage',
    ]
    for sel in fallbacks:
        try:
            btn = popup.locator(sel).first
            if btn.count() > 0:
                btn.click()
                return
        except Exception:
            continue

    raise RuntimeError("Could not find the Next Page button.")


# =============================================================================
# COMBINE IMAGES -> PDF
# =============================================================================
def combine_to_pdf(image_paths: list, output_pdf: str):
    """Convert list of image files into a single PDF using Pillow."""
    if not image_paths:
        print("  ⚠ WARNING: No images to combine.")
        return

    images = []
    for path in image_paths:
        try:
            img = PILImage.open(path).convert("RGB")
            images.append(img)
        except Exception as e:
            print(f"  ⚠ WARNING: Could not open {path}: {e}")

    if not images:
        print("  ⚠ WARNING: No valid images found.")
        return

    images[0].save(
        output_pdf,
        save_all=True,
        append_images=images[1:],
        resolution=150,
    )
    print(f"       | ✅ PDF created: {output_pdf}  ({len(images)} pages)")


# =============================================================================
# BATCH HELPER
# =============================================================================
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
            print(f"  ❌ FAILED: {e}")
            results[number] = {"status": "error", "error": str(e)}

    print("\n-- Batch Summary " + "-"*38)
    for num, info in results.items():
        detail = info.get("path") or info.get("error")
        print(f"  {num}  ->  {info['status']}  |  {detail}")


# =============================================================================
# ENTRY POINT
# =============================================================================
if __name__ == "__main__":

    # Single
    run("200400113194")

    # Batch (uncomment to use)
    # run_batch(["200400113194", "200400113195"])