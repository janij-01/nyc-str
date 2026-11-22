-- Open in pgAdmin, connected to nyc_str. Execute one section at a time.

-- 1. Show the database and the separation of raw and processed data.
SELECT current_database(), version();
SELECT schemaname, tablename FROM pg_tables
WHERE schemaname IN ('raw','clean','audit') ORDER BY 1,2;

-- 2. Show real raw rows without displaying names, addresses or review comments.
SELECT id, host_id, price, minimum_nights, license
FROM raw.listings_20260914 LIMIT 5;
SELECT excel_row, registration_number, booking_service, listing_url_or_listing_number
FROM raw.ose_rows WHERE excel_row::integer BETWEEN 3 AND 9 ORDER BY excel_row::integer;
SELECT source_line, payload::jsonb->>'complaint_type' complaint_type,
       payload::jsonb->'location' nested_location
FROM raw.requests_json LIMIT 1;

-- 3. Show source values beside cleaned prices and registration continuation rows.
SELECT r.id, r.price raw_price, c.price_usd cleaned_price
FROM raw.listings_20260914 r JOIN clean.listings c
  ON c.listing_id=r.id AND c.snapshot_date='2026-09-14'
WHERE r.price<>'' LIMIT 5;
SELECT r.excel_row,r.registration_number raw_registration,
       c.registration_number cleaned_registration,c.airbnb_listing_id
FROM raw.ose_rows r JOIN clean.ose_listings c
  ON c.source_excel_row=r.excel_row::integer
WHERE r.excel_row::integer BETWEEN 3 AND 9 ORDER BY c.source_excel_row;

-- 4. Show counted quality issues and their decisions.
SELECT * FROM audit.quality_issues ORDER BY dataset, check_name;
SELECT count(*) expected_requests FROM clean.requests;
SELECT sum(records) source_census_total FROM clean.complaint_census
WHERE complaint_type='Noise - Residential'
 OR (complaint_type='Special Projects Inspection Team (SPIT)'
     AND descriptor='Illegal Hotel Rooms In Residential Building')
 OR (complaint_type='Consumer Complaint' AND descriptor='Hotel or Motel');

-- 5. Show typed data after initial cleaning.
SELECT request_id,created_at,borough,zip,complaint_group
FROM clean.requests ORDER BY source_line LIMIT 5;
SELECT region_id,zip,month,zori_usd
FROM clean.zori_monthly WHERE state='NY'
ORDER BY region_id,month DESC LIMIT 5;
SELECT snapshot_date,count(*) listing_rows,
       count(*) FILTER (WHERE price_usd IS NULL) missing_prices
FROM clean.listings GROUP BY snapshot_date ORDER BY snapshot_date;
SELECT table_name,column_name,data_type FROM information_schema.columns
WHERE table_schema='clean' AND table_name IN ('listings','requests','zori_monthly')
ORDER BY table_name,ordinal_position;
