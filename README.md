# NYC Rental Explorer: did Local Law 18 work?

95-815 Data Engineering, Fall 2026. Section C2, Group 8: Jani Jiang, Andy Nguyen, Chau Vu, Heather Nguyen.

This repository holds the code for our final project. The project asks whether New York City's Local Law 18 (short-term rental registration, enforced from 5 September 2023) achieved its goals, and what that means for renters, hosts and city analysts. The pipeline ingests 11 Inside Airbnb snapshots (March 2023 to October 2026), StreetEasy monthly asking rents and the neighbourhood boundary GeoJSON, cleans them in Python, loads them into AWS PostgreSQL with PostGIS, and serves a read-only Node and D3 dashboard.

## Pipeline

Raw files in data/raw/ (SHA-256 fingerprinted) → clean.py (typed JSON Lines and a quality report) → export.py (typed CSVs and a transactional loader) → AWS PostgreSQL with PostGIS (schema rental: 5 tables, 3 views) → read-only Node API → D3 dashboard.

| Data | Result |
|---|---|
| Listing snapshots | 381,451 listing-snapshot rows from 11 snapshots, 0 rejected |
| Neighbourhood boundaries | 233 GeoJSON features merged to 230 PostGIS polygons |
| StreetEasy rents | 184,730 monthly rows, compared by borough only |

## Where to look

| What | File |
|---|---|
| File map and full run order | CODE_SUBMISSION_README.md |
| Cleaning walkthrough with before and after records | notebooks/cleaning-walkthrough.ipynb |
| Data-quality counts | data/reports/quality-report.json |
| Schema, loader and views | sql/01_schema.sql, sql/load_all.psql, sql/03_finalize.sql |
| Verification and report queries | sql/04_verify.sql, sql/05_report_evidence.sql |
| Dashboard | web/ |

## Run order (summary)

```sh
python3 pipeline/download_sources.py
python3 pipeline/clean.py
python3 pipeline/export.py
python3 -m unittest discover -s tests
python3 pipeline/validate_exports.py
```

Then load the database from pgAdmin's PSQL Tool with `\i '/absolute/path/to/project/sql/load_all.psql'`, copy `.env.example` to `.env` with your own database credentials, and start the dashboard from `web/` with `npm ci` and `npm start`. Requirements, database setup and caveats are in CODE_SUBMISSION_README.md.

## Report figures

Figure 2 of the report plots the short-stay count (listings with a 1–29-night minimum) in each snapshot, taken from the `advertised_under_30` field of data/reports/quality-report.json. Figures 1, 3 and 4 chart published figures (OSE annual reports, StreetEasy, NYC Comptroller, CoStar, AirDNA) that the report cites as context; they are not pipeline outputs.

## Notes

Raw source files, credentials and database dumps are not committed; download_sources.py fetches the public inputs and checks their fingerprints. HANDOFF.md is an internal development log kept for history and does not describe the final project scope.
