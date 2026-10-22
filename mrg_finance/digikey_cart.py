"""Prepare DigiKey carts through the visible website, with manual challenge recovery."""

from collections import Counter
import re

from selenium.common.exceptions import (
    ElementClickInterceptedException, ElementNotInteractableException,
    StaleElementReferenceException, TimeoutException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait

from . import digikey_quote, price_scraper
from .screenshot_capture import capture_evidence, navigate_for_evidence, save_page_screenshot


CART_URL = "https://www.digikey.com/ordering/shoppingcart"


def _cart_count(driver):
    counts = set()
    for link in driver.find_elements(By.CSS_SELECTOR, "a[href*='shoppingcart']"):
        if not link.is_displayed():
            continue
        text = " ".join(link.text.split())
        match = re.fullmatch(r"(?:your item\(s\)\s*)?(\d+)(?:\s*items?(?:\(s\))?)?", text, re.I)
        if match:
            counts.add(int(match[1]))
    return counts.pop() if len(counts) == 1 else None


def _manual_add(driver, item, folder, reason):
    diagnostic = save_page_screenshot(driver, folder / "cart_diagnostics" / "digikey_add.png", full_page=False)
    print(f"\nDigiKey could not confirm adding {item['item_name']}: {reason}\n"
          f"Diagnostic: {diagnostic}\n"
          "The browser is still open. Complete any verification or vendor prompt, then check the cart.\n"
          f"Ensure it contains {item['quantity']} of this product:\n  {item['link']}\n"
          "If it is already in the cart at that quantity, leave it there and press Enter. "
          "Otherwise add or correct it in Chrome, then press Enter.")
    if input("Finish adding this DigiKey item, then Enter (or 'cancel'): ").strip().lower() in ("cancel", "q", "quit"):
        raise ValueError("DigiKey cart preparation cancelled; no Engage request was prepared.")


def add_digikey_item(driver, item, folder):
    """Add once at the requested quantity; never bypass a challenge or guess controls."""
    navigate_for_evidence(driver, item["link"])
    price_scraper.dismiss_popups_and_interstitials(driver)
    name = "".join(c if c.isalnum() or c in " -_" else "_" for c in item["item_name"])
    capture_evidence(driver, folder / (name + ".png"), interactive=True)
    before = _cart_count(driver)

    def controls(d):
        buttons = [e for e in d.find_elements(By.XPATH,
            "//button[translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')='add to cart'] | "
            "//input[translate(@value, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')='add to cart']")
            if e.is_displayed() and e.is_enabled()]
        if len(buttons) != 1:
            return False
        button = buttons[0]
        quantity_selector = (
            "input[aria-label='Quantity' i], input[placeholder='Quantity' i], "
            "input[name='quantity' i], input[id*='quantity' i], input[data-testid*='quantity' i], input[type='number']")
        # Related-product tables also have quantity fields. Prefer the buy box
        # around the actual Add to Cart button rather than every input on page.
        for scope in button.find_elements(By.XPATH, "./ancestor::*[.//input][1]"):
            quantities = [e for e in scope.find_elements(By.CSS_SELECTOR, quantity_selector)
                          if e.is_displayed() and e.is_enabled()]
            if not quantities:
                quantities = [e for e in scope.find_elements(By.CSS_SELECTOR,
                    "input:not([type='hidden']):not([type='checkbox']):not([type='radio'])"
                    ":not([type='search']):not([type='submit']):not([type='button'])")
                    if e.is_displayed() and e.is_enabled()]
            if len(quantities) == 1:
                return quantities[0], button
            if quantities:
                return False
        quantities = [e for e in d.find_elements(By.CSS_SELECTOR, quantity_selector)
                      if e.is_displayed() and e.is_enabled()]
        return (quantities[0], button) if len(quantities) == 1 else False

    try:
        quantity, button = WebDriverWait(driver, 10, ignored_exceptions=(StaleElementReferenceException,)).until(controls)
        maximum = quantity.get_attribute("max")
        if maximum and maximum.isdigit() and item["quantity"] > int(maximum):
            raise ValueError(f"DigiKey limits {item['item_name']} to {maximum}; requested {item['quantity']}. "
                             "Correct the order quantity or replace its product URL before continuing.")
        quantity.clear()
        quantity.send_keys(str(item["quantity"]))
        quantity.send_keys(Keys.TAB)
        # A React update can replace the buy box when quantity changes.
        quantity, button = WebDriverWait(driver, 10, ignored_exceptions=(StaleElementReferenceException,)).until(controls)
        if quantity.get_attribute("value") != str(item["quantity"]):
            _manual_add(driver, item, folder, "quantity field did not retain the requested value")
            return
        driver.execute_script("arguments[0].scrollIntoView({block:'center', inline:'nearest'});", button)
        button.click()

        def added(d):
            count = _cart_count(d)
            if before is not None and count is not None and count > before:
                return True
            for alert in d.find_elements(By.CSS_SELECTOR, "[role='alert'], [role='status'], [aria-live='polite']"):
                if (alert.is_displayed()
                    and not re.search(r"\b(?:not|unable|failed|cannot|could not)\b", alert.text, re.I)
                    and re.search(r"\b(?:successfully added|added to (?:your )?cart)\b", alert.text, re.I)):
                    return True
            return False

        # The badge/toast is only a loading hint: some DigiKey layouts never
        # update it, even when the add succeeded. Briefly allow the add request
        # to finish, then use the actual cart instead of waiting for a toast.
        try:
            WebDriverWait(driver, 2, ignored_exceptions=(StaleElementReferenceException,)).until(added)
        except TimeoutException:
            pass
        print(f"  Checking the DigiKey cart for {item['quantity']} x {item['item_name']}…", flush=True)
        navigate_for_evidence(driver, CART_URL)
        # Inspect challenges in this same session; never treat them as proof
        # of a successful add or click Add again after an uncertain result.
        capture_evidence(driver, folder / (name + "_after_add.png"), interactive=True)
        part = digikey_quote.product_id(item["link"])

        def in_cart(d):
            try:
                snapshot = digikey_quote.read_cart(d)
            except ValueError:
                return False
            return sum(row["quantity"] for row in snapshot["items"]
                       if row["product_id"] == part) == item["quantity"]

        WebDriverWait(driver, 5, ignored_exceptions=(StaleElementReferenceException,)).until(in_cart)
        print(f"  Confirmed {item['quantity']} x {item['item_name']} in the cart.", flush=True)
    except (TimeoutException, ElementClickInterceptedException, ElementNotInteractableException, StaleElementReferenceException) as error:
        _manual_add(driver, item, folder, type(error).__name__)


def prepare_digikey_items(driver, items, folder):
    """Reuse matching rows, add absent products, and repair conflicts before adding."""
    grouped = {}
    for item in items:
        part = digikey_quote.product_id(item["link"])
        if part in grouped:
            grouped[part]["quantity"] += item["quantity"]
        else:
            grouped[part] = dict(item)
    expected = {part: item["quantity"] for part, item in grouped.items()}
    while True:
        navigate_for_evidence(driver, CART_URL)
        capture_evidence(driver, folder / "digikey_cart_before.png", interactive=True)
        body = driver.find_element(By.TAG_NAME, "body").text.lower()
        if any(text in body for text in ("your shopping cart is empty", "your cart is empty")):
            additions = list(grouped.values())
            break
        try:
            snapshot = digikey_quote.read_cart(driver)
            actual = Counter()
            for row in snapshot["items"]:
                actual[row["product_id"]] += row["quantity"]
            conflicts = {part: qty for part, qty in actual.items() if expected.get(part) != qty}
            if not conflicts:
                additions = [item for part, item in grouped.items() if part not in actual]
                print(f"Reusing {len(actual)} matching DigiKey product(s); adding {len(additions)} missing product(s).")
                break
            reason = "The current cart contains different products or quantities from this order."
            print("\nCurrent DigiKey cart:")
            for part, qty in actual.items():
                name = grouped[part]["item_name"] if part in grouped else f"unrelated product {part}"
                print(f"  {qty} x {name}")
        except ValueError as error:
            reason = f"Could not read the existing cart: {error}"
        print(f"\n{reason}\nThis order needs:")
        for item in grouped.values():
            print(f"  {item['quantity']} x {item['item_name']}\n    {item['link']}")
        print("In the open DigiKey cart, use New Cart for a different order, or correct the existing rows.\n"
              "Once the cart is empty or contains only matching rows, automatic preparation will add missing products.")
        while True:
            answer = input("Fix the DigiKey cart, then Enter to recheck and continue automatic preparation (or 'cancel'): ").strip().lower()
            if answer in ("cancel", "q", "quit"):
                raise ValueError("DigiKey cart preparation cancelled; no Engage request was prepared.")
            if not answer:
                break
            print("Correct the cart in Chrome and press Enter, or type 'cancel'.")
    for n, item in enumerate(additions, 1):
        print(f"\nDigiKey product {n}/{len(additions)}: {item['item_name']} (quantity {item['quantity']})")
        add_digikey_item(driver, item, folder)
