#!/usr/bin/env python3
"""Load every tabular raw file into the PostgreSQL raw schema, exactly as published.

* Creates the project database (PG_DB, default nyc_str) and the schemas
  raw (source records as text), staging, clean and audit.
* Every source column becomes a TEXT column, so no record can be rejected for a
  bad value: problem values are kept and handled later in the clean schema.
* Each table gets lineage columns: _snapshot_date (Inside Airbnb), _source_file, _loaded_at.
* After each file, the number of rows in the table is compared with the number of
  records in the file and written to audit.load_log. A mismatch stops the run with
  exit code 1, because a silent loss of raw records is a critical failure.

    python ingest_postgres.py                    load everything
    python ingest_postgres.py --only ose zori    reload some tables
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import re
import sys
import time
from pathlib import Path

from psycopg2 import sql

from pipeline_config import RAW, ROOT, manifest, pg_connect, require, load_env

import os

SOURCES = ["listings", "calendar", "reviews", "neighbourhoods", "ose", "zori"]


def open_text(path: Path):
    raw = gzip.open(path, "rb") if path.suffix == ".gz" else open(path, "rb")
    return io.TextIOWrapper(raw, encoding="utf-8", newline="")


def csv_header(path: Path) -> list[str]:
    with open_text(path) as f:
        return next(csv.reader(f))


def count_records(path: Path) -> int:
    with open_text(path) as f:
        return sum(1 for _ in csv.reader(f)) - 1


def snake(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


class Loader:
    def __init__(self, conn):
        self.conn = conn
        self.cur = conn.cursor()
        self.failed: list[str] = []
        self.man = manifest()

    def run(self, stmt, args=None):
        self.cur.execute(stmt, args)

    def create_table(self, table: str, columns: list[str], lineage: list[tuple[str, str]]):
        cols = [sql.SQL("{} text").format(sql.Identifier(c)) for c in columns]
        cols += [sql.SQL("{} {}").format(sql.Identifier(n), sql.SQL(t)) for n, t in lineage]
        self.run(sql.SQL("DROP TABLE IF EXISTS raw.{}").format(sql.Identifier(table)))
        self.run(sql.SQL("CREATE TABLE raw.{} ({})").format(sql.Identifier(table), sql.SQL(", ").join(cols)))
        self.conn.commit()

    def copy_file(self, table: str, path: Path, columns: list[str], defaults: dict[str, str], stream=None,
                  source_records: int | None = None):
        """COPY one file into raw.<table>; lineage values arrive as column defaults."""
        rel = path.relative_to(RAW).as_posix()
        t = time.time()
        for col, val in defaults.items():
            self.run(sql.SQL("ALTER TABLE raw.{} ALTER COLUMN {} SET DEFAULT {}").format(
                sql.Identifier(table), sql.Identifier(col), sql.Literal(val)))
        copy = sql.SQL("COPY raw.{} ({}) FROM STDIN WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')").format(
            sql.Identifier(table), sql.SQL(", ").join(sql.Identifier(c) for c in columns))
        if source_records is None:
            print(f"    counting records in {rel} ...")
            source_records = count_records(path)
        print(f"    loading {rel} ({source_records:,} records) ...")
        if stream is None:
            with (gzip.open(path, "rb") if path.suffix == ".gz" else open(path, "rb")) as f:
                self.cur.copy_expert(copy.as_string(self.conn), f, size=1 << 20)
        else:
            self.cur.copy_expert(copy.as_string(self.conn), stream, size=1 << 20)
        for col in defaults:
            self.run(sql.SQL("ALTER TABLE raw.{} ALTER COLUMN {} DROP DEFAULT").format(
                sql.Identifier(table), sql.Identifier(col)))
        self.run(sql.SQL("SELECT count(*) FROM raw.{} WHERE _source_file = %s").format(sql.Identifier(table)), (rel,))
        loaded = self.cur.fetchone()[0]
        status = "ok" if loaded == source_records else "FAILED"
        self.run("""INSERT INTO audit.load_log (target, source_file, source_sha256, source_records, loaded_records,
                    status, seconds) VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                 (f"raw.{table}", rel, self.man.get(rel, {}).get("sha256"), source_records, loaded, status,
                  round(time.time() - t, 1)))
        self.conn.commit()
        print(f"    {status:6} raw.{table} <- {rel}: {loaded:,} of {source_records:,} rows "
              f"({time.time() - t:,.0f} s)")
        if status != "ok":
            self.failed.append(f"raw.{table} from {rel}: {loaded} rows loaded, {source_records} in file")

    # ------------------------------------------------------------ Inside Airbnb
    def airbnb(self, name: str, table: str):
        files = sorted(RAW.glob(f"insideairbnb/*/{name}"), reverse=True)   # newest first
        if not files:
            self.failed.append(f"no {name} files under data/raw/insideairbnb")
            return
        headers = {f: csv_header(f) for f in files}
        columns: list[str] = []
        for f in files:                       # union of columns across snapshots, newest order first
            columns += [c for c in headers[f] if c not in columns]
        self.create_table(table, columns, [("_snapshot_date", "date"), ("_source_file", "text"),
                                           ("_loaded_at", "timestamptz NOT NULL DEFAULT now()")])
        for f in files:
            self.copy_file(table, f, headers[f], {"_snapshot_date": f.parent.name,
                                                  "_source_file": f.relative_to(RAW).as_posix()})

    # --------------------------------------------------------------------- OSE
    def ose(self):
        import pandas as pd
        path = sorted(RAW.glob("ose_registrations/*.xlsx"))[-1]
        probe = pd.read_excel(path, header=None, nrows=20, dtype=str)
        header = next(i for i, row in probe.iterrows()
                      if any(str(v).strip().lower() == "registration number" for v in row.values))
        df = pd.read_excel(path, header=header, dtype=str, keep_default_na=False, na_values=[])
        df.columns = [snake(c) for c in df.columns]
        df.insert(0, "excel_row", [str(i) for i in range(header + 2, header + 2 + len(df))])
        self.create_table("ose_registrations", list(df.columns),
                          [("_source_file", "text"), ("_loaded_at", "timestamptz NOT NULL DEFAULT now()")])
        buf = io.StringIO()
        df.to_csv(buf, index=False, lineterminator="\n")   # blank cells become NULL in COPY
        buf.seek(0)
        print(f"    title row above the header on sheet row {header + 1}; data rows start at row {header + 2}")
        self.copy_file("ose_registrations", path, list(df.columns),
                       {"_source_file": path.relative_to(RAW).as_posix()},
                       stream=io.BytesIO(buf.getvalue().encode("utf-8")), source_records=len(df))

    # -------------------------------------------------------------------- simple CSVs
    def plain_csv(self, table: str, path: Path, extra: dict[str, str] | None = None):
        cols = csv_header(path)
        lineage = [("_source_file", "text"), ("_loaded_at", "timestamptz NOT NULL DEFAULT now()")]
        if extra:
            lineage = [(k, "date") for k in extra] + lineage
        self.create_table(table, cols, lineage)
        self.copy_file(table, path, cols, {**(extra or {}), "_source_file": path.relative_to(RAW).as_posix()})


def create_database():
    target = os.environ.get("PG_DB", "nyc_str")
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", target):
        sys.exit("PG_DB must be a simple lower-case name such as nyc_str")
    admin = pg_connect("postgres")
    admin.autocommit = True
    with admin.cursor() as c:
        c.execute("SELECT 1 FROM pg_database WHERE datname = %s", (target,))
        if c.fetchone():
            print(f"database {target} already exists")
        else:
            c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target)))
            print(f"created database {target}")
    admin.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="+", choices=SOURCES)
    args = ap.parse_args()
    require("PG_HOST", "PG_USER", "PG_PASSWORD")
    load_env()
    t0 = time.time()
    create_database()
    conn = pg_connect()
    with conn.cursor() as c:
        for schema in ["raw", "staging", "clean", "audit"]:
            c.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
        c.execute("""CREATE TABLE IF NOT EXISTS audit.load_log (
            load_id bigserial PRIMARY KEY, target text NOT NULL, source_file text NOT NULL,
            source_sha256 text, source_records bigint, loaded_records bigint, status text NOT NULL,
            seconds numeric, loaded_at timestamptz NOT NULL DEFAULT now())""")
    conn.commit()
    ld = Loader(conn)
    todo = args.only or SOURCES
    if "listings" in todo:
        print("\n[raw.airbnb_listings] 4 quarterly snapshots")
        ld.airbnb("listings.csv.gz", "airbnb_listings")
    if "calendar" in todo:
        print("\n[raw.airbnb_calendar]")
        ld.airbnb("calendar.csv.gz", "airbnb_calendar")
    if "reviews" in todo:
        print("\n[raw.airbnb_reviews]")
        ld.airbnb("reviews.csv.gz", "airbnb_reviews")
    if "neighbourhoods" in todo:
        print("\n[raw.airbnb_neighbourhoods]")
        p = sorted(RAW.glob("insideairbnb/*/neighbourhoods.csv"))[-1]
        ld.plain_csv("airbnb_neighbourhoods", p, {"_snapshot_date": p.parent.name})
    if "ose" in todo:
        print("\n[raw.ose_registrations]")
        ld.ose()
    if "zori" in todo:
        print("\n[raw.zillow_zori]")
        ld.plain_csv("zillow_zori", sorted(RAW.glob("zillow_zori/*.csv"))[-1])
    conn.close()
    print(f"\nFinished in {(time.time() - t0) / 60:,.1f} min. Load history: audit.load_log")
    if ld.failed:
        print("CRITICAL: raw rows do not match the source files:")
        for f in ld.failed:
            print("  -", f)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
