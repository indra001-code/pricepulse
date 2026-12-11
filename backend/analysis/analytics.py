import numpy as np
import pandas as pd


SUMMARY_COLUMNS = [
    "product_name",
    "store",
    "records_count",
    "average_price",
    "min_price",
    "max_price",
    "latest_price",
    "previous_price",
    "first_price",
    "latest_date",
    "overall_change_pct",
    "recent_change_pct",
    "drop_from_peak_pct",
    "direction",
]


def _pct_change(old_value, new_value):
    """Calculate percentage change safely without zero-division errors."""
    if old_value is None or old_value == 0 or pd.isna(old_value):
        return 0.0
    return round(((float(new_value) - float(old_value)) / float(old_value)) * 100, 2)


def _direction_from_prices(previous_price, latest_price):
    if latest_price < previous_price:
        return "falling"
    if latest_price > previous_price:
        return "rising"
    return "stable"


def calculate_product_summary(df):
    """Calculate average, min, max, latest price, and rise/fall percentages per product-store."""
    if df is None or df.empty:
        return pd.DataFrame(columns=SUMMARY_COLUMNS)

    working = df.copy()
    working["parsed_date"] = pd.to_datetime(working["date"], errors="coerce")
    if "checked_at" in working.columns:
        working["sort_ts"] = working["checked_at"].fillna(working["date"])
    else:
        working["sort_ts"] = working["date"]

    working = working.dropna(subset=["parsed_date", "price"])
    if working.empty:
        return pd.DataFrame(columns=SUMMARY_COLUMNS)

    working = working.sort_values(by=["product_name", "store", "parsed_date", "sort_ts"])

    rows = []
    for (product_name, store), group in working.groupby(["product_name", "store"]):
        prices = group["price"].to_numpy(dtype=float)
        first_price = round(float(prices[0]), 2)
        latest_price = round(float(prices[-1]), 2)
        previous_price = round(float(prices[-2]), 2) if len(prices) >= 2 else latest_price
        max_price = round(float(np.max(prices)), 2)
        min_price = round(float(np.min(prices)), 2)
        latest_date = group["parsed_date"].iloc[-1].strftime("%Y-%m-%d")

        rows.append(
            {
                "product_name": product_name,
                "store": store,
                "records_count": int(len(prices)),
                "average_price": round(float(np.mean(prices)), 2),
                "min_price": min_price,
                "max_price": max_price,
                "latest_price": latest_price,
                "previous_price": previous_price,
                "first_price": first_price,
                "latest_date": latest_date,
                "overall_change_pct": _pct_change(first_price, latest_price),
                "recent_change_pct": _pct_change(previous_price, latest_price),
                "drop_from_peak_pct": round(abs(_pct_change(max_price, latest_price)), 2)
                if latest_price <= max_price
                else 0.0,
                "direction": _direction_from_prices(previous_price, latest_price),
            }
        )

    return pd.DataFrame(rows, columns=SUMMARY_COLUMNS)


def calculate_overall_metrics(df):
    """Compute high-level summary metrics for the filtered price dataset."""
    if df is None or df.empty:
        return {
            "total_products": 0,
            "total_records": 0,
            "average_price": 0.0,
            "min_price": 0.0,
            "max_price": 0.0,
            "latest_price": 0.0,
            "overall_change_pct": 0.0,
            "recent_change_pct": 0.0,
            "drop_from_peak_pct": 0.0,
            "direction": "stable",
        }

    summary_df = calculate_product_summary(df)
    prices = df["price"].dropna().to_numpy(dtype=float)

    if len(summary_df) == 1:
        row = summary_df.iloc[0]
        latest_price = float(row["latest_price"])
        overall_change = float(row["overall_change_pct"])
        recent_change = float(row["recent_change_pct"])
        drop_from_peak = float(row["drop_from_peak_pct"])
        direction = str(row["direction"])
    elif not summary_df.empty:
        latest_price = round(float(np.mean(summary_df["latest_price"])), 2)
        overall_change = round(float(np.mean(summary_df["overall_change_pct"])), 2)
        recent_change = round(float(np.mean(summary_df["recent_change_pct"])), 2)
        drop_from_peak = round(float(np.mean(summary_df["drop_from_peak_pct"])), 2)
        direction = "falling" if recent_change < 0 else ("rising" if recent_change > 0 else "stable")
    else:
        latest_price = 0.0
        overall_change = 0.0
        recent_change = 0.0
        drop_from_peak = 0.0
        direction = "stable"

    return {
        "total_products": int(len(summary_df)),
        "total_records": int(len(prices)),
        "average_price": round(float(np.mean(prices)), 2) if len(prices) else 0.0,
        "min_price": round(float(np.min(prices)), 2) if len(prices) else 0.0,
        "max_price": round(float(np.max(prices)), 2) if len(prices) else 0.0,
        "latest_price": latest_price,
        "overall_change_pct": overall_change,
        "recent_change_pct": recent_change,
        "drop_from_peak_pct": drop_from_peak,
        "direction": direction,
    }


def compute_deal_verdict(metrics):
    """Compute a 0-100 deal score, verdict, and 4-factor (/25) breakup."""
    latest = float(metrics.get("latest_price") or 0)
    min_p = float(metrics.get("min_price") or 0)
    max_p = float(metrics.get("max_price") or 0)
    avg_p = float(metrics.get("average_price") or 0)
    recent_pct = float(metrics.get("recent_change_pct") or 0)

    if latest <= 0 or max_p <= 0:
        return {
            "deal_score": 50,
            "verdict": "Neutral",
            "advice": "Insufficient data",
            "breakup": [],
        }

    # 1. No artificial price hike right before current price (/25)
    no_hike = 25 if recent_pct <= 0 else max(4, round(25 - min(21, recent_pct * 1.5)))

    # 2. Near all-time low (/25)
    if max_p == min_p:
        near_low = 18
    else:
        near_low = round(max(2, min(25, ((max_p - latest) / (max_p - min_p)) * 25)))

    # 3. Drop from highest / peak price (/25)
    drop_pct = ((max_p - latest) / max_p) * 100 if max_p > 0 else 0
    drop_score = round(max(3, min(25, (drop_pct / 40.0) * 25)))

    # 4. Below average price (/25)
    if avg_p > 0:
        avg_diff_pct = ((avg_p - latest) / avg_p) * 100
        below_avg = round(max(2, min(25, 13 + avg_diff_pct * 0.8)))
    else:
        below_avg = 13

    deal_score = int(max(5, min(99, no_hike + near_low + drop_score + below_avg)))

    if latest <= min_p * 1.03:
        verdict = "Best Time to Buy"
        advice = "Price is at or near its lowest recorded level."
    elif latest <= avg_p:
        verdict = "Good Deal"
        advice = f"Below the average price of ₹{avg_p:,.0f}. A solid time to buy."
    else:
        verdict = "Wait for Drop"
        advice = f"Currently above the ₹{avg_p:,.0f} average. Consider setting a target alert."

    breakup = [
        {
            "label": "No price hike before current price",
            "score": int(no_hike),
            "max": 25,
            "detail": "Price was not inflated before this offer" if recent_pct <= 0 else f"Recent change: {recent_pct:+.1f}%",
        },
        {
            "label": "Near lowest recorded price",
            "score": int(near_low),
            "max": 25,
            "detail": f"Lowest: ₹{min_p:,.0f}",
        },
        {
            "label": "Savings vs peak price",
            "score": int(drop_score),
            "max": 25,
            "detail": f"{drop_pct:.1f}% below peak (₹{max_p:,.0f})",
        },
        {
            "label": "Below average price",
            "score": int(below_avg),
            "max": 25,
            "detail": f"Avg: ₹{avg_p:,.0f}",
        },
    ]

    return {
        "deal_score": deal_score,
        "verdict": verdict,
        "advice": advice,
        "breakup": breakup,
    }


def compute_dashboard_direction_counts(products_list):
    """Count tracked products that are below target, decreasing, or increasing."""
    below_target = 0
    decreasing = 0
    increasing = 0

    for item in products_list:
        curr = item.get("current_price")
        prev = item.get("previous_price")
        target = item.get("target_price")

        if curr is not None and target is not None and float(target) > 0 and float(curr) <= float(target):
            below_target += 1
        if curr is not None and prev is not None:
            if float(curr) < float(prev):
                decreasing += 1
            elif float(curr) > float(prev):
                increasing += 1

    return {
        "below_target": below_target,
        "decreasing": decreasing,
        "increasing": increasing,
    }


def compare_products(df, selected_labels):
    """Filter history and build a comparison summary for selected 'Product (Store)' items."""
    if df is None or df.empty or not selected_labels:
        return pd.DataFrame(), pd.DataFrame(columns=SUMMARY_COLUMNS)

    working = df.copy()
    working["product_label"] = working["product_name"] + " (" + working["store"] + ")"
    filtered = working[working["product_label"].isin(selected_labels)].copy()
    summary = calculate_product_summary(filtered)
    return filtered, summary


def check_target_price_alert(latest_price, target_price):
    """Check whether the latest recorded price has reached or fallen below the target."""
    if latest_price is None or target_price is None or pd.isna(target_price) or float(target_price) <= 0:
        return {
            "has_target": False,
            "triggered": False,
            "difference": None,
            "savings": 0.0,
            "status": "No Target Set",
        }

    latest = float(latest_price)
    target = float(target_price)
    diff = round(latest - target, 2)
    triggered = latest <= target

    return {
        "has_target": True,
        "triggered": triggered,
        "difference": diff,
        "savings": round(max(0.0, target - latest), 2),
        "status": "Target Reached" if triggered else "Above Target",
    }


def evaluate_all_alerts(summary_df, products_list):
    """Evaluate target price alerts across all tracked products."""
    columns = [
        "product_name",
        "store",
        "latest_price",
        "target_price",
        "difference",
        "savings",
        "alert_triggered",
        "status",
    ]
    if summary_df is None or summary_df.empty:
        return pd.DataFrame(columns=columns)

    target_map = {}
    for item in products_list:
        key = (item.get("product_name"), item.get("store"))
        target_map[key] = item.get("target_price")

    rows = []
    for _, row in summary_df.iterrows():
        key = (row["product_name"], row["store"])
        target = target_map.get(key)
        check = check_target_price_alert(row["latest_price"], target)

        if check["has_target"]:
            rows.append(
                {
                    "product_name": row["product_name"],
                    "store": row["store"],
                    "latest_price": row["latest_price"],
                    "target_price": round(float(target), 2),
                    "difference": check["difference"],
                    "savings": check["savings"],
                    "alert_triggered": check["triggered"],
                    "status": check["status"],
                }
            )

    if not rows:
        return pd.DataFrame(columns=columns)

    alerts_df = pd.DataFrame(rows, columns=columns)
    return alerts_df.sort_values(
        by=["alert_triggered", "difference"], ascending=[False, True]
    ).reset_index(drop=True)
