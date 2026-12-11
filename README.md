# Smart Price Tracker & Analytics Platform

A full-stack **Frontend + Backend** price monitoring and analytics application inspired by the CLI `price-tracker` reference project (`tracker.py`, `scraper.py`, `storage.py`, `alert.py`) and upgraded with a modern web UI, interactive Plotly.js rise/fall price graphs, SVG circular percentage gauges, product dataset search (9,700+ products), MongoDB Atlas storage, and duplicate-protected SMTP email notifications.

> **Note:** Streamlit is **not** used. The application uses a separated **HTML/CSS/JS + Plotly.js Frontend** and a **Python FastAPI Backend** connected to **MongoDB Atlas**.

---

## Reference Project Analysis & Improvements

| Area | Reference CLI (`price-tracker-main`) | Improved Full-Stack Application |
|---|---|---|
| **Interface** | Terminal CLI (`argparse`) | Modern Dark-Theme Web Dashboard (6 dedicated views + live product search) |
| **Storage** | Local `history.csv` file | MongoDB Atlas (`users`, `products`, `price_history`, `notifications` collections) |
| **Product Input** | Single `--url` CLI argument | Product Name Search (9,700+ catalog items), URL Auto-Scraper, Manual Entry, & CSV Import |
| **Visualization** | Text-only table output | Interactive Plotly.js Rise/Fall Trend Graphs & Circular SVG Percentage Gauges |
| **Alerts & Email** | Hardcoded Gmail placeholder in `alert.py` | Environment-variable SMTP (`dotenv`), user settings in MongoDB, and duplicate-alert prevention |
| **Scraper** | Single `.price_color` selector | Modular `Requests + BeautifulSoup4` parser with JSON-LD, OpenGraph, site selectors, and CAPTCHA/timeout fallback |

---

## Technologies Used

- **Backend:** Python, FastAPI, Uvicorn
- **Frontend:** HTML5, CSS3, Vanilla JavaScript, Plotly.js
- **Database:** MongoDB Atlas (`pymongo`, `dnspython`)
- **Data Processing:** Pandas, NumPy
- **Web Scraping:** Requests, BeautifulSoup4
- **Notifications & Config:** Python `smtplib`, `python-dotenv`

---

## Project Structure

```text
SmartPriceTracker/
├── backend/
│   ├── __init__.py
│   ├── main.py                         # FastAPI REST API & static frontend serving
│   ├── config/
│   │   ├── __init__.py
│   │   └── db.py                       # MongoDB Atlas connection & index management
│   ├── database/
│   │   ├── __init__.py
│   │   ├── users.py                    # User email & alert preferences ('users')
│   │   ├── products.py                 # Tracked products CRUD & price snapshots ('products')
│   │   ├── price_history.py            # Historical price logging & filtering ('price_history')
│   │   └── notifications.py            # Alert records & duplicate prevention ('notifications')
│   ├── scrapers/
│   │   ├── __init__.py
│   │   └── product_scraper.py          # Modular Requests + BeautifulSoup4 scraper
│   ├── services/
│   │   ├── __init__.py
│   │   ├── catalog_service.py          # Search & timeline builder for uploaded product datasets
│   │   ├── monitor_service.py          # Price-check orchestration & history seeding
│   │   └── notification_service.py     # SMTP email delivery via env vars
│   ├── analysis/
│   │   ├── __init__.py
│   │   └── analytics.py                # Pandas/NumPy rise-fall, min/max/avg & alert analytics
│   └── utils/
│       ├── __init__.py
│       └── data_cleaning.py            # Price text parsing, CSV cleaning & export
├── frontend/
│   ├── index.html                      # 6-page dashboard UI + instant product analyzer
│   ├── styles.css                      # Professional dark slate/navy UI & SVG circle rings
│   ├── charts.js                       # Plotly.js rise/fall charts & SVG percentage gauges
│   └── app.js                          # Frontend state, autocomplete search & API integration
├── data/
│   ├── electronics_product.csv         # 9,600 electronics product records
│   ├── product_price_dataset.csv       # 120 multi-category retail records
│   ├── indian_retail_products.csv      # 744 Indian retail categorization records
│   └── sample_prices.csv               # 120 synthetic time-series INR price records
├── .env.example                        # MongoDB Atlas & SMTP credential template
├── .gitignore
├── requirements.txt
└── README.md
```

---

## MongoDB Atlas & SMTP Setup

1. Create a free cluster on [MongoDB Atlas](https://www.mongodb.com/atlas), add a database user, and allow network access.
2. Copy `.env.example` to `.env` inside `SmartPriceTracker/` and set your credentials:
   ```env
   MONGO_URI="mongodb+srv://<username>:<password>@<cluster-url>/?retryWrites=true&w=majority"
   DATABASE_NAME="price_tracker"

   # Optional SMTP credentials for email alerts
   SMTP_HOST="smtp.gmail.com"
   SMTP_PORT=465
   SMTP_USER="your_email@gmail.com"
   SMTP_PASSWORD="your_app_password"
   ```
   *(Never hardcode passwords or commit `.env` to Git.)*

---

## Installation & Execution

1. Open a terminal inside `SmartPriceTracker`:
   ```bash
   cd SmartPriceTracker
   ```
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Start the FastAPI backend (which also serves the frontend at `/`):
   ```bash
   uvicorn backend.main:app --reload
   ```
4. Open in your browser:
   - **Application UI:** `http://127.0.0.1:8000`
   - **Swagger API Docs:** `http://127.0.0.1:8000/docs`

---

## Deploy to Render

This repository includes `render.yaml` for a Python web service. In Render, create a new Blueprint and select this GitHub repository. Render installs `requirements.txt`, starts Uvicorn on its assigned port, and checks `/api/health`.

Set `MONGO_URI` in the Render service environment to your MongoDB Atlas connection string. `DATABASE_NAME` defaults to `price_tracker`. To enable email alerts, also set `SMTP_USER` and `SMTP_PASSWORD`; the SMTP host and port default to Gmail on port 465. Keep credentials in Render's environment settings, never in Git.

Both `.env` and `.env.example` are excluded from Git. Create local environment values directly in a local `.env` file or provide them through your deployment platform.

---

## Core Pages

1. **Dashboard:** Live product-name search across 9,700+ dataset items, 3 circular percentage gauges (Price Rise/Fall %, Drop from Peak %, Target Proximity %), interactive Plotly rise/fall price graph, KPI cards, and recent price-check activity.
2. **Add Product:** Auto-extract from product URLs (`Requests + BeautifulSoup4`), search dataset catalog, manual entry, or CSV import.
3. **My Tracked Products:** Product cards with current/previous/target prices, direction badge, scrape/manual check, target update, and removal.
4. **Price History:** Product/store/date filters, highest/lowest/average/latest stats, history chart, timestamp log, and CSV export.
5. **Price Analytics:** Per-product circular percentage metrics + multi-product grouped comparison chart.
6. **Notification Settings:** Email preference persistence, SMTP status check, test email sender, and duplicate-protected notification log.
