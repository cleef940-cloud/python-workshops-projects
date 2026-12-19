from curl_cffi import requests as cffi_requests
from bs4 import BeautifulSoup
import csv, os, re, json, smtplib
from datetime import datetime
from email.message import EmailMessage

# --- CONFIG: EDIT THESE ---
# Add more products by adding more entries to this list.
PRODUCTS = [
    {
        "url": "https://www.jumia.co.ke/renewed-refurbished-laptops-elitebook-x360-1030-g8-intel-core-i7-1185g7-8gb-ram-256gb-ssd-13.3-fhd-touchscreen-display-330089116.html",
        "target": 45000,  # alert if price drops to this (KES) or lower. Current price is KSh 48,999.
    },
]

CSV_FILE = "prices.csv"

# Email alert - use a Gmail App Password, not your normal password
from config_private import SENDER_EMAIL, SENDER_APP_PASSWORD, RECEIVER_EMAIL
# --------------------------

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Accept-Language": "en-KE,en;q=0.9",
}


def parse_price(text):
    # Grabs the first number: "KSh 4,999" / "KSh 4,999.00" / "KSh 4,999 - KSh 6,000"
    m = re.search(r"\d[\d,]*(?:\.\d+)?", text)
    return int(float(m.group().replace(",", ""))) if m else 0


def get_price(url):
    res = cffi_requests.get(url, headers=headers, impersonate="chrome", timeout=20)
    print("HTTP status:", res.status_code, "| page size:", len(res.text))
    res.raise_for_status()  # stops on 404/403 instead of carrying on
    soup = BeautifulSoup(res.text, "html.parser")

    name, price = None, 0

    # Attempt 1: structured data embedded in the page
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except json.JSONDecodeError:
            continue
        for item in (data if isinstance(data, list) else [data]):
            if isinstance(item, dict) and item.get("@type") == "Product":
                name = item.get("name") or name
                offers = item.get("offers", {})
                if isinstance(offers, list):
                    offers = offers[0] if offers else {}
                if isinstance(offers, dict):
                    raw = offers.get("price") or offers.get("lowPrice") or ""
                    price = parse_price(str(raw)) or price

    # Attempt 2: CSS selectors
    if not name:
        name_tag = soup.select_one("h1")
        name = name_tag.get_text(strip=True) if name_tag else None
    if not price:
        price_tag = soup.select_one("span.-b.-ltr.-tal.-fs24")
        price = parse_price(price_tag.get_text(strip=True)) if price_tag else 0

    # Attempt 3: first "KSh" amount on the page (the current price appears before the crossed-out old one)
    if not price:
        node = soup.find(string=re.compile(r"KSh\s*\d"))
        price = parse_price(node) if node else 0

    return name or "Unknown Product", price


def send_alert(name, price, url, target):
    msg = EmailMessage()
    msg["Subject"] = f"PRICE DROP: {name[:60]} now KSh {price:,}"
    msg["From"] = SENDER_EMAIL
    msg["To"] = RECEIVER_EMAIL
    msg.set_content(f"{name}\nNow: KSh {price:,}\nTarget: KSh {target:,}\nLink: {url}")

    password = SENDER_APP_PASSWORD.replace(" ", "")

    def via_587():
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.ehlo()
            smtp.login(SENDER_EMAIL, password)
            smtp.send_message(msg)

    def via_465():
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
            smtp.login(SENDER_EMAIL, password)
            smtp.send_message(msg)

    for label, method in (("port 587", via_587), ("port 465", via_465)):
        try:
            method()
            print(f"Alert email sent! (via {label})")
            return
        except smtplib.SMTPAuthenticationError:
            print("Gmail rejected the login: check the App Password and that 2-Step Verification is on.")
            return
        except (smtplib.SMTPException, OSError) as e:
            print(f"Email failed via {label}: {e}")
    print("Both ports failed. Likely antivirus/firewall or network blocking SMTP.")


def check_product(product):
    url, target = product["url"], product["target"]
    try:
        name, price = get_price(url)
    except Exception as e:
        print("Request failed:", e)
        return

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"{now} | {name} | KSh {price:,}")

    if price <= 0 or name == "Unknown Product":
        print("Scrape failed, not saving or alerting. Check the URL and the selectors.")
        return

    file_exists = os.path.exists(CSV_FILE)
    with open(CSV_FILE, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(["date", "product", "price", "url"])
        writer.writerow([now, name, price, url])

    if price <= target:
        send_alert(name, price, url, target)
    else:
        print(f"No drop yet. Need KSh {target:,} or less.")


def main():
    for product in PRODUCTS:
        check_product(product)


if __name__ == "__main__":
    main()