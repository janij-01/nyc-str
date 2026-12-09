# NYC Rental Explorer source submission

This package contains the code used to prepare and serve the final project. Report findings use 381,451 listing observations in eleven releases, 230 neighborhoods and 184,730 residential monthly observations. No credentials, raw source files, node_modules, database dump, synthetic prototype, report PDF or slide deck is embedded here.

## File map

| Path | Purpose |
|---|---|
| notebooks/cleaning-walkthrough.ipynb | Executed before/after cleaning walkthrough using production functions |
| notebooks/README.md | Notebook setup, narration route and validation scope |
| config/source-downloads.json | Exact raw file URLs and SHA-256 values for the final package |
| pipeline/download_sources.py | Download/verify those inputs; refuse changed fingerprints |
| pipeline/clean.py | Normalize listing/geography/residential sources to JSONL and quality reports |
| pipeline/export.py | Export typed CSVs and regenerate metadata and transactional loader |
| pipeline/validate_exports.py | Validate checksums, structure, counts, keys and geography |
| sql/00_create_database.sql | Optional one-time database creation; skip for existing database |
| sql/01_schema.sql | Tables, constraints, indexes, PostGIS and additive metadata columns |
| sql/02_source_metadata.sql | Generated source provenance and fingerprint guards |
| sql/load_all.psql | Generated pgAdmin PSQL loader with temporary staging and upserts |
| sql/03_finalize.sql | Count/geometry checks, readiness and analytical views |
| sql/04_verify.sql | Post-load checks |
| sql/05_report_evidence.sql | Read-only report and walkthrough queries |
| web/lib/database.mjs | Pool, TLS, read-only transactions and statement timeout |
| web/server.mjs | Static server and database-only bootstrap API |
| web/public/ | D3 map, linked table, comparison charts and CSS |
| web/package-lock.json | Pinned Node dependency installation |
| tests/test_clean.py | Four normalization edge-case tests |
| data/reports/ | Quality report, rejected-row logs and source/download validation reports |
| data/raw/manifest.json | Frozen source manifest with SHA-256 values |

`expand_sources.py`, `inventory_history.py` and `download_policy_history.py` preserve historical acquisition work. They contain original machine-specific archive paths and exploratory unavailable URLs. They are not part of the portable rebuild sequence; do not run them to replace the final package manifest. The final project does not use archived OSE/311 or synthetic prototypes as dashboard inputs.

## Requirements

Python 3.10+ (standard library for ingestion), Node.js 22+, PostgreSQL with PostGIS, and network access to public source URLs and your authorized database. Geometry installation needs suitable database privileges. Use your own database credentials; none are included. The public AWS CA bundle is included at config/aws-rds-ca.pem.

## Run order

From the extracted project root:

```sh
python3 pipeline/download_sources.py
python3 pipeline/clean.py
python3 pipeline/export.py
python3 -m unittest discover -s tests
python3 pipeline/validate_exports.py
```

The strict downloader verifies existing files or restores originals. Mutable provider downloads may no longer match the frozen hash or older links may be unavailable. In that case obtain the preserved original archive from the project team; do not disable the checksum or invent replacement data. This is a known external dependency. If raw files are already supplied separately, `python3 pipeline/download_sources.py --check-only` verifies them.

Create/select your dedicated database. These generated scripts require its name to be `nyc_rental_explorer`; review database guards before adapting to another name. From pgAdmin **PSQL Tool** connected to it:

```text
\i '/absolute/path/to/extracted/project/sql/load_all.psql'
```

Regenerate with export.py after moving this folder: generated copy paths are absolute. Use PSQL Tool, not Query Tool, for backslash-copy commands. The loader creates temporary staging tables, checks rows, merges in one transaction, validates geometry and commits. It does not drop/truncate tables. Never rerun ingestion merely to demonstrate the already loaded system.

Copy `.env.example` to `.env` locally and enter your own PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD and PGSSLROOTCERT. Start from web/ so the example certificate path resolves:

```sh
cd web
npm ci
npm run check
npm run db:check
npm start
```

Open http://127.0.0.1:3000 . `npm run check` validates JavaScript syntax, not browser behavior. Queries use read-only transactions but a dedicated read-only role is not automatically provisioned. The local server is not a public deployment.

## Analysis and interpretation

The API filters minimum nights 1–29, entire/private room type and all bedroom sizes. Nightly percentiles need ten positive quotes. Residential context is separate one-bedroom borough history. March 2023's date is inferred; December 2025/January 2026 have no usable prices. IDs remain text, unknown values remain NULL, and counts describe advertisements rather than bookings or displaced homes. The report's frozen queries document exact cohorts and coverage.

The video instructions show raw/normalized/staging-input/served structures and PostgreSQL operation. The report and video complement this package; submit the PDF and this ZIP together in Canvas. A local path is not a sharing link. If using a repository/shared folder instead, verify teaching-team access without a permission request. The package is intentionally a source-code submission, not a redistribution of all third-party raw data.
