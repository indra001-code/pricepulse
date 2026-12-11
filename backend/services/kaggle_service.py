from pathlib import Path
import shutil
import pandas as pd

from backend.services.catalog_service import reset_catalog_cache


DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def download_kaggle_dataset(dataset_slug):
    """Download a Kaggle dataset using kagglehub and copy CSV files into data/."""
    slug = (dataset_slug or "").strip()
    if not slug or "/" not in slug:
        return False, "Enter a valid Kaggle dataset slug (e.g., ahmedgmy/cars-raw-dataset).", None

    try:
        import kagglehub
    except ImportError:
        return False, "kagglehub package is not installed. Run: pip install kagglehub", None

    try:
        download_path = Path(kagglehub.dataset_download(slug))
        csv_files = list(download_path.rglob("*.csv"))
        if not csv_files:
            return False, f"Dataset downloaded to {download_path}, but no CSV files were found.", None

        DATA_DIR.mkdir(parents=True, exist_ok=True)
        copied = []
        total_rows = 0
        sample_columns = []

        for csv_path in csv_files:
            dest = DATA_DIR / csv_path.name
            shutil.copy2(csv_path, dest)
            df = pd.read_csv(dest, nrows=100)
            full_rows = sum(1 for _ in open(dest, "r", encoding="utf-8", errors="ignore")) - 1
            total_rows += max(0, full_rows)
            if not sample_columns:
                sample_columns = list(df.columns)
            copied.append({"filename": csv_path.name, "rows": max(0, full_rows)})

        reset_catalog_cache()
        return (
            True,
            f"Downloaded '{slug}' ({len(copied)} CSV file(s), ~{total_rows:,} rows).",
            {
                "dataset": slug,
                "cache_path": str(download_path),
                "files": copied,
                "columns": sample_columns,
            },
        )
    except Exception as err:
        return False, f"Kaggle download failed: {err}", None
