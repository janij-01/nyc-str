-- 10_serving.sql : build the four serving tables from the clean schema (raw is never touched).
-- Definitions are locked to the Milestone 2 report:
--   short stay  = minimum_nights < 30
--   active      = number_of_reviews_ltm > 0, OR bookable dates on the calendar
--                 (2026-09-14: any available day in clean.calendar; earlier snapshots: availability_365 > 0)
--   valid       = OSE status 'Registered' only
--   match       = OSE number in license first; else Airbnb listing ID in OSE listing links
--   unmatched   = 'potentially unregistered' (not a confirmed violation); 'Exempt' is NOT a match
-- Needs PostGIS (CREATE EXTENSION postgis; available on RDS).
-- If the team's clean table names differ, change only the names in the CLEAN INPUTS list below.
--   clean.listings_snapshot(snapshot_date, listing_id, host_id, host_listings_count, neighbourhood, borough,
--                           latitude, longitude, room_type, price_usd, minimum_nights, availability_365,
--                           number_of_reviews_ltm, license)
--   clean.calendar(listing_id, date, available)            -- 2026-09-14 calendar
--   clean.ose_registrations(registration_number, status, borough, zip)
--   clean.ose_listing_links(registration_number, booking_service, listing_ref)
--   clean.nyc311(unique_key, created_date, complaint_type, descriptor, latitude, longitude)  -- flattened from MongoDB
--   clean.zori_zip_month(zip, month, zori)
--   clean.modzcta(modzcta, zcta, label, pop, geom)                -- ZIP-area polygons, SRID 4326

\set ON_ERROR_STOP on
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS serving;

-- ---------- staging: ZIP for every listing-snapshot (point in polygon)
DROP TABLE IF EXISTS staging.listing_zip;
CREATE TABLE staging.listing_zip AS
SELECT l.listing_id, l.snapshot_date, z.modzcta
FROM clean.listings_snapshot l
LEFT JOIN clean.modzcta z
  ON ST_Contains(z.geom, ST_SetSRID(ST_MakePoint(l.longitude, l.latitude), 4326));
-- MODZCTA polygons do not overlap; keep one row per listing-snapshot defensively
DELETE FROM staging.listing_zip a USING staging.listing_zip b
 WHERE a.ctid < b.ctid AND a.listing_id = b.listing_id AND a.snapshot_date = b.snapshot_date;
ALTER TABLE staging.listing_zip ADD PRIMARY KEY (listing_id, snapshot_date);

-- ---------- staging: listings with at least one bookable day on the Sep 2026 calendar
DROP TABLE IF EXISTS staging.calendar_open;
CREATE TABLE staging.calendar_open AS
SELECT DISTINCT listing_id FROM clean.calendar WHERE available;
ALTER TABLE staging.calendar_open ADD PRIMARY KEY (listing_id);

-- ---------- staging: Airbnb listing IDs parsed from OSE listing links
DROP TABLE IF EXISTS staging.ose_airbnb_ids;
CREATE TABLE staging.ose_airbnb_ids AS
SELECT DISTINCT ON (airbnb_id) airbnb_id, registration_number
FROM (
  SELECT registration_number,
         COALESCE(substring(listing_ref FROM 'airbnb\.[^/]+/(?:h/|rooms/(?:plus/)?)?([0-9]{4,})'),
                  CASE WHEN lower(trim(booking_service)) = 'airbnb' AND trim(listing_ref) ~ '^[0-9]{4,}$'
                       THEN trim(listing_ref) END)::bigint AS airbnb_id
  FROM clean.ose_listing_links) t
WHERE airbnb_id IS NOT NULL
ORDER BY airbnb_id, registration_number;

-- ---------- staging: one row per listing-snapshot with stay type, activity and match result
DROP TABLE IF EXISTS staging.listing_enriched;
CREATE TABLE staging.listing_enriched AS
WITH base AS (
  SELECT l.*, z.modzcta,
         CASE WHEN l.minimum_nights IS NULL THEN NULL
              WHEN l.minimum_nights < 30 THEN 'short' ELSE '30plus' END AS stay_type,
         (l.number_of_reviews_ltm > 0
          OR (l.snapshot_date = DATE '2026-09-14' AND c.listing_id IS NOT NULL)
          OR (l.snapshot_date <> DATE '2026-09-14' AND l.availability_365 > 0)) AS is_active,
         substring(upper(l.license) FROM 'OSE-STRREG-[0-9]+') AS license_ose
  FROM clean.listings_snapshot l
  JOIN staging.listing_zip z USING (listing_id, snapshot_date)
  LEFT JOIN staging.calendar_open c ON c.listing_id = l.listing_id AND l.snapshot_date = DATE '2026-09-14'
)
SELECT b.*,
       COALESCE(rl.registration_number, ri.registration_number) AS matched_registration,
       CASE WHEN rl.registration_number IS NOT NULL THEN 'license number'
            WHEN ri.registration_number IS NOT NULL THEN 'listing id' END AS match_method,
       COALESCE(rl.status, r2.status) AS registration_status,
       CASE WHEN COALESCE(rl.status, r2.status) = 'Registered' THEN 'matched: Registered'
            WHEN COALESCE(rl.status, r2.status) IS NOT NULL THEN 'matched: expired/terminated/revoked'
            WHEN b.license ILIKE '%exempt%' THEN 'Exempt'
            ELSE 'potentially unregistered' END AS match_category,
       CASE WHEN b.host_listings_count <= 1 THEN '1 listing'
            WHEN b.host_listings_count <= 5 THEN '2-5 listings'
            WHEN b.host_listings_count >= 6 THEN '6+ listings' END AS host_size
FROM base b
LEFT JOIN clean.ose_registrations rl ON rl.registration_number = b.license_ose
LEFT JOIN staging.ose_airbnb_ids ri ON rl.registration_number IS NULL AND ri.airbnb_id = b.listing_id
LEFT JOIN clean.ose_registrations r2 ON r2.registration_number = ri.registration_number;
ALTER TABLE staging.listing_enriched ADD PRIMARY KEY (listing_id, snapshot_date);

-- ---------- staging: ZIP-code -> MODZCTA lookup (for OSE and Zillow ZIPs)
DROP TABLE IF EXISTS staging.zip_to_modzcta;
CREATE TABLE staging.zip_to_modzcta AS
-- zcta lists the census ZCTAs; label also lists postal ZIPs folded into the area (e.g. 11249 -> 11211)
SELECT DISTINCT ON (trim(zip)) trim(zip) AS zip, modzcta
FROM clean.modzcta, unnest(string_to_array(zcta || ',' || COALESCE(label, ''), ',')) AS zip
WHERE trim(zip) <> ''
ORDER BY trim(zip), modzcta;


-- ---------- staging: one borough per ZIP area (most common borough of its listings, else of its OSE registrations)
DROP TABLE IF EXISTS staging.zip_borough;
CREATE TABLE staging.zip_borough AS
SELECT z.modzcta,
       COALESCE((SELECT mode() WITHIN GROUP (ORDER BY e.borough) FROM staging.listing_enriched e WHERE e.modzcta = z.modzcta),
                (SELECT initcap(mode() WITHIN GROUP (ORDER BY r.borough)) FROM clean.ose_registrations r
                   JOIN staging.zip_to_modzcta m ON m.zip = left(trim(r.zip), 5) WHERE m.modzcta = z.modzcta)) AS borough
FROM clean.modzcta z;
ALTER TABLE staging.zip_borough ADD PRIMARY KEY (modzcta);

-- ---------- staging: 311 complaints with ZIP (point in polygon)
DROP TABLE IF EXISTS staging.complaint_zip;
CREATE TABLE staging.complaint_zip AS
SELECT DISTINCT ON (c.unique_key) c.unique_key, c.created_date,
       CASE WHEN c.complaint_type = 'Noise - Residential' THEN 'residential noise'
            WHEN c.descriptor = 'Illegal Hotel Rooms In Residential Building' THEN 'illegal hotel'
            ELSE 'other' END AS category,
       z.modzcta
FROM clean.nyc311 c
LEFT JOIN clean.modzcta z
  ON ST_Contains(z.geom, ST_SetSRID(ST_MakePoint(c.longitude, c.latitude), 4326))
ORDER BY c.unique_key;

-- =================== SERVING TABLES ===================

-- Q1: one row per ZIP area, active short-stay listings vs valid registrations (Sep 14, 2026)
DROP TABLE IF EXISTS serving.q1_zip_supply;
CREATE TABLE serving.q1_zip_supply AS
WITH lst AS (
  SELECT modzcta, count(*) AS active_short_listings
  FROM staging.listing_enriched
  WHERE snapshot_date = DATE '2026-09-14' AND is_active AND stay_type = 'short' AND modzcta IS NOT NULL
  GROUP BY modzcta),
reg AS (
  SELECT m.modzcta, count(*) AS valid_registrations
  FROM clean.ose_registrations r JOIN staging.zip_to_modzcta m ON m.zip = left(trim(r.zip), 5)
  WHERE r.status = 'Registered' GROUP BY m.modzcta)
SELECT z.modzcta, z.pop, b.borough,
       COALESCE(lst.active_short_listings, 0) AS active_short_listings,
       COALESCE(reg.valid_registrations, 0)   AS valid_registrations
FROM clean.modzcta z JOIN staging.zip_borough b USING (modzcta) LEFT JOIN lst USING (modzcta) LEFT JOIN reg USING (modzcta);
ALTER TABLE serving.q1_zip_supply ADD PRIMARY KEY (modzcta);

-- Q2: one row per active short-stay listing on Sep 14, 2026, with its match result
DROP TABLE IF EXISTS serving.q2_short_listings;
CREATE TABLE serving.q2_short_listings AS
SELECT listing_id, modzcta, borough, neighbourhood, room_type, price_usd,
       host_id, host_listings_count, host_size, license, license_ose,
       match_method, matched_registration, registration_status, match_category
FROM staging.listing_enriched
WHERE snapshot_date = DATE '2026-09-14' AND is_active AND stay_type = 'short';
ALTER TABLE serving.q2_short_listings ADD PRIMARY KEY (listing_id);

-- Q3: 30+ night supply per snapshot, by neighbourhood and by host
DROP TABLE IF EXISTS serving.q3_midterm_supply;
CREATE TABLE serving.q3_midterm_supply AS
SELECT snapshot_date, 'neighbourhood' AS group_type, borough || ' / ' || neighbourhood AS group_key,
       count(*) AS active_listings,
       count(*) FILTER (WHERE stay_type = '30plus') AS active_30plus,
       round(count(*) FILTER (WHERE stay_type = '30plus')::numeric / count(*), 4) AS share_30plus
FROM staging.listing_enriched WHERE is_active AND stay_type IS NOT NULL
GROUP BY snapshot_date, borough, neighbourhood
UNION ALL
SELECT snapshot_date, 'host', host_id::text, count(*),
       count(*) FILTER (WHERE stay_type = '30plus'),
       round(count(*) FILTER (WHERE stay_type = '30plus')::numeric / count(*), 4)
FROM staging.listing_enriched WHERE is_active AND stay_type IS NOT NULL
GROUP BY snapshot_date, host_id;
ALTER TABLE serving.q3_midterm_supply ADD PRIMARY KEY (snapshot_date, group_type, group_key);

-- Q4: one row per ZIP area; complaints and rents over Mar 16 - Sep 14, 2026 (between the last two snapshots)
DROP TABLE IF EXISTS serving.q4_zip_outcomes;
CREATE TABLE serving.q4_zip_outcomes AS
WITH lst AS (
  SELECT modzcta,
         count(*) FILTER (WHERE stay_type = 'short' AND match_category = 'potentially unregistered') AS unregistered_short,
         count(*) FILTER (WHERE stay_type = '30plus') AS active_30plus
  FROM staging.listing_enriched
  WHERE snapshot_date = DATE '2026-09-14' AND is_active AND modzcta IS NOT NULL
  GROUP BY modzcta),
cmp AS (
  SELECT modzcta,
         count(*) FILTER (WHERE category = 'illegal hotel')     AS illegal_hotel_complaints,
         count(*) FILTER (WHERE category = 'residential noise') AS noise_complaints
  FROM staging.complaint_zip
  WHERE created_date >= DATE '2026-03-16' AND created_date < DATE '2026-09-15' AND modzcta IS NOT NULL
  GROUP BY modzcta),
rent AS (
  SELECT m.modzcta,
         avg(zori) FILTER (WHERE month = DATE '2026-03-31') AS zori_start,
         avg(zori) FILTER (WHERE month = DATE '2026-09-30') AS zori_end
  FROM clean.zori_zip_month r JOIN staging.zip_to_modzcta m ON m.zip = r.zip
  GROUP BY m.modzcta)
SELECT z.modzcta, z.pop, b.borough,
       COALESCE(lst.unregistered_short, 0)       AS unregistered_short,
       COALESCE(lst.active_30plus, 0)            AS active_30plus,
       COALESCE(cmp.illegal_hotel_complaints, 0) AS illegal_hotel_complaints,
       COALESCE(cmp.noise_complaints, 0)         AS noise_complaints,
       round(rent.zori_start, 2) AS zori_start_mar2026,
       round(rent.zori_end, 2)   AS zori_end_sep2026,
       round(rent.zori_end / NULLIF(rent.zori_start, 0) - 1, 4) AS zori_growth,
       round(1000.0 * COALESCE(lst.unregistered_short, 0) / NULLIF(z.pop, 0), 3)       AS unregistered_per_1k,
       round(1000.0 * COALESCE(lst.active_30plus, 0) / NULLIF(z.pop, 0), 3)            AS midterm_per_1k,
       round(1000.0 * COALESCE(cmp.illegal_hotel_complaints, 0) / NULLIF(z.pop, 0), 3) AS illegal_hotel_per_1k,
       round(1000.0 * COALESCE(cmp.noise_complaints, 0) / NULLIF(z.pop, 0), 3)         AS noise_per_1k
FROM clean.modzcta z JOIN staging.zip_borough b USING (modzcta) LEFT JOIN lst USING (modzcta) LEFT JOIN cmp USING (modzcta) LEFT JOIN rent USING (modzcta);
ALTER TABLE serving.q4_zip_outcomes ADD PRIMARY KEY (modzcta);
