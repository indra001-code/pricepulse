from datetime import datetime, timezone
from pymongo.errors import PyMongoError


DEFAULT_USER_KEY = "default_user"


def get_user_settings(db):
    """Fetch notification settings for the active user."""
    try:
        doc = db["users"].find_one({"user_key": DEFAULT_USER_KEY}, {"_id": 0})
        if not doc:
            return {
                "user_key": DEFAULT_USER_KEY,
                "email": "",
                "alerts_enabled": True,
                "updated_at": None,
            }
        updated = doc.get("updated_at")
        if isinstance(updated, datetime):
            doc["updated_at"] = updated.isoformat()
        return doc
    except PyMongoError:
        return {
            "user_key": DEFAULT_USER_KEY,
            "email": "",
            "alerts_enabled": True,
            "updated_at": None,
        }


def save_user_settings(db, email, alerts_enabled=True):
    """Save or update user notification email and alert preference."""
    clean_email = (email or "").strip()
    if clean_email and "@" not in clean_email:
        return False, "Please enter a valid email address."

    now = datetime.now(timezone.utc)
    try:
        db["users"].update_one(
            {"user_key": DEFAULT_USER_KEY},
            {
                "$set": {
                    "email": clean_email,
                    "alerts_enabled": bool(alerts_enabled),
                    "updated_at": now,
                },
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
        )
        return True, "Notification settings saved."
    except PyMongoError as err:
        return False, f"Failed to save settings: {err}"
