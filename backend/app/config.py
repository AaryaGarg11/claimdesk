import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
DB_PATH = Path(os.getenv("CLAIMDESK_DB", str(ROOT / "claimdesk.db")))

API_PORT = int(os.getenv("API_PORT", "8000"))
CUSTOMER_URL = os.getenv("CUSTOMER_URL", "http://localhost:3000")
OPS_URL = os.getenv("OPS_URL", "http://localhost:3001")
