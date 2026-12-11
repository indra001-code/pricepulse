from datetime import datetime, timedelta
import os
from pathlib import Path
import re
from urllib.parse import quote_plus
import numpy as np
import pandas as pd
import requests

from backend.utils.data_cleaning import clean_price_value


DATA_DIR = Path(__file__).resolve().parents[2] / "data"
USD_TO_INR = 84.0
_catalog_cache = None
_datafiniti_cache = None


def reset_catalog_cache():
    """Clear the cached catalog so newly imported Kaggle/CSV datasets appear immediately."""
    global _catalog_cache, _datafiniti_cache
    _catalog_cache = None
    _datafiniti_cache = None


def _get_datafiniti_df():
    """Load and cache compact multi-date Datafiniti electronics pricing DataFrame."""
    global _datafiniti_cache
    if _datafiniti_cache is not None:
        return _datafiniti_cache

    path = DATA_DIR / "datafiniti_electronics.csv"
    if not path.exists():
        _datafiniti_cache = pd.DataFrame()
        return _datafiniti_cache

    _datafiniti_cache = pd.read_csv(path)
    return _datafiniti_cache


def _load_datafiniti_electronics():
    """Summarize multi-date Datafiniti electronics pricing records by product and merchant."""
    df = _get_datafiniti_df()
    if df.empty:
        return pd.DataFrame()

    sorted_df = df.sort_values("date")
    records = []
    for (name, store), group in sorted_df.groupby(["product_name", "store"]):
        latest = group.iloc[-1]
        current_price = float(latest["price_inr"])
        peak_price = float(max(group["price_max_inr"].max(), current_price))
        discount_pct = (
            round(((peak_price - current_price) / peak_price) * 100, 1)
            if peak_price > current_price
            else 0.0
        )
        deal_score = int(max(45, min(97, round(55 + discount_pct * 1.1 + min(15, len(group) * 2)))))

        extra_specs = {
            "Brand": str(latest.get("brand") or "N/A"),
            "Condition": str(latest.get("condition") or "New"),
            "Recorded Dates": str(len(group)),
            "Original USD Price": f"${float(latest.get('usd_price') or 0):,.2f} USD (1 USD = ₹{int(USD_TO_INR)})",
        }
        weight_val = str(latest.get("weight") or "").strip()
        if weight_val and weight_val.lower() != "nan":
            extra_specs["Weight"] = weight_val

        img_val = str(latest.get("image_url") or "").strip()
        url_val = str(latest.get("product_url") or "").strip()
        records.append(
            {
                "product_name": str(name),
                "store": str(store),
                "main_category": str(latest.get("category") or "Electronics"),
                "category": "Electronics (Multi-Store)",
                "current_price": round(current_price, 2),
                "actual_price": round(peak_price, 2),
                "discount_pct": discount_pct,
                "deal_score": deal_score,
                "rating": None,
                "no_of_ratings": f"{len(group)} historical price checks",
                "image_url": "" if img_val.lower() in ("nan", "none") else img_val,
                "product_url": "" if url_val.lower() in ("nan", "none") else url_val,
                "dataset_source": "datafiniti_electronics.csv",
                "extra_specs": extra_specs,
            }
        )
    return pd.DataFrame(records)


def _load_electronics_catalog():
    """Load and normalize products from electronics_product.csv."""
    path = DATA_DIR / "electronics_product.csv"
    if not path.exists():
        return pd.DataFrame()

    df = pd.read_csv(path)
    records = []
    for _, row in df.iterrows():
        name = str(row.get("name", "")).strip()
        if not name:
            continue
        actual_price = clean_price_value(row.get("actual_price"))
        discount_price = clean_price_value(row.get("discount_price"))
        current_price = discount_price or actual_price
        if not current_price:
            continue
        peak_price = actual_price if actual_price and actual_price >= current_price else current_price
        discount_pct = (
            round(((peak_price - current_price) / peak_price) * 100, 1)
            if peak_price > current_price
            else 0.0
        )

        rating_val = pd.to_numeric(row.get("ratings"), errors="coerce")
        reviews_raw = str(row.get("no_of_ratings", "")).strip()
        reviews_str = "" if reviews_raw.lower() in ("nan", "none", "") else reviews_raw
        deal_score = int(
            max(
                35,
                min(
                    98,
                    round(
                        45
                        + discount_pct * 0.9
                        + ((float(rating_val) - 3.5) * 10 if pd.notna(rating_val) else 0)
                    ),
                ),
            )
        )

        records.append(
            {
                "product_name": name,
                "store": "Amazon.in (Dataset)"
                if "amazon.in" in str(row.get("link", "")).lower()
                else "Electronics Catalog",
                "main_category": str(row.get("main_category") or "Electronics").strip(),
                "category": str(row.get("sub_category") or row.get("main_category") or "Electronics").strip(),
                "current_price": current_price,
                "actual_price": peak_price,
                "discount_pct": discount_pct,
                "deal_score": deal_score,
                "rating": round(float(rating_val), 1) if pd.notna(rating_val) else None,
                "no_of_ratings": reviews_str,
                "image_url": str(row.get("image", "")).strip(),
                "product_url": str(row.get("link", "")).strip(),
                "dataset_source": "electronics_product.csv",
                "extra_specs": None,
            }
        )
    return pd.DataFrame(records)


def _load_general_product_dataset():
    """Load and normalize products from product_price_dataset.csv."""
    path = DATA_DIR / "product_price_dataset.csv"
    if not path.exists():
        return pd.DataFrame()

    df = pd.read_csv(path)
    records = []
    for _, row in df.iterrows():
        name = str(row.get("ProductName", "")).strip()
        brand = str(row.get("Brand", "")).strip()
        full_name = f"{brand} {name}".strip() if brand and brand.lower() != "nan" else name
        price_val = clean_price_value(row.get("Price"))
        if not full_name or not price_val:
            continue
        rating_val = pd.to_numeric(row.get("Rating"), errors="coerce")
        reviews_val = row.get("NumReviews")
        reviews_str = str(int(reviews_val)) if pd.notna(reviews_val) else ""
        records.append(
            {
                "product_name": full_name,
                "store": brand or "Retail Catalog",
                "main_category": str(row.get("Category", "General")).strip(),
                "category": str(row.get("Category", "General")).strip(),
                "current_price": price_val,
                "actual_price": round(price_val * 1.15, 2),
                "discount_pct": 13.0,
                "deal_score": 68,
                "rating": round(float(rating_val), 1) if pd.notna(rating_val) else None,
                "no_of_ratings": reviews_str,
                "image_url": "",
                "product_url": "",
                "dataset_source": "product_price_dataset.csv",
                "extra_specs": None,
            }
        )
    return pd.DataFrame(records)


def _load_kaggle_cars_dataset():
    """Load and normalize vehicle listings from Kaggle's cars_raw.csv dataset."""
    path = DATA_DIR / "cars_raw.csv"
    if not path.exists():
        return pd.DataFrame()

    df = pd.read_csv(path)
    records = []
    for _, row in df.iterrows():
        year = str(row.get("Year", "")).strip()
        make = str(row.get("Make", "")).strip()
        model = str(row.get("Model", "")).strip()
        if not make or not model:
            continue
        title = f"{year} {make} {model}".strip()
        usd_price = clean_price_value(row.get("Price"))
        if not usd_price:
            continue

        inr_price = round(usd_price * USD_TO_INR, 2)
        deal_type = str(row.get("DealType", "")).strip()
        if deal_type == "Great":
            discount_pct = 14.0
            deal_score = 86
        elif deal_type == "Good":
            discount_pct = 9.0
            deal_score = 72
        else:
            discount_pct = 4.0
            deal_score = 55

        peak_inr = round(inr_price / (1 - discount_pct / 100.0), 2)
        rating_val = pd.to_numeric(row.get("ConsumerRating"), errors="coerce")
        reviews_val = row.get("ConsumerReviews")
        reviews_str = str(int(reviews_val)) if pd.notna(reviews_val) else ""
        seller = str(row.get("SellerName", "")).strip()
        store = seller if seller and seller.lower() != "nan" else f"{make} Dealer"
        ext_color = str(row.get("ExteriorColor", "")).strip()
        if ext_color.lower() in ("nan", "none"):
            ext_color = ""
        car_img_url = (
            f"/api/car-image?make={quote_plus(make)}&model={quote_plus(model)}"
            f"&year={quote_plus(year)}&color={quote_plus(ext_color)}"
        )

        extra_specs = {
            "Condition": str(row.get("Used/New", "Used")).strip(),
            "Exterior Color": ext_color or "Standard",
            "Mileage": f"{row.get('Mileage', 'N/A')} mi",
            "Fuel Type": str(row.get("FuelType", "N/A")).strip(),
            "Transmission": str(row.get("Transmission", "N/A")).strip(),
            "Engine": str(row.get("Engine", "N/A")).strip(),
            "Drivetrain": str(row.get("Drivetrain", "N/A")).strip(),
            "Original Kaggle Price": f"${usd_price:,.0f} USD (1 USD = ₹{int(USD_TO_INR)})",
        }

        records.append(
            {
                "product_name": title,
                "store": store,
                "main_category": "Cars & Vehicles",
                "category": "Cars & Vehicles",
                "current_price": inr_price,
                "actual_price": peak_inr,
                "discount_pct": discount_pct,
                "deal_score": deal_score,
                "rating": round(float(rating_val), 1) if pd.notna(rating_val) else None,
                "no_of_ratings": reviews_str,
                "image_url": car_img_url,
                "product_url": f"https://www.cars.com/shopping/results/?keyword={quote_plus(title)}",
                "dataset_source": "cars_raw.csv (Kaggle)",
                "extra_specs": extra_specs,
            }
        )
    return pd.DataFrame(records)


def _load_flipkart_smartphones():
    """Load and normalize mobile listings from flipkart_smartphones_data.csv."""
    path = DATA_DIR / "flipkart_smartphones_data.csv"
    if not path.exists():
        return pd.DataFrame()

    df = pd.read_csv(path)
    records = []
    for _, row in df.iterrows():
        name = str(row.get("Product Name", "")).strip()
        if not name:
            continue
        actual_price = clean_price_value(row.get("Actual Price"))
        discount_price = clean_price_value(row.get("Discounted Price"))
        current_price = discount_price or actual_price
        if not current_price:
            continue
        peak_price = actual_price if actual_price and actual_price >= current_price else current_price
        discount_pct = (
            round(((peak_price - current_price) / peak_price) * 100, 1)
            if peak_price > current_price
            else 0.0
        )

        ratings_cnt = str(row.get("Ratings Count", "")).strip()
        reviews_cnt = str(row.get("Reviews Count", "")).strip()
        reviews_label = ""
        if ratings_cnt and ratings_cnt.lower() != "nan":
            reviews_label = f"{ratings_cnt} ratings"
            if reviews_cnt and reviews_cnt.lower() != "nan":
                reviews_label += f", {reviews_cnt} reviews"

        deal_score = int(max(42, min(97, round(52 + discount_pct * 1.1))))
        img_url = str(row.get("Image URL", "")).strip()
        if img_url.lower() in ("nan", "none"):
            img_url = ""

        records.append(
            {
                "product_name": name,
                "store": "Flipkart (Dataset)",
                "main_category": "Mobiles & Smartphones",
                "category": "Smartphones",
                "current_price": current_price,
                "actual_price": peak_price,
                "discount_pct": discount_pct,
                "deal_score": deal_score,
                "rating": 4.3 if reviews_label else None,
                "no_of_ratings": reviews_label,
                "image_url": img_url,
                "product_url": f"https://www.flipkart.com/search?q={quote_plus(name)}",
                "dataset_source": "flipkart_smartphones_data.csv",
                "extra_specs": None,
            }
        )
    return pd.DataFrame(records)


def get_catalog_dataframe():
    """Return cached unified catalog DataFrame across uploaded CSV and Kaggle datasets."""
    global _catalog_cache
    if _catalog_cache is not None:
        return _catalog_cache

    parts = [
        _load_flipkart_smartphones(),
        _load_datafiniti_electronics(),
        _load_electronics_catalog(),
        _load_general_product_dataset(),
        _load_kaggle_cars_dataset(),
    ]
    valid_parts = [p for p in parts if not p.empty]
    if not valid_parts:
        _catalog_cache = pd.DataFrame()
        return _catalog_cache

    combined = pd.concat(valid_parts, ignore_index=True)
    combined = combined.drop_duplicates(subset=["product_name", "store"]).reset_index(drop=True)
    _catalog_cache = combined
    return _catalog_cache


def search_catalog(query="", limit=15):
    """Search uploaded product and Kaggle datasets by product name or category."""
    df = get_catalog_dataframe()
    if df.empty:
        return []

    q = (query or "").strip().lower()
    if not q:
        subset = df.head(limit)
    else:
        tokens = [t for t in q.split() if t]
        mask = pd.Series(True, index=df.index)
        names_lower = df["product_name"].str.lower()
        cats_lower = df["category"].str.lower()
        for tok in tokens:
            mask &= names_lower.str.contains(tok, regex=False) | cats_lower.str.contains(tok, regex=False)
        subset = df[mask].head(limit)

    return subset.replace({np.nan: None}).to_dict(orient="records")


def browse_catalog_deals(category=None, deal_type=None, query="", limit=16, offset=0):
    """Filter and paginate catalog items for the bubbly Deals Explorer grid."""
    df = get_catalog_dataframe()
    if df.empty:
        return {"deals": [], "total": 0, "categories": []}

    categories = df["category"].value_counts().head(15).index.tolist()

    working = df.copy()
    if category and category != "All":
        working = working[working["category"].str.lower() == category.strip().lower()]

    if query and query.strip():
        tokens = [t for t in query.strip().lower().split() if t]
        names_lower = working["product_name"].str.lower()
        for tok in tokens:
            working = working[names_lower.str.contains(tok, regex=False)]
            names_lower = working["product_name"].str.lower()

    if deal_type == "biggest_drops":
        working = working[working["discount_pct"] >= 35].sort_values("discount_pct", ascending=False)
    elif deal_type == "top_rated":
        working = working[working["rating"].fillna(0) >= 4.2].sort_values("deal_score", ascending=False)
    elif deal_type == "best_score":
        working = working.sort_values("deal_score", ascending=False)

    total = int(len(working))
    page_df = working.iloc[offset : offset + limit]
    return {
        "deals": page_df.replace({np.nan: None}).to_dict(orient="records"),
        "total": total,
        "categories": categories,
    }


def get_catalog_item(product_name, store=None):
    """Retrieve a single product record from the unified catalog by exact name."""
    df = get_catalog_dataframe()
    if df.empty:
        return None

    mask = df["product_name"].str.lower() == product_name.strip().lower()
    if store:
        mask &= df["store"].str.lower() == store.strip().lower()
    matches = df[mask]
    if matches.empty:
        return None
    return matches.iloc[0].replace({np.nan: None}).to_dict()


def build_catalog_price_timeline(catalog_item, points=8):
    """Build price timeline from real multi-date records when available, else MRP-to-current baseline."""
    if catalog_item.get("dataset_source") == "datafiniti_electronics.csv":
        df = _get_datafiniti_df()
        if not df.empty:
            matched = df[
                df["product_name"].str.lower() == str(catalog_item["product_name"]).lower()
            ].sort_values("date")
            if len(matched) >= 2:
                return [
                    {
                        "product_name": str(row["product_name"]),
                        "store": str(row["store"]),
                        "price": round(float(row["price_inr"]), 2),
                        "date": str(row["date"]),
                        "source": "datafiniti_history",
                    }
                    for _, row in matched.iterrows()
                ]

    current_price = float(catalog_item["current_price"])
    actual_price = float(catalog_item.get("actual_price") or current_price)
    base_date = datetime.now().date() - timedelta(days=(points - 1) * 7)

    ratios = [1.0, 0.97, 0.99, 0.93, 0.95, 0.90, 0.92, 0.88]
    span = actual_price - current_price
    timeline = []

    for idx in range(points):
        dt = (base_date + timedelta(days=idx * 7)).strftime("%Y-%m-%d")
        if idx == 0:
            price = round(actual_price, 2)
        elif idx == points - 1:
            price = round(current_price, 2)
        else:
            factor = idx / (points - 1)
            wobble = (ratios[idx] - 0.94) * (actual_price * 0.25)
            interpolated = actual_price - (span * factor) + wobble
            price = round(max(current_price * 0.92, min(actual_price * 1.03, interpolated)), 2)

        timeline.append(
            {
                "product_name": catalog_item["product_name"],
                "store": catalog_item["store"],
                "price": price,
                "date": dt,
                "source": "catalog_baseline",
            }
        )
    return timeline


def build_store_search_links(product_name, primary_url=""):
    """Build direct store search links across major e-commerce platforms."""
    short_query = quote_plus(" ".join(product_name.split()[:6]))
    return [
        {
            "platform": "Amazon.in",
            "url": primary_url
            if primary_url and "amazon" in primary_url.lower()
            else f"https://www.amazon.in/s?k={short_query}",
        },
        {"platform": "Flipkart", "url": f"https://www.flipkart.com/search?q={short_query}"},
        {"platform": "Croma", "url": f"https://www.croma.com/searchB?q={short_query}%3Arelevance"},
        {"platform": "Reliance Digital", "url": f"https://www.reliancedigital.in/search?q={short_query}:relevance"},
        {"platform": "Myntra", "url": f"https://www.myntra.com/{short_query.replace('+', '-')}"},
    ]


def fetch_live_serpapi_offers(product_name):
    """Fetch live Indian store prices via SerpApi Google Shopping when SERPAPI_KEY is configured."""
    api_key = os.getenv("SERPAPI_KEY", "").strip()
    if not api_key:
        return []

    try:
        resp = requests.get(
            "https://serpapi.com/search.json",
            params={
                "engine": "google_shopping",
                "q": product_name,
                "gl": "in",
                "hl": "en",
                "api_key": api_key,
            },
            timeout=8,
        )
        resp.raise_for_status()
        data = resp.json()
        offers = []
        for item in (data.get("shopping_results") or [])[:6]:
            price_val = clean_price_value(item.get("extracted_price") or item.get("price"))
            if not price_val:
                continue
            offers.append(
                {
                    "platform": item.get("source") or "Online Store",
                    "price": price_val,
                    "url": item.get("link") or "",
                    "image_url": item.get("thumbnail") or "",
                    "rating": item.get("rating"),
                    "reviews_count": item.get("reviews"),
                    "source_type": "Live Google Shopping",
                    "is_cheapest": False,
                }
            )
        return offers
    except Exception:
        return []


def find_platform_offers(db, product_name, base_product):
    """Find cheapest tracked, catalog-dealer, and live store offers."""
    offers = []
    seen_stores = set()

    if base_product and base_product.get("current_price"):
        store_label = base_product.get("store") or "Primary Store"
        offers.append(
            {
                "platform": store_label,
                "price": float(base_product["current_price"]),
                "url": base_product.get("product_url") or "",
                "source_type": "Recorded Price",
                "is_cheapest": False,
            }
        )
        seen_stores.add(store_label.lower())

    # Check other sellers/dealers in unified catalog for same model/product
    df = get_catalog_dataframe()
    if not df.empty:
        same_items = df[df["product_name"].str.lower() == product_name.strip().lower()].head(6)
        for _, row in same_items.iterrows():
            s_name = str(row["store"])
            if s_name.lower() in seen_stores:
                continue
            offers.append(
                {
                    "platform": s_name,
                    "price": float(row["current_price"]),
                    "url": str(row.get("product_url") or ""),
                    "source_type": str(row.get("dataset_source") or "Catalog"),
                    "is_cheapest": False,
                }
            )
            seen_stores.add(s_name.lower())

    if db is not None:
        prefix = re.escape(" ".join(product_name.split()[:3]))
        try:
            all_tracked = list(
                db["products"].find(
                    {"product_name": {"$regex": f"^{prefix}", "$options": "i"}},
                    {"_id": 0},
                )
            )
        except Exception:
            all_tracked = []
        for item in all_tracked:
            s_name = item.get("store") or "Store"
            if s_name.lower() in seen_stores or not item.get("current_price"):
                continue
            offers.append(
                {
                    "platform": s_name,
                    "price": float(item["current_price"]),
                    "url": item.get("product_url") or "",
                    "source_type": "MongoDB Tracked",
                    "is_cheapest": False,
                }
            )
            seen_stores.add(s_name.lower())

    for live in fetch_live_serpapi_offers(product_name):
        s_name = live["platform"]
        if s_name.lower() in seen_stores:
            continue
        offers.append(live)
        seen_stores.add(s_name.lower())

    offers.sort(key=lambda x: x["price"])
    if offers:
        offers[0]["is_cheapest"] = True

    primary_url = base_product.get("product_url", "") if base_product else ""
    direct_links = build_store_search_links(product_name, primary_url)

    return {"recorded_offers": offers, "store_search_links": direct_links}
