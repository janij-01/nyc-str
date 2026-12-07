# Current handoff — NYC Rental Market Explorer

Updated 6 December 2026 after user explicitly resumed work.

## Completed dashboard redesign

- Removed policy event marker and Local Law 18 focus from the active dashboard.
- Replaced historical measure dropdown with simultaneous median nightly asking-price and advertised listing-count charts.
- Selected neighborhood uses a bold accent line; up to four adjacent neighborhoods use thinner comparison lines. Shared legend, hover emphasis/readout and click/keyboard selection update the selected area, map and table.
- Real adjacency comes from canonical PostGIS polygons: bounding-box candidate filter, ST_Relate pattern F***1**** (shared boundary of dimension one; disjoint interiors), shared boundary length >1 meter. Returns 449 undirected edges; comparison order is descending shared length with deterministic ID tie-break. Isolated areas have an explicit fallback.
- All Airbnb metrics now use all bedroom sizes, consistently across map, table and charts; room-type filter remains entire/private with advertised minimum stays 1–29 nights. This permits comparison with the pre-law summary lacking bedroom counts. NULL prices stay missing and percentiles require at least ten positive quotes.
- Price YoY column replaced with Priced listings.
- Series break at missing observations and date gaps >183 days. March 2023 date clearly labeled inferred. No interpolation across the 2023–2025 gap.
- Residential asking-rent chart remains separate, one-bedroom conventional rental context at the selected borough level, showing completed months before the selected Airbnb release.

## Files changed

web/server.mjs: all-bedroom aggregate query with count/price coverage/quartiles/density; snapshot/source date provenance; PostGIS adjacency. All are read-only queries; no schema/import changes.
web/public/database-model.js: model, adjacency ranking, inferred date labels, multi-series chart renderer with gaps and keyboard-accessible points.
web/public/app.js: connected comparison legend and charts, sample counts, v5 state, initial selected row visible in table, cross-borough neighbor selection updates borough filter.
web/public/index.html: separate charts/layout and current source limitations.
web/public/styles.css: responsive side-by-side charts (stacked on small screens), legend and interaction styles.
README.md and this handoff updated.

## Validation actually performed

- Live AWS read-only checks: listings 381451, geography 230, residential 184730, all sources ready; zero invalid neighborhood boundaries.
- /api/bootstrap: eleven snapshot dates, 3292 all-bedroom metrics, 449 undirected adjacency edges, one inferred snapshot.
- Node syntax checks for server, app and model passed.
- Headless Chromium against running server: three charts render; selected row is visible; neighbor legend click and chart-point keyboard selection update map/table; dates with globally missing prices have no price points; chart segments do not bridge >183-day gaps; City Island has explicit no-adjacent-neighbor fallback; inferred date label shown; mobile dark mode at 390px has no page-level horizontal overflow; no browser page errors.
- Desktop and mobile screenshots inspected. Verification scripts and screenshots are conversation work artifacts, not runtime dependencies.
- No database writes, re-import or schema changes performed in this dashboard update.

## Runtime

Project: /Users/an/Documents/Fall26/data-engineer/final-project
Dashboard URL: http://127.0.0.1:3000
Confirmed old project Node server was stopped and restarted. New server runs in tool session 91011. Check current process state before starting another server. Start from web/ using npm start. Root .env secrets must not be printed or committed. TLS is verified with AWS CA. Database query wrapper uses read-only transactions; a dedicated read-only account has not been confirmed.

## Limits and follow-up context

The API is queried on page load; no local source-file fallback or synthetic production data. Historical dates remain irregular. March 6, 2023 is inferred, not a verified scrape date. December 2025 and January 2026 support counts but not prices. Bedroom-specific Airbnb filtering was deliberately removed for consistent historical coverage. Conventional StreetEasy residential history is still one-bedroom and explicitly labeled, never mixed with nightly prices or treated as a neighborhood crosswalk. Comparisons do not establish policy effects, occupancy, legal eligibility or homes removed from residential supply.

No further requested implementation remains for this redesign. A future user may choose a different scope or improve chart presentation, but do not infer additional requirements.

---

## Previous handoff (historical context; status superseded above)

# Agent handoff — NYC Rental Explorer

Updated 6 December 2026. The user explicitly stopped implementation and requested documentation so another agent can continue. Do not resume implementation without a new user request.

## Immediate state and accepted direction

The last implementation turn only inspected web/public/index.html, app.js, database-model.js, styles.css, web/server.mjs, and package.json. **No dashboard code was changed in that turn.** The requested comparison-chart redesign remains unimplemented. This handoff and README are the documentation-only follow-up.

The user approved removing the Local Law 18 focus: sparse pre-law history, an inferred date, irregular observations and missing periods do not support a convincing policy-impact investigation. Reframe as NYC Rental Market Explorer: prices, supply, and neighborhood differences. Preserve historical data and its provenance; removing policy framing does not mean deleting data. Keep the design simple enough for a ten-minute course presentation.

Approved next dashboard work:

1. Remove LL18 event markers, policy-impact wording, and stale single-snapshot limitations.
2. Replace the historical measure selector with **two simultaneously visible charts**: median nightly asking price and advertised listing count.
3. Highlight the selected neighborhood with a bold line; show up to four adjacent neighborhoods using thinner, muted distinguishable lines. Use the same colors, dates, and filters across both charts.
4. Define adjacent as sharing a boundary, not nearest centroid or proximity across water. Calculate from canonical PostGIS polygons. Exclude point-only contacts where practical; order a bounded comparison set deterministically (e.g., shared-boundary length). If no adjacent neighbors exist, say so rather than inventing comparisons.
5. Hover highlights the same neighborhood across both charts and exposes date, value, priced sample count and inferred-date status. Clicking a comparison line or legend item selects it and updates map/table. Keep controls keyboard accessible. Optionally permit comparison selection when many neighbors exist.
6. Replace the unusable Price YoY table column with Priced listings, retaining median and middle-50% range.
7. Keep conventional residential context separate at borough level. The earlier accepted discussion proposed a residential asking-rent chart below the two neighborhood charts; do not mix neighborhood Airbnb and borough StreetEasy lines or imply a geographic crosswalk. No selector should hide either of the two requested neighborhood charts.
8. Do not bridge missing price observations. Avoid a misleading continuous line across the large 2023–2025 gap; use isolated observations or visibly break long gaps. Clearly show actual irregular snapshot spacing.

Important cohort decision: current dashboard filters entire/private **one-bedroom** listings. The pre-law summary has no bedroom/accommodates fields. Do not convert unknown bedrooms to one or zero. For comparable history, use all bedroom sizes consistently (and label/change the shared filter) or explicitly exclude snapshots without the selected cohort and explain the gap. Do not mix all-bedroom and one-bedroom values within a series. The prepared rental.historical_neighborhood_metrics view aggregates all bedroom sizes by room type and stay category, while the current runtime still uses rental.neighborhood_snapshot_metrics WHERE bedrooms=1.

## Project and runtime

Canonical project: /Users/an/Documents/Fall26/data-engineer/final-project
User originally spelled parent /fall26; macOS resolves the casing. Separate from the earlier course project.
Original downloads: /Users/an/Documents/Fall26/data-engineering/project/rawdata — preserve these.

Runtime files:
- web/server.mjs: Node HTTP server, GET /api/bootstrap, static assets, binds 127.0.0.1:3000.
- web/lib/database.mjs: PostgreSQL access with verified TLS and read-only transactions; secrets in ignored .env at project root. Never print its contents.
- web/public/index.html: layout, selector, old Price YoY header, stale Sources and limits.
- web/public/app.js: state, map, connected table, selection, render/updateChart calls and old selector handlers.
- web/public/database-model.js: model adapter and drawHistory; contains LL18 marker and single-series chart code.
- web/public/styles.css: existing light/dark responsive design.
- web/public/vendor/d3.min.js: local D3.

Run from web/: npm start (uses root .env), then http://127.0.0.1:3000 . A server was previously started in tool session 90717, but its current process state was NOT rechecked in this documentation-only turn. Check before starting another process. Backend changes require restarting the appropriate server; frontend files are read from disk per request. Do not kill unrelated processes.

Architecture: raw archives → local cleaner/CSV staging → online AWS PostgreSQL → read-only Node API → browser. Dashboard reads only online PostgreSQL, never raw/clean files, synthetic fixtures, or archive prototypes. No new external app or Sites deployment is needed to maintain this existing local application.

## Database import status

Server in pgAdmin: DE PostgreSQL (AWS)
Database: nyc_rental_explorer; schema: rental
User ran sql/load_all.psql and pasted these matching table counts:
- listing_snapshots: 381,451
- neighborhoods: 230
- market_areas: 182
- residential_monthly: 184,730

The matching totals are user-confirmed. Final per-source ready statuses, invalid-boundary query output and live API behavior after this latest upload were NOT pasted or independently rechecked. Verify these read-only when implementation resumes. Do not re-create the database or re-upload data merely to resume frontend work.

Existing views:
- rental.neighborhood_snapshot_metrics: 1–29-night minimum stays, grouped by room type and bedroom count; suppresses percentiles with fewer than 10 positive quotes; density per polygon km².
- rental.historical_neighborhood_metrics: all bedroom sizes; source_key, snapshot_date, date_basis, date_note, neighborhood_id, neighborhood_name, borough, room_type, stay_category, listing_count, priced_count, median_nightly_price. No quartiles or density columns currently. Stay categories: under_30_nights, 30_plus_nights, unknown.
- rental.residential_latest: latest release per area/category/month, residential source separate.
- rental.source_files has date_basis and date_note additive migration for provenance.

Backend bootstrap currently returns snapshots, simplified neighborhood geometry, one-bedroom short-stay metrics, one-bedroom borough residential history, and source summaries. It does NOT yet return adjacency, date_basis/date_note, or all-bedroom history. Add these through read-only queries where needed; no database schema change is inherently required for adjacency.

## Downloaded and cleaned history

| Snapshot label | Rows |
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

Total 381,451 listing-snapshot rows, not unique properties across time. Within-snapshot IDs are unique; no listings rejected during normalization. All source neighborhoods matched the 230 canonical identities.

Pre-law source: Kaggle godofoutcasts/new-york-city-airbnb-2023-public-data, downloaded original ZIP and metadata. Exactly 42,931 rows, latest review March 6, published July 6, 2023. Matching contemporaneous Cornell March dataset corroborates inference, but CSV lacks last_scraped/scrape_id: **March 6 is provisional**, not verified. Display March 2023 (date inferred); do not call it a July scrape or a 2011–2023 time series. Missing bedrooms/accommodates stay NULL.

Post-law 2023 source: michaelmallari/airbnb-usa-ny-newyork on Hugging Face, revision 965bb58d7f99f418f9a3d3d0a7c30091075a1776, detailed listings, scraped December 4–6, 2023. Both external files in data/raw/external-airbnb-history/.
Remaining nine detailed snapshots in data/raw/inside-airbnb/. December 2025 and January 2026 have zero usable positive price quotes: counts only. Preserve source-release dates separately from actual per-listing scrape dates.

StreetEasy: 184,730 monthly observations, 182 market areas, bedroom categories all/studio/one/two/three_plus, overall coverage January 2010–November 2026. Per-series/month completeness varies. Runtime uses one-bedroom borough context and completed months before the selected Airbnb release; it does not expose all source coverage. Preserve observed zero inventory versus NULL asking rent. No validated neighborhood crosswalk.

## Pipeline and validation

pipeline/clean.py scans nine gzipped detailed snapshots plus two explicit external CSVs, normalizes fields, preserves listing IDs as strings, prices >0 else NULL, minimum stays >=1 else NULL, bounds checks coordinates, and writes per-date JSONL and quality report. Geography combines 233 raw features into 230 identities.
pipeline/export.py emits typed CSVs, source metadata, and transaction-based psql loader. Upserts by source_key/listing_id, checks fingerprints and staged counts, validates geometry before marking ready. No destructive drops/truncations.
pipeline/validate_exports.py checks checksums, headers, row counts, quoting, uniqueness, FK membership, positive prices, monthly dates, closed polygon rings.

Last preparation checks passed: four normalization unit tests; export validator; 11 unique snapshot dates, 381451 rows, zero rejected, one inferred source, fourteen CSV copy steps inside a single transaction. No browser tests were run for the unimplemented redesign. New SQL view execution was left to the user's loader; latest confirmation contains table counts only.

Rebuild only if ingestion changes:
    python3 pipeline/clean.py
    python3 pipeline/export.py
    python3 -m unittest discover -s tests
    python3 pipeline/validate_exports.py

Upload instructions in PGADMIN-HISTORICAL-IMPORT.txt. sql/load_all.psql is for pgAdmin PSQL Tool (client-side \copy), not Query Tool. Existing DB already populated; no upload is needed for frontend-only changes.

Useful records: data/clean/manifest.json, csv-manifest.json; data/reports/quality-report.json, external-history-validation.json; data/raw/external-airbnb-history/README.txt. Earlier historical-download-status/inventory reports may predate the final combined import; clean manifest and quality report are authoritative for this package.

## Constraints and next verification

- User requested no screen recording: prep data/instruct for pgAdmin; do not use GUI automation to access their database or ask them to sign in again.
- Do not expose .env, connection credentials, or SQL passwords. Current connection role may be privileged; do not claim a dedicated read-only role exists. Query wrapper enforces read-only transactions.
- Preserve raw datasets, prototypes in archive, and existing user files; prototypes contain synthetic data and must not become production inputs.
- Nightly prices are advertised quotes, not booking revenue, occupancy, trip totals, or proof of legality. Minimum stays 30+ on Airbnb are not conventional residential leases. Counts are not homes removed from housing supply. No Christmas-specific historical coverage claim.
- When resuming: inspect actual runtime, verify latest database/API read-only, implement approved changes, exercise selection/adjacency/no-data/mobile behavior, confirm policy language/marker gone, and report what was tested. Do not claim browser or live DB checks without running them.
