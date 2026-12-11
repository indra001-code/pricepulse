from datetime import datetime, timezone
from pymongo import DESCENDING
from pymongo.errors import PyMongoError


def add_product_review(db, product_name, reviewer_name, rating, comment):
    """Store a user-submitted public feedback review for a product in MongoDB."""
    name = (product_name or "").strip()
    author = (reviewer_name or "").strip() or "Anonymous Buyer"
    text = (comment or "").strip()

    if not name or not text:
        return False, "Product name and feedback comment are required."

    try:
        rating_val = round(float(rating), 1)
    except (TypeError, ValueError):
        return False, "Rating must be a number between 1 and 5."

    if rating_val < 1 or rating_val > 5:
        return False, "Rating must be between 1 and 5."

    doc = {
        "product_name": name,
        "reviewer_name": author,
        "rating": rating_val,
        "comment": text,
        "created_at": datetime.now(timezone.utc),
    }

    try:
        db["reviews"].insert_one(doc)
        return True, "Thank you! Your public feedback has been saved."
    except PyMongoError as err:
        return False, f"Failed to save feedback: {err}"


def get_product_reviews(db, product_name, limit=20):
    """Fetch user-submitted reviews for a product sorted newest first."""
    try:
        cursor = (
            db["reviews"]
            .find({"product_name": product_name.strip()}, {"_id": 0})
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
