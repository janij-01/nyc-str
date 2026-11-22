#!/usr/bin/env python3
"""Load the semi-structured sources into MongoDB Atlas, as published.

Collections (database MONGO_DB, default nyc_str):
  raw_nyc311_requests        311 service requests, one document per request exactly as the
                             Socrata API returned it (field sets differ by complaint type)
  raw_airbnb_neighbourhoods  Inside Airbnb neighbourhood polygons, one GeoJSON Feature each
  raw_nyc_modzcta            NYC Modified ZIP Code Tabulation Areas, one GeoJSON Feature each
  ingest_log                 what was loaded, from which file, with counts and checks

Atlas' free tier stores 512 MB including indexes, and the full 311 pull is about 928 MB of BSON.
MongoDB therefore keeps every short-term-rental complaint (illegal hotel rooms, hotel or motel)
plus residential noise complaints created between the March and September 2026 listing snapshots
(NOISE_WINDOW in pipeline_config.py). The complete file is kept unchanged in data/raw.
The script measures the BSON size first and stops before writing if it would not fit.

    python ingest_mongo.py
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import time

import bson
from pymongo import GEOSPHERE, ASCENDING

from pipeline_config import MONGO_BUDGET_MB, NOISE_TYPE, NOISE_WINDOW, RAW, manifest, mongo_db

BATCH = 5000


def keep_311(doc: dict) -> bool:
    if doc.get("complaint_type") != NOISE_TYPE:
        return True
    created = (doc.get("created_date") or "")[:10]
    return NOISE_WINDOW[0] <= created < NOISE_WINDOW[1]


def log(db, collection: str, source: str, **info):
    man = manifest().get(source, {})
    db.ingest_log.insert_one({"collection": collection, "source_file": source,
                              "source_sha256": man.get("sha256"), "source_url": man.get("url"),
                              "loaded_at": dt.datetime.now(dt.timezone.utc), **info})


def other_databases_mb(db) -> float:
    """Data + index size of every other database on the cluster (Atlas counts them all)."""
    total = 0.0
    for name in db.client.list_database_names():
        if name in (db.name, "admin", "local", "config"):
            continue
        try:
            st = db.client[name].command("dbStats")
            total += (st.get("dataSize", 0) + st.get("indexSize", 0)) / 1e6
        except Exception:
            pass
    return total


def load_311(db) -> list[str]:
    problems = []
    src = sorted(RAW.glob("nyc311/service_requests_*.ndjson"))[-1]
    rel = src.relative_to(RAW).as_posix()
    print(f"[raw_nyc311_requests] reading {rel}")
    total = kept = size = 0
    by_type: dict[str, int] = {}
    with open(src, encoding="utf-8") as f:
        for line in f:
            total += 1
            d = json.loads(line)
            if keep_311(d):
                kept += 1
                size += len(bson.encode(d))
                by_type[d.get("complaint_type")] = by_type.get(d.get("complaint_type"), 0) + 1
    print(f"  {total:,} records in file; {kept:,} selected ({size / 1e6:,.0f} MB of BSON)")
    for k, v in sorted(by_type.items(), key=lambda x: -x[1]):
        print(f"    {v:>8,}  {k}")
    other = other_databases_mb(db)
    room = 512 - other - 60          # 60 MB for indexes, boundary files and headroom
    print(f"  other databases on this cluster use {other:,.0f} MB; room for 311 documents: {room:,.0f} MB")
    if size / 1e6 > min(room, MONGO_BUDGET_MB):
        sys.exit(f"CRITICAL: {size / 1e6:,.0f} MB of 311 documents would not fit in the Atlas free tier "
                 f"(512 MB, {other:,.0f} MB already used by other databases). Free space or narrow NOISE_WINDOW "
                 "in pipeline_config.py. Nothing was written.")
    coll = db.raw_nyc311_requests
    coll.drop()
    t = time.time()
    batch, inserted = [], 0
    with open(src, encoding="utf-8") as f:
        for line in f:
            d = json.loads(line)
            if not keep_311(d):
                continue
            batch.append(d)
            if len(batch) == BATCH:
                inserted += len(coll.insert_many(batch, ordered=True).inserted_ids)
                batch = []
                print(f"    {inserted:,} inserted", end="\r")
    if batch:
        inserted += len(coll.insert_many(batch, ordered=True).inserted_ids)
    in_db = coll.count_documents({})
    print(f"  inserted {in_db:,} documents in {time.time() - t:,.0f} s          ")
    if in_db != kept:
        problems.append(f"raw_nyc311_requests has {in_db} documents, expected {kept}")
    index = "ok"
    try:
        coll.create_index([("location", GEOSPHERE)], name="location_2dsphere")
    except Exception as e:                        # a bad point stays stored; the issue is logged
        index = f"2dsphere index failed: {str(e)[:300]}"
        print(f"  RECOVERABLE: {index}")
    coll.create_index([("created_date", ASCENDING)], name="created_date")
    log(db, "raw_nyc311_requests", rel, records_in_file=total, documents_loaded=in_db, location_index=index,
        selection={"all complaint types except": NOISE_TYPE,
                   "plus": f"{NOISE_TYPE} created {NOISE_WINDOW[0]} to {NOISE_WINDOW[1]} (end excluded)"},
        documents_by_type=by_type, status="ok" if in_db == kept else "FAILED")
    return problems


def load_geojson(db, collection: str, src_glob: str) -> list[str]:
    problems = []
    src = sorted(RAW.glob(src_glob))[-1]
    rel = src.relative_to(RAW).as_posix()
    fc = json.loads(src.read_text(encoding="utf-8"))
    feats = fc.get("features", [])
    print(f"[{collection}] {len(feats):,} features from {rel}")
    coll = db[collection]
    coll.drop()
    coll.insert_many(feats)                       # each Feature stored as published
    in_db = coll.count_documents({})
    index = "ok"
    try:
        coll.create_index([("geometry", GEOSPHERE)], name="geometry_2dsphere")
    except Exception as e:                        # invalid polygons stay stored; the issue is logged
        index = f"2dsphere index failed: {str(e)[:300]}"
        print(f"  RECOVERABLE: {index}")
    if in_db != len(feats):
        problems.append(f"{collection} has {in_db} documents, expected {len(feats)}")
    log(db, collection, rel, records_in_file=len(feats), documents_loaded=in_db, geometry_index=index,
        status="ok" if in_db == len(feats) else "FAILED")
    print(f"  inserted {in_db:,} documents; geometry index: {'ok' if index == 'ok' else 'failed (logged)'}")
    return problems


def main() -> int:
    db = mongo_db()
    print(f"Connected to MongoDB database {db.name}\n")
    db.ingest_log.drop()
    problems = load_311(db)
    problems += load_geojson(db, "raw_airbnb_neighbourhoods", "insideairbnb/*/neighbourhoods.geojson")
    problems += load_geojson(db, "raw_nyc_modzcta", "nyc_zip_boundaries/modzcta.geojson")
    st = db.command("dbStats")
    used = (st.get("dataSize", 0) + st.get("indexSize", 0)) / 1e6
    print(f"\nAtlas storage used by {db.name}: {used:,.0f} MB (data + indexes) of 512 MB")
    if problems:
        print("CRITICAL:")
        for p in problems:
            print("  -", p)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
