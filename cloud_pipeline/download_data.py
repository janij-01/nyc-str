#!/usr/bin/env python3
"""Download the raw datasets for the 95-815 NYC short-term rentals project.

Every file is saved exactly as the provider publishes it under data/raw/ and
logged in data/raw/manifest.csv (UTC time, source URL, bytes, SHA-256).
Nothing inside data/raw/ is ever edited by this project: cleaning happens later
in PostgreSQL and MongoDB, so the raw layer stays a faithful copy of the source
(course requirements 10 and 13).

Examples
    python download_data.py --list                 show the plan, download nothing
    python download_data.py                        download every source
    python download_data.py --only airbnb ose      download selected sources
    python download_data.py --311-start 2025-01-01 change the 311 time window
    python download_data.py --register FILE URL    log a file you downloaded by hand

Sources: airbnb, ose, nyc311, modzcta, zori
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import hashlib
import json
import os
import re
import sys
import zipfile
from pathlib import Path
from urllib.parse import urljoin

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
MANIFEST = RAW / "manifest.csv"
MANIFEST_FIELDS = ["downloaded_at_utc", "source", "dataset", "file", "url", "bytes", "sha256", "notes"]

# All endpoints in one place. URLs were checked on 2026-11-08; the script
# re-discovers the newest Inside Airbnb snapshots and OSE file at run time.
URLS = {
    "airbnb_index": "https://insideairbnb.com/get-the-data/",
    "airbnb_base": "https://data.insideairbnb.com/united-states/ny/new-york-city",
    "airbnb_page_data": "https://insideairbnb.com/page-data/get-the-data/page-data.json",
    "ose_page": "https://www.nyc.gov/site/specialenforcement/registration-law/registration-and-listing-data.page",
    "ose_fallback": "https://www.nyc.gov/assets/specialenforcement/downloads/excel/ose-str-registration-dataset-2026-11-02.xlsx",
    "nyc311_api": "https://data.cityofnewyork.us/resource/erm2-nwe9.json",
    "modzcta": [
        "https://data.cityofnewyork.us/resource/pri4-ifjk.geojson?$limit=5000",
        "https://data.cityofnewyork.us/api/geospatial/pri4-ifjk?method=export&format=GeoJSON",
        "https://data.cityofnewyork.us/api/v3/views/pri4-ifjk/query.geojson?accessType=DOWNLOAD",
    ],
    "zori": "https://files.zillowstatic.com/research/public_csvs/zori/Zip_zori_uc_sfrcondomfr_sm_month.csv",
    "zillow_page": "https://www.zillow.com/research/data/",
}

AIRBNB_LINK_RE = re.compile(
    r"https?://data\.insideairbnb\.com/united-states/ny/new-york-city/"
    r"(\d{4}-\d{2}-\d{2})/(?:data|visualisations)/([A-Za-z0-9_.\-]+)"
)
AIRBNB_LATEST_ONLY = ["calendar.csv.gz", "reviews.csv.gz", "neighbourhoods.geojson", "neighbourhoods.csv"]
AIRBNB_STANDARD = {
    "listings.csv.gz": "data", "calendar.csv.gz": "data", "reviews.csv.gz": "data",
    "listings.csv": "visualisations", "reviews.csv": "visualisations",
    "neighbourhoods.csv": "visualisations", "neighbourhoods.geojson": "visualisations",
}

# 311 complaint types kept for the project. "Noise - Residential" is matched
# exactly; the pattern finds short-term rental and illegal hotel complaints in
# either the complaint type or its descriptor. Check the census file it saves.
NYC311_ALWAYS = ["Noise - Residential"]
NYC311_PATTERN = re.compile(r"hotel|short[\s\-]*term|transient|airbnb", re.IGNORECASE)

USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


# ----------------------------------------------------------------- helpers
def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def rel(p: Path) -> str:
    try:
        return str(p.relative_to(ROOT))
    except ValueError:
        return str(p)


def make_session() -> requests.Session:
    s = requests.Session()
    retry = Retry(total=5, backoff_factor=1,status_forcelist=[429, 500, 502, 503, 504],
                  allowed_methods=["GET"], respect_retry_after_header=True)
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.mount("http://", HTTPAdapter(max_retries=retry))
    s.headers["User-Agent"] = USER_AGENT
    return s


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def log_manifest(source: str, dataset: str, path: Path, url: str, nbytes: int, digest: str, notes: str = ""):
    RAW.mkdir(parents=True, exist_ok=True)
    new = not MANIFEST.exists()
    with open(MANIFEST, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=MANIFEST_FIELDS)
        if new:
            w.writeheader()
        w.writerow({"downloaded_at_utc": now_utc(), "source": source, "dataset": dataset,
                    "file": path.relative_to(RAW).as_posix(), "url": url, "bytes": nbytes,
                    "sha256": digest, "notes": notes})


def save_provenance(name: str, html: str):
    """Keep a copy of each web page we read links from, as evidence of where data came from."""
    d = RAW / "_provenance"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}_{dt.date.today().isoformat()}.html").write_text(html, encoding="utf-8")


def fetch_page(session: requests.Session, url: str) -> str | None:
    try:
        r = session.get(url, timeout=(15, 60))
    except requests.RequestException as e:
        print(f"  could not open {url}: {e}")
        return None
    if r.status_code != 200:
        print(f"  could not open {url}: HTTP {r.status_code}")
        return None
    return r.text


# ------------------------------------------------------------- validators
def _looks_like_html(head: bytes) -> bool:
    h = head.lstrip()[:200].lower()
    return h.startswith(b"<!doctype html") or h.startswith(b"<html")


def check_gzip_csv(path: Path):
    with open(path, "rb") as f:
        if f.read(2) != b"\x1f\x8b":
            raise ValueError("not a gzip file (the site may have returned an error page)")
    with gzip.open(path, "rb") as g:
        header = g.readline()
        if b"," not in header:
            raise ValueError("first line is not a CSV header")
        while g.read(1 << 22):  # reading to the end verifies the gzip CRC
            pass


def check_csv(path: Path, must_contain: str | None = None):
    with open(path, "rb") as f:
        head = f.read(4096)
    if _looks_like_html(head):
        raise ValueError("got an HTML page instead of a CSV")
    first = head.split(b"\n", 1)[0]
    if b"," not in first:
        raise ValueError("first line is not a CSV header")
    if must_contain and must_contain.encode() not in first:
        raise ValueError(f"CSV header does not contain {must_contain!r}")


def check_geojson(path: Path, min_features: int = 1):
    with open(path, encoding="utf-8") as f:
        obj = json.load(f)
    if obj.get("type") != "FeatureCollection":
        raise ValueError("not a GeoJSON FeatureCollection")
    n = len(obj.get("features", []))
    if n < min_features:
        raise ValueError(f"only {n} features, expected at least {min_features}")


def check_xlsx(path: Path):
    if not zipfile.is_zipfile(path):
        raise ValueError("not an .xlsx file (the site may have returned an error page)")
    with zipfile.ZipFile(path) as z:
        if "xl/workbook.xml" not in z.namelist():
            raise ValueError("zip file is not an Excel workbook")


def validator_for(name: str):
    if name.endswith(".csv.gz"):
        return check_gzip_csv
    if name.endswith(".geojson"):
        return check_geojson
    if name.endswith(".xlsx"):
        return check_xlsx
    if name.endswith(".csv"):
        return check_csv
    return None


# --------------------------------------------------------------- download
def download(session, url: str, dest: Path, source: str, dataset: str, *, force=False,
             validate=None, notes: str = "") -> bool:
    if dest.exists() and dest.stat().st_size > 0 and not force:
        print(f"  skip   {rel(dest)} (already downloaded; use --force to replace)")
        return True
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    h, n = hashlib.sha256(), 0
    print(f"  get    {url}")
    try:
        # identity encoding: save the bytes exactly as published
        with session.get(url, stream=True, timeout=(15, 300), headers={"Accept-Encoding": "identity"}) as r:
            if r.status_code != 200:
                print(f"  FAIL   HTTP {r.status_code} for {url}")
                return False
            with open(tmp, "wb") as f:
                next_report = 50 << 20
                for chunk in r.iter_content(chunk_size=1 << 20):
                    if not chunk:
                        continue
                    f.write(chunk)
                    h.update(chunk)
                    n += len(chunk)
                    if n >= next_report:
                        print(f"         {n / 1e6:,.0f} MB ...")
                        next_report += 50 << 20
    except requests.RequestException as e:
        print(f"  FAIL   {e}")
        tmp.unlink(missing_ok=True)
        return False
    if n == 0:
        print("  FAIL   empty response")
        tmp.unlink(missing_ok=True)
        return False
    check = validate or validator_for(dest.name)
    if check:
        try:
            check(tmp)
        except Exception as e:  # noqa: BLE001  any parse problem means a bad download
            print(f"  FAIL   content check: {e}")
            tmp.unlink(missing_ok=True)
            return False
    tmp.replace(dest)
    log_manifest(source, dataset, dest, url, n, h.hexdigest(), notes)
    print(f"  ok     {rel(dest)}  ({n / 1e6:,.1f} MB)")
    return True


# ---------------------------------------------------------- Inside Airbnb
def airbnb_archived_dates(session) -> list[str]:
    """NYC snapshot dates listed in the data behind the 'show archived data' links."""
    try:
        page = session.get(URLS["airbnb_page_data"], timeout=(15, 60)).json()
    except (requests.RequestException, ValueError) as e:
        print(f"  could not read the archived snapshot list: {e}")
        return []
    dates: set[str] = set()
    for qhash in page.get("staticQueryHashes", []):
        url = f"https://insideairbnb.com/page-data/sq/d/{qhash}.json"
        try:
            r = session.get(url, timeout=(15, 60))
            data = r.json()
        except (requests.RequestException, ValueError):
            continue
        datasets = ((data.get("data") or {}).get("allData") or {}).get("datasets") or []
        nyc = [ds for ds in datasets if ds.get("link") == "new-york-city"
               and str(ds.get("dataRoot", "")).rstrip("/") == URLS["airbnb_base"]]
        if nyc:
            save_provenance("insideairbnb_archived_snapshot_list", r.text)
            dates.update(ds["publishDate"] for ds in nyc if re.fullmatch(r"\d{4}-\d{2}-\d{2}",
                                                                         str(ds.get("publishDate", ""))))
    return sorted(dates, reverse=True)


def plan_airbnb(session, args) -> list[tuple[str, Path, str]]:
    """Return (url, destination, dataset) for every Inside Airbnb file to fetch."""
    found: dict[str, dict[str, str]] = {}
    if args.airbnb_dates:
        for d in args.airbnb_dates:
            found[d] = {f: f"{URLS['airbnb_base']}/{d}/{folder}/{f}" for f, folder in AIRBNB_STANDARD.items()}
    else:
        html = fetch_page(session, URLS["airbnb_index"])
        if html:
            save_provenance("insideairbnb_get-the-data", html)
            for m in AIRBNB_LINK_RE.finditer(html):
                url = m.group(0).replace("http://data.insideairbnb.com", "https://data.insideairbnb.com")
                found.setdefault(m.group(1), {})[m.group(2)] = url
        # The page's HTML links only the newest snapshot; the archived ones ("show archived
        # data") are loaded by JavaScript from the site's Gatsby data files.
        for d in airbnb_archived_dates(session):
            if d not in found:
                found[d] = {f: f"{URLS['airbnb_base']}/{d}/{folder}/{f}" for f, folder in AIRBNB_STANDARD.items()}
        if not found:
            print("  Could not find New York City links on the Inside Airbnb page.\n"
                  "  Open https://insideairbnb.com/get-the-data/ , find New York City, note the\n"
                  "  snapshot dates, then rerun with:  --airbnb-dates 2026-09-01 2026-06-01 ...")
            return []
    dates = sorted(found, reverse=True)[: args.airbnb_snapshots]
    latest = dates[0]
    print(f"  NYC snapshots available: {', '.join(sorted(found, reverse=True))}")
    print(f"  using: {', '.join(dates)} (latest {latest})")
    plan = []
    for d in dates:
        wanted = list(found[d]) if args.airbnb_full else (
            ["listings.csv.gz"] + (AIRBNB_LATEST_ONLY if d == latest else []))
        for fname in wanted:
            if fname in found[d]:
                plan.append((found[d][fname], RAW / "insideairbnb" / d / fname, f"airbnb_{fname}"))
            else:
                print(f"  note   {fname} not listed for {d}")
    return plan


# ------------------------------------------------------------------ OSE
def plan_ose(session) -> list[tuple[str, Path, str]]:
    url = None
    html = fetch_page(session, URLS["ose_page"])
    if html:
        save_provenance("nyc_ose_registration_page", html)
        links = re.findall(r'href="([^"]+\.xlsx)"', html, flags=re.IGNORECASE)
        links = [urljoin(URLS["ose_page"], u) for u in links if "regist" in u.lower()]
        if links:
            url = links[0]
    if not url:
        print("  using the last known file link (page could not be read)")
        url = URLS["ose_fallback"]
    return [(url, RAW / "ose_registrations" / Path(url).name, "ose_str_registrations")]


# ------------------------------------------------------------------ 311
def _soql_quote(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def socrata_json(session, params: dict, token: str | None):
    headers = {"X-App-Token": token} if token else {}
    r = session.get(URLS["nyc311_api"], params=params, headers=headers, timeout=(15, 300))
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
    return r.json(), r.url


def run_311(session, args) -> bool:
    token = os.environ.get("SOCRATA_APP_TOKEN")
    if not token:
        print("  tip: set SOCRATA_APP_TOKEN (free) to avoid throttling; see README")
    start, end = args.nyc311_start, args.nyc311_end
    window = f"created_date >= '{start}T00:00:00' AND created_date < '{end}T00:00:00'"
    out_dir = RAW / "nyc311"
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = f"{start}_to_{end}"

    # Step 1: census of every complaint type in the window (small, and it shows what exists)
    census_path = out_dir / f"complaint_census_{tag}.json"
    if census_path.exists() and not args.force:
        census = json.loads(census_path.read_text(encoding="utf-8"))
        print(f"  skip   {rel(census_path)} (already downloaded)")
    else:
        print("  counting complaint types in the window (can take a minute) ...")
        try:
            census, url = socrata_json(session, {
                "$select": "complaint_type, descriptor, count(*) AS n", "$where": window,
                "$group": "complaint_type, descriptor", "$order": "n DESC", "$limit": 50000}, token)
        except Exception as e:  # noqa: BLE001
            print(f"  FAIL   census query: {e}")
            return False
        data = json.dumps(census, indent=1).encode("utf-8")
        census_path.write_bytes(data)
        log_manifest("nyc311", "complaint_census", census_path, url, len(data),
                     hashlib.sha256(data).hexdigest(), f"window {tag}")
        print(f"  ok     {rel(census_path)}")

    # Step 2: choose (complaint_type, descriptor) pairs
    pairs = []
    if args.nyc311_include:
        for item in args.nyc311_include:
            t, _, d = item.partition("|")
            pairs.append((t.strip(), d.strip() or None))
    else:
        pairs += [(t, None) for t in NYC311_ALWAYS]
        for row in census:
            t, d = row.get("complaint_type") or "", row.get("descriptor") or ""
            if NYC311_PATTERN.search(t):      # whole complaint type is about hotels / STRs
                if (t, None) not in pairs:
                    pairs.append((t, None))
            elif d and NYC311_PATTERN.search(d) and (t, None) not in pairs:
                pairs.append((t, d))          # only this descriptor of a broader type
    expected = 0
    print("  311 complaint types selected:")
    for t, d in pairs:
        n = sum(int(r.get("n", 0)) for r in census
                if r.get("complaint_type") == t and (d is None or r.get("descriptor") == d))
        expected += n
        print(f"         {n:>9,}  {t}" + (f"  |  {d}" if d else "  (all descriptors)"))
    if not any(NYC311_PATTERN.search(t + " " + (d or "")) for t, d in pairs):
        print("  WARN   no short-term rental or hotel complaint type matched. Open the census file\n"
              "         above and pass the right ones with --311-include \"Type|Descriptor\".")
    clauses = []
    for t, d in pairs:
        c = f"complaint_type = {_soql_quote(t)}"
        if d:
            c += f" AND descriptor = {_soql_quote(d)}"
        clauses.append(f"({c})")
    where = f"{window} AND ({' OR '.join(clauses)})"

    # Step 3: page through the records, saving each one exactly as the API returns it
    dest = out_dir / f"service_requests_{tag}.ndjson"
    if dest.exists() and dest.stat().st_size > 0 and not args.force:
        print(f"  skip   {rel(dest)} (already downloaded; use --force to replace)")
        return True
    tmp = dest.with_name(dest.name + ".part")
    page, offset, total, h = args.nyc311_page_size, 0, 0, hashlib.sha256()
    first_url = ""
    try:
        with open(tmp, "wb") as f:
            while True:
                rows, url = socrata_json(session, {"$where": where, "$order": ":id",
                                                   "$limit": page, "$offset": offset}, token)
                first_url = first_url or url
                for rec in rows:
                    line = (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8")
                    f.write(line)
                    h.update(line)
                total += len(rows)
                print(f"         {total:,} records")
                if len(rows) < page:
                    break
                offset += page
    except Exception as e:  # noqa: BLE001
        print(f"  FAIL   311 download stopped at {total:,} records: {e}\n"
              "         rerun the same command to start this file again")
        tmp.unlink(missing_ok=True)
        return False
    tmp.replace(dest)
    log_manifest("nyc311", "service_requests", dest, URLS["nyc311_api"], dest.stat().st_size,
                 h.hexdigest(), f"{total} records; where: {where}")
    gap = total - expected
    print(f"  ok     {rel(dest)}  ({total:,} records, census expected {expected:,})")
    if expected and abs(gap) > max(50, expected * 0.01):
        print("  WARN   record count differs from the census by more than 1%; 311 is live data,\n"
              "         but a large gap means paging failed. Rerun with --force --only nyc311.")
    return True


# --------------------------------------------------------- MODZCTA / ZORI
def run_modzcta(session, args) -> bool:
    dest = RAW / "nyc_zip_boundaries" / "modzcta.geojson"
    for url in URLS["modzcta"]:
        if download(session, url, dest, "modzcta", "modzcta_boundaries", force=args.force,
                    validate=lambda p: check_geojson(p, min_features=100)):
            return True
    print("  Download it by hand from https://data.cityofnewyork.us/d/pri4-ifjk (Export, GeoJSON),\n"
          f"  save it as {rel(dest)}, then run: python download_data.py --register {rel(dest)} <url>")
    return False


def run_zori(session, args) -> bool:
    dest = RAW / "zillow_zori" / "Zip_zori_uc_sfrcondomfr_sm_month.csv"
    check = lambda p: check_csv(p, must_contain="RegionName")  # noqa: E731
    if download(session, URLS["zori"], dest, "zillow", "zori_zip_monthly", force=args.force, validate=check):
        return True
    html = fetch_page(session, URLS["zillow_page"])
    if html:
        m = re.search(r'https://[^"\']+Zip_zori_uc_sfrcondomfr_sm_month\.csv[^"\']*', html)
        if m and download(session, m.group(0), dest, "zillow", "zori_zip_monthly", force=args.force, validate=check):
            return True
    print("  Download it by hand: https://www.zillow.com/research/data/ , section Rentals,\n"
          "  data type ZORI (Smoothed): All Homes Plus Multifamily Time Series, geography ZIP Code.\n"
          f"  Save it as {rel(dest)}, then run: python download_data.py --register {rel(dest)} <url>")
    return False


# ------------------------------------------------------------------ main
def register(path_str: str, url: str) -> int:
    p = Path(path_str).resolve()
    if not p.exists():
        print(f"no such file: {path_str}")
        return 1
    try:
        p.relative_to(RAW)
    except ValueError:
        print(f"move the file inside {rel(RAW)} first (into its source folder), then register it")
        return 1
    source = p.relative_to(RAW).parts[0]
    log_manifest(source, "manual_download", p, url, p.stat().st_size, sha256_of(p), "downloaded by hand")
    print(f"registered {rel(p)} in {rel(MANIFEST)}")
    return 0


def main(argv=None) -> int:
    today = dt.date.today()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="+", choices=["airbnb", "ose", "nyc311", "modzcta", "zori"],
                    help="download only these sources")
    ap.add_argument("--list", action="store_true", help="show the download plan without downloading data")
    ap.add_argument("--force", action="store_true", help="download again even if the file exists")
    ap.add_argument("--airbnb-snapshots", type=int, default=4,
                    help="how many of the newest NYC snapshots to use (default 4, about one year)")
    ap.add_argument("--airbnb-dates", nargs="+", metavar="YYYY-MM-DD",
                    help="use these snapshot dates instead of reading the Inside Airbnb page")
    ap.add_argument("--airbnb-full", action="store_true",
                    help="every file for every snapshot (default: listings for all, the rest for the latest)")
    ap.add_argument("--311-start", dest="nyc311_start", default="2025-07-01", help="first day (default 2025-07-01)")
    ap.add_argument("--311-end", dest="nyc311_end", default=(today + dt.timedelta(days=1)).isoformat(),
                    help="day after the last day (default tomorrow)")
    ap.add_argument("--311-include", dest="nyc311_include", nargs="+", metavar="TYPE[|DESCRIPTOR]",
                    help="exact complaint types to keep, replacing the automatic selection")
    ap.add_argument("--311-page-size", dest="nyc311_page_size", type=int, default=50000)
    ap.add_argument("--register", nargs=2, metavar=("FILE", "URL"), help="log a hand-downloaded file in the manifest")
    args = ap.parse_args(argv)

    if args.register:
        return register(*args.register)

    sources = args.only or ["airbnb", "ose", "nyc311", "modzcta", "zori"]
    session = make_session()
    results: dict[str, bool] = {}
    print(f"Saving raw data under {rel(RAW)}\n")

    if "airbnb" in sources:
        print("[Inside Airbnb] listings, calendar, reviews, neighbourhoods")
        plan = plan_airbnb(session, args)
        ok = bool(plan)
        for url, dest, dataset in plan:
            if args.list:
                print(f"  plan   {url}\n         -> {rel(dest)}")
            else:
                ok &= download(session, url, dest, "insideairbnb", dataset, force=args.force)
        results["airbnb"] = ok
    if "ose" in sources:
        print("\n[NYC OSE] short-term rental registrations")
        (url, dest, dataset), = plan_ose(session)
        if args.list:
            print(f"  plan   {url}\n         -> {rel(dest)}")
            results["ose"] = True
        else:
            results["ose"] = download(session, url, dest, "ose", dataset, force=args.force)
            if not results["ose"]:
                print(f"  Download it by hand from {URLS['ose_page']} , save it into {rel(dest.parent)}/,\n"
                      "  then run: python download_data.py --register <file> <url>")
    if "nyc311" in sources:
        print(f"\n[NYC 311] service requests {args.nyc311_start} to {args.nyc311_end} (end excluded)")
        if args.list:
            print(f"  plan   census of complaint types, then matching records from {URLS['nyc311_api']}")
            results["nyc311"] = True
        else:
            results["nyc311"] = run_311(session, args)
    if "modzcta" in sources:
        print("\n[NYC Open Data] ZIP code boundaries (MODZCTA)")
        results["modzcta"] = True if args.list else run_modzcta(session, args)
        if args.list:
            print(f"  plan   {URLS['modzcta'][0]}")
    if "zori" in sources:
        print("\n[Zillow] Observed Rent Index by ZIP code")
        results["zori"] = True if args.list else run_zori(session, args)
        if args.list:
            print(f"  plan   {URLS['zori']}")

    print("\nSummary")
    for k, v in results.items():
        print(f"  {'ok  ' if v else 'FAIL'}  {k}")
    if not args.list:
        print(f"\nManifest: {rel(MANIFEST)}\nNext: python verify_data.py")
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
