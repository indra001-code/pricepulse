from datetime import datetime, timezone
from pymongo import DESCENDING
from pymongo.errors import PyMongoError


def has_duplicate_notification(db, product_name, store, triggered_price, target_price):
    """Prevent duplicate alerts for the same price and target state."""
    event_key = f"{product_name.strip()}|{store.strip()}|{float(triggered_price):.2f}|{float(target_price):.2f}"
    try:
        latest = db["notifications"].find_one(
            {"product_name": product_name.strip(), "store": store.strip()},
            {"_id": 0, "event_key": 1},
            sort=[("created_at", DESCENDING)],
        )
        return bool(latest and latest.get("event_key") == event_key)
    except PyMongoError:
        return False


def create_notification(
    db,
    product_name,
    store,
    triggered_price,
    target_price,
    recipient_email,
    email_sent,
    status_message,
):
    """Store a triggered target-price notification record in MongoDB."""
    name = product_name.strip()
    store_name = store.strip()
    price_val = round(float(triggered_price), 2)
    target_val = round(float(target_price), 2)
    savings = round(max(0.0, target_val - price_val), 2)
    event_key = f"{name}|{store_name}|{price_val:.2f}|{target_val:.2f}"

    doc = {
        "product_name": name,
        "store": store_name,
        "triggered_price": price_val,
        "target_price": target_val,
        "savings": savings,
        "recipient_email": recipient_email or "",
        "email_sent": bool(email_sent),
        "status_message": status_message,
        "event_key": event_key,
        "created_at": datetime.now(timezone.utc),
    }

    try:
        db["notifications"].insert_one(doc)
        return True
    except PyMongoError:
        return False


def get_notifications(db, limit=100):
    """Retrieve recent notification records sorted newest first."""
    try:
        cursor = (
            db["notifications"]
            .find({}, {"_id": 0})
            .sort([("created_at", DESCENDING)])
            .limit(limit)
        )
        results = []
        for doc in cursor:
            item = dict(doc)
            if isinstance(item.get("created_at"), datetime):
                item["created_at"] = item["created_at"].isoformat()
            results.append(item)
        return results
    except PyMongoError:
        return []
