#!/usr/bin/env python3
"""Initial cleaning: MongoDB -> staging, critical checks, clean tables, quality log.

1. Flatten MongoDB documents into PostgreSQL staging tables with an aggregation pipeline
   (311 requests and the MODZCTA ZIP areas); everything stays text at this point.
2. CRITICAL checks on raw and staging. Any failure is written to audit.quality_log and the
   run stops with exit code 1 before the clean layer is touched.
3. Build the clean schema (sql/01_setup_clean.sql, sql/02_clean_tables.sql). Primary and foreign
   keys are added after each table is built, so a key violation also stops the run.
4. RECOVERABLE and INFO checks: count every value that was converted to NULL, every row that was
   removed or merged and every record kept but flagged, with the decision taken.
   Results go to audit.quality_log and data/reports/quality_log_<date>.md.

    python run_cleaning.py
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import sys
import time

from pipeline_config import ROOT, SQL_DIR, mongo_db, pg_connect

FIELDS_311 = ["unique_key", "created_date", "closed_date", "agency", "complaint_type", "descriptor",
              "location_type", "status", "resolution_description", "incident_zip", "incident_address",
              "city", "borough", "community_board", "bbl", "latitude", "longitude"]
LATEST = "(SELECT max(_snapshot_date) FROM raw.airbnb_listings)"
NYC_COUNTIES = "('New York County','Kings County','Queens County','Bronx County','Richmond County')"

# ---------------------------------------------------------------- checks
# (check id, dataset, severity, issue, SQL returning one number, how it is handled, optional example SQL)
CRITICAL = [
    ("C01", "All raw tables", "CRITICAL", "Raw table row count differs from its source file",
     """SELECT count(*) FROM (SELECT DISTINCT ON (target, source_file) status FROM audit.load_log
        ORDER BY target, source_file, loaded_at DESC) x WHERE status <> 'ok'""",
     "Stop. Reload with ingest_postgres.py; never clean a partial load."),
    ("C02", "Inside Airbnb listings", "CRITICAL", "Listing id missing or not numeric (primary key)",
     "SELECT count(*) FROM raw.airbnb_listings WHERE id IS NULL OR btrim(id) !~ '^\\d+$'",
     "Stop. Without an id a listing cannot be tracked across snapshots or joined."),
    ("C03", "Inside Airbnb listings", "CRITICAL", "Quarterly snapshot with fewer than 1,000 listings",
     "SELECT count(*) FROM (SELECT _snapshot_date FROM raw.airbnb_listings GROUP BY 1 HAVING count(*) < 1000) s",
     "Stop. A near-empty snapshot means a truncated download."),
    ("C04", "NYC OSE registrations", "CRITICAL", "No registration numbers found under the detected header",
     "SELECT CASE WHEN count(registration_number) = 0 THEN 1 ELSE 0 END FROM raw.ose_registrations",
     "Stop. The sheet layout changed; fix the header detection."),
    ("C05", "NYC 311 (MongoDB)", "CRITICAL", "Request without a numeric unique_key",
     "SELECT count(*) FROM staging.nyc311_requests WHERE unique_key IS NULL OR btrim(unique_key) !~ '^\\d+$'",
     "Stop. unique_key is the only identifier of a 311 request."),
    ("C06", "Zillow ZORI", "CRITICAL", "No NYC ZIP codes in the rent file",
     f"""SELECT CASE WHEN count(*) = 0 THEN 1 ELSE 0 END FROM raw.zillow_zori
         WHERE "State" = 'NY' AND "CountyName" IN {NYC_COUNTIES}""",
     "Stop. Wrong file or changed layout."),
]

CHECKS = [
    # Inside Airbnb listings
    ("L01", "Inside Airbnb listings", "RECOVERABLE", "Duplicate rows for the same listing in one snapshot",
     "SELECT (SELECT count(*) FROM raw.airbnb_listings) - (SELECT count(*) FROM clean.listing_snapshot)",
     "Kept the most recently scraped row per listing and snapshot."),
    ("L02", "Inside Airbnb listings", "RECOVERABLE", "Price blank",
     "SELECT count(*) FROM raw.airbnb_listings WHERE NULLIF(btrim(price), '') IS NULL",
     "Kept the listing; price_usd is NULL and it is left out of price comparisons."),
    ("L03", "Inside Airbnb listings", "RECOVERABLE", "Price present but not a valid amount, or $0",
     """SELECT count(*) FROM raw.airbnb_listings WHERE NULLIF(btrim(price), '') IS NOT NULL
        AND coalesce(clean.try_money(price), 0) <= 0""",
     "Text such as \"$1,200.00\" parsed to 1200.00; invalid or zero amounts set to NULL."),
    ("L04", "Inside Airbnb listings", "RECOVERABLE", "minimum_nights not a whole number",
     "SELECT count(*) FROM raw.airbnb_listings WHERE clean.try_int(minimum_nights) IS NULL",
     "minimum_nights and stay_type set to NULL; listing left out of the under-30 / 30+ split.",
     "SELECT string_agg(DISTINCT coalesce(minimum_nights, '(blank)'), ', ') FROM raw.airbnb_listings WHERE clean.try_int(minimum_nights) IS NULL"),
    ("L05", "Inside Airbnb listings", "INFO", "minimum_nights above 365",
     "SELECT count(*) FROM clean.listing_snapshot WHERE minimum_nights > 365",
     "Kept; hosts can set very long minimums. Flagged as outliers for analysis."),
    ("L06", "Inside Airbnb listings", "INFO", "License field blank",
     "SELECT count(*) FROM clean.listing_snapshot WHERE license_type = 'blank'",
     "Kept; license_type = 'blank', read as no registration shown on the listing."),
    ("L07", "Inside Airbnb listings", "INFO", "License field says Exempt",
     "SELECT count(*) FROM clean.listing_snapshot WHERE license_type = 'exempt'",
     "Kept; license_type = 'exempt' (for example hotels and 30+ night stays)."),
    ("L08", "Inside Airbnb listings", "RECOVERABLE", "License text that is neither an OSE number nor Exempt",
     "SELECT count(*) FROM clean.listing_snapshot WHERE license_type = 'other text'",
     "Kept as license_type = 'other text'; no registration number extracted.",
     "SELECT string_agg(v, ' | ') FROM (SELECT DISTINCT left(license_raw, 40) v FROM clean.listing_snapshot WHERE license_type = 'other text' LIMIT 5) x"),
    ("L09", "Inside Airbnb listings", "INFO", "Latest snapshot: OSE number on the listing is not in the OSE file",
     f"""SELECT count(*) FROM clean.listing_snapshot s WHERE s.snapshot_date = {LATEST}
         AND s.registration_number IS NOT NULL
         AND NOT EXISTS (SELECT 1 FROM clean.ose_registration o WHERE o.registration_number = s.registration_number)""",
     "Kept; flagged for the compliance analysis in Milestone 3."),
    ("L10", "Inside Airbnb listings", "RECOVERABLE", "Schema drift: snapshot without the 5 price_quote_* columns",
     """SELECT coalesce(sum(n), 0) FROM (SELECT _snapshot_date, count(*) n, count(price_quote_raw) c
        FROM raw.airbnb_listings GROUP BY 1) s WHERE c = 0""",
     "Raw table holds the union of all columns (NULL where a file lacks one); the clean layer does not use price_quote_*."),
    ("L11", "Inside Airbnb listings", "RECOVERABLE", "Neighbourhood name not in the neighbourhood list",
     "SELECT count(*) FROM clean.listing_snapshot WHERE neighbourhood_name IS NULL",
     "neighbourhood_name set to NULL; borough is still known."),
    ("L12", "Inside Airbnb listings", "INFO", "Coordinates outside the NYC bounding box",
     """SELECT count(*) FROM clean.listing_snapshot WHERE latitude IS NULL OR longitude IS NULL
        OR latitude NOT BETWEEN 40.47 AND 40.93 OR longitude NOT BETWEEN -74.27 AND -73.68""",
     "Checked every row; any found would be kept and flagged before the spatial join."),
    ("L13", "Inside Airbnb listings", "RECOVERABLE", "amenities value is not a JSON array",
     "SELECT count(*) FROM raw.airbnb_listings WHERE jsonb_typeof(clean.try_jsonb(amenities)) IS DISTINCT FROM 'array'",
     "Listing kept; it gets no rows in clean.listing_amenity."),
    ("L14", "Inside Airbnb listings", "INFO", "Distinct amenity names after flattening the JSON arrays",
     "SELECT count(*) FROM clean.amenity",
     "Flattened to clean.amenity and clean.listing_amenity; grouping brand variants is planned for Milestone 3."),
    # Calendar
    ("K01", "Inside Airbnb calendar", "RECOVERABLE", "Rows with unusable listing id or date, or a listing not in listings",
     "SELECT (SELECT count(*) FROM raw.airbnb_calendar) - (SELECT count(*) FROM clean.calendar_day)",
     "Removed from clean.calendar_day (raw keeps them)."),
    ("K02", "Inside Airbnb calendar", "RECOVERABLE", "available is not t or f",
     "SELECT count(*) FROM clean.calendar_day WHERE available IS NULL",
     "Kept with available = NULL."),
    ("K03", "Inside Airbnb calendar", "INFO", "Duplicate (listing, date) pairs",
     "SELECT count(*) - count(DISTINCT (listing_id, \"date\")) FROM raw.airbnb_calendar",
     "None allowed: the clean table's primary key (listing_id, calendar_date) enforces it."),
    ("K04", "Inside Airbnb calendar", "INFO", "Calendar file has no price column",
     "SELECT NULL::bigint",
     "Prices come from listing snapshots; the calendar is used for availability only."),
    # Reviews
    ("V01", "Inside Airbnb reviews", "RECOVERABLE", "Blank review comment",
     "SELECT count(*) FROM clean.review WHERE comments IS NULL",
     "Kept; comments = NULL. The review still counts as activity."),
    ("V02", "Inside Airbnb reviews", "RECOVERABLE", "Duplicate review id or review of an unknown listing",
     "SELECT (SELECT count(*) FROM raw.airbnb_reviews) - (SELECT count(*) FROM clean.review)",
     "Removed from clean.review (raw keeps them)."),
    ("V04", "Inside Airbnb reviews", "INFO", "Review text is only a placeholder such as N/A, None or Nil",
     "SELECT count(*) FROM clean.review WHERE lower(btrim(comments)) IN ('na', 'n/a', 'nan', 'null', 'none', 'nil', '#n/a')",
     "Kept as written: they are real reviews. COPY keeps the text; a default pandas read turns N/A, NA, n/a and None into missing values."),
    ("V03", "Inside Airbnb reviews", "INFO", "Review dated after the snapshot it came from",
     f"SELECT count(*) FROM clean.review WHERE review_date > {LATEST}",
     "Kept; flagged."),
    # OSE
    ("O01", "NYC OSE registrations", "RECOVERABLE", "Row holds only a listing reference (no registration number)",
     "SELECT count(*) FROM raw.ose_registrations WHERE NULLIF(btrim(registration_number), '') IS NULL",
     "Assigned to the registration in the row above (forward fill by sheet order); marked inherited_from_row_above."),
    ("O02", "NYC OSE registrations", "INFO", "Registration that names no listing",
     """SELECT count(*) FROM clean.ose_registration r WHERE NOT EXISTS
        (SELECT 1 FROM clean.registered_listing l WHERE l.registration_number = r.registration_number)""",
     "Kept in clean.ose_registration; it has no row in clean.registered_listing."),
    ("O03", "NYC OSE registrations", "RECOVERABLE", "Missing or malformed ZIP on a registration",
     "SELECT count(*) FROM clean.ose_registration WHERE zip_code IS NULL",
     "zip_code = NULL; the registration still counts at borough level."),
    ("O04", "NYC OSE registrations", "RECOVERABLE", "Listing reference is not a listing number or room URL",
     "SELECT count(*) FROM clean.registered_listing WHERE listing_ref_raw IS NOT NULL AND listing_ref_id IS NULL",
     "listing_ref_id = NULL; this listing cannot be matched to Inside Airbnb.",
     "SELECT string_agg(v, ' | ') FROM (SELECT DISTINCT left(listing_ref_raw, 40) v FROM clean.registered_listing WHERE listing_ref_raw IS NOT NULL AND listing_ref_id IS NULL LIMIT 5) x"),
    ("O05", "NYC OSE registrations", "INFO", "Registration not in Registered status (Expired, Terminated, Revoked)",
     "SELECT count(*) FROM clean.ose_registration WHERE strr_status IS DISTINCT FROM 'Registered'",
     "Kept with its status; questions 1 and 2 count Registered only."),
    ("O06", "NYC OSE registrations", "RECOVERABLE", "Expiration date unreadable",
     """SELECT count(*) FROM raw.ose_registrations WHERE NULLIF(btrim(registration_expiration_date), '') IS NOT NULL
        AND clean.try_date(registration_expiration_date) IS NULL""",
     "expiration_date = NULL."),
    ("O07", "NYC OSE registrations", "INFO", "Named listing found in Inside Airbnb (any snapshot)",
     "SELECT count(*) FROM clean.registered_listing WHERE in_inside_airbnb",
     "Basis for matching registrations to listings in Milestone 3."),
    ("O08", "NYC OSE registrations", "RECOVERABLE", "Borough written in capitals (MANHATTAN)",
     "SELECT count(*) FROM raw.ose_registrations WHERE borough IS NOT NULL AND borough = upper(borough)",
     "Mapped to the shared borough code (MN, BK, QN, BX, SI)."),
    # 311
    ("S02", "NYC 311 (MongoDB)", "RECOVERABLE", "Missing or malformed incident ZIP",
     "SELECT count(*) FROM clean.service_request WHERE incident_zip IS NULL",
     "incident_zip = NULL; the request can still be placed by coordinates."),
    ("S03", "NYC 311 (MongoDB)", "RECOVERABLE", "Incident ZIP not in the NYC ZIP areas",
     """SELECT count(*) FROM clean.service_request s WHERE incident_zip IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM clean.zip_code z WHERE z.zip_code = s.incident_zip)""",
     "Kept; flagged. Left out of ZIP-level rates.",
     """SELECT string_agg(z, ', ') FROM (SELECT DISTINCT incident_zip z FROM clean.service_request s WHERE incident_zip IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM clean.zip_code c WHERE c.zip_code = s.incident_zip) LIMIT 8) x"""),
    ("S04", "NYC 311 (MongoDB)", "RECOVERABLE", "No coordinates",
     "SELECT count(*) FROM clean.service_request WHERE latitude IS NULL OR longitude IS NULL",
     "Kept; counted by ZIP but cannot be placed in a neighbourhood polygon."),
    ("S05", "NYC 311 (MongoDB)", "RECOVERABLE", "Borough 'Unspecified' or missing",
     "SELECT count(*) FROM clean.service_request WHERE borough_code IS NULL",
     "borough_code = NULL."),
    ("S06", "NYC 311 (MongoDB)", "RECOVERABLE", "Closed before it was created",
     "SELECT count(*) FROM clean.service_request WHERE closed_at < created_at",
     "Kept; excluded from any response-time measure."),
    ("S07", "NYC 311 (MongoDB)", "RECOVERABLE", "Duplicate unique_key",
     "SELECT (SELECT count(*) FROM staging.nyc311_requests) - (SELECT count(*) FROM clean.service_request)",
     "Kept one row per unique_key."),
    ("S08", "NYC 311 (MongoDB)", "INFO", "Distinct field counts across documents (semi-structure)",
     "SELECT count(DISTINCT source_field_count) FROM clean.service_request",
     "Stored as documents in MongoDB; flattened to fixed columns with NULL for absent fields."),
    # Zillow
    ("Z01", "Zillow ZORI", "RECOVERABLE", "NYC ZIP-months without a rent value",
     f"""SELECT (SELECT count(*) FROM raw.zillow_zori WHERE "State" = 'NY' AND "CountyName" IN {NYC_COUNTIES})
          * (SELECT count(*) FROM information_schema.columns WHERE table_schema = 'raw' AND table_name = 'zillow_zori'
             AND column_name ~ '^\\d{{4}}-\\d{{2}}-\\d{{2}}$')
          - (SELECT count(*) FROM clean.rent_index)""",
     "Left out of the long table; Zillow publishes a ZIP only once it has enough listings."),
    ("Z02", "Zillow ZORI", "RECOVERABLE", "ZORI ZIP not in the NYC ZIP areas",
     "SELECT count(DISTINCT zip_code) FROM clean.rent_index WHERE NOT in_modzcta",
     "Kept; flagged, and left out of ZIP-level joins.",
     "SELECT string_agg(DISTINCT zip_code, ', ') FROM clean.rent_index WHERE NOT in_modzcta"),
    ("Z03", "Zillow ZORI", "INFO", "Wide file: one column per month",
     "SELECT count(*) FROM clean.rent_index",
     "Reshaped to one row per ZIP and month (rows shown) for joins and trends."),
    # ZIP areas
    ("M01", "NYC MODZCTA (MongoDB)", "INFO", "ZIP codes listed inside the ZIP areas",
     "SELECT count(*) FROM clean.zip_code",
     "Split the comma-separated zcta list into clean.zip_code, the bridge every ZIP join uses."),
    ("M02", "NYC MODZCTA (MongoDB)", "RECOVERABLE", "ZIP listed in more than one ZIP area",
     """SELECT count(*) - count(DISTINCT btrim(z)) FROM staging.nyc_modzcta m
        CROSS JOIN LATERAL unnest(string_to_array(m.zcta, ',')) z WHERE btrim(z) <> ''""",
     "Assigned to the lowest-numbered area."),
]


SPIKE_TOLERANCE = 5e-6   # degrees, about half a metre


def _same_point(a, b) -> bool:
    return abs(a[0] - b[0]) <= SPIKE_TOLERANCE and abs(a[1] - b[1]) <= SPIKE_TOLERANCE


def remove_spikes(ring: list) -> tuple[list, int]:
    """Drop A-B-A spikes: the ring goes out to B and comes back to (almost exactly) A.

    MongoDB's 2dsphere index rejects them as duplicate vertices (exact return) or as
    crossing edges (return within a few centimetres, e.g. College Point).
    """
    pts, removed, changed = list(ring), 0, True
    while changed:
        changed = False
        for i in range(len(pts) - 2):
            if _same_point(pts[i], pts[i + 2]):
                del pts[i + 1:i + 3]
                removed += 1
                changed = True
                break
    if pts and pts[0] != pts[-1]:
        pts.append(pts[0])
    return pts, removed


def repair_neighbourhoods(db) -> dict:
    """Copy raw neighbourhood polygons into clean_airbnb_neighbourhoods with spikes removed, then index them."""
    from pymongo import GEOSPHERE
    fixed, names = 0, []
    docs = []
    for d in db.raw_airbnb_neighbourhoods.find({}, {"_id": 0}):
        g = d.get("geometry") or {}
        polys = g.get("coordinates", []) if g.get("type") == "MultiPolygon" else [g.get("coordinates", [])]
        n = 0
        new_polys = []
        for poly in polys:
            rings = []
            for ring in poly:
                r, k = remove_spikes(ring)
                rings.append(r)
                n += k
            new_polys.append(rings)
        if n:
            fixed += 1
            names.append(d["properties"].get("neighbourhood"))
            g = {"type": g["type"], "coordinates": new_polys if g["type"] == "MultiPolygon" else new_polys[0]}
        docs.append({**d, "geometry": g, "spikes_removed": n})
    coll = db.clean_airbnb_neighbourhoods
    coll.drop()
    coll.insert_many(docs)
    try:
        coll.create_index([("geometry", GEOSPHERE)], name="geometry_2dsphere")
        index = "ok"
    except Exception as e:
        index = f"failed: {str(e)[-200:]}"
    print(f"  clean_airbnb_neighbourhoods: {len(docs)} polygons, spikes removed from {fixed}; 2dsphere index {index}")
    return {"fixed": fixed, "names": names, "index": index}


def flatten_mongo(conn) -> dict:
    """Aggregation pipelines in MongoDB, results copied into staging tables (all text)."""
    db = mongo_db()
    info = {d["collection"]: d for d in db.ingest_log.find({}, {"_id": 0})}
    repair = repair_neighbourhoods(db)
    specs = {
        "nyc311_requests": ("raw_nyc311_requests", FIELDS_311 + ["field_count"], [
            {"$project": {"_id": 0, **{f: 1 for f in FIELDS_311},
                          "field_count": {"$subtract": [{"$size": {"$objectToArray": "$$ROOT"}}, 1]}}}]),
        "nyc_modzcta": ("raw_nyc_modzcta", ["modzcta", "label", "zcta", "pop_est", "geometry_type"], [
            {"$project": {"_id": 0, "modzcta": "$properties.modzcta", "label": "$properties.label",
                          "zcta": "$properties.zcta", "pop_est": "$properties.pop_est",
                          "geometry_type": "$geometry.type"}}]),
        "airbnb_neighbourhood_features": ("raw_airbnb_neighbourhoods",
                                          ["neighbourhood", "neighbourhood_group", "geometry_type"], [
            {"$project": {"_id": 0, "neighbourhood": "$properties.neighbourhood",
                          "neighbourhood_group": "$properties.neighbourhood_group",
                          "geometry_type": "$geometry.type"}}]),
    }
    counts = {}
    with conn.cursor() as cur:
        for table, (coll, cols, pipeline) in specs.items():
            t = time.time()
            n_mongo = db[coll].count_documents({})
            buf = io.StringIO()
            w = csv.writer(buf, lineterminator="\n")
            w.writerow(cols)
            n = 0
            for d in db[coll].aggregate(pipeline, allowDiskUse=True):
                w.writerow(["" if d.get(c) is None else str(d.get(c)) for c in cols])
                n += 1
            cur.execute(f"DROP TABLE IF EXISTS staging.{table}")
            cur.execute(f"CREATE TABLE staging.{table} ({', '.join(c + ' text' for c in cols)})")
            buf.seek(0)
            cur.copy_expert(f"COPY staging.{table} FROM STDIN WITH (FORMAT csv, HEADER true)", buf)
            cur.execute(f"SELECT count(*) FROM staging.{table}")
            n_pg = cur.fetchone()[0]
            counts[table] = (n_mongo, n_pg)
            print(f"  staging.{table}: {n_pg:,} rows from MongoDB {coll} ({n_mongo:,} documents, {time.time() - t:,.0f} s)")
    conn.commit()
    return {"counts": counts, "ingest": info, "repair": repair}


def log_rows(cur, run_id, rows):
    for r in rows:
        cur.execute("""INSERT INTO audit.quality_log (run_id, check_id, dataset, severity, issue, rows_affected,
                       example, handling) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""", (run_id, *r))


def run_check(cur, check):
    cid, ds, sev, issue, q, handling, *ex = check
    cur.execute(q)
    n = cur.fetchone()[0]
    example = None
    if ex and n:
        cur.execute(ex[0])
        example = cur.fetchone()[0]
    return (cid, ds, sev, issue, n, example, handling)


def write_report(rows, run_id):
    out = ROOT / "data" / "reports" / f"quality_log_{dt.date.today().isoformat()}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# Data quality log, run {run_id}", "",
             "| Check | Dataset | Severity | Issue | Rows | Example | Handling |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for cid, ds, sev, issue, n, ex, h in rows:
        num = "" if n is None else f"{n:,}"
        lines.append(f"| {cid} | {ds} | {sev} | {issue} | {num} | {(ex or '').replace('|', '/')} | {h} |")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def main() -> int:
    t0 = time.time()
    run_id = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = pg_connect()
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS audit.quality_log (
        log_id bigserial PRIMARY KEY, run_id text NOT NULL, check_id text NOT NULL, dataset text NOT NULL,
        severity text NOT NULL CHECK (severity IN ('CRITICAL', 'RECOVERABLE', 'INFO')), issue text NOT NULL,
        rows_affected bigint, example text, handling text NOT NULL, checked_at timestamptz NOT NULL DEFAULT now())""")
    conn.commit()

    print("1. Flattening MongoDB documents into staging tables")
    mongo = flatten_mongo(conn)

    print("2. Critical checks")
    cur.execute((SQL_DIR / "01_setup_clean.sql").read_text(encoding="utf-8"))
    conn.commit()
    rows = []
    missing = [t for t in ["raw.airbnb_listings", "raw.airbnb_calendar", "raw.airbnb_reviews",
                           "raw.airbnb_neighbourhoods", "raw.ose_registrations", "raw.zillow_zori"]
               if (cur.execute("SELECT to_regclass(%s)", (t,)) or cur.fetchone()[0]) is None]
    rows.append(("C00", "All raw tables", "CRITICAL", "Expected raw table missing", len(missing),
                 ", ".join(missing) or None, "Stop. Run ingest_postgres.py first."))
    if not missing:
        rows += [run_check(cur, c) for c in CRITICAL]
    n_mongo, n_pg = mongo["counts"]["nyc311_requests"]
    rows.append(("C07", "NYC 311 (MongoDB)", "CRITICAL", "Staging rows differ from MongoDB documents",
                 abs(n_mongo - n_pg), None, "Stop. Rerun the flatten step."))
    failed = [r for r in rows if r[4]]
    if failed:
        log_rows(cur, run_id, rows)
        conn.commit()
        print("CRITICAL checks failed; the clean layer was not built:")
        for r in failed:
            print(f"  {r[0]} {r[3]}: {r[4]:,} {('(' + r[5] + ')') if r[5] else ''}")
        return 1
    print(f"   all {len(rows)} passed")

    print("3. Building the clean schema (this takes a few minutes on the 10.9M-row calendar)")
    t = time.time()
    try:
        cur.execute((SQL_DIR / "02_clean_tables.sql").read_text(encoding="utf-8"))
        conn.commit()
    except Exception as e:
        conn.rollback()
        rows.append(("C08", "Clean layer", "CRITICAL", "Building the clean tables failed (key or type violation)",
                     1, str(e).splitlines()[0][:300], "Stop. Fix the rule or the data, then rerun."))
        log_rows(cur, run_id, rows)
        conn.commit()
        print("CRITICAL:", str(e).splitlines()[0])
        return 1
    print(f"   done in {(time.time() - t) / 60:,.1f} min")

    print("4. Recoverable and info checks")
    nyc = mongo["ingest"].get("raw_nyc311_requests", {})
    rows.append(("S01", "NYC 311 (MongoDB)", "INFO", "Noise complaints outside the MongoDB window (Atlas 512 MB limit)",
                 (nyc.get("records_in_file") or 0) - (nyc.get("documents_loaded") or 0), None,
                 "Not loaded into MongoDB; kept unchanged in the raw 311 file. All short-term rental complaints are loaded."))
    idx = mongo["ingest"].get("raw_nyc_modzcta", {}).get("geometry_index", "unknown")
    rows.append(("M03", "NYC MODZCTA (MongoDB)", "INFO" if idx == "ok" else "RECOVERABLE",
                 "ZIP polygons accepted by the 2dsphere index", 0 if idx == "ok" else 1, None if idx == "ok" else idx[:200],
                 "Index built on raw_nyc_modzcta; ready for point-in-polygon joins."))
    rep = mongo["repair"]
    rows.append(("N01", "Inside Airbnb neighbourhoods (MongoDB)", "RECOVERABLE",
                 "Polygon ring repeats a vertex two steps later (spike); the 2dsphere index rejects it",
                 rep["fixed"], ", ".join(rep["names"]) or None,
                 f"raw_airbnb_neighbourhoods kept as published; clean_airbnb_neighbourhoods drops each spike, "
                 f"and its 2dsphere index {'builds' if rep['index'] == 'ok' else 'still fails: ' + rep['index']}."))
    for c in CHECKS:
        rows.append(run_check(cur, c))
    log_rows(cur, run_id, rows)
    conn.commit()

    cur.execute("""SELECT table_name, (xpath('/row/n/text()', query_to_xml('SELECT count(*) AS n FROM clean.' || table_name,
                   false, true, '')))[1]::text::bigint FROM information_schema.tables WHERE table_schema = 'clean' ORDER BY 1""")
    print("\nClean tables:")
    for name, n in cur.fetchall():
        print(f"  clean.{name:<22} {n:>12,} rows")
    print("\nQuality log:")
    for cid, ds, sev, issue, n, ex, h in rows:
        print(f"  {cid} {sev:<11} {'' if n is None else f'{n:>10,}'}  {ds}: {issue}")
    out = write_report(rows, run_id)
    print(f"\nWritten to audit.quality_log and {out.relative_to(ROOT)} in {(time.time() - t0) / 60:,.1f} min")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
