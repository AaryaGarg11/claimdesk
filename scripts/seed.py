"""Create or reset the SQLite database from data/*.json."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.seed import reset_to_seed  # noqa: E402


def main():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        result = reset_to_seed(db)
    finally:
        db.close()
    print("Seeded:", result)
    print("Database:", ROOT / "claimdesk.db")


if __name__ == "__main__":
    main()
