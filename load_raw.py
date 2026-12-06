#!/usr/bin/env python3
"""Load the Milestone 2 source files that are not yet in nyc_str into the raw schema, as-is.

Nothing is cleaned here. Every value is stored as text (or the original JSON document), the
source files are only read, and each load is recorded in audit.load_log with the file's SHA-256.
Cleaning happens afterwards in SQL (11_clean_extra.sql).

Tables written (each is dropped and reloaded, so the script can be rerun):
  raw.listings_history       Inside Airbnb listings, snapshots 2025-12-04, 2026-03-16, 2026-06-14
                             (2026-09-14 is already in raw.listings and is not loaded again)
  raw.calendar               Inside Airbnb calendar of the 2026-09-14 snapshot (about 10.9 million rows)
  raw.zori                   Zillow ZORI by ZIP, wide format exactly as downloaded
  raw.modzcta_features       one row per GeoJSON feature of the MODZCTA boundary file
  raw.nyc311_requests        one row per 311 document from the shared-folder NDJSON (full file)
  raw.complaints_311_mongo   MongoDB nyc_str.complaints_311_clean, only when MONGO_URI is set

Credentials come only from the environment:
  PG_DSN     libpq connection string, e.g. "host=... dbname=nyc_str user=... sslmode=require"
             (leave the password out and use PGPASSWORD or ~/.pgpass)
  MONGO_URI  optional; when set, the MongoDB illegal-hotel collection is copied too

Usage:
  python3 load_raw.py --data-dir /path/to/shared/raw
"""

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import re
import sys
from pathlib import Path

import psycopg2

SNAPSHOTS = ["2025-12-04", "2026-03-16", "2026-06-14"]
FILES = {
    "listings": "insideairbnb/{snap}/listings.csv.gz",
    "calendar": "insideairbnb/2026-09-14/calendar.csv.gz",
    "zori": "zillow_zori/Zip_zori_uc_sfrcondomfr_sm_month.csv",
    "modzcta": "nyc_zip_boundaries/modzcta.geojson",
    "nyc311": "nyc311/service_requests_2025-07-01_to_2026-11-09.ndjson",
}
CHUNK = 50_000


def column_name(name):
    """Same naming rule as 01_import.py, so new raw tables line up with raw.listings."""
    text = re.sub(r"[^0-9a-zA-Z]+", "_", str(name).strip()).strip("_").lower()
    if not text:
        text = "col"
    if text[0].isdigit():
        text = "c_" + text
    return text[:63]


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def log_load(cur, table, path, rows, note=""):
    cur.execute(
        "INSERT INTO audit.load_log(table_name, source_file, source_sha256, rows_loaded, note) "
        "VALUES (%s, %s, %s, %s, %s)",
        (table, str(path.name) if path else "MongoDB", sha256(path) if path else None, rows, note),
    )
    print(f"  {table:<28} <- {rows:>11,} rows  {note}")


def copy_rows(cur, table, columns, rows):
    """COPY an iterable of lists into table(columns) in chunks; returns the row count."""
    sql = f"COPY {table} ({', '.join(quote(c) for c in columns)}) FROM STDIN WITH (FORMAT csv)"
    total, buf, writer, n = 0, io.StringIO(), None, 0
    writer = csv.writer(buf)
    for row in rows:
        writer.writerow(row)
        n += 1
        if n == CHUNK:
            buf.seek(0)
            cur.copy_expert(sql, buf)
            total += n
            buf, n = io.StringIO(), 0
            writer = csv.writer(buf)
    if n:
        buf.seek(0)
        cur.copy_expert(sql, buf)
        total += n
    return total


def header_columns(header):
    cols, used = [], {}
    for name in header:
        c = column_name(name)
        if c in used:
            used[c] += 1
            c = f"{c}_{used[c]}"[:63]
        else:
            used[c] = 0
        cols.append(c)
    return cols


def load_listings_history(cur, data_dir):
    headers = {}
    for snap in SNAPSHOTS:
        with gzip.open(data_dir / FILES["listings"].format(snap=snap), "rt", encoding="utf-8", newline="") as f:
            headers[snap] = header_columns(next(csv.reader(f)))
    union = []
    for snap in SNAPSHOTS:
        union += [c for c in headers[snap] if c not in union]
    cur.execute("DROP TABLE IF EXISTS raw.listings_history")
    cur.execute("CREATE TABLE raw.listings_history (snapshot_date text, "
                + ", ".join(f"{quote(c)} text" for c in union) + ")")
    for snap in SNAPSHOTS:
        path = data_dir / FILES["listings"].format(snap=snap)
        cols = headers[snap]
        with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            next(reader)
            rows = ([snap] + (r + [""] * (len(cols) - len(r)))[: len(cols)] for r in reader)
            n = copy_rows(cur, "raw.listings_history", ["snapshot_date"] + cols, rows)
        log_load(cur, "raw.listings_history", path, n, f"snapshot {snap}")


def load_csv_as_text(cur, table, path, opener):
    with opener(path) as f:
        reader = csv.reader(f)
        cols = header_columns(next(reader))
        cur.execute(f"DROP TABLE IF EXISTS {table}")
        cur.execute(f"CREATE TABLE {table} (" + ", ".join(f"{quote(c)} text" for c in cols) + ")")
        n = copy_rows(cur, table, cols, reader)
    log_load(cur, table, path, n)


def load_modzcta(cur, path):
    cur.execute("DROP TABLE IF EXISTS raw.modzcta_features")
    cur.execute("CREATE TABLE raw.modzcta_features (feature jsonb)")
    with open(path, encoding="utf-8") as f:
        features = json.load(f)["features"]
    n = copy_rows(cur, "raw.modzcta_features", ["feature"], ([json.dumps(x)] for x in features))
    log_load(cur, "raw.modzcta_features", path, n)


def load_311_file(cur, path):
    cur.execute("DROP TABLE IF EXISTS raw.nyc311_requests")
    cur.execute("CREATE TABLE raw.nyc311_requests (doc jsonb)")
    with open(path, encoding="utf-8") as f:
        n = copy_rows(cur, "raw.nyc311_requests", ["doc"], ([line.rstrip("\n")] for line in f if line.strip()))
    log_load(cur, "raw.nyc311_requests", path, n)


def load_311_mongo(cur):
    cur.execute("DROP TABLE IF EXISTS raw.complaints_311_mongo")
    cur.execute("CREATE TABLE raw.complaints_311_mongo (doc jsonb)")
    uri = os.environ.get("MONGO_URI")
    if not uri:
        print("  raw.complaints_311_mongo     (MONGO_URI not set; left empty, the shared-folder file is used)")
        return
    from bson import json_util
    from pymongo import MongoClient

    client = MongoClient(uri)
    coll = client[os.environ.get("MONGO_DB", "nyc_str")][os.environ.get("MONGO_COLLECTION", "complaints_311_clean")]
    docs = coll.find({}, {"_id": 0, "location": 0})
    rows = ([json_util.dumps(d, json_options=json_util.RELAXED_JSON_OPTIONS)] for d in docs)
    n = copy_rows(cur, "raw.complaints_311_mongo", ["doc"], rows)
    client.close()
    log_load(cur, "raw.complaints_311_mongo", None, n, "MongoDB complaints_311_clean")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", required=True, help="folder that holds insideairbnb/, nyc311/, zillow_zori/, nyc_zip_boundaries/")
    ap.add_argument("--only", nargs="*", choices=["listings", "calendar", "zori", "modzcta", "nyc311", "mongo"],
                    help="load only these parts (default: all)")
    args = ap.parse_args()
    data_dir = Path(args.data_dir)
    parts = set(args.only or ["listings", "calendar", "zori", "modzcta", "nyc311", "mongo"])

    dsn = os.environ.get("PG_DSN")
    if dsn is None:
        sys.exit("Set PG_DSN (no password in it; use PGPASSWORD or ~/.pgpass).")
    conn = psycopg2.connect(dsn)
    with conn, conn.cursor() as cur:
        cur.execute("CREATE SCHEMA IF NOT EXISTS raw; CREATE SCHEMA IF NOT EXISTS audit")
        cur.execute("""CREATE TABLE IF NOT EXISTS audit.load_log(
                         loaded_at timestamptz DEFAULT now(), table_name text, source_file text,
                         source_sha256 text, rows_loaded bigint, note text)""")
    steps = [
        ("listings", lambda cur: load_listings_history(cur, data_dir)),
        ("calendar", lambda cur: load_csv_as_text(cur, "raw.calendar", data_dir / FILES["calendar"],
                                                  lambda p: gzip.open(p, "rt", encoding="utf-8", newline=""))),
        ("zori", lambda cur: load_csv_as_text(cur, "raw.zori", data_dir / FILES["zori"],
                                              lambda p: open(p, encoding="utf-8", newline=""))),
        ("modzcta", lambda cur: load_modzcta(cur, data_dir / FILES["modzcta"])),
        ("nyc311", lambda cur: load_311_file(cur, data_dir / FILES["nyc311"])),
        ("mongo", load_311_mongo),
    ]
    for name, fn in steps:
        if name in parts:
            with conn, conn.cursor() as cur:  # one transaction per source: a failure leaves no half table
                fn(cur)
    conn.close()


if __name__ == "__main__":
    main()
