import json
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

from backend.utils.data_cleaning import clean_price_value


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-IN,en;q=0.9",
}

CAPTCHA_SIGNALS = ("captcha", "robot check", "are you a human", "access denied", "verify you are human")


def _extract_store_from_url(url):
    """Derive a clean store label from a URL hostname."""
    hostname = urlparse(url).netloc.lower()
    if hostname.startswith("www."):
        hostname = hostname[4:]
    return hostname or "Online Store"


def fetch_page(url, timeout=10):
    """Fetch a public product page with graceful network and anti-bot error handling."""
    if not url or not url.startswith(("http://", "https://")):
        return None, "Please enter a valid http:// or https:// product URL."

    try:
        response = requests.get(url, headers=HEADERS, timeout=timeout)
        if response.status_code in (403, 429, 503):
            return None, (
                f"Website returned status {response.status_code} (rate-limited or restricted). "
                "Please enter product details manually."
            )
        response.raise_for_status()
        html = response.text
        lowered = html.lower()
        if any(sig in lowered for sig in CAPTCHA_SIGNALS) and "price" not in lowered:
            return None, "Website requested human verification/CAPTCHA. Use manual price entry instead."
        return html, None
    except requests.exceptions.Timeout:
        return None, "Request timed out while contacting the website."
    except requests.exceptions.ConnectionError:
        return None, "Connection error — check the URL or your internet connection."
    except requests.exceptions.RequestException as err:
        return None, f"Failed to fetch page: {err}"


def _extract_json_ld(soup):
    """Try extracting product name and price from JSON-LD structured data."""
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except Exception:
            continue

        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict):
                continue
            offers = item.get("offers")
            if isinstance(offers, list) and offers:
                offers = offers[0]
            if isinstance(offers, dict):
                price = clean_price_value(offers.get("price"))
                name = item.get("name")
                if price:
                    return name, price
    return None, None


def _extract_meta_tags(soup):
    """Try extracting product title and price from OpenGraph / meta tags."""
    title_meta = soup.find("meta", property="og:title") or soup.find("meta", attrs={"name": "title"})
    price_meta = (
        soup.find("meta", property="product:price:amount")
        or soup.find("meta", property="og:price:amount")
        or soup.find("meta", attrs={"itemprop": "price"})
    )
    name = title_meta.get("content", "").strip() if title_meta else None
    price = clean_price_value(price_meta.get("content")) if price_meta else None
    return name, price


def parse_product(html, url):
    """Parse product title, price, and image from HTML using site and generic selectors."""
    soup = BeautifulSoup(html, "html.parser")
    domain = _extract_store_from_url(url)

    # 1. Reference project selector support (books.toscrape.com)
    if "books.toscrape.com" in domain:
        h1 = soup.select_one("h1")
        price_el = soup.select_one(".price_color")
        name = h1.get_text(strip=True) if h1 else "Book Product"
        price = clean_price_value(price_el.get_text(strip=True)) if price_el else None
        if price:
            return {"product_name": name, "price": price, "store": domain, "image_url": ""}

    # 2. Structured JSON-LD and Meta tags
    name, price = _extract_json_ld(soup)
    if not price:
        meta_name, meta_price = _extract_meta_tags(soup)
        name = name or meta_name
        price = meta_price

    # 3. Common HTML fallback selectors
    if not name:
        for selector in ("#productTitle", "h1.product-title", "h1"):
            el = soup.select_one(selector)
            if el and el.get_text(strip=True):
                name = el.get_text(strip=True)
                break

    if not price:
        for selector in (
            ".a-price .a-offscreen",
            ".Nx9bqj",
            "[itemprop='price']",
            ".price_color",
            ".product-price",
            ".price",
        ):
            el = soup.select_one(selector)
            if el:
                candidate = clean_price_value(el.get("content") or el.get_text(strip=True))
                if candidate:
                    price = candidate
                    break

    img_meta = soup.find("meta", property="og:image")
    image_url = img_meta.get("content", "").strip() if img_meta else ""

    if not price:
        return None

    return {
        "product_name": (name or "Tracked Product")[:180],
        "price": price,
        "store": domain,
        "image_url": image_url,
    }


def scrape_product(url):
    """Fetch and parse a product URL, returning (product_dict, error_message)."""
    html, err = fetch_page(url)
    if err:
        return None, err

    parsed = parse_product(html, url)
    if not parsed:
        return None, (
            "Could not automatically detect the price on this page. "
            "Please enter the product name and price manually."
        )
    return parsed, None
