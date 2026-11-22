-- Queries to run in pgAdmin (database nyc_str) while recording the Milestone 2 video.
-- Each block is one shot; run them one at a time.

-- E4  Where the data is stored: the four layers and their tables
SELECT table_schema AS layer, table_name
FROM information_schema.tables
WHERE table_schema IN ('raw', 'staging', 'clean', 'audit')
ORDER BY 1, 2;

-- E3  Ingestion proof: rows in each file vs rows loaded
SELECT target, source_file, source_records, loaded_records, status, seconds
FROM audit.load_log ORDER BY load_id;

-- E2  Raw data as published: prices are text, license is free text
SELECT id, _snapshot_date, price, minimum_nights, license, room_type
FROM raw.airbnb_listings
WHERE license IS NOT NULL
LIMIT 10;

-- E2  Raw OSE sheet: rows with only a listing number belong to the registration above
SELECT excel_row, registration_number, strr_status, booking_service, listing_url_or_listing_number
FROM raw.ose_registrations ORDER BY excel_row::int LIMIT 12;

-- E2  Raw Zillow file is wide: one column per month
SELECT "RegionName", "City", "2026-07-31", "2026-08-31", "2026-09-30"
FROM raw.zillow_zori WHERE "State" = 'NY' AND "City" = 'New York' LIMIT 5;

-- E5  Data quality: critical checks vs recoverable issues, with counts and handling
SELECT check_id, severity, dataset, issue, rows_affected, handling
FROM audit.quality_log
WHERE run_id = (SELECT max(run_id) FROM audit.quality_log)
ORDER BY severity, check_id;

-- E6  After cleaning: typed price, stay type and license category per snapshot
SELECT snapshot_date, stay_type, count(*) AS listings,
       round(avg(price_usd), 0) AS avg_price_usd,
       count(*) FILTER (WHERE license_type = 'OSE registration number') AS shows_ose_number
FROM clean.listing_snapshot
GROUP BY 1, 2 ORDER BY 1, 2;

-- E6  After cleaning: OSE extra rows now carry their registration
SELECT excel_row, registration_number, inherited_from_row_above, booking_service, listing_ref_id, in_inside_airbnb
FROM clean.registered_listing ORDER BY excel_row LIMIT 12;

-- E6  After cleaning: 311 documents flattened into a typed table
SELECT complaint_group, count(*) AS requests,
       count(*) FILTER (WHERE incident_zip IS NULL) AS no_zip,
       min(created_at)::date AS first_day, max(created_at)::date AS last_day
FROM clean.service_request GROUP BY 1 ORDER BY 2 DESC;

-- E6  After cleaning: Zillow reshaped to one row per ZIP and month
SELECT zip_code, month, zori_usd FROM clean.rent_index
WHERE zip_code = '10002' ORDER BY month DESC LIMIT 6;
