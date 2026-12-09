# NYC Rental Explorer — Data Engineering Final Project

Working folder: `/Users/an/Documents/Fall26/data-engineer/final-project`.

Explore neighborhood Airbnb concentration, advertised nightly prices and historical listing changes, with separate borough-level residential rental context. Local Law 18 is no longer the central research question: available history cannot support a policy-impact evaluation.

## Current status

- All eleven downloaded Airbnb snapshots cleaned: **381,451 listing-snapshot records**, no rejected listings.
- User confirmed AWS PostgreSQL table totals: listings 381451, neighborhoods 230, market areas 182, residential monthly 184730.
- Existing Node/D3 dashboard reads the online PostgreSQL database through a read-only API. Raw and cleaned files are ingestion inputs only.
- Redesign implemented: simultaneous nightly-price and listing-count charts, selected neighborhood highlighted beside up to four shared-boundary neighbors; Price YoY replaced with priced listing counts; separate residential borough chart. Policy annotation and framing removed.
- Work resumed at user request. See [HANDOFF.md](HANDOFF.md) for current implementation and validation details.

## Start the existing dashboard

From `web/`, run `npm start`, then open http://127.0.0.1:3000 . Check for an existing server first. Root `.env` holds secrets; never expose or commit it. AWS CA configuration verifies TLS. Query access uses read-only transactions; a dedicated read-only login has not been confirmed.

## Data and import

| Table | Rows |
|---|---:|
| rental.listing_snapshots | 381,451 |
| rental.neighborhoods | 230 |
| rental.market_areas | 182 |
| rental.residential_monthly | 184,730 |

| Snapshot | Rows |
|---|---:|
| 2023-03-06 (inferred) | 42,931 |
| 2023-12-04 | 39,627 |
| 2025-06-04 | 36,587 |
| 2025-12-04 | 36,261 |
| 2026-01-15 | 36,282 |
| 2026-03-16 | 35,979 |
| 2026-04-14 | 35,036 |
| 2026-05-14 | 28,994 |
| 2026-06-14 | 30,259 |
| 2026-09-14 | 29,918 |
| 2026-10-04 | 29,577 |

The snapshot table contains repeated properties across dates, not 381451 distinct homes. The March 2023 date is inferred. December 2025 and January 2026 have counts but no usable positive price quotes. Pre-law summary data lacks bedrooms, so one-bedroom history is not comparable across all snapshots. Preserve NULLs and label cohorts explicitly.

StreetEasy monthly history spans 2010–2026 with varying series coverage. Residential and Airbnb neighborhood definitions are not reconciled; residential comparisons remain borough-level. Preserve zero inventory versus missing rent.

Database already exists on **DE PostgreSQL (AWS)** as `nyc_rental_explorer`, schema `rental`. Do not create it again. For a future ingestion change, follow [PGADMIN-HISTORICAL-IMPORT.txt](PGADMIN-HISTORICAL-IMPORT.txt). The repeatable loader uses pgAdmin **PSQL Tool**, not Query Tool:

```text
\i '/Users/an/Documents/Fall26/data-engineer/final-project/sql/load_all.psql'
```

No re-import is needed for frontend-only work. All source statuses were verified ready; zero invalid boundaries. Live API and browser behavior were verified after this update.

## Rebuild ingestion package

```sh
python3 pipeline/clean.py
python3 pipeline/export.py
python3 -m unittest discover -s tests
python3 pipeline/validate_exports.py
```

Local normalization and exported-file checks passed. Database execution and UI verification are separate checks. All sources retain provenance; no synthetic data enters the runtime.

## Architecture and evidence

Raw archive → normalization/quality checks → CSV staging → AWS PostgreSQL → read-only Node API → browser.

- `data/clean/manifest.json` and `csv-manifest.json`: current prepared package and fingerprints.
- `data/reports/quality-report.json`: normalization counts and source quality.
- `data/reports/external-history-validation.json`: 2023 archive provenance.
- `sql/`: additive schema, metadata, loader, views and verification.
- `web/`: Node server, database wrapper, D3 map/table/charts.
- `archive/`: old synthetic prototypes, excluded from production.

## Sources and limits

- Inside Airbnb: https://insideairbnb.com/get-the-data/
- Pre-law Kaggle archive: https://www.kaggle.com/datasets/godofoutcasts/new-york-city-airbnb-2023-public-data
- December 2023 mirror: https://huggingface.co/datasets/michaelmallari/airbnb-usa-ny-newyork
- March-date corroboration: https://pages.github.coecis.cornell.edu/info2950-s23/project-wondrous-raichu/eda.html
- StreetEasy: https://streeteasy.com/blog/data-dashboard/

Prices are advertised asking quotes, not booked prices or trip totals. Counts are listing observations, not occupied homes or residential conversions. Irregular snapshots support descriptive comparisons, not a continuous five-year series or causal policy conclusions. Missing periods must remain missing.

## Final deliverables

Prepared report, source ZIP, video instructions and presentation demo guide are in `deliverables/`. See `deliverables/README.md` for the pending video URL and submission steps. The folder is ignored by Git. `CODE_SUBMISSION_README.md` documents the portable rebuild and actual runtime environment variables.

## Cleaning walkthrough

Open `notebooks/cleaning-walkthrough.ipynb` for an executed, narrated explanation of the raw-to-clean process. It reuses production normalizers, compares real records, checks exports and offers optional read-only PostgreSQL verification. See `notebooks/README.md` for setup.
