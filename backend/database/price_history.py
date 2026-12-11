from datetime import datetime, timezone
import pandas as pd
from pymongo import ASCENDING, UpdateOne
from pymongo.errors import PyMongoError


HISTORY_COLUMNS = ["product_name", "store", "price", "date", "checked_at", "source"]


def normalize_date(date_value):
    """Convert a date input into a standardized YYYY-MM-DD string."""
    parsed = pd.to_datetime(date_value, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed.strftime("%Y-%m-%d")


def add_price_record(
    db,
    product_name,
    store,
    price,
    date_value=None,
    source="manual",
    allow_intraday=False,
    overwrite=False,
):
    """Insert a price history record while supporting both CSV deduplication and live checks."""
    name = product_name.strip()
    store_name = store.strip() or "Online Store"
    now = datetime.now(timezone.utc)
    date_str = normalize_date(date_value) if date_value else now.strftime("%Y-%m-%d")

    if not name:
        return False, "Product name is required."
    if date_str is None:
        return False, "Invalid date format."

    try:
        numeric_price = round(float(price), 2)
    except (TypeError, ValueError):
        return False, "Price must be a valid number."

    if numeric_price <= 0:
        return False, "Price must be greater than zero."

    checked_at = now.isoformat()
    if allow_intraday:
        dedup_key = f"check|{name}|{store_name}|{checked_at}"
    else:
        dedup_key = f"daily|{name}|{store_name}|{date_str}"

    filter_query = {"dedup_key": dedup_key}
    doc_fields = {
        "product_name": name,
        "store": store_name,
        "price": numeric_price,
        "date": date_str,
        "checked_at": checked_at,
        "source": source,
        "dedup_key": dedup_key,
    }
    update_doc = {"$set": doc_fields} if overwrite else {"$setOnInsert": doc_fields}

    try:
        result = db["price_history"].update_one(filter_query, update_doc, upsert=True)
        if result.upserted_id is not None:
            return True, f"Saved price ₹{numeric_price:,.2f} for {name} on {date_str}."
        if overwrite:
            return True, f"Updated price to ₹{numeric_price:,.2f} for {name} on {date_str}."
        return False, f"Price record already exists for {name} ({store_name}) on {date_str}."
    except PyMongoError as err:
        return False, f"Failed to save price record: {err}"


def insert_price_records_bulk(db, df, source="csv"):
    """Bulk-insert cleaned price records while skipping existing duplicates."""
    if df.empty:
        return 0, 0, "No valid records to import."

    now_iso = datetime.now(timezone.utc).isoformat()
    operations = []
    for _, row in df.iterrows():
        date_str = normalize_date(row["date"])
        if date_str is None:
            continue
        name = str(row["product_name"]).strip()
        store_name = str(row["store"]).strip()
        dedup_key = f"daily|{name}|{store_name}|{date_str}"
        operations.append(
            UpdateOne(
                {"dedup_key": dedup_key},
                {
                    "$setOnInsert": {
                        "product_name": name,
                        "store": store_name,
                        "price": round(float(row["price"]), 2),
                        "date": date_str,
                        "checked_at": now_iso,
                        "source": source,
                        "dedup_key": dedup_key,
                    }
                },
                upsert=True,
            )
        )

    if not operations:
        return 0, 0, "No valid records found for import."

    try:
        result = db["price_history"].bulk_write(operations, ordered=False)
        inserted = result.upserted_count
        skipped = len(operations) - inserted
        return inserted, skipped, None
    except PyMongoError as err:
        return 0, 0, f"Bulk import failed: {err}"


def get_price_history(db, product_name=None, store=None, start_date=None, end_date=None):
    """Fetch filtered price history records as a sorted Pandas DataFrame."""
    query = {}

    if product_name and product_name != "All":
        query["product_name"] = product_name
    if store and store != "All":
        query["store"] = store

    date_filter = {}
    if start_date:
        start_str = normalize_date(start_date)
        if start_str:
            date_filter["$gte"] = start_str
    if end_date:
        end_str = normalize_date(end_date)
        if end_str:
            date_filter["$lte"] = end_str
    if date_filter:
        query["date"] = date_filter

    try:
        records = list(
            db["price_history"]
            .find(query, {"_id": 0})
            .sort([("date", ASCENDING), ("checked_at", ASCENDING), ("product_name", ASCENDING)])
        )
    except PyMongoError:
        return pd.DataFrame(columns=HISTORY_COLUMNS)

    if not records:
        return pd.DataFrame(columns=HISTORY_COLUMNS)

    df = pd.DataFrame(records)
    for col in HISTORY_COLUMNS:
        if col not in df.columns:
            df[col] = None

    df = df[HISTORY_COLUMNS].copy()
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    return df
