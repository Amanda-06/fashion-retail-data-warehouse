"""Konfigurasi terpusat. Nilai rahasia dibaca dari environment / file .env (tidak ada password di kode)."""
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Pembaca .env sederhana (tanpa library tambahan). Variabel yang sudah ada di environment tidak ditimpa."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(PROJECT_ROOT / ".env")

# --- koneksi DWH. Di laptop: localhost:5433. Di dalam Docker (Airflow): postgres:5432 (diset oleh docker-compose)
DB = {
    "host": os.getenv("DWH_HOST", "localhost"),
    "port": int(os.getenv("DWH_PORT", "5433")),
    "dbname": os.getenv("DWH_DB", "fashion_dwh"),
    "user": os.getenv("DWH_USER", ""),
    "password": os.getenv("DWH_PASSWORD", ""),
}

# --- folder data
DATA_DIR = Path(os.getenv("DATA_DIR", PROJECT_ROOT / "data"))
SOURCE_DIR = DATA_DIR / "source"
LOG_DIR = Path(os.getenv("LOG_DIR", PROJECT_ROOT / "logs"))

# --- parameter pipeline
CHUNK_ROWS = 200_000
QUALITY_FAIL_THRESHOLD_PCT = 5.0
RETRY_MAX = 3
RETRY_WAIT_SECONDS = (2, 4, 8)
COST_CURRENCY = "USD"      # mata uang biaya produksi (asumsi hasil analisis rasio harga/biaya)

# --- daftar sumber: nama -> (file relatif terhadap data/source, tabel raw, kolom raw berurutan sesuai file)
SOURCES = {
    "transactions": {
        "file": "transactions.csv",
        "table": "raw.transactions",
        "columns": ["invoice_id", "line", "customer_id", "product_id", "size", "color", "unit_price",
                    "quantity", "txn_date", "discount", "line_total", "store_id", "employee_id",
                    "currency", "currency_symbol", "sku", "transaction_type", "payment_method",
                    "invoice_total"],
    },
    "customers": {
        "file": "customers.csv",
        "table": "raw.customers",
        "columns": ["customer_id", "name", "email", "telephone", "city", "country", "gender",
                    "date_of_birth", "job_title"],
    },
    "products": {
        "file": "products.csv",
        "table": "raw.products",
        "columns": ["product_id", "category", "sub_category", "description_pt", "description_de",
                    "description_fr", "description_es", "description_en", "description_zh", "color",
                    "sizes", "production_cost"],
    },
    "discounts": {
        "file": "discounts.csv",
        "table": "raw.discounts",
        "columns": ["start_date", "end_date", "discount", "description", "category", "sub_category"],
    },
    "vendor_products": {
        "file": "Products Vendor.csv",
        "table": "raw.vendor_products",
        "columns": ["product_id", "name", "gender", "selling_price", "weight_kg"],
    },
    "vendor_production_costs": {
        "file": "Production Costs.csv",
        "table": "raw.vendor_production_costs",
        "columns": ["factory_id", "product_id", "manufac_cost"],
    },
    "fx_rates": {
        "file": "frankfurter/fx_rates_idr.csv",
        "table": "raw.fx_rates",
        "columns": ["rate_date", "base_currency", "quote_currency", "rate"],
    },
}
