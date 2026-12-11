from backend.database.price_history import add_price_record, insert_price_records_bulk
from backend.database.products import (
    add_product,
    get_product,
    update_product_price_snapshot,
)
from backend.scrapers.product_scraper import scrape_product
from backend.services.catalog_service import build_catalog_price_timeline, get_catalog_item
from backend.services.notification_service import trigger_target_alert_if_needed
import pandas as pd


def register_and_seed_product(
    db,
    product_name,
    store,
    category="General",
    product_url="",
    current_price=None,
    previous_price=None,
    target_price=None,
    image_url="",
    seed_catalog_history=True,
):
    """Save a product to MongoDB, seed initial price history, and evaluate target alert."""
    ok, msg = add_product(
        db=db,
        product_name=product_name,
        store=store,
        category=category,
        product_url=product_url,
        target_price=target_price,
        current_price=current_price,
        previous_price=previous_price,
        image_url=image_url,
    )
    if not ok:
        return False, msg, None

    catalog_item = get_catalog_item(product_name, store) if seed_catalog_history else None
    if catalog_item:
        timeline = build_catalog_price_timeline(catalog_item)
        timeline_df = pd.DataFrame(timeline)
        insert_price_records_bulk(db, timeline_df, source="catalog_baseline")
        first_price = timeline[0]["price"]
        latest_price = timeline[-1]["price"]
        update_product_price_snapshot(db, product_name, store, latest_price, product_url)
        db["products"].update_one(
            {"product_name": product_name.strip(), "store": store.strip()},
            {"$set": {"previous_price": timeline[-2]["price"] if len(timeline) >= 2 else first_price}},
        )
        effective_price = latest_price
    elif current_price is not None and float(current_price) > 0:
        if previous_price and float(previous_price) > 0 and float(previous_price) != float(current_price):
            add_price_record(
                db,
                product_name,
                store,
                float(previous_price),
                source="initial_baseline",
                allow_intraday=True,
            )
        add_price_record(
            db,
            product_name,
            store,
            float(current_price),
            source="initial",
            allow_intraday=True,
        )
        effective_price = float(current_price)
    else:
        effective_price = None

    alert_res = trigger_target_alert_if_needed(
        db, product_name, store, effective_price, target_price
    )
    return True, msg, alert_res


def check_and_record_price(db, product_name, store, manual_price=None):
    """Run a live scrape or manual price update, log history, and evaluate target alert."""
    product = get_product(db, product_name, store)
    if not product:
        return False, "Product not found in tracked products.", None

    source = "manual"
    new_price = None

    if manual_price is not None and float(manual_price) > 0:
        new_price = round(float(manual_price), 2)
    else:
        url = product.get("product_url", "").strip()
        if not url:
            return False, "No product URL configured. Please enter a manual price update.", None
        scraped, err = scrape_product(url)
        if err:
            return False, err, None
        new_price = scraped["price"]
        source = "scraped"

    add_price_record(
        db=db,
        product_name=product_name,
        store=store,
        price=new_price,
        source=source,
        allow_intraday=True,
    )
    _, prev_price = update_product_price_snapshot(db, product_name, store, new_price)

    alert_res = trigger_target_alert_if_needed(
        db, product_name, store, new_price, product.get("target_price")
    )

    change_pct = 0.0
    if prev_price and float(prev_price) > 0:
        change_pct = round(((new_price - float(prev_price)) / float(prev_price)) * 100, 2)

    return (
        True,
        f"Price updated to ₹{new_price:,.2f} ({change_pct:+.2f}%).",
        {"new_price": new_price, "previous_price": prev_price, "change_pct": change_pct, "alert": alert_res},
    )
