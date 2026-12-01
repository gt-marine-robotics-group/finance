import os
import sys
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
import time
import re
import pandas as pd
from dotenv import load_dotenv
load_dotenv()
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.common.action_chains import ActionChains
import getpass
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# === CONFIG & PATHS ===
CWD_XLSX = os.path.join(os.getcwd(), "FY27_Bills_Budget.xlsx")
REPO_XLSX = os.path.expanduser("~/mrg/finance/FY27_Bills_Budget.xlsx")
ONEDRIVE_XLSX = os.path.expanduser(
    "~/Library/CloudStorage/OneDrive-GeorgiaInstituteofTechnology/"
    "Documents - Marine Robotics Group/OPS-1 Operations/FY27 Finances/FY27_Bills_Budget.xlsx"
)

if os.path.exists(CWD_XLSX):
    DEFAULT_XLSX = CWD_XLSX
elif os.path.exists(REPO_XLSX):
    DEFAULT_XLSX = REPO_XLSX
elif os.path.exists(ONEDRIVE_XLSX):
    DEFAULT_XLSX = ONEDRIVE_XLSX
else:
    DEFAULT_XLSX = REPO_XLSX

CSV_FILE = os.environ.get("FINANCE_XLSX_PATH", DEFAULT_XLSX)
SHEET_NAME = "Bills"
SCREENSHOT_DIR = "screenshots"
USERNAME = os.environ.get("ENGAGE_USERNAME", "")
PASSWORD = ""
BILL_URL = ""  # Auto-generated from Bill No. in spreadsheet
BILL_NO = ""   # Will prompt — shows available options


# === Utility functions ===
class BillDraftRequired(ValueError):
    pass


def require_engage_draft_number(rows, bill_title):
    """Every product row must reference the same already-created Engage draft."""
    import spreadsheet_utils
    items = [row for row in rows.to_dict("records")
             if spreadsheet_utils.get_col_val(row, "item_name")]
    numbers = [spreadsheet_utils.clean_id(spreadsheet_utils.get_col_val(row, "bill_no")) for row in items]
    if not items:
        problem = f"No product items found for '{bill_title}'."
    elif any(not number for number in numbers):
        problem = f"Bill No. is missing on one or more item rows for '{bill_title}'."
    elif any(not number.isascii() or not number.isdigit() or int(number) <= 0 for number in numbers):
        problem = "Bill No. must contain the numeric Engage request ID, not a title or URL."
    elif len({int(number) for number in numbers}) != 1:
        problem = f"Item rows for '{bill_title}' contain conflicting Engage Bill No. values."
    else:
        return str(int(numbers[0]))
    raise BillDraftRequired(f"Bill request stopped before Chrome: {problem}\n"
        "Create and save the bill draft in Engage first. Copy its numeric ID from "
        "the edit URL (.../requests#/edit/344042) into Bill No. on every item row for this bill.\n"
        "Save and close the workbook, finish cloud sync if using --fresh, then rerun bill-request. "
        "The tool fills an existing draft; it does not create one.")


def prepare_bill_budget(driver, bill_url, folder):
    """Recover in the same Chrome window before any bill items are changed."""
    from mrg_finance.engage_bill_lookup import open_budget_view
    from mrg_finance.engage_fields import run_engage_step

    def open_current_draft():
        if (driver.current_url or "").split("?")[0].rstrip("/") != bill_url.rstrip("/"):
            raise RuntimeError(f"Open the expected Engage draft first: {bill_url}")
        try:
            return open_budget_view(driver, require_editable=True)
        except TimeoutException as error:
            raise RuntimeError("Could not find editable Budget sections. Open Menu → Budget and check that this draft allows editing.") from error

    return run_engage_step(driver, folder, "Engage bill Budget navigation", open_current_draft,
        instructions="Chrome remains open. Finish loading/sign-in, then open this draft's Menu → Budget and retry. No bill items have been changed.",
        cancel_message="Bill preparation cancelled; checked screenshots remain saved and Chrome stays open.")


def _find_screenshot(item_name, bill_title="", *, accept=None):
    """Find screenshot file for an item using exact, sanitized, and alphanumeric normalized matching."""
    if not item_name:
        return None

    import re
    safe_name = re.sub(r'[<>:"/\\|?*]', '_', item_name)
    safe_bill = "".join(c if c.isalnum() or c in " -_" else "_" for c in bill_title)
    dirs_to_check = []
    if bill_title:
        dirs_to_check.append(os.path.join(SCREENSHOT_DIR, bill_title))
        dirs_to_check.append(os.path.join(SCREENSHOT_DIR, safe_bill))
    else:
        dirs_to_check.append(SCREENSHOT_DIR)

    if not bill_title and os.path.isdir(SCREENSHOT_DIR):
        for sub in os.listdir(SCREENSHOT_DIR):
            sp = os.path.join(SCREENSHOT_DIR, sub)
            if os.path.isdir(sp) and sp not in dirs_to_check:
                dirs_to_check.append(sp)

    alnum_target = re.sub(r'[^a-zA-Z0-9]+', '', item_name.lower())
    candidates = []

    for d in dirs_to_check:
        if not os.path.isdir(d):
            continue
        for ext in [".png", ".jpg", ".jpeg", ".pdf"]:
            exact = os.path.join(d, f"{safe_name}{ext}")
            if os.path.exists(exact):
                candidates.append(exact)
            exact_orig = os.path.join(d, f"{item_name}{ext}")
            if os.path.exists(exact_orig):
                candidates.append(exact_orig)
            alnum_fn = "".join(c if c.isalnum() or c in " -_" else "_" for c in item_name) + ext
            alnum_path = os.path.join(d, alnum_fn)
            if os.path.exists(alnum_path):
                candidates.append(alnum_path)

        # Alphanumeric fallback scan across all files in directory
        try:
            for f in os.listdir(d):
                f_base, f_ext = os.path.splitext(f)
                if f_ext.lower() in [".png", ".jpg", ".jpeg", ".pdf"]:
                    if re.sub(r'[^a-zA-Z0-9]+', '', f_base.lower()) == alnum_target:
                        candidates.append(os.path.join(d, f))
        except Exception:
            pass

    if accept:
        candidates = [p for p in set(candidates) if accept(p)]
        # A newly reviewed PDF must win over an older screenshot of the same item.
        return max(candidates, key=lambda p: os.path.getmtime(p + ".evidence.json"), default=None)
    return candidates[0] if candidates else None


def _verified_screenshot(item_name, bill_title, url):
    from mrg_finance.screenshot_capture import validate_evidence
    return _find_screenshot(item_name, bill_title,
                            accept=lambda p: validate_evidence(p, source_url=url or None))


def require_bill_evidence(items, bill_title):
    """Stop before opening Engage if any linked product lacks checked evidence."""
    missing = [name for name, url in items if url.startswith("http")
               and not _verified_screenshot(name, bill_title, url)]
    if missing:
        raise ValueError("Bill stopped before Engage: missing or unverified product screenshots for "
                         + ", ".join(missing)
                         + ". Run screenshots --interactive for this bill and complete verification first.")


def safe_int(val, default=0):
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return default


def safe_float(val, default=0.0):
    try:
        if isinstance(val, str):
            val = val.replace("$", "").replace(",", "").strip()
        return float(val)
    except (ValueError, TypeError):
        return default


def click_save_button(driver, retries=5, wait_between=1.5):
    """Click Save and verify it actually saved by waiting for the form to close."""
    xpath = "//a[contains(@class,'button-success') and contains(text(),'Save')]"
    actions = ActionChains(driver)

    for attempt in range(retries):
        try:
            save_button = WebDriverWait(driver, 10).until(
                lambda d: d.find_element(By.XPATH, xpath)
            )
            ng_disabled = save_button.get_attribute("ng-disabled")
            if ng_disabled and ng_disabled.lower() in ("true", "1"):
                time.sleep(wait_between)
                continue
            driver.execute_script("arguments[0].scrollIntoView({block:'center'});", save_button)
            time.sleep(0.3)
            actions.move_to_element(save_button).perform()
            save_button.click()

            # Wait for the form/modal to disappear (indicates save completed)
            try:
                WebDriverWait(driver, 15).until(
                    EC.invisibility_of_element_located((By.ID, "Name"))
                )
            except TimeoutException:
                # Form didn't close — try clicking again
                print("    ⚠️ Save form did not close, retrying...")
                time.sleep(wait_between)
                continue

            time.sleep(1.5)
            return True
        except (StaleElementReferenceException, ElementClickInterceptedException, TimeoutException):
            time.sleep(wait_between)
        except Exception:
            time.sleep(wait_between)
    return False


def verify_item_exists(driver, section_name, item_name):
    """Check if an item with the given name already exists in the section."""
    try:
        section_anchor = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((
                By.XPATH,
                f"//h4[@class='groupTitle bdg-margin-vert']/a[contains(text(), '{section_name}')]"
            ))
        )
        section_container = section_anchor.find_element(By.XPATH, "./../../..")
        line_items = section_container.find_elements(
            By.XPATH, ".//a[@ng-click='editLineItem(lineItem)']"
        )
        for li in line_items:
            # Normalize whitespace for comparison
            import re as _re
            normalized_name = _re.sub(r'\s+', ' ', item_name.lower().strip())
            normalized_li = _re.sub(r'\s+', ' ', li.text.lower().strip())
            if normalized_name in normalized_li:
                return True
    except Exception:
        pass
    return False


def count_section_items(driver, section_name):
    """Count the number of line items currently in a section."""
    try:
        section_anchor = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((
                By.XPATH,
                f"//h4[@class='groupTitle bdg-margin-vert']/a[contains(text(), '{section_name}')]"
            ))
        )
        section_container = section_anchor.find_element(By.XPATH, "./../../..")
        line_items = section_container.find_elements(
            By.XPATH, ".//a[@ng-click='editLineItem(lineItem)']"
        )
        return len(line_items)
    except Exception:
        return -1


def clear_existing_line_items(driver, section_name):
    """Remove all existing line items from a section."""
    while True:
        try:
            section_link = WebDriverWait(driver, 10).until(
                EC.presence_of_element_located((
                    By.XPATH,
                    f"//h4[@class='groupTitle bdg-margin-vert']/a[contains(text(), '{section_name}')]"
                ))
            )
            section_container = section_link.find_element(By.XPATH, "./../../..")
            line_items = section_container.find_elements(
                By.XPATH, ".//a[@ng-click='editLineItem(lineItem)']"
            )
            if not line_items:
                return
            item = line_items[-1]
            driver.execute_script("arguments[0].scrollIntoView({block:'center'});", item)
            time.sleep(0.3)
            item.click()
            delete_button = WebDriverWait(driver, 10).until(
                EC.element_to_be_clickable((By.XPATH, "//a[@ng-click='deleteLineItem()']"))
            )
            driver.execute_script("arguments[0].scrollIntoView({block:'center'});", delete_button)
            delete_button.click()
            time.sleep(1.0)
        except StaleElementReferenceException:
            time.sleep(0.5)
            continue
        except Exception:
            time.sleep(0.5)
            continue


def main():
    global CSV_FILE, USERNAME, PASSWORD, BILL_URL, BILL_NO

    if "--excel-path" in sys.argv:
        idx = sys.argv.index("--excel-path")
        if idx + 1 < len(sys.argv):
            CSV_FILE = sys.argv[idx + 1]

    if "--bill" in sys.argv:
        idx = sys.argv.index("--bill")
        if idx + 1 < len(sys.argv):
            BILL_NO = sys.argv[idx + 1]
    elif "-b" in sys.argv:
        idx = sys.argv.index("-b")
        if idx + 1 < len(sys.argv):
            BILL_NO = sys.argv[idx + 1]

    # --- Fresh sync from SharePoint ---
    if "--fresh" in sys.argv or "-f" in sys.argv:
        print("Downloading fresh xlsx from SharePoint...")
        import subprocess
        result = subprocess.run(
            ["rclone", "copy", "--ignore-checksum", "--ignore-size", "--update",
             "onedrive:OPS-1 Operations/FY27 Finances/FY27_Bills_Budget.xlsx",
             os.path.dirname(CSV_FILE)],
            capture_output=True, text=True, timeout=30
        )
        if result.returncode == 0:
            print("✅ Fresh copy downloaded")
        else:
            print(f"⚠️ rclone failed: {result.stderr.strip()}")
            print("Continuing with local copy...")

    import spreadsheet_utils
    if CSV_FILE.endswith(".xlsx"):
        with pd.ExcelFile(CSV_FILE) as ef:
            _df_temp = spreadsheet_utils.read_sheet_robust(ef, ["Bills", "Bill", "Budget"])
    else:
        _df_temp = pd.read_csv(CSV_FILE)
    _df_temp = _df_temp.astype(object).fillna("")
    _df_temp.columns = _df_temp.columns.str.strip()
    _titles = [str(t).strip() for t in _df_temp["Bill Title"].unique() if str(t).strip()]
    _skip = ("nan", "request", "liquid", "misc")
    _titles = [t for t in _titles if not any(t.lower().startswith(s) for s in _skip)]

    if not BILL_NO:
        print("\nAvailable Bill Titles:")
        for i, t in enumerate(_titles, 1):
            _mask = _df_temp["Bill Title"].astype(str).str.strip().str.lower() == t.lower()
            _bill_nos = list(dict.fromkeys(spreadsheet_utils.clean_id(
                spreadsheet_utils.get_col_val(row, "bill_no")) for row in _df_temp[_mask].to_dict("records")))
            _bill_no_str = "/".join(number for number in _bill_nos if number) or "?"
            count = _mask.sum()
            print(f"  {i}. {t} (Bill #{_bill_no_str}, {count} items)")

        while not BILL_NO:
            choice = input(f"\nSelect Bill Title [1-{len(_titles)}]: ").strip()
            if choice.isdigit() and 1 <= int(choice) <= len(_titles):
                BILL_NO = _titles[int(choice) - 1]
            elif any(choice.lower() == t.lower() for t in _titles):
                BILL_NO = next(t for t in _titles if choice.lower() == t.lower())
            elif any(choice.lower() in t.lower() for t in _titles):
                BILL_NO = next(t for t in _titles if choice.lower() in t.lower())
            else:
                print(f"⚠️ Invalid selection '{choice}'. Please enter a number between 1 and {len(_titles)}.")
    else:
        # Match provided bill title
        match = [t for t in _titles if BILL_NO.lower() in t.lower()]
        if match:
            BILL_NO = match[0]
        print(f"\nUsing Bill: {BILL_NO}")

    # The draft must already exist and its ID must be recorded before automation.
    _mask = _df_temp["Bill Title"].astype(str).str.strip().str.lower() == BILL_NO.lower()
    _bill_num = require_engage_draft_number(_df_temp[_mask], BILL_NO)
    BILL_URL = f"https://gatech.campuslabs.com/engage/actionCenter/organization/MRG/budgeting/requests#/edit/{_bill_num}"
    print(f"\n  → Existing Engage draft #{_bill_num}: {BILL_URL}")

    if "--fresh" in sys.argv or "-f" in sys.argv or "--sync-evidence" in sys.argv:
        from mrg_finance.evidence_sync import download_evidence_folder
        safe_bill = "".join(c if c.isalnum() or c in " -_" else "_" for c in BILL_NO)
        download_evidence_folder(os.path.join(SCREENSHOT_DIR, safe_bill))

    if not USERNAME:
        USERNAME = input("Enter your GT username: ").strip()
    if not PASSWORD:
        PASSWORD = getpass.getpass("Enter GT password (for CampusLabs + Duo MFA): ")

    # Interactive Screenshot Audit & On-Demand Capture
    safe_bill = "".join(c if c.isalnum() or c in " -_" else "_" for c in BILL_NO)
    bill_shot_dir = os.path.join(SCREENSHOT_DIR, safe_bill)
    print(f"\nBill evidence folder: {os.path.abspath(bill_shot_dir)}")
    bill_items_df = _df_temp[_df_temp["Bill Title"].astype(str).str.strip().str.lower() == BILL_NO.lower()]

    missing_items = []
    existing_items = []
    from mrg_finance.purchase_sources import is_product_url
    from mrg_finance.quote_attachment import prompt_quote_attachment

    for _, row in bill_items_df.iterrows():
        item_name = str(row.get("Item Name", "")).strip()
        url = str(row.get("Link", "")).strip()
        if item_name:
            found_shot = _verified_screenshot(item_name, BILL_NO, url)
            if not is_product_url(url):
                if not found_shot:
                    print(f"\n{item_name}: no product URL; attach a saved vendor quote instead of capturing a webpage.")
                    try:
                        found_shot = prompt_quote_attachment(
                            bill_shot_dir, item_name, source_url=url)
                    except ValueError as error:
                        raise SystemExit(f"Bill preparation stopped: {error}") from error
                existing_items.append((item_name, url, found_shot))
                continue
            if found_shot and os.path.exists(found_shot):
                existing_items.append((item_name, url, found_shot))
            else:
                safe_name = "".join(c if c.isalnum() or c in " -_" else "_" for c in item_name)
                expected_shot = os.path.join(SCREENSHOT_DIR, safe_bill, f"{safe_name}.png")
                missing_items.append((item_name, url, expected_shot))

    print(f"\n📸 Screenshot Audit for '{BILL_NO}':")
    print(f"   ✅ Checked screenshots: {len(existing_items)}")
    print(f"   ⚠️ Missing or unverified screenshots: {len(missing_items)}")

    items_to_capture = []
    if missing_items:
        print("\nItems missing screenshots:")
        for m_name, m_url, _ in missing_items:
            print(f"   - {m_name} ({'Link available' if m_url else 'No link'})")

        take_missing = input("\nCapture missing screenshots in Chrome? (Y/n): ").strip().lower()
        if take_missing in ("", "y", "yes"):
            items_to_capture = missing_items
    elif any(is_product_url(url) for _, url, _ in existing_items):
        retake = input("\nAll screenshots exist! Re-capture screenshots anyway? (y/N): ").strip().lower()
        if retake in ("y", "yes"):
            items_to_capture = [item for item in existing_items if is_product_url(item[1])]

    if items_to_capture:
        from mrg_finance.screenshot_capture import invalidate_evidence
        for _, _, shot_path in items_to_capture:
            invalidate_evidence(shot_path)
        print(f"\nLaunching Chrome to capture {len(items_to_capture)} screenshot(s); solve CAPTCHAs when prompted.")
        from selenium.webdriver.chrome.options import Options
        from selenium.webdriver.chrome.service import Service

        c_opts = Options()
        c_opts.add_argument("--window-size=1920,1080")
        c_opts.add_argument(f"--user-data-dir={os.path.abspath(os.path.join('.mrg-finance-browser', 'evidence'))}")
        c_opts.add_argument("--no-sandbox")
        c_opts.add_argument("--disable-dev-shm-usage")

        try:
            c_driver = webdriver.Chrome(service=Service(), options=c_opts)
            c_driver.set_page_load_timeout(20)

            bill_shot_dir = os.path.join(SCREENSHOT_DIR, safe_bill)
            os.makedirs(bill_shot_dir, exist_ok=True)

            for m_name, m_url, shot_path in items_to_capture:
                if not m_url or not m_url.startswith("http"):
                    print(f"   ⚠️ Skipping '{m_name}': no valid URL link")
                    continue
                print(f"   📸 Capturing '{m_name}'...", end=" ", flush=True)
                try:
                    from mrg_finance.screenshot_capture import navigate_for_evidence, capture_evidence
                    navigate_for_evidence(c_driver, m_url)
                    time.sleep(2)
                    import price_scraper
                    if getattr(c_driver, "is_regular_chrome", False) is not True:
                        price_scraper.dismiss_popups_and_interstitials(c_driver)
                    from mrg_finance.screenshot_capture import UseRegularChrome
                    try:
                        capture_evidence(c_driver, shot_path, interactive=True, source_url=m_url,
                                         offer_regular_chrome=getattr(c_driver, "is_regular_chrome", False) is not True)
                    except UseRegularChrome:
                        from mrg_finance.regular_chrome import RegularChrome
                        regular = RegularChrome()
                        c_driver.quit()
                        c_driver = regular
                        navigate_for_evidence(c_driver, m_url)
                        capture_evidence(c_driver, shot_path, interactive=True, source_url=m_url)
                    print(f"✅ Saved: {os.path.abspath(shot_path)}")
                except Exception as err:
                    print(f"❌ Failed: {err}")

            c_driver.quit()
        except Exception as chrome_err:
            print(f"⚠️ Screenshot capture could not finish: {chrome_err}")

    # Reused screenshots and attached quotes need uploading too. Keep this
    # outside Chrome's lifetime so a failed browser close cannot skip the copy.
    if os.path.isdir(bill_shot_dir):
        from automation_screenshots import sync_screenshots_to_sharepoint
        sync_screenshots_to_sharepoint(bill_shot_dir)

    require_bill_evidence([(str(row.get("Item Name", "")).strip(), str(row.get("Link", "")).strip())
                           for _, row in bill_items_df.iterrows()], BILL_NO)
    print(f"Review the workbook and checked screenshots in {os.path.abspath(SCREENSHOT_DIR)} before proceeding.")

    del _df_temp, _titles

    # === Read spreadsheet ===
    if CSV_FILE.endswith(".xlsx"):
        df = pd.read_excel(CSV_FILE, sheet_name=SHEET_NAME)
    else:
        df = pd.read_csv(CSV_FILE)
    df = df.astype(object).fillna("")
    df.columns = df.columns.str.strip()

    if "Cost" in df.columns:
        df["Cost"] = (
            df["Cost"]
            .astype(str)
            .str.replace(r"[^0-9.\-]", "", regex=True)
            .replace({"": None, ".": None, "..": None})
        )
        df["Cost"] = pd.to_numeric(df["Cost"], errors="coerce").fillna(0.0)

    required_cols = {"Item Name", "Link", "Cost", "Bill Title"}
    missing = required_cols - set(df.columns)
    if missing:
        raise ValueError(f"Missing columns in CSV: {missing}")

    mask = df["Bill Title"].astype(str).str.strip().str.lower() == BILL_NO.lower()
    df_filtered = df[mask].copy()

    if df_filtered.empty:
        print(f"No entries for '{BILL_NO}'")
        return

    if "Budget Section" in df_filtered.columns:
        df_filtered["Budget Section"] = df_filtered["Budget Section"].replace("", pd.NA).ffill()
        grouped = df_filtered.groupby("Budget Section", sort=False)
        sections = [(name, items) for name, items in grouped]
    else:
        sections = []

    # === PRE-FLIGHT CHECK ===
    print(f"\n{'='*60}")
    print(f"📋 PRE-FLIGHT: {len(df_filtered)} items for '{BILL_NO}'")
    print(f"{'='*60}")
    for section_name, items in sections:
        print(f"\n  📁 {section_name} ({len(items)} items):")
        for _, row in items.iterrows():
            name = str(row.get("Item Name", "")).strip()
            cost = safe_float(row.get("Cost", 0))
            qty = safe_int(row.get("Quantity", 1))
            has_file = "📎" if _find_screenshot(name, BILL_NO) else "⚠️"
            print(f"    {has_file} {name:<40} ${cost:.2f} x{qty}")

    total_cost = sum(safe_float(row.get("Cost", 0)) * safe_int(row.get("Quantity", 1)) for _, row in df_filtered.iterrows())
    print(f"\n  💰 Total: ${total_cost:.2f}")
    print(f"  📎 = file found, ⚠️ = no file in {SCREENSHOT_DIR}/")

    confirm = input(f"\nProceed? [Y/n]: ").strip().lower()
    if confirm == "n":
        print("Cancelled.")
        return

    # === Selenium Setup ===
    options = webdriver.ChromeOptions()
    options.add_argument("--incognito")
    options.add_experimental_option("detach", True)
    driver = webdriver.Chrome(options=options)
    driver.get("https://gatech.campuslabs.com/engage/")

    # Login
    WebDriverWait(driver, 20).until(
        lambda d: d.execute_script("return !!document.getElementById('discovery-bar')")
    )

    sign_in_button = None
    try:
        discovery_bar = driver.find_element(By.ID, "discovery-bar")
        parent_root = discovery_bar.find_element(By.ID, "parent-root")
        shadow_root = driver.execute_script("return arguments[0].shadowRoot", parent_root)
        sign_in_candidates = shadow_root.find_elements(By.CSS_SELECTOR, "a[href*='/engage/account/login'], a[href*='account/login'], button, [role='button']")
        for candidate in sign_in_candidates:
            href = (candidate.get_attribute("href") or "").lower()
            text = (candidate.text or "").lower()
            if "account/login" in href or "sign in" in text or "log in" in text:
                sign_in_button = candidate
                break
    except Exception:
        sign_in_button = None

    if sign_in_button is None:
        try:
            sign_in_button = driver.find_element(By.CSS_SELECTOR, "a[href*='/engage/account/login']")
        except Exception:
            sign_in_button = driver.find_element(By.XPATH, "//a[contains(@href, '/engage/account/login') or contains(normalize-space(.), 'Sign In') or contains(normalize-space(.), 'Log In')][1]")

    if sign_in_button is None:
        raise RuntimeError("Could not locate the Engage sign-in link")

    try:
        sign_in_button.click()
    except Exception:
        driver.execute_script("arguments[0].click();", sign_in_button)

    username_input = WebDriverWait(driver, 20).until(
        EC.presence_of_element_located((By.ID, "username"))
    )
    username_input.send_keys(USERNAME)
    password_input = driver.find_element(By.ID, "password")
    password_input.send_keys(PASSWORD)
    login_button = driver.find_element(By.NAME, "submitbutton")
    login_button.click()
    print("\nComplete Duo MFA if prompted...")
    try:
        WebDriverWait(driver, 180).until(lambda d: bool(d.current_url and "gatech.campuslabs.com/engage" in d.current_url))
    except TimeoutException:
        print("  ⏳ Duo MFA wait timed out automatically.")
        input("  Press Enter after completing Duo MFA in your browser window → ")
    print("✅ Logged in\n")

    driver.get(BILL_URL)
    prepare_bill_budget(driver, BILL_URL, os.path.join(SCREENSHOT_DIR, safe_bill))

    # === Ask about existing items ===
    print(f"\n⚠️  What to do with existing line items in each section?")
    print(f"  1. Clear all existing items first (start fresh)")
    print(f"  2. Keep existing items (only add new ones, skip duplicates)")
    clear_choice = input("\nChoice [1/2]: ").strip()
    CLEAR_EXISTING = clear_choice != "2"
    if CLEAR_EXISTING:
        print("→ Will DELETE all existing items before adding.")
    else:
        print("→ Will KEEP existing items and skip duplicates.")

    # === Process Sections (SINGLE PASS with tracking & verification) ===
    results = {"success": [], "failed": [], "skipped_duplicate": []}

    for section_name, items in sections:
        print(f"\n{'='*60}")
        print(f"Processing section: {section_name} ({len(items)} items)")
        print(f"{'='*60}")

        if CLEAR_EXISTING:
            print(f"  🗑️  Clearing existing items...")
            clear_existing_line_items(driver, section_name)
            print(f"  ✅ Section cleared")

        items_list = list(items.iterrows())
        for item_idx, (_, item) in enumerate(items_list):
            item_name = " ".join(str(item["Item Name"]).split())  # normalize whitespace

            # --- DEDUPLICATION CHECK: skip if already in section ---
            if verify_item_exists(driver, section_name, item_name):
                print(f"  ⏭️  '{item_name}' already exists in section — skipping")
                results["skipped_duplicate"].append(item_name)
                continue

            count_before = count_section_items(driver, section_name)

            # --- ADD ITEM WITH RETRY ---
            max_retries = 3
            item_added = False

            for attempt in range(max_retries):
                try:
                    # Re-check for duplicate before retry (prior attempt may have partially saved)
                    if attempt > 0 and verify_item_exists(driver, section_name, item_name):
                        print(f"    ✅ '{item_name}' appeared after retry — already saved")
                        item_added = True
                        break

                    # Re-fetch section and Add button each time
                    section_anchor = WebDriverWait(driver, 15).until(
                        EC.presence_of_element_located((
                            By.XPATH,
                            f"//h4[@class='groupTitle bdg-margin-vert']/a[contains(text(), '{section_name}')]"
                        ))
                    )
                    section_container = section_anchor.find_element(By.XPATH, "./../../..")
                    add_item_button = section_container.find_element(By.XPATH, ".//a[contains(@class,'add')]")

                    # Scroll and click
                    driver.execute_script("arguments[0].scrollIntoView({block:'center'});", add_item_button)
                    time.sleep(0.3)
                    driver.execute_script("arguments[0].click();", add_item_button)

                    # Wait for form fields to appear
                    WebDriverWait(driver, 10).until(
                        EC.presence_of_element_located((By.ID, "Name"))
                    )

                    # Fill form
                    name_field = driver.find_element(By.ID, "Name")
                    name_field.clear()
                    name_field.send_keys(item_name)

                    desc_field = driver.find_element(By.ID, "Description")
                    desc_field.clear()
                    desc_field.send_keys(str(item.get("Description", "")))

                    quantity_field = driver.find_element(By.ID, "Quantity")
                    quantity_field.clear()
                    quantity_field.send_keys(str(safe_int(item.get("Quantity", 1))))

                    price_field = driver.find_element(By.ID, "Price")
                    price_field.clear()
                    price_field.send_keys(str(safe_float(item.get("Cost", 0.0))))

                    # Revalidate the source and bytes immediately before upload.
                    item_url = str(item.get("Link", "")).strip()
                    local_path = _verified_screenshot(item_name, BILL_NO, item_url)
                    if item_url.startswith("http") and not local_path:
                        raise RuntimeError(f"Screenshot evidence changed for {item_name}; attachment upload stopped.")
                    if local_path:
                        file_input = driver.find_element(By.ID, "fileUploadInput")
                        driver.execute_script("arguments[0].style.display='block';", file_input)
                        file_input.send_keys(os.path.abspath(local_path))
                        print(f"    📎 Uploaded: {os.path.basename(local_path)}")
                        time.sleep(1.5)  # wait for upload to register
                    else:
                        print(f"    ⚠️ No file for '{item_name}'")

                    # Save and verify
                    save_ok = click_save_button(driver)
                    if not save_ok:
                        print(f"    ⚠️ Save button failed on attempt {attempt+1}")
                        time.sleep(1)
                        continue

                    # Verify the item actually appeared in the section
                    time.sleep(1)
                    count_after = count_section_items(driver, section_name)
                    if count_after > count_before:
                        item_added = True
                        break
                    elif verify_item_exists(driver, section_name, item_name):
                        item_added = True
                        break
                    else:
                        print(f"    ⚠️ Item count didn't increase ({count_before} → {count_after}), retrying...")
                        time.sleep(1)

                except (StaleElementReferenceException, ElementClickInterceptedException, TimeoutException) as e:
                    print(f"    ⚠️ Attempt {attempt+1}/{max_retries} failed: {type(e).__name__}")
                    time.sleep(1.5)

            if item_added:
                print(f"  ✅ [{item_idx+1}/{len(items_list)}] Added: {item_name}")
                results["success"].append(item_name)
            else:
                print(f"  ❌ [{item_idx+1}/{len(items_list)}] FAILED: {item_name}")
                results["failed"].append(item_name)

        # Section-level verification
        final_count = count_section_items(driver, section_name)
        print(f"\n  📊 Section '{section_name}': {final_count} items in UI (expected {len(items_list)})")

    # === Final Report ===
    print(f"\n{'='*60}")
    print(f"🎉 COMPLETED — Bill: {BILL_NO}")
    print(f"{'='*60}")
    print(f"  ✅ Successfully added: {len(results['success'])}")
    print(f"  ⏭️  Skipped (duplicate): {len(results['skipped_duplicate'])}")
    print(f"  ❌ Failed: {len(results['failed'])}")
    if results["failed"]:
        print(f"\n  Failed items:")
        for name in results["failed"]:
            print(f"    - {name}")
    print()


if __name__ == "__main__":
    try:
        main()
    except BillDraftRequired as error:
        print(error)
        sys.exit(1)
