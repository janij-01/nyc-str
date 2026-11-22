-- Clean layer, step 2: typed, keyed, de-duplicated tables.
-- Inputs: raw.* (PostgreSQL copies of the source files) and staging.* (311 and ZIP areas
-- flattened from MongoDB by run_cleaning.py). Every rule here is counted in audit.quality_log.

------------------------------------------------------------------ neighbourhoods
CREATE TABLE clean.neighbourhood AS
SELECT btrim(n.neighbourhood) AS neighbourhood_name,
       b.borough_code
FROM raw.airbnb_neighbourhoods n
LEFT JOIN clean.borough b ON lower(b.borough_name) = lower(btrim(n.neighbourhood_group));
ALTER TABLE clean.neighbourhood
  ADD PRIMARY KEY (neighbourhood_name),
  ALTER COLUMN borough_code SET NOT NULL,
  ADD FOREIGN KEY (borough_code) REFERENCES clean.borough;
COMMENT ON TABLE clean.neighbourhood IS 'Inside Airbnb neighbourhoods; polygons stay in MongoDB raw_airbnb_neighbourhoods';

------------------------------------------------------------------ listing snapshots
-- One row per listing per quarterly snapshot. Duplicate (id, snapshot) rows keep the latest scrape.
CREATE TABLE clean.listing_snapshot AS
WITH ranked AS (
  SELECT l.*,
         row_number() OVER (PARTITION BY l.id, l._snapshot_date ORDER BY l.last_scraped DESC NULLS LAST) AS dup_rank
  FROM raw.airbnb_listings l
)
SELECT
  clean.try_bigint(r.id)                          AS listing_id,
  r._snapshot_date                                AS snapshot_date,
  clean.try_date(r.last_scraped)                  AS last_scraped,
  clean.try_bigint(r.host_id)                     AS host_id,
  n.neighbourhood_name,                           -- NULL when the name is not in the neighbourhood list (logged)
  b.borough_code,
  clean.try_numeric(r.latitude)                   AS latitude,
  clean.try_numeric(r.longitude)                  AS longitude,
  NULLIF(btrim(r.property_type), '')              AS property_type,
  NULLIF(btrim(r.room_type), '')                  AS room_type,
  clean.try_int(r.accommodates)                   AS accommodates,
  clean.try_numeric(r.bedrooms)                   AS bedrooms,
  -- $0 or unparseable prices become NULL; blank prices are already NULL
  CASE WHEN clean.try_money(r.price) > 0 THEN clean.try_money(r.price) END AS price_usd,
  clean.try_int(r.minimum_nights)                 AS minimum_nights,
  clean.try_int(r.maximum_nights)                 AS maximum_nights,
  CASE WHEN clean.try_int(r.minimum_nights) < 30  THEN 'short stay (under 30 nights)'
       WHEN clean.try_int(r.minimum_nights) >= 30 THEN '30+ nights' END AS stay_type,
  clean.try_int(r.availability_30)                AS availability_30,
  clean.try_int(r.availability_365)               AS availability_365,
  clean.try_int(r.number_of_reviews)              AS number_of_reviews,
  clean.try_int(r.number_of_reviews_ltm)          AS number_of_reviews_ltm,
  clean.try_date(r.first_review)                  AS first_review,
  clean.try_date(r.last_review)                   AS last_review,
  clean.try_numeric(r.review_scores_rating)       AS review_scores_rating,
  clean.try_int(r.estimated_occupancy_l365d)      AS estimated_occupancy_l365d,
  NULLIF(btrim(r.license), '')                    AS license_raw,
  CASE WHEN NULLIF(btrim(r.license), '') IS NULL THEN 'blank'
       WHEN r.license ~* 'OSE-STRREG-\d+'         THEN 'OSE registration number'
       WHEN r.license ~* 'exempt'                 THEN 'exempt'
       ELSE 'other text' END                      AS license_type,
  upper(substring(r.license from '(?i)OSE-STRREG-\d+')) AS registration_number,
  clean.try_bool(r.instant_bookable)              AS instant_bookable,
  clean.try_int(r.calculated_host_listings_count) AS host_listings_in_snapshot
FROM ranked r
LEFT JOIN clean.borough b ON lower(b.borough_name) = lower(btrim(r.neighbourhood_group_cleansed))
LEFT JOIN clean.neighbourhood n ON n.neighbourhood_name = btrim(r.neighbourhood_cleansed)
WHERE r.dup_rank = 1;

------------------------------------------------------------------ hosts and listings
-- Hosts: attributes from the newest snapshot each host appears in.
CREATE TABLE clean.host AS
SELECT DISTINCT ON (clean.try_bigint(host_id))
  clean.try_bigint(host_id)                       AS host_id,
  NULLIF(btrim(host_name), '')                    AS host_name,
  clean.try_date(host_since)                      AS host_since,
  clean.try_bool(host_is_superhost)               AS host_is_superhost,
  clean.try_int(host_total_listings_count)        AS host_total_listings_count,
  _snapshot_date                                  AS as_of_snapshot
FROM raw.airbnb_listings
WHERE clean.try_bigint(host_id) IS NOT NULL
ORDER BY clean.try_bigint(host_id), _snapshot_date DESC;
ALTER TABLE clean.host ADD PRIMARY KEY (host_id);

-- Listings: one row per listing id, with the attributes from its newest snapshot.
CREATE TABLE clean.listing AS
SELECT DISTINCT ON (listing_id)
  listing_id, host_id, neighbourhood_name, borough_code, latitude, longitude, room_type, property_type,
  min(snapshot_date) OVER (PARTITION BY listing_id) AS first_seen_snapshot,
  max(snapshot_date) OVER (PARTITION BY listing_id) AS last_seen_snapshot,
  count(*)          OVER (PARTITION BY listing_id) AS snapshots_seen
FROM clean.listing_snapshot
ORDER BY listing_id, snapshot_date DESC;
ALTER TABLE clean.listing
  ADD PRIMARY KEY (listing_id),
  ADD FOREIGN KEY (host_id) REFERENCES clean.host,
  ADD FOREIGN KEY (neighbourhood_name) REFERENCES clean.neighbourhood,
  ADD FOREIGN KEY (borough_code) REFERENCES clean.borough;

ALTER TABLE clean.listing_snapshot
  ADD PRIMARY KEY (listing_id, snapshot_date),
  ADD FOREIGN KEY (listing_id) REFERENCES clean.listing,
  ADD FOREIGN KEY (host_id) REFERENCES clean.host,
  ADD FOREIGN KEY (neighbourhood_name) REFERENCES clean.neighbourhood,
  ADD FOREIGN KEY (borough_code) REFERENCES clean.borough;
CREATE INDEX ON clean.listing_snapshot (snapshot_date, stay_type);
COMMENT ON TABLE clean.listing_snapshot IS 'One row per listing per quarterly Inside Airbnb snapshot; stay_type splits at the 30-night line of Local Law 18';

------------------------------------------------------------------ amenities (JSON array -> bridge table)
CREATE FUNCTION clean.try_jsonb(t text) RETURNS jsonb LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN RETURN t::jsonb; EXCEPTION WHEN others THEN RETURN NULL; END $$;

CREATE TABLE staging.listing_amenity_text AS
SELECT DISTINCT clean.try_bigint(l.id) AS listing_id, l._snapshot_date AS snapshot_date, btrim(a.value) AS amenity_name
FROM raw.airbnb_listings l
CROSS JOIN LATERAL jsonb_array_elements_text(
  CASE WHEN jsonb_typeof(clean.try_jsonb(l.amenities)) = 'array' THEN clean.try_jsonb(l.amenities) ELSE '[]'::jsonb END) a
WHERE clean.try_bigint(l.id) IS NOT NULL AND btrim(a.value) <> '';

CREATE TABLE clean.amenity AS
SELECT row_number() OVER (ORDER BY amenity_name)::int AS amenity_id, amenity_name
FROM (SELECT DISTINCT amenity_name FROM staging.listing_amenity_text) d;
ALTER TABLE clean.amenity ADD PRIMARY KEY (amenity_id), ADD UNIQUE (amenity_name);

CREATE TABLE clean.listing_amenity AS
SELECT t.listing_id, t.snapshot_date, a.amenity_id
FROM staging.listing_amenity_text t JOIN clean.amenity a USING (amenity_name)
JOIN clean.listing_snapshot s USING (listing_id, snapshot_date);
ALTER TABLE clean.listing_amenity
  ADD PRIMARY KEY (listing_id, snapshot_date, amenity_id),
  ADD FOREIGN KEY (listing_id, snapshot_date) REFERENCES clean.listing_snapshot,
  ADD FOREIGN KEY (amenity_id) REFERENCES clean.amenity;
DROP TABLE staging.listing_amenity_text;

------------------------------------------------------------------ calendar and reviews
CREATE TABLE clean.calendar_day AS
SELECT clean.try_bigint(listing_id)                                     AS listing_id,
       CASE WHEN "date" ~ '^\d{4}-\d{2}-\d{2}$' THEN "date"::date END   AS calendar_date,
       clean.try_bool(available)                                        AS available,
       clean.try_int(minimum_nights)                                    AS minimum_nights,
       clean.try_int(maximum_nights)                                    AS maximum_nights,
       _snapshot_date                                                   AS snapshot_date
FROM raw.airbnb_calendar;
DELETE FROM clean.calendar_day WHERE listing_id IS NULL OR calendar_date IS NULL;   -- counted in quality log
DELETE FROM clean.calendar_day c WHERE NOT EXISTS (SELECT 1 FROM clean.listing l WHERE l.listing_id = c.listing_id);
ALTER TABLE clean.calendar_day
  ADD PRIMARY KEY (listing_id, calendar_date),
  ADD FOREIGN KEY (listing_id) REFERENCES clean.listing;

CREATE TABLE clean.review AS
SELECT DISTINCT ON (clean.try_bigint(id))
  clean.try_bigint(id)                                              AS review_id,
  clean.try_bigint(listing_id)                                      AS listing_id,
  CASE WHEN "date" ~ '^\d{4}-\d{2}-\d{2}$' THEN "date"::date END    AS review_date,
  clean.try_bigint(reviewer_id)                                     AS reviewer_id,
  NULLIF(btrim(reviewer_name), '')                                  AS reviewer_name,
  NULLIF(btrim(comments), '')                                       AS comments
FROM raw.airbnb_reviews
WHERE clean.try_bigint(id) IS NOT NULL
ORDER BY clean.try_bigint(id), "date" DESC;
DELETE FROM clean.review r WHERE NOT EXISTS (SELECT 1 FROM clean.listing l WHERE l.listing_id = r.listing_id);
ALTER TABLE clean.review
  ADD PRIMARY KEY (review_id),
  ADD FOREIGN KEY (listing_id) REFERENCES clean.listing;

------------------------------------------------------------------ OSE registrations
CREATE TABLE clean.ose_registration AS
SELECT upper(btrim(o.registration_number))            AS registration_number,
       NULLIF(btrim(o.strr_status), '')                AS strr_status,
       clean.try_date(o.registration_expiration_date)  AS expiration_date,
       NULLIF(btrim(o.street_address), '')             AS street_address,
       NULLIF(btrim(o.unit_number), '')                AS unit_number,
       b.borough_code,
       clean.zip5(o.zip)                               AS zip_code,
       clean.try_bigint(o.bin)                         AS bin,
       clean.try_int(o.excel_row)                      AS excel_row
FROM raw.ose_registrations o
LEFT JOIN clean.borough b ON lower(b.borough_name) = lower(btrim(o.borough))
WHERE NULLIF(btrim(o.registration_number), '') IS NOT NULL;
ALTER TABLE clean.ose_registration
  ADD PRIMARY KEY (registration_number),
  ADD FOREIGN KEY (borough_code) REFERENCES clean.borough;

-- Rows that hold only a listing reference belong to the registration above them:
-- a running count of registration numbers groups each registration with its extra rows.
CREATE TABLE clean.registered_listing AS
WITH ordered AS (
  SELECT o.*, clean.try_int(o.excel_row) AS row_no,
         count(NULLIF(btrim(o.registration_number), '')) OVER (ORDER BY clean.try_int(o.excel_row)) AS grp
  FROM raw.ose_registrations o
), filled AS (
  SELECT *, first_value(upper(btrim(registration_number))) OVER (PARTITION BY grp ORDER BY row_no) AS reg_filled
  FROM ordered
)
SELECT row_no                                                     AS excel_row,
       reg_filled                                                 AS registration_number,
       NULLIF(btrim(registration_number), '') IS NULL             AS inherited_from_row_above,
       NULLIF(btrim(booking_service), '')                         AS booking_service,
       NULLIF(btrim(listing_url_or_listing_number), '')           AS listing_ref_raw,
       clean.try_bigint(coalesce(substring(listing_url_or_listing_number from 'rooms/(?:plus/)?(\d+)'),
                                 btrim(listing_url_or_listing_number))) AS listing_ref_id
FROM filled
WHERE grp > 0
  AND (NULLIF(btrim(booking_service), '') IS NOT NULL OR NULLIF(btrim(listing_url_or_listing_number), '') IS NOT NULL);
ALTER TABLE clean.registered_listing
  ADD PRIMARY KEY (excel_row),
  ADD FOREIGN KEY (registration_number) REFERENCES clean.ose_registration;
ALTER TABLE clean.registered_listing ADD COLUMN in_inside_airbnb boolean;
UPDATE clean.registered_listing r
   SET in_inside_airbnb = EXISTS (SELECT 1 FROM clean.listing l WHERE l.listing_id = r.listing_ref_id);
COMMENT ON TABLE clean.registered_listing IS 'One row per listing named on an OSE registration; extra rows inherit the registration above';

------------------------------------------------------------------ ZIP areas (flattened from MongoDB)
CREATE TABLE clean.zip_area AS
SELECT clean.zip5(modzcta) AS modzcta, NULLIF(btrim(label), '') AS label,
       round(clean.try_numeric(pop_est))::int AS pop_est, geometry_type
FROM staging.nyc_modzcta;
ALTER TABLE clean.zip_area ADD PRIMARY KEY (modzcta);

CREATE TABLE clean.zip_code AS
SELECT DISTINCT ON (clean.zip5(z)) clean.zip5(z) AS zip_code, clean.zip5(m.modzcta) AS modzcta
FROM staging.nyc_modzcta m
CROSS JOIN LATERAL unnest(string_to_array(m.zcta, ',')) z
WHERE clean.zip5(z) IS NOT NULL
ORDER BY clean.zip5(z), clean.zip5(m.modzcta);
ALTER TABLE clean.zip_code
  ADD PRIMARY KEY (zip_code),
  ADD FOREIGN KEY (modzcta) REFERENCES clean.zip_area;

------------------------------------------------------------------ Zillow rents: wide -> long, NYC only
CREATE TABLE clean.rent_index AS
SELECT clean.zip5(z."RegionName")               AS zip_code,
       kv.key::date                             AS month,
       round(clean.try_numeric(kv.value), 2)    AS zori_usd,
       z."CountyName"                           AS county_name
FROM raw.zillow_zori z
CROSS JOIN LATERAL jsonb_each_text(to_jsonb(z)) kv
WHERE z."State" = 'NY'
  AND z."CountyName" IN ('New York County', 'Kings County', 'Queens County', 'Bronx County', 'Richmond County')
  AND kv.key ~ '^\d{4}-\d{2}-\d{2}$'
  AND clean.try_numeric(kv.value) IS NOT NULL;
ALTER TABLE clean.rent_index ADD PRIMARY KEY (zip_code, month);
ALTER TABLE clean.rent_index ADD COLUMN in_modzcta boolean;
UPDATE clean.rent_index r SET in_modzcta = EXISTS (SELECT 1 FROM clean.zip_code z WHERE z.zip_code = r.zip_code);
COMMENT ON TABLE clean.rent_index IS 'Zillow Observed Rent Index (USD per month) for NYC ZIP codes, reshaped from one column per month';

------------------------------------------------------------------ 311 (flattened from MongoDB)
CREATE TABLE clean.service_request AS
SELECT DISTINCT ON (clean.try_bigint(s.unique_key))
  clean.try_bigint(s.unique_key)                                              AS unique_key,
  CASE WHEN s.created_date ~ '^\d{4}-\d{2}-\d{2}T' THEN s.created_date::timestamp END AS created_at,
  CASE WHEN s.closed_date  ~ '^\d{4}-\d{2}-\d{2}T' THEN s.closed_date::timestamp  END AS closed_at,
  NULLIF(btrim(s.agency), '')                                                 AS agency,
  s.complaint_type,
  s.descriptor,
  CASE WHEN s.complaint_type = 'Noise - Residential'     THEN 'residential noise'
       WHEN s.descriptor ILIKE '%illegal hotel%'          THEN 'illegal short-term rental'
       ELSE 'hotel or motel consumer complaint' END                           AS complaint_group,
  NULLIF(btrim(s.location_type), '')                                          AS location_type,
  NULLIF(btrim(s.status), '')                                                 AS status,
  NULLIF(btrim(s.resolution_description), '')                                 AS resolution_description,
  clean.zip5(s.incident_zip)                                                  AS incident_zip,
  NULLIF(btrim(s.incident_address), '')                                       AS incident_address,
  b.borough_code,
  NULLIF(btrim(s.community_board), '')                                        AS community_board,
  clean.try_bigint(s.bbl)                                                     AS bbl,
  clean.try_numeric(s.latitude)                                               AS latitude,
  clean.try_numeric(s.longitude)                                              AS longitude,
  clean.try_int(s.field_count)                                                AS source_field_count
FROM staging.nyc311_requests s
LEFT JOIN clean.borough b ON lower(b.borough_name) = lower(btrim(s.borough))
WHERE clean.try_bigint(s.unique_key) IS NOT NULL
ORDER BY clean.try_bigint(s.unique_key), s.created_date DESC;
ALTER TABLE clean.service_request
  ADD PRIMARY KEY (unique_key),
  ADD FOREIGN KEY (borough_code) REFERENCES clean.borough;
CREATE INDEX ON clean.service_request (incident_zip, complaint_group);
COMMENT ON TABLE clean.service_request IS '311 requests flattened from MongoDB raw_nyc311_requests: short-term rental complaints plus residential noise, Mar 16 to Sep 14 2026';
