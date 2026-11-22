# Milestone 2 cloud pipeline: ingestion and initial cleaning

C2 Group 8, 95-815 Data Engineering, Fall 2026 Mini 2.

This folder downloads all five sources, loads them into PostgreSQL (AWS RDS) and MongoDB Atlas exactly as published, and builds a typed, keyed `clean` schema with a logged quality check for every rule. Data files, `.env` and the virtual environment stay out of git.

## Layers

| Layer | Where | What |
| --- | --- | --- |
| Landing | Team shared Google Drive folder and `data/raw/` | Every file as downloaded, with `manifest.csv` (URL, time, bytes, SHA-256) |
| Raw | PostgreSQL `nyc_str.raw` | 6 tables, every source column as `text`, plus `_snapshot_date`, `_source_file`, `_loaded_at` |
| Raw | MongoDB `nyc_str.raw_*` | `raw_nyc311_requests` (311 documents as the API returned them), `raw_airbnb_neighbourhoods`, `raw_nyc_modzcta` (GeoJSON features) |
| Staging | PostgreSQL `nyc_str.staging` | Fields pulled out of MongoDB by an aggregation, still text |
| Clean | PostgreSQL `nyc_str.clean`, MongoDB `clean_airbnb_neighbourhoods` | 15 typed tables with primary and foreign keys; repaired neighbourhood polygons |
| Audit | PostgreSQL `nyc_str.audit` | `load_log` (rows in each file vs rows loaded) and `quality_log` (every check, severity, count, handling) |

MongoDB holds all 3,664 short-term-rental complaints and the 193,563 residential noise complaints from Mar 16 to Sep 14, 2026 (197,227 documents). The full 311 pull (573,316 requests, 928 MB as BSON) does not fit the 512 MB free Atlas tier; the complete file stays in the shared folder.

## Setup (once)

Python 3.10 or newer.

```bash
cd cloud_pipeline
python -m venv .venv
.venv/Scripts/activate        # Windows; on Mac or Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then fill in PG_HOST, PG_PASSWORD and MONGO_URI
```

Your IP address must be allowed in the RDS security group (port 5432) and in Atlas Network Access.

## Run

| Step | Command | Time |
| --- | --- | --- |
| 1. Download every source and log it | `python download_data.py` | about 20 min (311 API) |
| 2. Check files against the manifest, profile them | `python verify_data.py` | 2 min |
| 3. Load tabular files into PostgreSQL `raw` | `python ingest_postgres.py` | about 7 min |
| 4. Load 311 and GeoJSON into MongoDB | `python ingest_mongo.py` | about 4 min |
| 5. Flatten, check, clean, log | `python run_cleaning.py` | about 10 min |
| Optional: CSV copy of every dataset | `python export_csv.py --out <folder>` | 2 min |

Instead of step 1, teammates can copy `data/raw/` from the shared folder and run step 2: identical SHA-256 values prove everyone works from the same files.

Steps 3 to 5 stop with exit code 1 on a critical problem: a raw table whose row count differs from its file, a missing or non-numeric key, an empty snapshot, MongoDB and staging counts that disagree, or a key violation while building the clean tables. Recoverable issues are fixed or flagged and logged with a count and the decision.

## Files

| File | Purpose |
| --- | --- |
| `download_data.py` | Finds and downloads the 4 latest Inside Airbnb snapshots, the OSE registration file, 311 requests (Socrata API), MODZCTA ZIP boundaries and Zillow ZORI; writes `data/raw/manifest.csv` |
| `verify_data.py` | Re-hashes every file, checks expected columns, writes `data/reports/data_profile_<date>.md` |
| `ingest_postgres.py` | Creates database `nyc_str` and schemas `raw`, `staging`, `clean`, `audit`; `COPY`s each file into an all-text table; logs and compares row counts |
| `ingest_mongo.py` | Inserts 311 documents and GeoJSON features; builds 2dsphere indexes; refuses to load if the cluster would pass 512 MB |
| `run_cleaning.py` | Repairs neighbourhood polygons, flattens MongoDB into staging, runs critical checks, executes the SQL below, writes `audit.quality_log` and `data/reports/quality_log_<date>.md` |
| `sql/01_setup_clean.sql` | Clean schema, safe-cast functions (bad values become NULL, never a lost row), borough lookup |
| `sql/02_clean_tables.sql` | The 15 clean tables, keys and indexes |
| `sql/video_demo_queries.sql` | Queries for the Milestone 2 video, one per rubric item |
| `reports/` | Data profile and quality log from the run used in the Milestone 2 report |
