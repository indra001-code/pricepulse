from datetime import datetime, timezone
from pymongo import ASCENDING, UpdateOne
from pymongo.errors import DuplicateKeyError, PyMongoError


def _serialize_product(doc):
    """Convert datetime fields to ISO strings for JSON responses."""
    item = dict(doc)
    for field in ("created_at", "updated_at", "last_checked"):
        val = item.get(field)
        if isinstance(val, datetime):
            item[field] = val.isoformat()
    return item


def _compute_direction(current_price, previous_price):
    """Determine whether price is rising, falling, or stable."""
    if current_price is None or previous_price is None:
        return "stable"
    if float(current_price) < float(previous_price):
        return "falling"
    if float(current_price) > float(previous_price):
        return "rising"
    return "stable"


def add_product(
    db,
    product_name,
    store,
    category="General",
    product_url="",
    target_price=None,
    current_price=None,
    previous_price=None,
    image_url="",
):
    """Add a new tracked product to the products collection."""
    name = product_name.strip()
    store_name = store.strip() or "Online Store"
    cat = (category or "").strip() or "General"
    url = (product_url or "").strip()
    img = (image_url or "").strip()

    if not name:
        return False, "Product name is required."

    parsed_target = round(float(target_price), 2) if target_price and float(target_price) > 0 else None
    parsed_current = round(float(current_price), 2) if current_price and float(current_price) > 0 else None
    parsed_prev = (
        round(float(previous_price), 2)
        if previous_price and float(previous_price) > 0
        else parsed_current
    )

    now = datetime.now(timezone.utc)
    document = {
        "product_name": name,
        "store": store_name,
        "category": cat,
        "product_url": url,
        "image_url": img,
        "current_price": parsed_current,
        "previous_price": parsed_prev,
        "target_price": parsed_target,
        "price_direction": _compute_direction(parsed_current, parsed_prev),
        "last_checked": now if parsed_current is not None else None,
        "created_at": now,
        "updated_at": now,
    }

    try:
        db["products"].insert_one(document)
        return True, f"Added '{name}' ({store_name}) to tracked products."
    except DuplicateKeyError:
        return False, f"'{name}' at '{store_name}' is already being tracked."
    except PyMongoError as err:
        return False, f"Failed to add product: {err}"


def get_all_products(db):
    """Retrieve all tracked products sorted by name and store."""
    try:
        cursor = db["products"].find({}, {"_id": 0}).sort(
            [("product_name", ASCENDING), ("store", ASCENDING)]
        )
        return [_serialize_product(doc) for doc in cursor]
    except PyMongoError:
        return []


def get_product(db, product_name, store):
    """Fetch a single product document by product name and store."""
    try:
        doc = db["products"].find_one(
            {"product_name": product_name.strip(), "store": store.strip()},
            {"_id": 0},
        )
        return _serialize_product(doc) if doc else None
    except PyMongoError:
        return None


def update_product(
    db,
    product_name,
    store,
    category=None,
    product_url=None,
    target_price=None,
):
    """Update editable product metadata or target price."""
    updates = {"updated_at": datetime.now(timezone.utc)}

    if category is not None:
        updates["category"] = category.strip() or "General"
    if product_url is not None:
        updates["product_url"] = product_url.strip()
    if target_price is not None:
        updates["target_price"] = round(float(target_price), 2) if float(target_price) > 0 else None

    try:
        result = db["products"].update_one(
            {"product_name": product_name.strip(), "store": store.strip()},
            {"$set": updates},
        )
        if result.matched_count == 0:
            return False, "Product not found."
        return True, "Product updated successfully."
    except PyMongoError as err:
        return False, f"Failed to update product: {err}"


def update_product_price_snapshot(db, product_name, store, new_price, product_url=None):
    """Update current_price, previous_price, direction, and last_checked after a price check."""
    name = product_name.strip()
    store_name = store.strip() or "Online Store"
    latest_val = round(float(new_price), 2)
    now = datetime.now(timezone.utc)

    existing = get_product(db, name, store_name)
    prev_val = (
        existing.get("current_price")
        if existing and existing.get("current_price") is not None
        else latest_val
    )

    updates = {
        "previous_price": round(float(prev_val), 2),
        "current_price": latest_val,
        "price_direction": _compute_direction(latest_val, prev_val),
        "last_checked": now,
        "updated_at": now,
    }
    if product_url:
        updates["product_url"] = product_url.strip()

    try:
        db["products"].update_one(
            {"product_name": name, "store": store_name},
            {
                "$set": updates,
                "$setOnInsert": {
                    "category": "General",
                    "image_url": "",
                    "target_price": None,
                    "created_at": now,
                },
            },
            upsert=True,
        )
        return True, prev_val
    except PyMongoError:
        return False, prev_val


def set_target_price(db, product_name, store, target_price):
    """Set or update the target price for a product."""
    if target_price is None or float(target_price) <= 0:
        return False, "Target price must be greater than zero."

    name = product_name.strip()
    store_name = store.strip()
    now = datetime.now(timezone.utc)

    try:
        db["products"].update_one(
            {"product_name": name, "store": store_name},
            {
                "$set": {
                    "target_price": round(float(target_price), 2),
                    "updated_at": now,
                },
                "$setOnInsert": {
                    "category": "General",
                    "product_url": "",
                    "image_url": "",
                    "current_price": None,
                    "previous_price": None,
                    "price_direction": "stable",
                    "last_checked": None,
                    "created_at": now,
                },
            },
            upsert=True,
        )
        return True, f"Target price set to ₹{float(target_price):,.2f} for {name} ({store_name})."
    except PyMongoError as err:
        return False, f"Failed to save target price: {err}"


def delete_product(db, product_name, store, delete_history=False):
    """Delete a product and optionally its price history records."""
    name = product_name.strip()
    store_name = store.strip()

    try:
        result = db["products"].delete_one({"product_name": name, "store": store_name})
        if delete_history:
            db["price_history"].delete_many({"product_name": name, "store": store_name})

        if result.deleted_count == 0:
            return False, "Product not found."
        return True, f"Removed '{name}' ({store_name})."
    except PyMongoError as err:
        return False, f"Failed to delete product: {err}"


def ensure_products_exist(db, df):
    """Register unique product-store pairs from a DataFrame if not already present."""
    if df.empty:
        return 0

    now = datetime.now(timezone.utc)
    latest_rows = df.sort_values("date").groupby(["product_name", "store"], as_index=False).last()
    operations = []

    for _, row in latest_rows.iterrows():
        latest_price = round(float(row["price"]), 2)
        operations.append(
            UpdateOne(
                {"product_name": row["product_name"], "store": row["store"]},
                {
                    "$setOnInsert": {
                        "category": "General",
                        "product_url": "",
                        "image_url": "",
                        "current_price": latest_price,
                        "previous_price": latest_price,
                        "target_price": None,
                        "price_direction": "stable",
                        "last_checked": now,
                        "created_at": now,
                        "updated_at": now,
                    }
                },
                upsert=True,
            )
        )

    if not operations:
        return 0

    try:
        result = db["products"].bulk_write(operations, ordered=False)
        return result.upserted_count
    except PyMongoError:
        return 0
