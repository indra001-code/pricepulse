import os
from pathlib import Path
from dotenv import load_dotenv
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import PyMongoError

ENV_PATH = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(dotenv_path=ENV_PATH)

_client_cache = {}
_indexed_uris = set()


def get_mongo_uri():
    """Read MongoDB Atlas URI from environment variables or .env file."""
    load_dotenv(dotenv_path=ENV_PATH, override=True)
    uri = os.getenv("MONGO_URI", "").strip()
    return uri if uri else None


def get_database_name():
    """Return configured MongoDB database name, defaulting to 'price_tracker'."""
    name = os.getenv("DATABASE_NAME", "price_tracker").strip()
    return name or "price_tracker"


def ensure_indexes(db):
    """Create indexes across users, products, price_history, and notifications collections."""
    db["users"].create_index([("user_key", ASCENDING)], unique=True)
    db["products"].create_index(
        [("product_name", ASCENDING), ("store", ASCENDING)],
        unique=True,
    )
    db["price_history"].create_index([("dedup_key", ASCENDING)], unique=True)
    db["price_history"].create_index(
        [("product_name", ASCENDING), ("store", ASCENDING), ("date", ASCENDING)]
    )
    db["notifications"].create_index([("created_at", DESCENDING)])
    db["notifications"].create_index([("event_key", ASCENDING)])
    db["reviews"].create_index([("product_name", ASCENDING), ("created_at", DESCENDING)])


def get_database():
    """Return a connected MongoDB database instance and an optional error message."""
    uri = get_mongo_uri()
    if not uri:
        return None, (
            "MongoDB URI not found. Copy .env.example to .env and set MONGO_URI, "
            "or set MONGO_URI as an environment variable."
        )

    if "<username>" in uri or "<password>" in uri or "<db_password>" in uri:
        return None, (
            "Placeholder credentials detected in MONGO_URI. "
            "Replace them with your actual MongoDB Atlas connection string."
        )

    db_name = get_database_name()
    try:
        if uri not in _client_cache:
            _client_cache[uri] = MongoClient(uri, serverSelectionTimeoutMS=5000)

        client = _client_cache[uri]
        client.admin.command("ping")
        db = client[db_name]

        cache_key = f"{uri}::{db_name}"
        if cache_key not in _indexed_uris:
            ensure_indexes(db)
            _indexed_uris.add(cache_key)

        return db, None
    except PyMongoError as err:
        _client_cache.pop(uri, None)
        return None, f"MongoDB connection failed: {err}"
    except Exception as err:
        _client_cache.pop(uri, None)
        return None, f"Unexpected database error: {err}"
