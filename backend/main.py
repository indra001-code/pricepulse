import os
from pathlib import Path
from typing import List, Optional

from dotenv import set_key
import pandas as pd
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.analysis.analytics import (
    calculate_overall_metrics,
    calculate_product_summary,
    compute_dashboard_direction_counts,
    compute_deal_verdict,
    compare_products,
    evaluate_all_alerts,
)
from backend.config.db import get_database, get_database_name
from backend.database.notifications import get_notifications
from backend.database.price_history import (
    add_price_record,
    get_price_history,
    insert_price_records_bulk,
)
from backend.database.products import (
    delete_product,
    ensure_products_exist,
    get_all_products,
    get_product,
    set_target_price,
    update_product,
)
from backend.database.reviews import add_product_review, get_product_reviews
from backend.database.users import get_user_settings, save_user_settings
from backend.scrapers.product_scraper import scrape_product
from backend.services.car_image_service import get_car_image_response
from backend.services.catalog_service import (
    browse_catalog_deals,
    build_catalog_price_timeline,
    build_store_search_links,
    fetch_live_serpapi_offers,
    find_platform_offers,
    get_catalog_dataframe,
    get_catalog_item,
    search_catalog,
)
from backend.services.kaggle_service import download_kaggle_dataset
from backend.services.monitor_service import (
    check_and_record_price,
    register_and_seed_product,
)
from backend.services.notification_service import (
    get_smtp_status,
    send_test_email,
    trigger_target_alert_if_needed,
)
from backend.services.review_service import generate_honest_review
from backend.utils.data_cleaning import (
    clean_price_dataset,
    convert_df_to_csv,
    load_csv_bytes,
    load_csv_file,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"
SAMPLE_CSV_PATH = PROJECT_ROOT / "data" / "sample_prices.csv"

app = FastAPI(
    title="Smart Price Tracker & Analytics API",
    description="REST API for product search, rise/fall price analytics, web scraping, MongoDB storage, and SMTP alerts.",
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ScrapePreviewRequest(BaseModel):
    url: str


class ProductCreate(BaseModel):
    product_name: str
    store: str = "Online Store"
    category: str = "General"
    product_url: str = ""
    image_url: str = ""
    current_price: Optional[float] = None
    previous_price: Optional[float] = None
    target_price: Optional[float] = None
    seed_catalog_history: bool = True


class ProductUpdate(BaseModel):
    product_name: str
    store: str
    category: Optional[str] = None
    product_url: Optional[str] = None
    target_price: Optional[float] = None


class PriceCheckRequest(BaseModel):
    product_name: str
    store: str
    manual_price: Optional[float] = None


class TargetPriceRequest(BaseModel):
    product_name: str
    store: str
    target_price: float


class PriceEntryCreate(BaseModel):
    product_name: str
    store: str
    price: float
    date: Optional[str] = None
    overwrite: bool = False


class CompareRequest(BaseModel):
    selected_labels: List[str]
    start_date: Optional[str] = None
    end_date: Optional[str] = None


class UserSettingsRequest(BaseModel):
    email: str
    alerts_enabled: bool = True


class TestEmailRequest(BaseModel):
    email: str


class ReviewCreate(BaseModel):
    product_name: str
    reviewer_name: str = "Anonymous Buyer"
    rating: float
    comment: str


class KaggleImportRequest(BaseModel):
    dataset_slug: str = "ahmedgmy/cars-raw-dataset"


class BotConfigRequest(BaseModel):
    llm_mode: str = "auto"
    gemini_api_key: Optional[str] = None
    groq_api_key: Optional[str] = None
    serpapi_key: Optional[str] = None


def _require_db():
    """Return connected MongoDB database or raise HTTP 503 with setup instructions."""
    db, error = get_database()
    if db is None:
        raise HTTPException(status_code=503, detail=error)
    return db


@app.get("/api/health")
def health_check():
    """Check backend API, MongoDB Atlas, catalog, and SMTP configuration status."""
    db, error = get_database()
    catalog_df = get_catalog_dataframe()
    return {
        "status": "ok",
        "db_connected": db is not None,
        "db_name": get_database_name(),
        "catalog_count": int(len(catalog_df)),
        "smtp": get_smtp_status(),
        "error": error,
    }


@app.get("/api/catalog/search")
def search_product_catalog(
    q: str = Query(default=""),
    limit: int = Query(default=12, ge=1, le=50),
):
    """Search uploaded product datasets by product name or category."""
    results = search_catalog(query=q, limit=limit)
    return {"results": results, "total_catalog": int(len(get_catalog_dataframe()))}


@app.get("/api/car-image")
def serve_car_image(
    make: str = Query(default=""),
    model: str = Query(default=""),
    year: str = Query(default=""),
    color: str = Query(default=""),
):
    """Serve a real car photo when reachable or a color-matched car SVG graphic."""
    return get_car_image_response(make=make, model=model, year=year, color=color)


@app.get("/api/deals")
def list_catalog_deals(
    category: Optional[str] = Query(default=None),
    deal_type: Optional[str] = Query(default=None),
    q: str = Query(default=""),
    limit: int = Query(default=16, ge=1, le=40),
    offset: int = Query(default=0, ge=0),
):
    """Return filtered product deals with discount % and deal score for the Deals Explorer."""
    return browse_catalog_deals(
        category=category,
        deal_type=deal_type,
        query=q,
        limit=limit,
        offset=offset,
    )


@app.get("/api/analyze")
def analyze_product_by_name(
    product_name: str = Query(...),
    store: Optional[str] = Query(default=None),
):
    """Analyze price rise/fall graph and circular percentage metrics for a product name."""
    db, _ = get_database()
    clean_name = product_name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Product name is required.")

    tracked_product = None
    history_df = pd.DataFrame()

    if db is not None:
        all_products = get_all_products(db)
        for p in all_products:
            name_match = p["product_name"].lower() == clean_name.lower()
            store_match = not store or p["store"].lower() == store.strip().lower()
            if name_match and store_match:
                tracked_product = p
                break

        if tracked_product:
            history_df = get_price_history(
                db,
                product_name=tracked_product["product_name"],
                store=tracked_product["store"],
            )
        else:
            all_hist = get_price_history(db)
            if not all_hist.empty:
                matched = all_hist[
                    all_hist["product_name"].str.lower().str.contains(clean_name.lower(), regex=False)
                ]
                if not matched.empty:
                    first_name = matched.iloc[0]["product_name"]
                    first_store = store or matched.iloc[0]["store"]
                    history_df = matched[
                        (matched["product_name"] == first_name) & (matched["store"] == first_store)
                    ].copy()

    catalog_item = get_catalog_item(clean_name, store)
    if history_df.empty:
        if not catalog_item:
            matches = search_catalog(clean_name, limit=1)
            catalog_item = matches[0] if matches else None

        if catalog_item:
            timeline = build_catalog_price_timeline(catalog_item)
            history_df = pd.DataFrame(timeline)
            data_source = "catalog_preview"
        else:
            live_offers = fetch_live_serpapi_offers(clean_name)
            if live_offers:
                live_offers.sort(key=lambda x: x["price"])
                cheapest = live_offers[0]
                catalog_item = {
                    "product_name": clean_name,
                    "store": cheapest["platform"],
                    "category": "Live Search",
                    "current_price": cheapest["price"],
                    "actual_price": max(o["price"] for o in live_offers),
                    "rating": cheapest.get("rating"),
                    "no_of_ratings": cheapest.get("reviews_count"),
                    "image_url": cheapest.get("image_url", ""),
                    "product_url": cheapest.get("url", ""),
                }
                timeline = build_catalog_price_timeline(catalog_item)
                history_df = pd.DataFrame(timeline)
                data_source = "live_google_shopping"
            else:
                return {
                    "found": False,
                    "product_name": clean_name,
                    "store_search_links": build_store_search_links(clean_name),
                    "user_reviews": get_product_reviews(db, clean_name) if db is not None else [],
                }
    else:
        data_source = "mongodb"

    metrics = calculate_overall_metrics(history_df)
    summary_df = calculate_product_summary(history_df)
    summary_row = summary_df.iloc[0].to_dict() if not summary_df.empty else {}

    meta = tracked_product or catalog_item or {
        "product_name": summary_row.get("product_name", clean_name),
        "store": summary_row.get("store", store or "Online Store"),
        "category": "General",
        "image_url": "",
        "product_url": "",
        "target_price": None,
    }
    if catalog_item:
        meta = {
            **catalog_item,
            **meta,
            "rating": meta.get("rating") or catalog_item.get("rating"),
            "no_of_ratings": meta.get("no_of_ratings") or catalog_item.get("no_of_ratings"),
            "actual_price": meta.get("actual_price") or catalog_item.get("actual_price"),
            "image_url": meta.get("image_url") or catalog_item.get("image_url"),
            "product_url": meta.get("product_url") or catalog_item.get("product_url"),
        }

    target_price = meta.get("target_price")
    latest_price = metrics["latest_price"]
    target_proximity_pct = 0.0
    if target_price and float(target_price) > 0 and latest_price > 0:
        if latest_price <= float(target_price):
            target_proximity_pct = 100.0
        else:
            target_proximity_pct = round(min(99.9, (float(target_price) / latest_price) * 100), 1)

    deal = compute_deal_verdict(metrics)
    platform_offers = find_platform_offers(db, meta.get("product_name", clean_name), meta)
    user_reviews = get_product_reviews(db, meta.get("product_name", clean_name)) if db is not None else []
    review_summary = generate_honest_review(meta, metrics)

    specifications = [
        {"label": "Product Name", "value": meta.get("product_name", clean_name)},
        {"label": "Category", "value": meta.get("category", "General")},
        {"label": "Primary Source", "value": meta.get("store", "Catalog")},
        {"label": "Highest Recorded / MRP", "value": f"₹{metrics['max_price']:,.2f}"},
        {"label": "Lowest Recorded", "value": f"₹{metrics['min_price']:,.2f}"},
        {"label": "Average Price", "value": f"₹{metrics['average_price']:,.2f}"},
        {"label": "Public Rating", "value": f"{meta['rating']} / 5 ({meta.get('no_of_ratings') or 'N/A'} reviews)" if meta.get("rating") else "Not listed"},
    ]
    extra_specs = meta.get("extra_specs")
    if isinstance(extra_specs, dict):
        for k, v in extra_specs.items():
            specifications.append({"label": str(k), "value": str(v)})

    circles = {
        "rise_fall_pct": metrics["overall_change_pct"],
        "recent_change_pct": metrics["recent_change_pct"],
        "drop_from_peak_pct": metrics["drop_from_peak_pct"],
        "target_proximity_pct": target_proximity_pct,
        "deal_score": deal["deal_score"],
        "direction": metrics["direction"],
    }

    return {
        "found": True,
        "product": meta,
        "is_tracked": tracked_product is not None,
        "data_source": data_source,
        "metrics": metrics,
        "deal": deal,
        "platform_offers": platform_offers,
        "review": review_summary,
        "user_reviews": user_reviews,
        "specifications": specifications,
        "summary": summary_row,
        "circles": circles,
        "timeline": history_df.fillna("").to_dict(orient="records"),
    }


@app.get("/api/reviews")
def list_reviews(product_name: Optional[str] = Query(default=None)):
    """Return user-submitted feedback reviews (filtered by product or overall site feedback)."""
    db = _require_db()
    if product_name and product_name.strip():
        return {"reviews": get_product_reviews(db, product_name)}
    return {"reviews": get_product_reviews(db, "PricePulse Feedback")}


@app.post("/api/reviews")
def submit_review(payload: ReviewCreate):
    """Save user feedback and star rating for a product into MongoDB."""
    db = _require_db()
    ok, msg = add_product_review(
        db=db,
        product_name=payload.product_name,
        reviewer_name=payload.reviewer_name,
        rating=payload.rating,
        comment=payload.comment,
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"success": True, "message": msg}


@app.post("/api/kaggle/import")
def import_from_kaggle(payload: KaggleImportRequest):
    """Download a Kaggle dataset via kagglehub into data/ and refresh catalog."""
    ok, msg, details = download_kaggle_dataset(payload.dataset_slug)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"success": True, "message": msg, "details": details}


def _mask_key(val):
    v = (val or "").strip()
    if not v:
        return {"configured": False, "preview": "Not set"}
    return {"configured": True, "preview": f"Configured (***{v[-4:]})"}


@app.get("/api/bot/config")
def get_bot_api_config():
    """Return active LLM/Shopping API status and database health for the Robotic API Panel."""
    db, err = get_database()
    return {
        "db_connected": db is not None,
        "db_name": get_database_name(),
        "db_error": err,
        "llm_mode": os.getenv("LLM_MODE", "auto"),
        "gemini": _mask_key(os.getenv("GEMINI_API_KEY", "")),
        "groq": _mask_key(os.getenv("GROQ_API_KEY", "")),
        "serpapi": _mask_key(os.getenv("SERPAPI_KEY", "")),
    }


@app.post("/api/bot/config")
def update_bot_api_config(payload: BotConfigRequest):
    """Switch active API mode or update LLM / SerpApi keys cleanly in .env and memory."""
    env_file = PROJECT_ROOT / ".env"
    if not env_file.exists():
        env_file.write_text("", encoding="utf-8")

    mode = payload.llm_mode.strip().lower()
    if mode not in ("auto", "gemini", "groq", "data_summary"):
        raise HTTPException(status_code=400, detail="Invalid LLM mode.")

    os.environ["LLM_MODE"] = mode
    set_key(str(env_file), "LLM_MODE", mode)

    if payload.gemini_api_key is not None and payload.gemini_api_key.strip():
        val = payload.gemini_api_key.strip()
        os.environ["GEMINI_API_KEY"] = val
        set_key(str(env_file), "GEMINI_API_KEY", val)

    if payload.groq_api_key is not None and payload.groq_api_key.strip():
        val = payload.groq_api_key.strip()
        os.environ["GROQ_API_KEY"] = val
        set_key(str(env_file), "GROQ_API_KEY", val)

    if payload.serpapi_key is not None and payload.serpapi_key.strip():
        val = payload.serpapi_key.strip()
        os.environ["SERPAPI_KEY"] = val
        set_key(str(env_file), "SERPAPI_KEY", val)

    return {"success": True, "message": f"API configuration updated (mode: {mode})."}


@app.get("/api/dashboard")
def get_dashboard():
    """Return dashboard KPIs, direction counts, recent activity, and product summaries."""
    db = _require_db()
    products = get_all_products(db)
    history_df = get_price_history(db)

    summary_df = calculate_product_summary(history_df)
    direction_counts = compute_dashboard_direction_counts(products)
    alerts_df = evaluate_all_alerts(summary_df, products)

    recent_activity = []
    if not history_df.empty:
        recent_df = history_df.sort_values(by=["date", "checked_at"], ascending=False).head(12)
        recent_activity = recent_df.fillna("").to_dict(orient="records")

    return {
        "kpis": {
            "total_tracked": len(products),
            "below_target": direction_counts["below_target"],
            "decreasing": direction_counts["decreasing"],
            "increasing": direction_counts["increasing"],
            "total_history_points": int(len(history_df)),
            "triggered_alerts": int(alerts_df["alert_triggered"].sum()) if not alerts_df.empty else 0,
        },
        "products": products,
        "summary": summary_df.to_dict(orient="records"),
        "recent_activity": recent_activity,
        "history": history_df.fillna("").to_dict(orient="records"),
    }


@app.post("/api/scrape-preview")
def preview_scrape_url(payload: ScrapePreviewRequest):
    """Scrape product title and price from a supported public URL."""
    result, err = scrape_product(payload.url.strip())
    if err:
        raise HTTPException(status_code=400, detail=err)
    return {"success": True, "product": result}


@app.get("/api/products")
def list_products():
    """Return all tracked products from MongoDB."""
    db = _require_db()
    return {"products": get_all_products(db)}


@app.post("/api/products")
def create_product(payload: ProductCreate):
    """Register a tracked product, seed initial history, and evaluate target alert."""
    db = _require_db()
    ok, msg, alert_res = register_and_seed_product(
        db=db,
        product_name=payload.product_name,
        store=payload.store,
        category=payload.category,
        product_url=payload.product_url,
        current_price=payload.current_price,
        previous_price=payload.previous_price,
        target_price=payload.target_price,
        image_url=payload.image_url,
        seed_catalog_history=payload.seed_catalog_history,
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"success": True, "message": msg, "alert": alert_res}


@app.put("/api/products")
def edit_product(payload: ProductUpdate):
    """Edit product metadata or target price."""
    db = _require_db()
    ok, msg = update_product(
        db=db,
        product_name=payload.product_name,
        store=payload.store,
        category=payload.category,
        product_url=payload.product_url,
        target_price=payload.target_price,
    )
    if not ok:
        raise HTTPException(status_code=404, detail=msg)

    product = get_product(db, payload.product_name, payload.store)
    alert_res = None
    if product and product.get("current_price") is not None:
        alert_res = trigger_target_alert_if_needed(
            db,
            payload.product_name,
            payload.store,
            product["current_price"],
            product.get("target_price"),
        )
    return {"success": True, "message": msg, "alert": alert_res}


@app.delete("/api/products")
def remove_product(
    product_name: str = Query(...),
    store: str = Query(...),
    delete_history: bool = Query(default=False),
):
    """Remove a tracked product and optionally delete its price history."""
    db = _require_db()
    ok, message = delete_product(
        db,
        product_name=product_name,
        store=store,
        delete_history=delete_history,
    )
    if not ok:
        raise HTTPException(status_code=404, detail=message)
    return {"success": True, "message": message}


@app.post("/api/products/check-price")
def run_price_check(payload: PriceCheckRequest):
    """Check latest price (scraped or manual), update history, and trigger alerts."""
    db = _require_db()
    ok, message, details = check_and_record_price(
        db=db,
        product_name=payload.product_name,
        store=payload.store,
        manual_price=payload.manual_price,
    )
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    return {"success": True, "message": message, "details": details}


@app.post("/api/products/target-price")
def update_target_price(payload: TargetPriceRequest):
    """Set target price for a product and immediately evaluate alert."""
    db = _require_db()
    ok, message = set_target_price(
        db,
        product_name=payload.product_name,
        store=payload.store,
        target_price=payload.target_price,
    )
    if not ok:
        raise HTTPException(status_code=400, detail=message)

    product = get_product(db, payload.product_name, payload.store)
    curr = product.get("current_price") if product else None
    alert_res = trigger_target_alert_if_needed(
        db, payload.product_name, payload.store, curr, payload.target_price
    )
    return {"success": True, "message": message, "alert": alert_res}


@app.get("/api/prices")
def fetch_prices(
    product_name: Optional[str] = Query(default=None),
    store: Optional[str] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
):
    """Fetch filtered price history, statistical metrics, and filter options."""
    db = _require_db()
    all_df = get_price_history(db)
    filtered_df = get_price_history(
        db,
        product_name=product_name,
        store=store,
        start_date=start_date,
        end_date=end_date,
    )

    metrics = calculate_overall_metrics(filtered_df)
    summary_df = calculate_product_summary(filtered_df)

    target_price = None
    if len(summary_df) == 1:
        row = summary_df.iloc[0]
        prod = get_product(db, row["product_name"], row["store"])
        if prod:
            target_price = prod.get("target_price")

    product_options = (
        sorted(all_df["product_name"].dropna().unique().tolist())
        if not all_df.empty
        else []
    )
    store_options = (
        sorted(all_df["store"].dropna().unique().tolist()) if not all_df.empty else []
    )
    date_bounds = (
        {"min": str(all_df["date"].min()), "max": str(all_df["date"].max())}
        if not all_df.empty
        else {"min": None, "max": None}
    )

    return {
        "records": filtered_df.fillna("").to_dict(orient="records"),
        "metrics": metrics,
        "summary": summary_df.to_dict(orient="records"),
        "target_price": target_price,
        "filters": {
            "products": product_options,
            "stores": store_options,
            "date_bounds": date_bounds,
        },
    }


@app.post("/api/prices")
def create_price_entry(payload: PriceEntryCreate):
    """Manually insert a price record and update product snapshot + alert."""
    db = _require_db()
    ok, message = add_price_record(
        db,
        product_name=payload.product_name,
        store=payload.store,
        price=payload.price,
        date_value=payload.date,
        source="manual",
        allow_intraday=True,
        overwrite=payload.overwrite,
    )
    if not ok:
        raise HTTPException(status_code=400, detail=message)

    from backend.database.products import update_product_price_snapshot

    update_product_price_snapshot(db, payload.product_name, payload.store, payload.price)
    prod = get_product(db, payload.product_name, payload.store)
    alert_res = trigger_target_alert_if_needed(
        db,
        payload.product_name,
        payload.store,
        payload.price,
        prod.get("target_price") if prod else None,
    )
    return {"success": True, "message": message, "alert": alert_res}


@app.post("/api/csv/preview")
async def preview_uploaded_csv(file: UploadFile = File(...)):
    """Validate and clean an uploaded CSV file and return a preview."""
    raw_bytes = await file.read()
    raw_df, err = load_csv_bytes(raw_bytes)
    if err:
        raise HTTPException(status_code=400, detail=err)

    cleaned_df, summary = clean_price_dataset(raw_df)
    return {
        "summary": summary,
        "preview": cleaned_df.head(50).to_dict(orient="records"),
    }


@app.post("/api/csv/import")
async def import_uploaded_csv(
    file: UploadFile = File(...),
    register_products: bool = Form(default=True),
):
    """Clean an uploaded CSV file and import unique records into MongoDB."""
    db = _require_db()
    raw_bytes = await file.read()
    raw_df, err = load_csv_bytes(raw_bytes)
    if err:
        raise HTTPException(status_code=400, detail=err)

    cleaned_df, summary = clean_price_dataset(raw_df)
    if not summary["valid"]:
        raise HTTPException(status_code=400, detail=summary["error"])

    inserted, skipped, import_err = insert_price_records_bulk(db, cleaned_df)
    if import_err:
        raise HTTPException(status_code=500, detail=import_err)

    new_products = ensure_products_exist(db, cleaned_df) if register_products else 0
    return {
        "success": True,
        "summary": summary,
        "inserted": inserted,
        "skipped": skipped,
        "new_products": new_products,
    }


@app.post("/api/csv/import-sample")
def import_sample_csv(register_products: bool = Query(default=True)):
    """Import the built-in synthetic sample CSV dataset into MongoDB."""
    db = _require_db()
    if not SAMPLE_CSV_PATH.exists():
        raise HTTPException(status_code=404, detail="Sample CSV file not found.")

    raw_df, err = load_csv_file(SAMPLE_CSV_PATH)
    if err:
        raise HTTPException(status_code=400, detail=err)

    cleaned_df, summary = clean_price_dataset(raw_df)
    inserted, skipped, import_err = insert_price_records_bulk(db, cleaned_df)
    if import_err:
        raise HTTPException(status_code=500, detail=import_err)

    new_products = ensure_products_exist(db, cleaned_df) if register_products else 0
    return {
        "success": True,
        "summary": summary,
        "inserted": inserted,
        "skipped": skipped,
        "new_products": new_products,
    }


@app.post("/api/compare")
def compare_selected_products(payload: CompareRequest):
    """Compare selected product-store series over an optional date range."""
    db = _require_db()
    history_df = get_price_history(
        db, start_date=payload.start_date, end_date=payload.end_date
    )
    comp_df, comp_summary = compare_products(history_df, payload.selected_labels)
    return {
        "records": comp_df.fillna("").to_dict(orient="records"),
        "summary": comp_summary.to_dict(orient="records"),
    }


@app.get("/api/notifications/settings")
def fetch_notification_settings():
    """Return user notification settings and SMTP status."""
    db = _require_db()
    return {
        "settings": get_user_settings(db),
        "smtp": get_smtp_status(),
    }


@app.post("/api/notifications/settings")
def update_notification_settings(payload: UserSettingsRequest):
    """Save user notification email and alert preferences."""
    db = _require_db()
    ok, msg = save_user_settings(db, payload.email, payload.alerts_enabled)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"success": True, "message": msg}


@app.post("/api/notifications/test-email")
def trigger_test_email(payload: TestEmailRequest):
    """Send a test email using configured SMTP environment variables."""
    ok, msg = send_test_email(payload.email)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"success": True, "message": msg}


@app.get("/api/notifications")
def list_notifications():
    """Return alert rules summary and historical notification logs."""
    db = _require_db()
    products = get_all_products(db)
    history_df = get_price_history(db)
    summary_df = calculate_product_summary(history_df)
    alerts_df = evaluate_all_alerts(summary_df, products)
    logs = get_notifications(db)
    return {
        "alerts": alerts_df.to_dict(orient="records"),
        "notifications": logs,
    }


@app.get("/api/export-csv")
def export_filtered_csv(
    product_name: Optional[str] = Query(default=None),
    store: Optional[str] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
):
    """Export filtered price history records as a downloadable CSV file."""
    db = _require_db()
    filtered_df = get_price_history(
        db,
        product_name=product_name,
        store=store,
        start_date=start_date,
        end_date=end_date,
    )
    csv_text = convert_df_to_csv(filtered_df)
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="filtered_price_history.csv"'},
    )


if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
