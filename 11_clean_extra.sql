-- 11_clean_extra.sql : raw -> clean for the sources added by load_raw.py, in SQL.
-- Produces exactly the clean inputs that 10_serving.sql expects, so 10_serving.sql runs unchanged.
-- Raw tables are only read. Existing team tables (raw.listings, clean.listings,
-- clean.str_registrations, clean.registration_listings) are only read as well.
-- Needs PostGIS:  CREATE EXTENSION IF NOT EXISTS postgis;

\set ON_ERROR_STOP on
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE SCHEMA IF NOT EXISTS clean;
CREATE SCHEMA IF NOT EXISTS audit;

-- ---------- listings: four snapshots in one table
-- 2026-09-14 comes from the team's raw.listings; the three earlier snapshots from raw.listings_history.
DROP TABLE IF EXISTS clean.listings_snapshot CASCADE;
CREATE TABLE clean.listings_snapshot AS
WITH src AS (
  SELECT snapshot_date, id, host_id, calculated_host_listings_count, neighbourhood_cleansed,
         neighbourhood_group_cleansed, latitude, longitude, room_type, price, minimum_nights,
         availability_365, number_of_reviews_ltm, license
  FROM raw.listings_history
  UNION ALL
  SELECT '2026-09-14', id, host_id, calculated_host_listings_count, neighbourhood_cleansed,
         neighbourhood_group_cleansed, latitude, longitude, room_type, price, minimum_nights,
         availability_365, number_of_reviews_ltm, license
  FROM raw.listings)
SELECT snapshot_date::date                                        AS snapshot_date,
       id::bigint                                                 AS listing_id,
       NULLIF(trim(host_id), '')::bigint                          AS host_id,
       NULLIF(trim(calculated_host_listings_count), '')::int      AS host_listings_count,
       NULLIF(trim(neighbourhood_cleansed), '')                   AS neighbourhood,
       NULLIF(trim(neighbourhood_group_cleansed), '')             AS borough,
       NULLIF(trim(latitude), '')::double precision               AS latitude,
       NULLIF(trim(longitude), '')::double precision              AS longitude,
       NULLIF(trim(room_type), '')                                AS room_type,
       NULLIF(regexp_replace(coalesce(price, ''), '[$,\s]', '', 'g'), '')::numeric(10,2) AS price_usd,
       NULLIF(trim(minimum_nights), '')::int                      AS minimum_nights,
       NULLIF(trim(availability_365), '')::int                    AS availability_365,
       NULLIF(trim(number_of_reviews_ltm), '')::int               AS number_of_reviews_ltm,
       NULLIF(trim(license), '')                                  AS license
FROM src
WHERE id ~ '^[0-9]+$';
ALTER TABLE clean.listings_snapshot ADD PRIMARY KEY (listing_id, snapshot_date);

-- ---------- calendar (2026-09-14 snapshot)
DROP TABLE IF EXISTS clean.calendar CASCADE;
CREATE TABLE clean.calendar AS
SELECT listing_id::bigint AS listing_id, date::date AS date, (available = 't') AS available
FROM raw.calendar;
ALTER TABLE clean.calendar ADD PRIMARY KEY (listing_id, date);

-- ---------- OSE: views over the team's existing clean tables (names 10_serving.sql expects)
CREATE OR REPLACE VIEW clean.ose_registrations AS
SELECT registration_number, strr_status AS status, borough, zip, bin
FROM clean.str_registrations;

CREATE OR REPLACE VIEW clean.ose_listing_links AS
SELECT registration_number, booking_service, listing_url AS listing_ref
FROM clean.registration_listings;

-- ---------- 311: flatten the documents
-- Residential noise: only 2026-03-16 to 2026-09-14 (the Q4 window; Atlas free tier cannot hold the full year).
-- Illegal hotel rooms: from MongoDB complaints_311_clean when it was copied, otherwise from the shared-folder file.
-- Hotel or motel (consumer complaint): from the file, all dates.
DROP TABLE IF EXISTS clean.nyc311 CASCADE;
CREATE TABLE clean.nyc311 AS
WITH mongo_has_rows AS (SELECT EXISTS (SELECT 1 FROM raw.complaints_311_mongo) AS yes),
docs AS (
  SELECT doc, 'file' AS src FROM raw.nyc311_requests
  WHERE doc->>'complaint_type' <> 'Special Projects Inspection Team (SPIT)'
     OR NOT (SELECT yes FROM mongo_has_rows)
  UNION ALL
  SELECT doc, 'mongo' FROM raw.complaints_311_mongo),
flat AS (
  SELECT (doc->>'unique_key')::bigint                                   AS unique_key,
         (doc->>'created_date')::timestamp                              AS created_date,
         doc->>'complaint_type'                                         AS complaint_type,
         doc->>'descriptor'                                             AS descriptor,
         NULLIF(doc->>'incident_zip', '')                               AS incident_zip,
         NULLIF(doc->>'borough', '')                                    AS borough,
         COALESCE(NULLIF(doc->>'latitude', ''),  doc->'location'->'coordinates'->>1)::double precision AS latitude,
         COALESCE(NULLIF(doc->>'longitude', ''), doc->'location'->'coordinates'->>0)::double precision AS longitude,
         src
  FROM docs)
SELECT DISTINCT ON (unique_key) unique_key, created_date, complaint_type, descriptor, incident_zip, borough,
       latitude, longitude, src
FROM flat
WHERE complaint_type <> 'Noise - Residential'
   OR (created_date >= DATE '2026-03-16' AND created_date < DATE '2026-09-15')
ORDER BY unique_key, src DESC;   -- 'mongo' wins over 'file' for the same complaint
ALTER TABLE clean.nyc311 ADD PRIMARY KEY (unique_key);

-- ---------- Zillow ZORI: wide -> long (one row per ZIP and month), New York State ZIPs
DROP TABLE IF EXISTS clean.zori_zip_month CASCADE;
CREATE TABLE clean.zori_zip_month AS
SELECT lpad(z.regionname, 5, '0')                        AS zip,
       to_date(substr(kv.key, 3), 'YYYY_MM_DD')          AS month,
       kv.value::numeric                                 AS zori
FROM raw.zori z,
     jsonb_each_text(to_jsonb(z)) AS kv
WHERE z.state = 'NY'
  AND kv.key ~ '^c_[0-9]{4}_[0-9]{2}_[0-9]{2}$'
  AND NULLIF(kv.value, '') IS NOT NULL;
ALTER TABLE clean.zori_zip_month ADD PRIMARY KEY (zip, month);

-- ---------- MODZCTA polygons
DROP TABLE IF EXISTS clean.modzcta CASCADE;
CREATE TABLE clean.modzcta AS
SELECT feature->'properties'->>'modzcta'                AS modzcta,
       feature->'properties'->>'zcta'                   AS zcta,
       feature->'properties'->>'label'                  AS label,   -- label also lists ZIPs folded into this area (e.g. 11249 in 11211)
       (feature->'properties'->>'pop_est')::int         AS pop,
       ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(feature->>'geometry'), 4326)) AS geom
FROM raw.modzcta_features;
ALTER TABLE clean.modzcta ADD PRIMARY KEY (modzcta);
CREATE INDEX ON clean.modzcta USING gist (geom);

-- ---------- row counts (compare with the Milestone 2 report)
SELECT 'clean.listings_snapshot' AS tbl, snapshot_date::text AS part, count(*) AS rows
  FROM clean.listings_snapshot GROUP BY snapshot_date
UNION ALL SELECT 'clean.calendar', NULL, count(*) FROM clean.calendar
UNION ALL SELECT 'clean.nyc311', src || ' / ' || complaint_type, count(*) FROM clean.nyc311 GROUP BY src, complaint_type
UNION ALL SELECT 'clean.nyc311', 'total', count(*) FROM clean.nyc311
UNION ALL SELECT 'clean.zori_zip_month', NULL, count(*) FROM clean.zori_zip_month
UNION ALL SELECT 'clean.modzcta', NULL, count(*) FROM clean.modzcta
UNION ALL SELECT 'clean.ose_registrations', NULL, count(*) FROM clean.ose_registrations
UNION ALL SELECT 'clean.ose_listing_links', NULL, count(*) FROM clean.ose_listing_links
ORDER BY 1, 2;
