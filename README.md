# ⚓ MRG Finance Automation Suite

Automated budget management, live price auditing, quotation comparisons, screenshot capture, and CampusLabs Engage submissions for the **Georgia Tech Marine Robotics Group**.

All team purchasing begins in the master shared workbook:
👉 **[FY27_Bills_Budget.xlsx on SharePoint](https://gtvault.sharepoint.com/:x:/r/sites/MarineRoboticsGroup/Shared%20Documents/OPS-1%20Operations/FY27%20Finances/FY27_Bills_Budget.xlsx?d=w89396907686c491395b64a5ef042181c&csf=1&web=1&e=b5knap)** *(sign in with your `@gatech.edu` account)*.

---

## 📑 Table of Contents
1. [Installation from Scratch](#-installation-from-scratch)
2. [One-Time SharePoint Connection (`rclone`)](#-one-time-sharepoint-connection-rclone)
3. [Optional: Manual & Offline Usage (Without `rclone`)](#-optional-manual--offline-usage-without-rclone)
4. [Complete Uninstall & Reset](#-complete-uninstall--reset)
5. [Running Tests from Scratch](#-running-tests-from-scratch)
6. [CLI Commands Reference](#-cli-commands-reference)
7. [Core Purchasing Workflow Guide](#-core-purchasing-workflow-guide)
8. [Mobile Purchasing Web App](#-mobile-purchasing-web-app)
9. [Troubleshooting & FAQs](#-troubleshooting--faqs)
10. [Detailed Reference Guides](#-detailed-reference-guides)

---

## 🚀 Installation from Scratch

Choose either **Option A** (recommended for general members) or **Option B** (for developers contributing code):

### Option A: Global CLI Install via `uv` (Recommended)
Installs `mrg-finance` into an isolated environment and exposes the CLI command directly to your PATH:

```bash
# 1. Install uv (if not already installed)
# macOS / Linux:
curl -LsSf https://astral.sh/uv/install.sh | sh
# Windows PowerShell:
irm https://astral.sh/uv/install.ps1 | iex

# 2. Install mrg-finance globally directly from GitHub
uv tool install git+https://github.com/gt-marine-robotics-group/finance.git

# 3. Verify installation
mrg-finance --help
```

To update to the latest version at any time:
```bash
uv tool install --force --refresh git+https://github.com/gt-marine-robotics-group/finance.git
```

### Option B: Local Repository Setup (Developers)
```bash
# 1. Clone the repository
git clone https://github.com/gt-marine-robotics-group/finance.git
cd finance

# 2. Install dependencies into virtual environment
uv sync

# 3. Verify CLI execution
uv run mrg-finance --help
```

---

## ☁️ One-Time SharePoint Connection (`rclone`)

The recommended way to use `mrg-finance` is with `rclone`. This allows the CLI to automatically synchronize the master `FY27_Bills_Budget.xlsx` spreadsheet and screenshots directly with Georgia Tech's SharePoint vault using the `--fresh` (`-f`) flag.

### 1. Install `rclone`
* **macOS**: `brew install rclone`
* **Linux**: `sudo -v ; curl https://rclone.org/install.sh | sudo bash`
* **Windows**: `winget install Rclone.Rclone`

### 2. Configure the GT SharePoint Remote
Run the interactive wizard in your terminal:
```bash
rclone config
```

Follow the prompts below (select options by **name**, not number):

| Prompt | What to Enter / Select |
| :--- | :--- |
| `No remotes found, make a new?` | `n` *(New remote)* |
| `name>` | `onedrive` *(Must be lowercase `onedrive`)* |
| `Storage>` | `onedrive` *(Microsoft OneDrive / SharePoint)* |
| `client_id>` | *(Press Enter to leave blank)* |
| `client_secret>` | *(Press Enter to leave blank)* |
| `region>` | *(Press Enter for global default)* |
| `Edit advanced config?` | `n` |
| `Use web browser to authenticate?` | `y` *(Opens browser: log in with `@gatech.edu` and approve Duo 2FA)* |
| `Your choice>` | Select `SharePoint site` |
| `Site URL>` | `https://gtvault.sharepoint.com/sites/MarineRoboticsGroup` |
| `Select drive / document library` | Select `Documents` |
| `Confirm details?` | `y` |
| `Quit config?` | `q` |

### 3. Verify Connection & Pull Master Spreadsheet
```bash
# Verify connection by listing the team finances directory
rclone ls "onedrive:OPS-1 Operations/FY27 Finances"

# Download the master spreadsheet to your working directory
rclone copy --ignore-checksum --ignore-size --update "onedrive:OPS-1 Operations/FY27 Finances/FY27_Bills_Budget.xlsx" .
```

> [!TIP]
> Once `rclone` is configured, adding `--fresh` (`-f`) to any command (e.g. `mrg-finance doctor --fresh` or `mrg-finance purchase --fresh`) automatically pulls the newest spreadsheet and screenshots from SharePoint before executing.

For `purchase --fresh` and `bill-request --fresh`, the workbook syncs first, then only the selected order/bill's evidence folder downloads after selection. An evidence-download timeout warns and continues with local files; evidence checks still apply before uploading. Purchases continue to verify the current vendor cart or saved quote.

---

## 📁 Optional: Manual & Offline Usage (Without `rclone`)

While `rclone` is the recommended setup for automated cloud sync, it is **strictly optional**. You can use `mrg-finance` completely offline or with a manually managed spreadsheet.

### 1. Running Locally Without `rclone`
Simply **omit the `--fresh` flag** from any command (e.g., run `mrg-finance doctor` instead of `mrg-finance doctor --fresh`). 

The CLI automatically searches for `FY27_Bills_Budget.xlsx` in this priority order:
1. **Current Working Directory**: `./FY27_Bills_Budget.xlsx`  
   *(If you run `mrg-finance` in the same directory as your downloaded `FY27_Bills_Budget.xlsx`, it detects it automatically!)*
2. **Repository Root**: `~/mrg/finance/FY27_Bills_Budget.xlsx`
3. **Native Desktop OneDrive Sync Folder** *(Mac/Windows)*: Automatically detected if you use the official Microsoft OneDrive desktop sync client.
4. **Custom Path Environment Variable**:
   ```bash
   export FINANCE_XLSX_PATH="/path/to/my_custom_budget.xlsx"
   ```

### 2. Manual Spreadsheet Workflow
1. Download `FY27_Bills_Budget.xlsx` directly from SharePoint in your browser (**File > Save As > Download a Copy**).
2. Move it into your working directory.
3. Run CLI commands without `--fresh`:
   ```bash
   mrg-finance doctor
   mrg-finance price-check --bill "Marine Robotics Group RobotX Testing Equipment Bill"
   mrg-finance report --order 260811_amazon_awu335
   ```
4. When finished, upload the edited spreadsheet back to SharePoint via the web interface (or let your desktop OneDrive client sync it).

### 3. Working Completely Offline (No Internet / Field Use)
* **What works 100% offline**:
  - `mrg-finance doctor` (validates formulas, columns, and costs using local Python libraries).
  - `uv run pytest` (runs the 8 simulation workflows offline against in-memory mock data).
  - `mrg-finance report --order <ID>` (generates formatted `.xlsx` and `.csv` reports; automatically falls back to budgeted baseline unit costs if vendor sites are unreachable).
  - Local spreadsheet editing in Microsoft Excel, LibreOffice, or Numbers.
* **What requires internet**:
  - Dynamic scraping of live vendor prices (`price-check`, `screenshots`) and CampusLabs Engage web submissions (`bill-request`, `purchase`). Prepare everything offline, then submit once connected.

---

## 🧹 Complete Uninstall & Reset

If you ever need to uninstall `mrg-finance` or reset your environment to a clean state:

```bash
# 1. Uninstall the global CLI tool
uv tool uninstall mrg-finance

# 2. Uninstall any pip packages (if installed previously via pip)
pip uninstall -y mrg-finance

# 3. Verify binary is completely removed
which mrg-finance  # Should return empty or 'not found'

# 4. (Optional) Reset rclone SharePoint connection
rclone config delete onedrive
# Or delete the config file entirely: rm -f ~/.config/rclone/rclone.conf

# 5. Clean local virtual environments, test caches, and build artifacts
rm -rf .venv build dist *.egg-info __pycache__ mrg_finance/__pycache__ .pytest_cache
```

---

## 🧪 Running Tests from Scratch

The repository includes a consolidated end-to-end simulation suite in [`tests/test_workflow_simulation.py`](tests/test_workflow_simulation.py). The tests build temporary mock workbooks in memory and verify all 8 core workflows against deterministic ground truth without requiring external network calls or SharePoint logins:

```bash
uv run pytest
```

### Workflows Simulated & Verified:
1. **Spreadsheet Ingestion & Health Checks**: Multi-bill parsing, empty row handling, formula filtering.
2. **Dynamic Price Scraping & Fallbacks**: Scrapes Amazon, Adafruit, and generic vendors; tests baseline cost fallbacks on scrape failure; verifies 10-character Amazon ASIN extraction.
3. **Engage Bill Request Submission**: Authentication, line item entry, cost calculations, and screenshot upload sequencing.
4. **Engage Bill Line Lookup**: Automated bill matching, budget category identification, and dropdown line indexing.
5. **Budget vs Quoted Report Compilation**: Multi-tab formatted Excel sheet (`.xlsx`) and `.csv` generation with executive KPI blocks.
6. **Cart Generation**: 1-Click Amazon Multi-Item Cart URL and Share-A-Cart JSON payload building.
7. **Spreadsheet Review**: Approved versus quoted price reports with cart reconciliation.
8. **Web App Dashboard**: Multi-sheet aggregation and vendor allocation visualization.

---

## 🛠️ CLI Commands Reference

All commands accept `--fresh` (`-f`) when `rclone` is configured to sync directly with SharePoint:

| Command | Description |
| :--- | :--- |
| `mrg-finance doctor [--fresh]` | Diagnostics: validates formulas, missing bill numbers, blank URLs, and non-positive costs. *(Works offline without `--fresh`)*. |
| `mrg-finance price-check [--bill <TITLE>] [--cart]` | Scrapes live vendor prices, reports price deltas, and generates 1-Click Amazon multi-item cart links. |
| `mrg-finance report --order <ORDER_ID>` | Compiles formatted Budget vs Quoted Excel (`.xlsx`) & `.csv` comparison reports. *(Works offline)*. |
| `mrg-finance screenshots [--bill <TITLE>] [--fresh] [--headless] [--browser chrome]` | Opens visible Chrome by default, saves screenshots and a price audit, and offers regular Chrome when verification blocks Selenium. |
| `mrg-finance bill-request [--bill <TITLE>] [--fresh]` | Fills an existing Engage funding draft with screenshot or saved-quote attachments. |
| `mrg-finance purchase [--order <ORDER_ID>] [--fresh] [--cart-source personal]` | Checks cart or saved-quote amounts, builds comparison reports, and fills Engage funding and payee fields. |

---

## 📋 Core Purchasing Workflow Guide

All team purchasing data lives in **`FY27_Bills_Budget.xlsx`**:

### Step 1: Request Funding (`Bills` sheet)
> *Do this when you want SGA to approve budget for future purchases.*

1. Open the **`Bills`** sheet on SharePoint.
2. Group items under a shared **`Bill Title`** (e.g. `Marine Robotics Group RobotX Testing Equipment Bill`).
3. Fill in: `Item Name`, `Vendor`, unit `Cost`, `Quantity`, product `Link` (leave blank when using a saved quote), `Budget Section` (`B03` for equipment/tools, `B06` for supplies), and `Person Requesting`.
4. **Do not edit `Bill Item ID` or `Total Cost`** — Excel calculates these automatically.
5. Create and save the funding request draft in [Engage Budgeting](https://gatech.campuslabs.com/engage/actionCenter/organization/MRG/budgeting) first. Use the same bill title and fiscal year. Copy the numeric request ID from its edit URL (`.../requests#/edit/344042`) into **`Bill No.` on every item row** for that bill. Save and close Excel; let OneDrive finish syncing before using `--fresh`.
6. Fill the existing Engage draft:
   ```bash
   mrg-finance bill-request --fresh
   ```
   The tool adds line items and evidence to that draft; it does not create the Engage request. Review the completed draft and submit it manually to SGA.
7. Wait for SGA approval before preparing a purchase. The Engage request ID is already recorded in **`Bill No.`**; approval is a later step.

---

### Step 2: Order Items (`Ordering` sheet)
> *Do this when you are ready to purchase items with approved funding.*

1. Open the **`Ordering`** sheet.
2. Create an **`Order ID`**: `YYMMDD_vendor_gtusername` (e.g. `260811_amazon_awu335`) on every row in this cart.
3. **Copy the `Bill Item ID`** from the `Bills` sheet into Column B (`Bill Item ID`). Formulas will auto-pull the item details.
4. Fill in: `Quantity` (how many you are ordering now), `Purchaser`, and `Status` (`Pending`).

---

### Step 3: Submit the Purchase Request

Run the automated purchasing assistant:
```bash
mrg-finance purchase --fresh
```
This checks the vendor cart or records a reviewed saved quote, builds the Budget vs Quoted comparison report (`.xlsx`/`.csv`), and fills the Engage request form. The requested amount includes shipping/tax and must match the verified vendor total before attachments upload. Review the spreadsheet and submit manually in Engage.

For flights or other non-catalog purchases from vendors other than Amazon/DigiKey, leave the product link blank. The CLI asks for a saved quote PDF/image and its amount, fills the comparison workbook, and attaches the quote in Engage without a cart or Share-A-Cart. `bill-request` also accepts saved quotes for items without links. See the [purchase guide](docs/user/PURCHASE_GUIDE.md#flights-and-other-purchases-without-product-links).

Select the funding Category/Account in Engage. If neither SGA option is selected, the CLI selects Bill/Budget from the resolved funding references; conflicting selections pause for correction.

Run `mrg-finance purchase --order <ORDER_ID>` to use the default automated cart source; there is no cart-source selection prompt. For Amazon, use `--cart-source personal` to sign into your own account in a dedicated Chrome profile and create a Share-A-Cart link from the actual cart. DigiKey reuses matching cart products and adds missing ones in a persistent browser, pauses for manual bot verification, and uses the Share-A-Cart Everything extension; no cart-source flag is required. The CLI reads DigiKey cart products, quantities, prices, and displayed charges automatically; manual quote entry is an explicit fallback when reading fails. Verified quotes fill the comparison workbook before GT login. Enter at the final continue prompt opens Engage; final submission stays manual. Vendor cart profiles retain Share-A-Cart across runs and working folders. Funding references are read from the approved bill’s Menu → Budget view. The cart link is saved and verified in every matching Ordering row before Engage preparation. See the [purchase guide](docs/user/PURCHASE_GUIDE.md) for CAPTCHA handling, payee lookup, field mapping, and reconciliation. The side-by-side review GUI has been removed.

Purchase offers replacement product URLs before cart preparation and when verified prices exceed allocation. It saves accepted replacements to the active workbook's Ordering Link/Vendor cells and rebuilds the cart for the detected vendor, including Amazon-to-DigiKey changes. Approved bill prices remain the baseline.

*(If submitting manually without the CLI: take a vendor cart screenshot, open [Create Purchase Request in Engage](https://gatech.campuslabs.com/engage/actionCenter/organization/MRG/Finance/CreatePurchaseRequest), attach your cart screenshot and price comparison, and record the Engage URL in Col V and cart link in Col U).*

---

## 📱 Mobile Purchasing Web App

The repository includes a mobile-friendly Flask web application located in [`web-app/`](web-app/) designed to run 24/7 on the lab's SIM PC (accessible via Tailscale):
- **Quick Add**: Add items with vendor URLs directly from your phone.
- **Background Scraping**: Automatic screenshot capture and price fetching.
- **Bi-directional Cloud Sync**: Direct reads from local cached copy and writes to SharePoint via Microsoft Graph API.

To run the web app locally:
```bash
python web-app/app.py
# Access http://localhost:5000 (Set LOGIN_PASSWORD in your environment)
```

---

## ❓ Troubleshooting & FAQs

### Token Expired or OAuth Error on `rclone`
If SharePoint synchronization reports an authorization error:
```bash
rclone config reconnect onedrive:
```
Follow the browser prompt to re-authenticate with your Georgia Tech credentials and approve Duo 2FA.

### Running with a Custom Spreadsheet Path
If your spreadsheet is stored in a custom directory, point the CLI to it with:
```bash
export FINANCE_XLSX_PATH="/path/to/my_custom_budget.xlsx"
```

### Windows Path Whitespace Issues
`mrg-finance` v0.2.8+ automatically handles usernames and paths containing spaces on Windows without splitting arguments.

### Headless Chrome / Selenium Issues
Selenium Manager uses installed Chrome or downloads Chrome for Testing and its matching driver when Chrome is unavailable. New Mac users normally do not need a manual Chrome installation. The first browser run needs internet to obtain uncached components; manually installing Chrome is a fallback when browser downloads are blocked. [Selenium browser management](https://www.selenium.dev/documentation/selenium_manager/)

If verification loops in Selenium, use `mrg-finance screenshots --browser chrome` to capture through your regular installed Chrome on macOS, Windows, or Linux. This requires a one-time installation of the bundled **MRG Finance Evidence** extension; the CLI opens setup instructions with its folder path. Regular Chrome captures the visible product page and retains your existing browser profile. CAPTCHA pages remain excluded from bill evidence. See the [regular Chrome and local-workbook guide](docs/user/REGULAR_CHROME_GUIDE.md).

---

## 📚 Detailed Reference Guides
- [Video Recording Runbook](docs/user/VIDEO_RUNBOOK.md) — Recording sequence, narration, and setup notes for installation, funding bills, purchases, and optional feature clips.
- [Bill Request Automation Guide](docs/user/BILL_REQUEST_GUIDE.md) — Step-by-step interactive walkthrough for `mrg-finance bill-request`, GT Duo MFA, form autofill, and quote screenshots.
- [Regular Chrome & Local Workbook Guide](docs/user/REGULAR_CHROME_GUIDE.md) — Cross-platform screenshot fallback, one-time extension setup, and local spreadsheet commands.
- [Purchase Request Automation Guide](docs/user/PURCHASE_GUIDE.md) — Cart or saved-quote preparation, Engage funding lookups, and quote/cart evidence plus the Excel comparison report.
- [Spreadsheet & Manual Workflow Guide](docs/user/WORKFLOW_GUIDE.md) — Comprehensive schema, formulas, column reference, and manual Engage walkthrough.
- [CLI & Troubleshooting Guide](docs/user/CLI_GUIDE.md) — Full CLI flags, custom paths, and troubleshooting FAQs.
- [Developer & Architecture Guide](docs/dev/DEVELOPMENT.md) — System architecture, simulation test suites, SIM PC deployment, and Graph API.
