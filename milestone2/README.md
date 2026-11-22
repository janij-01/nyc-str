# Milestone 2: local ingestion and initial cleaning

This folder contains the completed local workflow for the four Airbnb listing
snapshots, latest calendar/reviews, OSE workbook, 311 requests, Zillow ZORI and
geographic reference files. Python ingests source values; PostgreSQL SQL creates
separate cleaned tables and records quality findings.

The workflow uses its own Docker PostgreSQL server at `127.0.0.1:55433`.
The repository root describes the team's RDS/MongoDB workflow. Run the scripts
in this folder against the dedicated local database described here.

## Files

- `pipeline/ingest.py`: verify the manifest and load source records into `raw`.
- `pipeline/cleaning.sql`: build typed tables in `clean` and quality checks in `audit`.
- `pipeline/additional_checks.sql`: add flags and document further findings.
- `pipeline/verify.py`: reconcile counts and export validation evidence.
- `pipeline/demo_queries.sql`: inspect storage, source rows, before/after examples
  and quality findings in pgAdmin or another SQL client.
- `evidence/`: saved execution logs, row counts, source metadata and quality results
  from the completed run on November 21, 2026.

The PDF, video, raw downloads and database backup are excluded from this Git
contribution. Download the source files from the
[team raw-data folder](https://drive.google.com/drive/folders/1QrQU00QxuG0WzrqnzrADVMKL20WkPC1q).
Keep the original folder structure and `manifest.csv` together.

## Run from the raw files

Requirements: Docker Desktop with Compose, Python 3 and `openpyxl`.
Run these commands from this `milestone2` directory.

```sh
python3 -m pip install -r pipeline/requirements.txt
docker volume create nyc-str-milestone2-pgdata
docker compose -f pipeline/compose.yaml up -d
```

Check that PostgreSQL is ready before loading:

```sh
docker exec nyc-str-milestone2 pg_isready -U nyc_student -d nyc_str
```

Then load into a fresh, empty database and run initial cleaning:

```sh
python3 pipeline/ingest.py /absolute/path/to/rawdata
docker exec -i nyc-str-milestone2 psql -X -v ON_ERROR_STOP=1 -U nyc_student -d nyc_str < pipeline/cleaning.sql
docker exec -i nyc-str-milestone2 psql -X -v ON_ERROR_STOP=1 -U nyc_student -d nyc_str < pipeline/additional_checks.sql
python3 pipeline/verify.py
```

The loader refuses to overwrite existing schemas. The cleaning scripts are
one-time build steps for that new database. `verify.py` can be rerun and refreshes
the evidence files. If the completed container already exists on this Mac, use
`docker start nyc-str-milestone2` instead of creating or loading it again.

Connect a SQL client with:

| Setting | Value |
| --- | --- |
| Host | `127.0.0.1` |
| Port | `55433` |
| Database | `nyc_str` |
| User | `nyc_student` |
| Password | `nyc_local_coursework` |

These are the local coursework container's development credentials. The server
port is bound to loopback. No team cloud-service credentials are included.

## Storage and cleaning decisions

Original JSON/GeoJSON and other source files remain in shared Drive. The local
database also retains native document text for reproducible parsing. Raw tabular
columns are text, blank source values are retained, and raw tables have no
deduplication or analytic filtering. Original column headers and workbook row
numbers are recorded for traceability.

Clean tables parse numeric and date fields, standardize borough labels, fill OSE
continuation context within ordered registration blocks, extract selected JSON
fields, and reshape Zillow's month columns into region-month rows. IDs and ZIPs
remain text. Missing prices and rents remain NULL. Problematic calendar bounds
and 311 response times are flagged; original records remain available.

## Verified results

- All 13 manifest-listed files match their recorded byte sizes and SHA-256 hashes.
- Four listing snapshots combine into 132,417 listing-snapshot rows.
- Calendar: 10,920,077 rows. Reviews: 999,099 rows.
- OSE: 4,620 body rows, including 778 continuation rows, and 3,842 registrations.
- 311: 573,316 requests, matching the separate source complaint census exactly.
- ZORI: 8,340 national region rows become 1,175,940 region-month observations,
  including 706,520 missing observations retained as NULL.
- One-to-one raw/clean stages reconcile. Required processed key indexes succeed.

See `evidence/quality_issues.csv` for the counts, severity and handling decisions.
Critical gates stop on failures; recoverable issues stay documented.

## Scope

This is initial cleaning. Spatial joins, geographic crosswalks, registration and
exemption reconciliation, serving tables and final analysis remain to be done.
The November registry cannot certify September registration status. All four
listing snapshots are after enforcement began; unmatched listings are not legal
findings, and these extracts alone do not establish a causal policy effect.
