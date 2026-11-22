#!/usr/bin/env python3
"""Check every raw file and write a data quality profile for Milestone 2.

1. Integrity: each file in data/raw/manifest.csv still exists, with the same
   size and SHA-256 as when it was downloaded (the raw layer must never change).
2. Structure: each file opens and has the columns the pipeline relies on.
3. Profile: row counts, value patterns and quality issues worth logging.

Writes data/reports/data_profile_<date>.md. Exits with code 1 if any CRITICAL
issue is found, so problems fail loudly instead of slipping into the pipeline
(course requirement 14).

    python verify_data.py              full check
    python verify_data.py --skip-hash  faster, skips re-hashing large files
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
REPORTS = ROOT / "data" / "reports"
MANIFEST = RAW / "manifest.csv"

LISTING_COLS = ["id", "host_id", "latitude", "longitude", "room_type", "price", "minimum_nights",
                "number_of_reviews", "last_review", "availability_365", "license",
                "calculated_host_listings_count", "neighbourhood_cleansed",
                "neighbourhood_group_cleansed", "amenities"]
CALENDAR_COLS = ["listing_id", "date", "available", "minimum_nights"]
REVIEW_COLS = ["listing_id", "id", "date", "comments"]
OSE_COLS = ["Registration Number", "STRR Status", "Street Address", "Unit Number", "Borough",
            "Zip", "BIN", "Booking Service", "Listing URL or Listing Number"]
NYC_COUNTIES = {"New York County", "Kings County", "Queens County", "Bronx County", "Richmond County"}
NYC_BBOX = (40.47, 40.93, -74.27, -73.68)  # lat min, lat max, lon min, lon max
ZIP_RE = re.compile(r"^\d{5}$")

issues: list[tuple[str, str, str]] = []   # (severity, dataset, message)
report: list[str] = []


def flag(severity: str, dataset: str, msg: str):
    issues.append((severity, dataset, msg))


def pct(n: int, d: int) -> str:
    return f"{(100 * n / d):.1f}%" if d else "n/a"


def blank(s: pd.Series) -> pd.Series:
    return s.fillna("").astype(str).str.strip() == ""


def zip5(v) -> str:
    """Normalize a ZIP value read from Excel or JSON ('10001', 10001, '10001.0', '10001-1234')."""
    s = str(v).strip() if v is not None else ""
    if s.endswith(".0"):
        s = s[:-2]
    return s.split("-")[0]


# --------------------------------------------------------------- integrity
def check_manifest(skip_hash: bool):
    report.append("## 1. Integrity against the download manifest\n")
    if not MANIFEST.exists():
        flag("CRITICAL", "manifest", "data/raw/manifest.csv not found; run download_data.py first")
        return
    latest: dict[str, dict] = {}
    with open(MANIFEST, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            latest[row["file"]] = row
    report.append("| File | Source | Downloaded (UTC) | MB | Status |\n| --- | --- | --- | --- | --- |")
    for name, row in sorted(latest.items()):
        p = RAW / name
        status = "ok"
        if not p.exists():
            status = "MISSING"
            flag("CRITICAL", name, "listed in manifest but missing on disk")
        elif p.stat().st_size != int(row["bytes"]):
            status = "SIZE CHANGED"
            flag("CRITICAL", name, "file size differs from the manifest; the raw file was modified")
        elif not skip_hash:
            h = hashlib.sha256()
            with open(p, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            if h.hexdigest() != row["sha256"]:
                status = "HASH CHANGED"
                flag("CRITICAL", name, "SHA-256 differs from the manifest; the raw file was modified")
        report.append(f"| `{name}` | {row['source']} | {row['downloaded_at_utc']} | "
                      f"{int(row['bytes']) / 1e6:,.1f} | {status} |")
    on_disk = {p.relative_to(RAW).as_posix() for p in RAW.rglob("*")
               if p.is_file() and p.name != "manifest.csv" and "_provenance" not in p.parts
               and not p.name.endswith(".part")}
    for extra in sorted(on_disk - set(latest)):
        flag("WARN", extra, "file is not in the manifest; if you downloaded it by hand, run "
                            "download_data.py --register FILE URL")
    report.append("")


# ------------------------------------------------------------ Inside Airbnb
def profile_listings(path: Path, snapshot: str) -> dict:
    df = pd.read_csv(path, compression="gzip", dtype=str, keep_default_na=False, na_values=[""],
                     low_memory=False)
    ds = f"listings {snapshot}"
    missing = [c for c in LISTING_COLS if c not in df.columns]
    if missing:
        flag("CRITICAL", ds, f"missing expected columns: {', '.join(missing)}")
    n = len(df)
    out = {"snapshot": snapshot, "rows": n, "cols": df.shape[1]}
    if "id" in df:
        dups = int(df["id"].duplicated().sum())
        out["dup_ids"] = dups
        if dups:
            flag("WARN", ds, f"{dups} duplicate listing ids")
    if "minimum_nights" in df:
        mn = pd.to_numeric(df["minimum_nights"], errors="coerce")
        out["short_stay"] = int((mn < 30).sum())
        out["mid_term"] = int((mn >= 30).sum())
        bad = int(mn.isna().sum())
        if bad:
            flag("WARN", ds, f"{bad} rows with non-numeric minimum_nights")
    if "license" in df:
        lic = df["license"].fillna("").astype(str).str.strip()
        kinds = Counter()
        for v in lic:
            if not v:
                kinds["blank"] += 1
            elif re.match(r"^OSE-STRREG-\d+", v, re.IGNORECASE):
                kinds["OSE registration number"] += 1
            elif "exempt" in v.lower():
                kinds["exempt"] += 1
            else:
                kinds["other text"] += 1
        out["license"] = dict(kinds)
        others = lic[(lic != "") & ~lic.str.match(r"(?i)^OSE-STRREG-\d+") & ~lic.str.contains("(?i)exempt")]
        out["license_other_examples"] = others.value_counts().head(5).to_dict()
    if "price" in df:
        raw_price = df["price"].fillna("").astype(str).str.strip()
        num = pd.to_numeric(raw_price.str.replace(r"[$,]", "", regex=True), errors="coerce")
        out["price_blank"] = int((raw_price == "").sum())
        out["price_unparseable"] = int(((raw_price != "") & num.isna()).sum())
        out["price_zero"] = int((num == 0).sum())
        if out["price_unparseable"]:
            flag("WARN", ds, f"{out['price_unparseable']} prices that do not parse as numbers")
    if {"latitude", "longitude"} <= set(df.columns):
        lat = pd.to_numeric(df["latitude"], errors="coerce")
        lon = pd.to_numeric(df["longitude"], errors="coerce")
        outside = ~(lat.between(NYC_BBOX[0], NYC_BBOX[1]) & lon.between(NYC_BBOX[2], NYC_BBOX[3]))
        out["outside_nyc"] = int(outside.sum())
        if out["outside_nyc"]:
            flag("WARN", ds, f"{out['outside_nyc']} listings with coordinates outside the NYC bounding box")
    if "last_review" in df:
        lr = pd.to_datetime(df["last_review"], errors="coerce")
        cutoff = pd.Timestamp(snapshot) - pd.DateOffset(months=12)
        out["reviewed_last_12m"] = int((lr >= cutoff).sum())
    if "amenities" in df:
        sample = df["amenities"].dropna().head(200)
        ok = 0
        for v in sample:
            try:
                ok += isinstance(json.loads(v), list)
            except (TypeError, ValueError):
                pass
        out["amenities_json_share"] = pct(ok, len(sample))
    return out


def profile_calendar(path: Path):
    rows, listings, dmin, dmax, avail = 0, set(), None, None, Counter()
    cols = pd.read_csv(path, compression="gzip", nrows=0).columns.tolist()
    missing = [c for c in CALENDAR_COLS if c not in cols]
    if missing:
        flag("CRITICAL", "calendar", f"missing expected columns: {', '.join(missing)}")
        return None
    for chunk in pd.read_csv(path, compression="gzip", usecols=CALENDAR_COLS, dtype=str, chunksize=1_000_000):
        rows += len(chunk)
        listings.update(chunk["listing_id"].unique())
        d = chunk["date"].dropna()
        if len(d):
            dmin = min(dmin or d.min(), d.min())
            dmax = max(dmax or d.max(), d.max())
        avail.update(chunk["available"].fillna("<blank>").value_counts().to_dict())
    return {"rows": rows, "listings": len(listings), "dmin": dmin, "dmax": dmax, "available": dict(avail),
            "columns": cols}


def profile_reviews(path: Path):
    cols = pd.read_csv(path, compression="gzip", nrows=0).columns.tolist()
    missing = [c for c in REVIEW_COLS if c not in cols]
    if missing:
        flag("CRITICAL", "reviews", f"missing expected columns: {', '.join(missing)}")
        return None
    rows, blank_comments, listings, ids, dup, dmin, dmax = 0, 0, set(), set(), 0, None, None
    for chunk in pd.read_csv(path, compression="gzip", usecols=REVIEW_COLS, dtype=str, chunksize=250_000):
        rows += len(chunk)
        blank_comments += int(blank(chunk["comments"]).sum())
        listings.update(chunk["listing_id"].unique())
        for i in chunk["id"]:
            if i in ids:
                dup += 1
            else:
                ids.add(i)
        d = chunk["date"].dropna()
        if len(d):
            dmin = min(dmin or d.min(), d.min())
            dmax = max(dmax or d.max(), d.max())
    if dup:
        flag("WARN", "reviews", f"{dup} duplicate review ids")
    return {"rows": rows, "listings": len(listings), "blank_comments": blank_comments,
            "dmin": dmin, "dmax": dmax, "columns": cols}


def profile_geojson(path: Path, name: str, min_features: int) -> dict | None:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        flag("CRITICAL", name, f"not valid JSON: {e}")
        return None
    feats = obj.get("features", [])
    if len(feats) < min_features:
        flag("CRITICAL", name, f"only {len(feats)} features")
    keys = Counter(k for f in feats for k in (f.get("properties") or {}))
    geoms = Counter((f.get("geometry") or {}).get("type", "<none>") for f in feats)
    nogeom = geoms.get("<none>", 0)
    if nogeom:
        flag("WARN", name, f"{nogeom} features without geometry")
    return {"features": len(feats), "property_keys": dict(keys), "geometry_types": dict(geoms)}


def section_airbnb():
    report.append("## 2. Inside Airbnb\n")
    base = RAW / "insideairbnb"
    snaps = sorted([p.name for p in base.glob("*") if p.is_dir()], reverse=True) if base.exists() else []
    if not snaps:
        flag("CRITICAL", "insideairbnb", "no snapshots found in data/raw/insideairbnb")
        return
    stats = []
    for s in snaps:
        f = base / s / "listings.csv.gz"
        if f.exists():
            print(f"  listings {s} ...")
            stats.append(profile_listings(f, s))
        else:
            flag("WARN", "insideairbnb", f"snapshot {s} has no listings.csv.gz")
    if stats:
        report.append("**Listings by snapshot** (minimum stay under 30 nights = short stay, "
                      "covered by Local Law 18)\n")
        report.append("| Snapshot | Listings | Columns | Short stay | 30+ nights | Reviewed in last 12 months "
                      "| License blank | License = OSE number | Price unparseable | Outside NYC box |")
        report.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for o in stats:
            lic = o.get("license", {})
            report.append(
                f"| {o['snapshot']} | {o['rows']:,} | {o['cols']} | {o.get('short_stay', 0):,} | "
                f"{o.get('mid_term', 0):,} | {o.get('reviewed_last_12m', 0):,} | "
                f"{pct(lic.get('blank', 0), o['rows'])} | {pct(lic.get('OSE registration number', 0), o['rows'])} | "
                f"{o.get('price_unparseable', 0):,} | {o.get('outside_nyc', 0):,} |")
        latest = stats[0]
        report.append(f"\nLicense field patterns in {latest['snapshot']}: {latest.get('license')}. "
                      f"Most common other values: {latest.get('license_other_examples')}.")
        report.append(f"Amenities stored as a JSON array in {latest.get('amenities_json_share')} of sampled rows "
                      "(semi-structured column to flatten into a bridge table).\n")
        cols_by_snapshot = {o["snapshot"]: o["cols"] for o in stats}
        if len(set(cols_by_snapshot.values())) > 1:
            flag("WARN", "insideairbnb", f"column count changes across snapshots {cols_by_snapshot}; "
                                         "check for schema drift before loading")
    latest_dir = base / snaps[0]
    cal = latest_dir / "calendar.csv.gz"
    if cal.exists():
        print("  calendar (large, chunked) ...")
        c = profile_calendar(cal)
        if c:
            report.append(f"**Calendar {snaps[0]}:** {c['rows']:,} rows, {c['listings']:,} listings, dates "
                          f"{c['dmin']} to {c['dmax']}, available values {c['available']}.\n")
    else:
        flag("WARN", "insideairbnb", f"no calendar.csv.gz in latest snapshot {snaps[0]}")
    rev = latest_dir / "reviews.csv.gz"
    if rev.exists():
        print("  reviews (large, chunked) ...")
        r = profile_reviews(rev)
        if r:
            report.append(f"**Reviews {snaps[0]}:** {r['rows']:,} reviews of {r['listings']:,} listings, "
                          f"{r['dmin']} to {r['dmax']}, {r['blank_comments']:,} blank comments.\n")
    else:
        flag("WARN", "insideairbnb", f"no reviews.csv.gz in latest snapshot {snaps[0]}")
    geo = latest_dir / "neighbourhoods.geojson"
    if geo.exists():
        g = profile_geojson(geo, "neighbourhoods.geojson", 50)
        if g:
            report.append(f"**Neighbourhoods GeoJSON:** {g['features']} features, geometry {g['geometry_types']}, "
                          f"properties {list(g['property_keys'])}.\n")
    else:
        flag("WARN", "insideairbnb", "no neighbourhoods.geojson in latest snapshot")


# --------------------------------------------------------------------- OSE
def section_ose():
    report.append("## 3. NYC OSE short-term rental registrations\n")
    files = sorted((RAW / "ose_registrations").glob("*.xlsx"))
    if not files:
        flag("CRITICAL", "ose", "no .xlsx file in data/raw/ose_registrations")
        return
    path = files[-1]
    probe = pd.read_excel(path, header=None, nrows=20, dtype=str)
    header_row = None
    for i, row in probe.iterrows():
        if any(str(v).strip().lower() == "registration number" for v in row.values):
            header_row = i
            break
    if header_row is None:
        flag("CRITICAL", "ose", "could not find a 'Registration Number' header in the first 20 rows")
        return
    df = pd.read_excel(path, header=header_row, dtype=str)
    df.columns = [re.sub(r"\s+", " ", str(c)).strip() for c in df.columns]
    lower = {c.lower(): c for c in df.columns}
    missing = [c for c in OSE_COLS if c.lower() not in lower]
    if missing:
        flag("CRITICAL", "ose", f"missing expected columns: {', '.join(missing)}")
    col = lambda name: df[lower[name.lower()]] if name.lower() in lower else pd.Series(dtype=str)  # noqa: E731
    n = len(df)
    report.append(f"File `{path.name}`: {n:,} rows, header found on spreadsheet row {header_row + 1}, "
                  f"columns {list(df.columns)}.\n")
    reg = col("Registration Number").fillna("").astype(str).str.strip()
    dups = int(reg[reg != ""].duplicated().sum())
    if dups:
        flag("INFO", "ose", f"{dups} repeated registration numbers (a registration can cover several listings)")
    cont = int((reg == "").sum())
    if cont:
        flag("INFO", "ose", f"{cont} rows have only a listing reference: extra listings of the registration "
                            "in the row above. Forward-fill the registration columns in the processed layer.")
    zips = col("Zip").map(zip5)[reg != ""]
    bad_zip = int((~zips.str.match(ZIP_RE)).sum())
    if bad_zip:
        flag("WARN", "ose", f"{bad_zip} registrations with a missing or malformed ZIP code")
    report.append(f"Status counts: {col('STRR Status').value_counts(dropna=False).to_dict()}\n")
    report.append(f"Booking services: {col('Booking Service').value_counts(dropna=False).head(10).to_dict()}\n")
    ref = col("Listing URL or Listing Number").fillna("").astype(str).str.strip()
    airbnb_id = ref.str.extract(r"airbnb\.[a-z.]+/rooms/(?:plus/)?(\d+)", flags=re.IGNORECASE)[0]
    numeric = ref.str.fullmatch(r"\d+")
    report.append(f"Listing reference: {int(airbnb_id.notna().sum()):,} Airbnb room URLs, "
                  f"{int(numeric.sum()):,} bare numbers, {int((ref == '').sum()):,} blank, "
                  f"{int(((ref != '') & airbnb_id.isna() & ~numeric).sum()):,} other. "
                  "Airbnb room ids are the join key to Inside Airbnb `id`.\n")


# --------------------------------------------------------------------- 311
def section_311():
    report.append("## 4. NYC 311 service requests (JSON)\n")
    files = sorted((RAW / "nyc311").glob("service_requests_*.ndjson"))
    if not files:
        flag("CRITICAL", "nyc311", "no service_requests_*.ndjson in data/raw/nyc311")
        return
    path = files[-1]
    n, bad_json, types, keysets, nfields = 0, 0, Counter(), Counter(), Counter()
    zip_missing, zip_bad, no_coords, dup = 0, 0, 0, 0
    seen: set[str] = set()
    dmin = dmax = None
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                bad_json += 1
                continue
            n += 1
            types[(r.get("complaint_type"), r.get("descriptor"))] += 1
            keysets[frozenset(r)] += 1
            nfields[len(r)] += 1
            z = r.get("incident_zip")
            if not z:
                zip_missing += 1
            elif not ZIP_RE.match(zip5(z)):
                zip_bad += 1
            if not r.get("latitude") or not r.get("longitude"):
                no_coords += 1
            k = r.get("unique_key")
            if k in seen:
                dup += 1
            else:
                seen.add(k)
            c = r.get("created_date")
            if c:
                dmin = c if dmin is None or c < dmin else dmin
                dmax = c if dmax is None or c > dmax else dmax
    if bad_json:
        flag("CRITICAL", "nyc311", f"{bad_json} lines are not valid JSON")
    if dup:
        flag("WARN", "nyc311", f"{dup} duplicate unique_key values")
    if zip_missing + zip_bad:
        flag("WARN", "nyc311", f"{zip_missing:,} records without incident_zip and {zip_bad:,} malformed ZIPs")
    if no_coords:
        flag("INFO", "nyc311", f"{no_coords:,} records without coordinates (cannot be placed on a map)")
    report.append(f"File `{path.name}`: {n:,} records, created {dmin} to {dmax}.\n")
    report.append("| Complaint type | Descriptor | Records |\n| --- | --- | --- |")
    for (t, d), c in types.most_common(25):
        report.append(f"| {t} | {d} | {c:,} |")
    report.append(f"\nSemi-structure: {len(keysets)} distinct field sets across records; fields per record range "
                  f"from {min(nfields) if nfields else 0} to {max(nfields) if nfields else 0}. Records "
                  "carry different optional fields depending on complaint type, which supports storing "
                  "them as documents in MongoDB before flattening.\n")


# ---------------------------------------------------------- MODZCTA / ZORI
def section_modzcta():
    report.append("## 5. NYC ZIP code boundaries (MODZCTA)\n")
    path = RAW / "nyc_zip_boundaries" / "modzcta.geojson"
    if not path.exists():
        flag("CRITICAL", "modzcta", "modzcta.geojson not found")
        return
    g = profile_geojson(path, "modzcta", 100)
    if g:
        report.append(f"{g['features']} ZIP areas, geometry {g['geometry_types']}, "
                      f"properties {list(g['property_keys'])}.\n")


def section_zori():
    report.append("## 6. Zillow Observed Rent Index (ZIP, monthly)\n")
    files = sorted((RAW / "zillow_zori").glob("*.csv"))
    if not files:
        flag("CRITICAL", "zori", "no CSV in data/raw/zillow_zori")
        return
    df = pd.read_csv(files[-1], dtype={"RegionName": str})
    need = ["RegionName", "State", "CountyName"]
    missing = [c for c in need if c not in df.columns]
    if missing:
        flag("CRITICAL", "zori", f"missing expected columns: {', '.join(missing)}")
        return
    months = sorted(c for c in df.columns if re.fullmatch(r"\d{4}-\d{2}-\d{2}", c))
    nyc = df[(df["State"] == "NY") & df["CountyName"].isin(NYC_COUNTIES)]
    last = months[-1] if months else None
    miss_last = int(nyc[last].isna().sum()) if last else 0
    report.append(f"{len(df):,} ZIP codes nationally, {len(nyc):,} in the five NYC counties; months "
                  f"{months[0] if months else '?'} to {last}. Wide format (one column per month): "
                  "reshape to long format in the processed layer.\n")
    report.append(f"NYC ZIPs with no value in {last}: {miss_last:,} of {len(nyc):,}.\n")
    if len(nyc) == 0:
        flag("CRITICAL", "zori", "no NYC ZIP codes found")
    elif miss_last:
        flag("INFO", "zori", f"{miss_last} NYC ZIPs have no rent value in the latest month "
                             "(Zillow publishes only where it has enough listings)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skip-hash", action="store_true", help="skip SHA-256 re-check (faster)")
    args = ap.parse_args()
    report.append(f"# Raw data profile, {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}\n")
    steps = [("integrity", lambda: check_manifest(args.skip_hash)), ("airbnb", section_airbnb),
             ("ose", section_ose), ("nyc311", section_311), ("modzcta", section_modzcta), ("zori", section_zori)]
    for name, fn in steps:
        print(f"checking {name} ...")
        try:
            fn()
        except Exception as e:  # noqa: BLE001  any unexpected failure is itself a finding
            flag("CRITICAL", name, f"check crashed: {type(e).__name__}: {e}")
    order = {"CRITICAL": 0, "WARN": 1, "INFO": 2}
    issues.sort(key=lambda x: order[x[0]])
    summary = ["## Quality flags (log these in your data quality record)\n",
               "| Severity | Dataset | Issue |", "| --- | --- | --- |"]
    summary += [f"| {s} | {d} | {m} |" for s, d, m in issues] or ["| none | | |"]
    report[1:1] = summary + [""]
    REPORTS.mkdir(parents=True, exist_ok=True)
    out = REPORTS / f"data_profile_{dt.date.today().isoformat()}.md"
    out.write_text("\n".join(report) + "\n", encoding="utf-8")
    crit = sum(1 for s, _, _ in issues if s == "CRITICAL")
    print(f"\n{len(issues)} flags ({crit} critical). Report: {out.relative_to(ROOT)}")
    for s, d, m in issues:
        if s == "CRITICAL":
            print(f"  CRITICAL  {d}: {m}")
    return 1 if crit else 0


if __name__ == "__main__":
    sys.exit(main())
