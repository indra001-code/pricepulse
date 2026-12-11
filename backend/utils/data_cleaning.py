import io
import re
import pandas as pd


REQUIRED_COLUMNS = ["product_name", "store", "price", "date"]


def clean_price_value(raw_value):
    """Extract a positive numeric price from strings like '₹10,999', '$51.77', or numbers."""
    if raw_value is None or pd.isna(raw_value):
        return None
    if isinstance(raw_value, (int, float)):
        val = float(raw_value)
        return round(val, 2) if val > 0 else None

    text = str(raw_value).strip()
    match = re.search(r"[\d,]+(?:\.\d+)?", text.replace(" ", ""))
    if not match:
        return None
    try:
        val = float(match.group(0).replace(",", ""))
        return round(val, 2) if val > 0 else None
    except ValueError:
        return None


def load_csv_bytes(file_bytes):
    """Read raw CSV bytes into a Pandas DataFrame."""
    try:
        df = pd.read_csv(io.BytesIO(file_bytes))
        if df.empty:
            return None, "The uploaded CSV file is empty."
        return df, None
    except Exception as err:
        return None, f"Could not read CSV file: {err}"


def load_csv_file(file_path):
    """Read a CSV file path into a Pandas DataFrame."""
    try:
        df = pd.read_csv(file_path)
        if df.empty:
            return None, "The CSV file is empty."
        return df, None
    except Exception as err:
        return None, f"Could not read CSV file: {err}"


def _clean_text(series):
    """Trim whitespace and normalize blank strings to missing values."""
    cleaned = series.astype(str).str.strip()
    cleaned = cleaned.str.replace(r"\s+", " ", regex=True)
    cleaned = cleaned.replace({"": pd.NA, "nan": pd.NA, "None": pd.NA, "NaN": pd.NA})
    return cleaned


def _parse_prices(series):
    """Strip common currency characters and convert values to numeric prices."""
    text = series.astype(str).str.replace(r"[₹$£€,\s]", "", regex=True)
    text = text.str.replace("INR", "", case=False, regex=False)
    return pd.to_numeric(text, errors="coerce")


def clean_price_dataset(df):
    """Validate and clean a raw price dataset, returning cleaned data and summary stats."""
    summary = {
        "valid": False,
        "error": None,
        "total_rows": len(df),
        "missing_values_dropped": 0,
        "invalid_prices_dropped": 0,
        "invalid_dates_dropped": 0,
        "duplicates_removed": 0,
        "valid_rows": 0,
    }

    if df is None or df.empty:
        summary["error"] = "Dataset is empty."
        return pd.DataFrame(columns=REQUIRED_COLUMNS), summary

    working_df = df.copy()
    working_df.columns = [
        str(col).strip().lower().replace(" ", "_") for col in working_df.columns
    ]

    missing_cols = [col for col in REQUIRED_COLUMNS if col not in working_df.columns]
    if missing_cols:
        summary["error"] = f"Missing required columns: {', '.join(missing_cols)}"
        return pd.DataFrame(columns=REQUIRED_COLUMNS), summary

    working_df = working_df[REQUIRED_COLUMNS].copy()
    working_df["product_name"] = _clean_text(working_df["product_name"])
    working_df["store"] = _clean_text(working_df["store"])

    before_missing = len(working_df)
    working_df = working_df.dropna(subset=["product_name", "store", "price", "date"])
    summary["missing_values_dropped"] = before_missing - len(working_df)

    working_df["price"] = _parse_prices(working_df["price"])
    before_price = len(working_df)
    working_df = working_df[working_df["price"].notna() & (working_df["price"] > 0)]
    summary["invalid_prices_dropped"] = before_price - len(working_df)
    working_df["price"] = working_df["price"].round(2)

    parsed_dates = pd.to_datetime(working_df["date"], errors="coerce", format="mixed")
    before_date = len(working_df)
    working_df = working_df[parsed_dates.notna()].copy()
    parsed_dates = parsed_dates[parsed_dates.notna()]
    summary["invalid_dates_dropped"] = before_date - len(working_df)
    working_df["date"] = parsed_dates.dt.strftime("%Y-%m-%d")

    before_dedup = len(working_df)
    working_df = working_df.drop_duplicates(
        subset=["product_name", "store", "date"], keep="last"
    )
    summary["duplicates_removed"] = before_dedup - len(working_df)

    working_df = working_df.sort_values(
        by=["product_name", "store", "date"]
    ).reset_index(drop=True)

    summary["valid_rows"] = len(working_df)
    summary["valid"] = len(working_df) > 0
    if not summary["valid"]:
        summary["error"] = "No valid rows remained after cleaning."

    return working_df, summary


def convert_df_to_csv(df):
    """Convert a DataFrame into UTF-8 CSV text for download."""
    return df.to_csv(index=False)
