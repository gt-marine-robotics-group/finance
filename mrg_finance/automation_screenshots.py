import os
import sys
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
import time
import re
import json
from urllib.parse import urlparse
import pandas as pd
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.common.exceptions import TimeoutException

# === CONFIG ===
DEFAULT_XLSX = os.path.expanduser(
    "~/Library/CloudStorage/OneDrive-GeorgiaInstituteofTechnology/"
    "Documents - Marine Robotics Group/OPS-1 Operations/FY27 Finances/FY27_Bills_Budget.xlsx"
)
CSV_PATH = os.environ.get("FINANCE_XLSX_PATH", DEFAULT_XLSX)
OUTPUT_CSV = "./FY27_Bills_Budget_Updated.csv"
SHEET_NAME = "Bills"
SAVE_FOLDER = "./screenshots"
MAX_RETRIES = 2  # retry failed page loads


# === Price extraction ===
def parse_price(s: str):
    """Return float for first valid price string."""
    if not isinstance(s, str) or not s.strip():
        return None
    s = s.replace("\xa0", " ").strip()

    dollar_match = re.search(r'\$\s*([\d,]+\.?\d*)', s)
    if dollar_match:
        num_str = dollar_match.group(1).replace(",", "")
        try:
            return float(num_str)
        except ValueError:
            pass

    match = re.search(r'(\d{1,3}(?:[,]\d{3})*(?:\.\d{1,2})|\d+\.\d{1,2})', s)
    if match:
        num_str = match.group(1).replace(",", "")
        try:
            return float(num_str)
        except ValueError:
            pass

    euro_match = re.search(r'(\d{1,3}(?:\.\d{3})*,\d{1,2})', s)
    if euro_match:
        num_str = euro_match.group(1).replace(".", "").replace(",", ".")
        try:
            return float(num_str)
        except ValueError:
            pass

    fallback = re.search(r'(\d+\.?\d*)', s)
    if fallback:
        try:
            val = float(fallback.group(1))
            if val > 0:
                return val
        except ValueError:
            pass
    return None


def _get_text(element):
    """Get text content from an element."""
    txt = (element.text or "").strip()
    if not txt:
        txt = (element.get_attribute("innerText") or "").strip()
    if not txt:
        txt = (element.get_attribute("textContent") or "").strip()
    if not txt:
        txt = (element.get_attribute("content") or "").strip()
    return txt


def _find_price_in_json(data):
    """Recursively find price in JSON-LD schema data."""
    if isinstance(data, list):
        for item in data:
            result = _find_price_in_json(item)
            if result:
                return result
    elif isinstance(data, dict):
        if "offers" in data:
            offers = data["offers"]
            if isinstance(offers, dict) and "price" in offers:
                return str(offers["price"])
            elif isinstance(offers, list):
                for offer in offers:
                    if isinstance(offer, dict) and "price" in offer:
                        return str(offer["price"])
        if "price" in data:
            return str(data["price"])
        for val in data.values():
            if isinstance(val, (dict, list)):
                result = _find_price_in_json(val)
                if result:
                    return result
    return None


def _extract_amazon_price(driver):
    """Amazon-specific price extraction — multiple strategies."""
    # Strategy 1: Try the page source directly for twister-plus-price-data or JS-embedded price
    try:
        page_source = driver.page_source
        # Amazon embeds price in various data attributes and scripts
        # Look for "priceAmount" in the page source (from JS state)
        price_match = re.search(r'"priceAmount"\s*:\s*"?([\d.]+)"?', page_source)
        if price_match:
            return f"${price_match.group(1)}", "high"
        # Also check for "price":{"value": pattern
        price_match = re.search(r'"price"\s*:\s*\{\s*"value"\s*:\s*"?([\d.]+)"?', page_source)
        if price_match:
            return f"${price_match.group(1)}", "high"
        # Check for buyingPrice
        price_match = re.search(r'"buyingPrice"\s*:\s*"?([\d.]+)"?', page_source)
        if price_match:
            return f"${price_match.group(1)}", "high"
    except Exception:
        pass

    # Strategy 2: CSS selectors for visible price elements
    selectors = [
        "#corePriceDisplay_desktop_feature_div .a-offscreen",
        "#apex_desktop .a-offscreen",
        "#corePrice_desktop .a-offscreen",
        "#priceblock_ourprice",
        "#priceblock_dealprice",
        "#sns-base-price",
        "#newBuyBoxPrice",
        "#price_inside_buybox",
        "#buyNewSection .a-price .a-offscreen",
        "#price .a-offscreen",
        "span.a-price .a-offscreen",
        "#tp_price_block_total_price_ww .a-offscreen",
    ]
    for sel in selectors:
        try:
            elems = driver.find_elements(By.CSS_SELECTOR, sel)
            for el in elems:
                text = _get_text(el)
                if text and re.search(r'\$[\d,]+\.?\d*', text):
                    return text, "high"
        except Exception:
            continue

    try:
        whole_els = driver.find_elements(By.CSS_SELECTOR, ".a-price-whole")
        frac_els = driver.find_elements(By.CSS_SELECTOR, ".a-price-fraction")
        if whole_els and frac_els:
            w = whole_els[0].text.replace(",", "").replace(".", "").strip()
            f = frac_els[0].text.strip()
            if w.isdigit() and f.isdigit():
                return f"${w}.{f}", "high"
    except Exception:
        pass
    return "", "low"


def _extract_schema_price(driver):
    """Extract price from JSON-LD or microdata."""
    try:
        scripts = driver.find_elements(By.CSS_SELECTOR, 'script[type="application/ld+json"]')
        for script in scripts:
            try:
                data = json.loads(script.get_attribute("innerHTML"))
                price = _find_price_in_json(data)
                if price:
                    return price
            except (json.JSONDecodeError, Exception):
                continue
    except Exception:
        pass
    try:
        price_el = driver.find_element(By.CSS_SELECTOR, '[itemprop="price"]')
        content = price_el.get_attribute("content") or price_el.text
        if content and re.search(r'\d', content):
            return content.strip()
    except Exception:
        pass
    return None


def _extract_meta_price(driver):
    """Extract from meta tags."""
    for sel in ['meta[property="og:price:amount"]', 'meta[property="product:price:amount"]',
                'meta[name="price"]', 'meta[property="price"]']:
        try:
            el = driver.find_element(By.CSS_SELECTOR, sel)
            content = el.get_attribute("content")
            if content and re.search(r'\d', content):
                return content.strip()
        except Exception:
            continue
    return None


def _extract_generic_css_price(driver):
    """Try common CSS selectors for price elements."""
    selectors = [
        '[class*="price"]:not([class*="compare"]):not([class*="was"]):not([class*="old"]):not([class*="shipping"])',
        '[id*="price"]:not([id*="compare"]):not([id*="was"])',
        '[data-price]', '[itemprop*="price"]', '[data-testid*="price"]',
        '[class*="ProductPrice"]', '[class*="product-price"]',
        '[class*="sale-price"]', '[class*="current-price"]',
    ]
    for sel in selectors:
        try:
            elems = driver.find_elements(By.CSS_SELECTOR, sel)
        except Exception:
            continue
        for el in elems:
            text = _get_text(el)
            if not text:
                continue
            if re.search(r'\$\s*\d', text) or re.search(r'\d+\.\d{2}', text):
                if "–" in text or " - " in text:
                    continue
                return text
    return None


def _extract_regex_price(driver):
    """Last resort: regex the page source."""
    try:
        html = driver.page_source
        matches = re.findall(r'\$\s*(\d{1,6}(?:,\d{3})*\.\d{2})', html)
        for m in matches:
            val = float(m.replace(",", ""))
            if val > 0:
                return f"${m}"
    except Exception:
        pass
    return None


def extract_price_from_page(driver, url):
    """Multi-strategy price extraction. Returns (price_text, confidence)."""
    domain = ""
    try:
        from urllib.parse import urlparse
        domain = urlparse(url).netloc.lower()
    except Exception:
        pass

    if "amazon" in domain:
        return _extract_amazon_price(driver)

    price_text = _extract_schema_price(driver)
    if price_text:
        return price_text, "high"

    price_text = _extract_meta_price(driver)
    if price_text:
        return price_text, "high"

    price_text = _extract_generic_css_price(driver)
    if price_text:
        return price_text, "medium"

    price_text = _extract_regex_price(driver)
    if price_text:
        return price_text, "low"

    return "", "none"


def dismiss_popups(driver):
    """Try to dismiss cookie/popup overlays and Amazon continue shopping interstitials."""
    import price_scraper
    price_scraper.dismiss_popups_and_interstitials(driver)


def wait_for_page_ready(driver, timeout=15):
    """Wait for the page to fully load."""
    try:
        WebDriverWait(driver, timeout).until(
            lambda d: d.execute_script("return document.readyState") == "complete"
        )
    except TimeoutException:
        pass
    time.sleep(2)  # Extra settle for JS content


def sync_screenshots_to_sharepoint(folder):
    """Upload one selected bill/order's evidence, preserving its SharePoint folder."""
    import subprocess
    from pathlib import Path
    source = Path(folder).resolve()
    if not source.is_dir():
        print(f"Screenshot upload skipped: evidence folder not found: {source}")
        return
    destination = f"onedrive:OPS-1 Operations/FY27 Finances/screenshots/{source.name}"
    print(f"Uploading saved evidence to {destination}...", flush=True)
    try:
        result = subprocess.run(
            ["rclone", "copy", "--ignore-checksum", "--ignore-size", "--update",
             str(source), destination],
            capture_output=True, text=True, timeout=120,
        )
        if result.returncode:
            errors = [line for line in result.stderr.splitlines() if "ERROR" in line]
            detail = (errors[-1] if errors else result.stderr.strip())[-500:]
            print(f"Screenshot upload incomplete: {detail}\nLocal evidence remains saved in {source}. Retry this bill's upload after resolving the rclone error.")
        else:
            print(f"Screenshot evidence uploaded to SharePoint: {source.name}")
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"Screenshot upload incomplete: {error}\nLocal evidence remains saved in {source}.")


def main():
    import argparse
    from pathlib import Path
    # Support running both as a package and via the CLI's script subprocess.
    project_root = os.path.dirname(SCRIPT_DIR)
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    from mrg_finance import spreadsheet_utils
    from mrg_finance.screenshot_capture import capture_evidence, navigate_for_evidence, invalidate_evidence, BrowserChallenge, UseRegularChrome
    from mrg_finance.regular_chrome import RegularChrome
    parser = argparse.ArgumentParser(description="Capture vendor screenshots and a price audit for spreadsheet review")
    parser.add_argument("--bill", "-b")
    parser.add_argument("--excel-path", default=os.environ.get("FINANCE_XLSX_PATH"))
    display = parser.add_mutually_exclusive_group()
    display.add_argument("--interactive", dest="interactive", action="store_true",
                         help="Show Chrome and pause for verification (default)")
    display.add_argument("--headless", dest="interactive", action="store_false",
                         help="Run without a browser window; record challenges without prompting")
    parser.set_defaults(interactive=True)
    parser.add_argument("--browser", choices=("auto", "chrome", "selenium"), default="auto",
                        help="auto: existing capture with regular-Chrome fallback; chrome: regular Chrome extension")
    parser.add_argument("--no-review", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.interactive and args.browser == "chrome":
        parser.error("--browser chrome requires a visible browser; omit --headless")
    if not args.excel_path:
        from mrg_finance.cli import get_xlsx_path
        args.excel_path = get_xlsx_path()
    if args.excel_path.endswith(".xlsx"):
        import warnings
        with warnings.catch_warnings():
            # This command only reads the master workbook; it never resaves its
            # unsupported Excel validation extension. Keep other warnings visible.
            warnings.filterwarnings("ignore", category=UserWarning,
                                    message="Data Validation extension is not supported and will be removed")
            df = spreadsheet_utils.read_sheet_robust(args.excel_path, ["Bills", "Bill", "Budget"])
    else:
        df = pd.read_csv(args.excel_path).fillna("")
    title_col = next((c for c in df.columns if str(c).strip().lower() in spreadsheet_utils.COLUMN_ALIASES["bill_title"]), None)
    if not title_col:
        raise ValueError("Bill Title column not found")
    print(f"Workbook: {Path(args.excel_path).resolve()}")
    # Request separators and liquid/misc allocations are not product bills.
    # Keep actual items even without a URL so the audit can flag missing links.
    def is_product_item(row):
        record = row.to_dict()
        title = spreadsheet_utils.get_col_val(record, "bill_title").lower()
        return bool(title and spreadsheet_utils.get_col_val(record, "item_name")) and not (
            title.startswith("liquid -") or title == "misc")
    df = df.loc[df.apply(is_product_item, axis=1).astype(bool)].copy()
    titles = list(dict.fromkeys(df[title_col].astype(str).str.strip()))
    if not titles:
        print("No product bills found. Add a Bill Title, Item Name, and product Link in Bills.")
        return 1
    def match_title(value):
        return next((title for title in titles if title.lower() == value.strip().lower()), None)
    if not args.bill:
        print("\nAvailable product bills:")
        for i, title in enumerate(titles, 1):
            print(f"  {i}. {title}")
        while True:
            choice = input("Select bill title or number (or 'cancel'): ").strip()
            if choice.lower() in ("cancel", "quit", "q"):
                return 0
            args.bill = titles[int(choice) - 1] if choice.isdigit() and 1 <= int(choice) <= len(titles) else match_title(choice)
            if args.bill:
                break
            print(f"Choose a listed bill title or a number from 1 to {len(titles)}.")
    else:
        selected = match_title(args.bill)
        if not selected:
            print(f"No product items for bill '{args.bill}'. Run screenshots without --bill to see the available bills.")
            return 1
        args.bill = selected
    df = df[df[title_col].astype(str).str.strip().str.lower() == args.bill.lower()]
    if df.empty:
        raise ValueError(f"No items for bill {args.bill}")
    safe_bill = "".join(c if c.isalnum() or c in " -_" else "_" for c in args.bill)
    folder = Path(SAVE_FOLDER, safe_bill).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    print(f"Bill: {args.bill}\nEvidence directory: {folder}")
    print("Screenshot mode: regular Chrome with the MRG Finance Evidence extension." if args.browser == "chrome" else
          "Screenshot mode: visible Chrome; verification prompts pause for retry." if args.interactive else
          "Screenshot mode: headless Chrome. Use --interactive to show pages and solve verification prompts.")
    if args.browser == "auto" and args.interactive:
        print("If vendor verification blocks capture, regular Chrome is available as a fallback.")
    options = Options()
    if not args.interactive:
        options.add_argument("--headless=new")
    options.add_argument("--window-size=1920,1200")
    options.add_argument(f"--user-data-dir={Path('.mrg-finance-browser', 'evidence').resolve()}")
    try:
        driver = RegularChrome() if args.browser == "chrome" else webdriver.Chrome(service=Service(), options=options)
    except Exception as error:
        print(f"Screenshots stopped before capture: {error}")
        return 1
    driver.set_page_load_timeout(30)
    results = []
    try:
        for i, (_, row) in enumerate(df.iterrows(), 1):
            record = row.to_dict()
            name = str(spreadsheet_utils.get_col_val(record, "item_name") or "").strip()
            url = str(spreadsheet_utils.get_col_val(record, "link") or "").strip()
            cost = spreadsheet_utils.get_col_val(record, "cost")
            result = {"Item": name, "URL": url, "Approved Unit Cost": cost,
                      "Quoted Unit Cost": None, "Status": "skipped", "Screenshot": "", "Error": ""}
            print(f"\n[{i}/{len(df)}] {name}")
            try:
                parsed = urlparse(url)
                valid_url = parsed.scheme in ("https", "http") and bool(parsed.hostname)
            except ValueError:
                valid_url = False
            if valid_url:
                shot = folder / ("".join(c if c.isalnum() or c in " -_" else "_" for c in name) + ".png")
                invalidate_evidence(shot)
                for attempt in range(MAX_RETRIES + 1):
                    try:
                        navigate_for_evidence(driver, url)
                        if getattr(driver, "is_regular_chrome", False) is not True:
                            dismiss_popups(driver)
                        try:
                            result["Screenshot"] = capture_evidence(driver, shot,
                                interactive=args.interactive or getattr(driver, "is_regular_chrome", False) is True,
                                source_url=url, offer_regular_chrome=args.browser == "auto"
                                and getattr(driver, "is_regular_chrome", False) is not True)
                        except BrowserChallenge as challenge:
                            if not args.interactive or args.browser != "auto" or getattr(driver, "is_regular_chrome", False) is True:
                                raise
                            if not isinstance(challenge, UseRegularChrome):
                                answer = input("Verification unresolved. Use regular Chrome for this bill? [Y/n]: ").strip().lower()
                                if answer not in ("", "y", "yes"):
                                    raise
                            try:
                                regular = RegularChrome()
                            except Exception as error:
                                raise BrowserChallenge(f"Regular Chrome unavailable: {error}") from error
                            driver.quit()
                            driver = regular
                            navigate_for_evidence(driver, url)
                            result["Screenshot"] = capture_evidence(driver, shot, interactive=True, source_url=url)
                        text, confidence = extract_price_from_page(driver, url)
                        value = parse_price(text)
                        result["Quoted Unit Cost"] = value
                        result["Status"] = "captured" if value is not None else "price_unverified"
                        result["Error"] = ""
                        print(f"  Screenshot: {result['Screenshot']}")
                        print(f"  Quoted unit price: {value if value is not None else 'unverified'}")
                        break
                    except BrowserChallenge as error:
                        result["Status"] = "challenge"
                        result["Error"] = str(error)
                        break
                    except Exception as error:
                        result["Status"] = "failed"
                        result["Error"] = str(error)
                        if getattr(driver, "is_regular_chrome", False) is True or attempt == MAX_RETRIES:
                            print(f"  Failed after {attempt + 1} attempt(s): {error}")
                            break
            else:
                result["Status"] = "missing_url" if not url else "invalid_url"
                result["Error"] = "Add a complete HTTP(S) product URL to the item's Link cell in Bills."
                print(f"  Needs attention: {result['Error']}")
            results.append(result)
    finally:
        driver.quit()
    audit = folder / "screenshot_audit.csv"
    pd.DataFrame(results).to_csv(audit, index=False)
    print(f"\nReview audit in your spreadsheet: {audit}")
    print(f"Screenshots: {folder}\nCAPTCHA diagnostics: {folder / 'challenges'}")
    failed = sum(r["Status"] != "captured" for r in results)
    print(f"Items: {len(results)} | Need attention: {failed}")
    sync_screenshots_to_sharepoint(folder)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
