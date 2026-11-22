#!/usr/bin/env python3
"""Write a CSV copy of every raw dataset, for loading or opening in a spreadsheet.

data/raw/ stays untouched; this only reads from it. Values are copied as text,
exactly as published (prices keep "$", IDs keep every digit). The only changes are
the ones a CSV forces:

* .csv.gz files are decompressed byte for byte.
* GeoJSON: one row per feature, its properties as columns, plus geometry_type and
  geometry_geojson (the geometry as a GeoJSON string, which PostGIS reads with
  ST_GeomFromGeoJSON).
* 311 JSON: one row per record, one column per field; nested values such as
  `location` are kept as JSON text.
* OSE Excel: the title row above the header is dropped and an excel_row column
  (the spreadsheet row number) is added, because rows that hold only a listing
  reference belong to the registration in the row above.

    python export_csv.py --out "D:/CMU/Data Engineering/Data"
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import shutil
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
EXCEL_CELL_LIMIT = 32767

written: list[dict] = []


def record(out: Path, source: Path, rows: int, note: str = ""):
    written.append({"file": out.name, "rows": rows, "columns": "", "mb": round(out.stat().st_size / 1e6, 1),
                    "made_from": source.relative_to(ROOT).as_posix(), "note": note})
    with open(out, encoding="utf-8", errors="replace", newline="") as f:
        written[-1]["columns"] = len(next(csv.reader(f)))
    print(f"  ok  {out.name}  ({rows:,} rows, {written[-1]['mb']:,} MB)")


def count_rows(path: Path) -> int:
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        return sum(1 for _ in csv.reader(f)) - 1


def gunzip(src: Path, out: Path):
    with gzip.open(src, "rb") as g, open(out, "wb") as f:
        shutil.copyfileobj(g, f, 1 << 22)
    record(out, src, count_rows(out))


def copy_csv(src: Path, out: Path):
    shutil.copyfile(src, out)
    record(out, src, count_rows(out))


def geojson_to_csv(src: Path, out: Path):
    feats = json.loads(src.read_text(encoding="utf-8"))["features"]
    keys: list[str] = []
    for ft in feats:
        for k in (ft.get("properties") or {}):
            if k not in keys:
                keys.append(k)
    too_long = 0
    with open(out, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(keys + ["geometry_type", "geometry_geojson"])
        for ft in feats:
            props = ft.get("properties") or {}
            geom = ft.get("geometry")
            gj = json.dumps(geom, separators=(",", ":")) if geom else ""
            too_long += len(gj) > EXCEL_CELL_LIMIT
            w.writerow([props.get(k, "") for k in keys] + [(geom or {}).get("type", ""), gj])
    note = (f"{too_long} geometries exceed Excel's 32,767-character cell limit; Excel truncates them, "
            "databases do not") if too_long else ""
    record(out, src, len(feats), note)


def ndjson_to_csv(src: Path, out: Path):
    keys: list[str] = []
    seen: set[str] = set()
    with open(src, encoding="utf-8") as f:
        for line in f:
            for k in json.loads(line):
                if k not in seen:
                    seen.add(k)
                    keys.append(k)
    n = 0
    with open(src, encoding="utf-8") as f, open(out, "w", encoding="utf-8", newline="") as o:
        w = csv.writer(o, lineterminator="\n")
        w.writerow(keys)
        for line in f:
            r = json.loads(line)
            w.writerow([json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else
                        ("" if v is None else v) for v in (r.get(k) for k in keys)])
            n += 1
    record(out, src, n, "nested fields (location) stored as JSON text")


def ose_to_csv(src: Path, out: Path):
    probe = pd.read_excel(src, header=None, nrows=20, dtype=str)
    header = next(i for i, row in probe.iterrows()
                  if any(str(v).strip().lower() == "registration number" for v in row.values))
    df = pd.read_excel(src, header=header, dtype=str, keep_default_na=False)
    df.insert(0, "excel_row", range(header + 2, header + 2 + len(df)))
    df.to_csv(out, index=False, encoding="utf-8", lineterminator="\n")
    blank = int((df["Registration Number"].str.strip() == "").sum())
    record(out, src, len(df), f"title row dropped; {blank} rows hold only a listing reference and belong "
                              "to the registration in the row above")


def census_to_csv(src: Path, out: Path):
    rows = json.loads(src.read_text(encoding="utf-8"))
    pd.DataFrame(rows, columns=["complaint_type", "descriptor", "n"]).to_csv(
        out, index=False, encoding="utf-8", lineterminator="\n")
    record(out, src, len(rows), "count of every 311 complaint type and descriptor in the window")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, help="folder to write the CSV files into")
    ap.add_argument("--force", action="store_true", help="rewrite CSV files that are already up to date")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    index = out / "_index.csv"
    previous: dict[str, dict] = {}
    if index.exists():
        with open(index, encoding="utf-8", newline="") as f:
            previous = {r["file"]: r for r in csv.DictReader(f)}
    print(f"Writing CSV files to {out}\n")

    def convert(fn, src: Path, dest: Path):
        """Run one conversion, skipping it when the CSV is newer than its raw file."""
        prev = previous.get(dest.name)
        if (not args.force and prev and dest.exists() and dest.stat().st_mtime >= src.stat().st_mtime
                and prev.get("made_from") == src.relative_to(ROOT).as_posix()):
            written.append(prev)
            print(f"  skip {dest.name} (up to date; use --force to rewrite)")
        else:
            fn(src, dest)

    snaps = sorted(p for p in (RAW / "insideairbnb").glob("*") if p.is_dir())
    for snap in snaps:
        d = snap.name
        for name in ["listings", "calendar", "reviews"]:
            src = snap / f"{name}.csv.gz"
            if src.exists():
                convert(gunzip, src, out / f"airbnb_{name}_{d}.csv")
        if (snap / "neighbourhoods.csv").exists():
            convert(copy_csv, snap / "neighbourhoods.csv", out / f"airbnb_neighbourhoods_{d}.csv")
        if (snap / "neighbourhoods.geojson").exists():
            convert(geojson_to_csv, snap / "neighbourhoods.geojson",
                    out / f"airbnb_neighbourhood_boundaries_{d}.csv")

    for src in sorted((RAW / "ose_registrations").glob("*.xlsx")):
        convert(ose_to_csv, src,
                out / (src.stem.replace("ose-str-registration-dataset", "ose_str_registrations") + ".csv"))

    for src in sorted((RAW / "nyc311").glob("service_requests_*.ndjson")):
        convert(ndjson_to_csv, src, out / ("nyc311_" + src.stem + ".csv"))
    for src in sorted((RAW / "nyc311").glob("complaint_census_*.json")):
        convert(census_to_csv, src, out / ("nyc311_" + src.stem + ".csv"))

    mz = RAW / "nyc_zip_boundaries" / "modzcta.geojson"
    if mz.exists():
        convert(geojson_to_csv, mz, out / "nyc_modzcta_zip_boundaries.csv")

    for src in sorted((RAW / "zillow_zori").glob("*.csv")):
        convert(copy_csv, src, out / "zillow_zori_zip_monthly.csv")

    if not written:
        print("Nothing to export: run download_data.py first.")
        return 1
    with open(index, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["file", "rows", "columns", "mb", "made_from", "note"], lineterminator="\n")
        w.writeheader()
        w.writerows(written)
    print(f"\n{len(written)} CSV files. List with row counts: {index}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
