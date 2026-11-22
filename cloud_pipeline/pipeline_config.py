"""Shared settings for the ingestion and cleaning scripts.

Connection details come from the .env file next to this script (never from code),
so passwords stay out of the scripts and out of git.
"""
from __future__ import annotations

import csv
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
MANIFEST = RAW / "manifest.csv"
SQL_DIR = ROOT / "sql"

# 311 documents loaded into MongoDB. The free Atlas tier holds 512 MB (data plus indexes),
# and the full 311 pull is about 928 MB, so MongoDB keeps every short-term-rental complaint
# and the residential noise complaints for the six months between the March and September
# 2026 listing snapshots. The complete file stays in data/raw (and the team's shared folder).
NOISE_TYPE = "Noise - Residential"
NOISE_WINDOW = ("2026-03-16", "2026-09-15")   # start inclusive, end exclusive
MONGO_BUDGET_MB = 450                          # stop before Atlas' 512 MB cap


def load_env() -> None:
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def require(*keys: str) -> None:
    load_env()
    missing = [k for k in keys if not os.environ.get(k)]
    if missing:
        sys.exit(f"Missing {', '.join(missing)} in {ROOT / '.env'}. Fill them in and run again.")


def pg_connect(dbname: str | None = None):
    import psycopg2
    require("PG_HOST", "PG_USER", "PG_PASSWORD")
    return psycopg2.connect(
        host=os.environ["PG_HOST"], port=int(os.environ.get("PG_PORT", "5432")),
        user=os.environ["PG_USER"], password=os.environ["PG_PASSWORD"],
        dbname=dbname or os.environ.get("PG_DB", "nyc_str"), connect_timeout=20,
        application_name="nyc_str_pipeline",
        # keepalives detect a dead connection (e.g. after the laptop sleeps) instead of hanging
        keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=5)


def mongo_db():
    from pymongo import MongoClient
    require("MONGO_URI")
    client = MongoClient(os.environ["MONGO_URI"], serverSelectionTimeoutMS=20000)
    client.admin.command("ping")
    return client[os.environ.get("MONGO_DB", "nyc_str")]


def manifest() -> dict[str, dict]:
    """Latest manifest row per raw file (path relative to data/raw)."""
    rows: dict[str, dict] = {}
    if MANIFEST.exists():
        with open(MANIFEST, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                rows[r["file"]] = r
    return rows
