\set ON_ERROR_STOP on
\timing on
BEGIN;
SET LOCAL datestyle = 'ISO, MDY';

-- Helpers return NULL for unusable inputs; audit checks count those outcomes.
CREATE FUNCTION clean.number(v text) RETURNS numeric LANGUAGE sql IMMUTABLE AS $$
 SELECT CASE WHEN btrim(v) ~ '^[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)$' THEN btrim(v)::numeric END
$$;
CREATE FUNCTION clean.day(v text) RETURNS date LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN RETURN nullif(btrim(v),'')::date;
EXCEPTION WHEN others THEN RETURN NULL; END $$;
CREATE FUNCTION clean.moment(v text) RETURNS timestamp LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN RETURN nullif(btrim(v),'')::timestamp;
EXCEPTION WHEN others THEN RETURN NULL; END $$;

-- Select shared fields explicitly: the oldest snapshot has a different schema.
CREATE TABLE clean.listings AS
WITH combined AS (
 SELECT DATE '2025-12-04' snapshot_date,id,host_id,neighbourhood_group_cleansed,neighbourhood_cleansed,latitude,longitude,room_type,price,minimum_nights,availability_365,last_review,license,calculated_host_listings_count FROM raw.listings_20251204
 UNION ALL SELECT DATE '2026-03-16',id,host_id,neighbourhood_group_cleansed,neighbourhood_cleansed,latitude,longitude,room_type,price,minimum_nights,availability_365,last_review,license,calculated_host_listings_count FROM raw.listings_20260316
 UNION ALL SELECT DATE '2026-06-14',id,host_id,neighbourhood_group_cleansed,neighbourhood_cleansed,latitude,longitude,room_type,price,minimum_nights,availability_365,last_review,license,calculated_host_listings_count FROM raw.listings_20260614
 UNION ALL SELECT DATE '2026-09-14',id,host_id,neighbourhood_group_cleansed,neighbourhood_cleansed,latitude,longitude,room_type,price,minimum_nights,availability_365,last_review,license,calculated_host_listings_count FROM raw.listings_20260914
), typed AS (
 SELECT snapshot_date,nullif(btrim(id),'') listing_id,nullif(btrim(host_id),'') host_id,
 nullif(upper(btrim(neighbourhood_group_cleansed)),'') borough,
 nullif(btrim(neighbourhood_cleansed),'') neighbourhood,
 clean.number(latitude) latitude, clean.number(longitude) longitude,
 nullif(btrim(room_type),'') room_type,
 clean.number(replace(replace(btrim(price),'$',''),',','')) price_usd,
 clean.number(minimum_nights) minimum_nights,
 clean.number(availability_365) availability_365,clean.day(last_review) last_review,
 nullif(upper(btrim(license)),'') license,
 clean.number(calculated_host_listings_count) host_portfolio_in_snapshot
 FROM combined
)
SELECT *, CASE WHEN minimum_nights < 1 OR minimum_nights <> trunc(minimum_nights) THEN true ELSE false END invalid_minimum_nights,
 (latitude IS NULL OR longitude IS NULL OR latitude NOT BETWEEN -90 AND 90 OR longitude NOT BETWEEN -180 AND 180) invalid_coordinates,
 CASE WHEN minimum_nights >= 30 THEN '30_plus' WHEN minimum_nights >= 1 THEN 'under_30' ELSE 'unknown' END stay_category,
 (availability_365 > 0 OR last_review BETWEEN snapshot_date - 90 AND snapshot_date) active_proxy
FROM typed;
-- Enforce keys only after raw ingestion, fail clearly rather than silently deduplicate.
ALTER TABLE clean.listings ALTER COLUMN listing_id SET NOT NULL;
CREATE UNIQUE INDEX listings_snapshot_key ON clean.listings(snapshot_date,listing_id);

-- Preserve workbook order and fill context only inside a registration block.
CREATE TABLE clean.ose_listings AS
WITH numbered AS (
 SELECT *,sum(CASE WHEN nullif(btrim(registration_number),'') IS NOT NULL THEN 1 ELSE 0 END)
 OVER (ORDER BY excel_row::integer) AS block
 FROM raw.ose_rows
), filled AS (
 SELECT excel_row::integer source_excel_row,
 first_value(nullif(btrim(registration_number),'')) OVER w registration_number,
 first_value(nullif(btrim(strr_status),'')) OVER w registration_status,
 first_value(nullif(btrim(registration_expiration_date),'')) OVER w expiration_date,
 first_value(nullif(btrim(street_address),'')) OVER w street_address,
 first_value(nullif(btrim(unit_number),'')) OVER w unit_number,
 first_value(nullif(btrim(borough),'')) OVER w borough,
 first_value(nullif(btrim(zip),'')) OVER w zip,
 first_value(nullif(btrim(bin),'')) OVER w bin,
 nullif(btrim(booking_service),'') booking_service,
 nullif(btrim(listing_url_or_listing_number),'') listing_reference
 FROM numbered WINDOW w AS (PARTITION BY block ORDER BY excel_row::integer ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
)
SELECT source_excel_row,upper(registration_number) registration_number,
 upper(registration_status) registration_status,clean.day(expiration_date) expiration_date,
 street_address,unit_number,upper(borough) borough,
 CASE WHEN zip ~ '^[0-9]{5}$' THEN zip END zip, bin,upper(booking_service) booking_service,listing_reference,
 CASE WHEN upper(booking_service) = 'AIRBNB' THEN
  CASE WHEN listing_reference ~ '^[0-9]+$' THEN listing_reference
  ELSE substring(listing_reference FROM '/rooms/([0-9]+)') END END airbnb_listing_id
FROM filled;
CREATE UNIQUE INDEX ose_source_row ON clean.ose_listings(source_excel_row);

CREATE TABLE clean.calendar AS SELECT nullif(listing_id,'') listing_id,clean.day(date) calendar_date,
 CASE available WHEN 't' THEN true WHEN 'f' THEN false END available,
 clean.number(minimum_nights) minimum_nights,clean.number(maximum_nights) maximum_nights
FROM raw.calendar_20260914;
ALTER TABLE clean.calendar ALTER COLUMN listing_id SET NOT NULL;
ALTER TABLE clean.calendar ALTER COLUMN calendar_date SET NOT NULL;
ALTER TABLE clean.calendar ADD COLUMN invalid_night_bounds boolean GENERATED ALWAYS AS
 (minimum_nights IS NULL OR maximum_nights IS NULL OR minimum_nights<1 OR maximum_nights<minimum_nights) STORED;
CREATE UNIQUE INDEX calendar_key ON clean.calendar(listing_id,calendar_date);

CREATE TABLE clean.reviews AS SELECT nullif(id,'') review_id,nullif(listing_id,'') listing_id,
 clean.day(date) review_date,nullif(reviewer_id,'') reviewer_id
FROM raw.reviews_20260914;
ALTER TABLE clean.reviews ALTER COLUMN review_id SET NOT NULL;
CREATE UNIQUE INDEX reviews_key ON clean.reviews(review_id);

-- JSONB captures native nested location objects; exact JSON remains in raw/Drive.
CREATE TABLE clean.requests AS
WITH parsed AS MATERIALIZED (SELECT source_line::bigint source_line,payload::jsonb j FROM raw.requests_json)
SELECT source_line,nullif(j->>'unique_key','') request_id,
 clean.moment(j->>'created_date') created_at,clean.moment(j->>'closed_date') closed_at,
 nullif(upper(btrim(j->>'borough')),'') borough,
 CASE WHEN btrim(j->>'incident_zip') ~ '^[0-9]{5}$' THEN btrim(j->>'incident_zip') END zip,
 nullif(btrim(j->>'complaint_type'),'') complaint_type,nullif(btrim(j->>'descriptor'),'') descriptor,
 clean.number(j->>'latitude') latitude,clean.number(j->>'longitude') longitude,
 j->'location' location_json,
 CASE WHEN j->>'complaint_type' = 'Noise - Residential' THEN 'residential_noise'
 WHEN j->>'complaint_type' = 'Special Projects Inspection Team (SPIT)' AND j->>'descriptor' = 'Illegal Hotel Rooms In Residential Building' THEN 'illegal_hotel_complaint'
 ELSE 'hotel_consumer_complaint' END complaint_group
FROM parsed;
ALTER TABLE clean.requests ADD COLUMN invalid_resolution_time boolean GENERATED ALWAYS AS (closed_at<created_at) STORED;
ALTER TABLE clean.requests ALTER COLUMN request_id SET NOT NULL;
CREATE UNIQUE INDEX requests_key ON clean.requests(request_id);

CREATE TABLE clean.zip_features AS
SELECT f->'properties'->>'modzcta' modzcta,f->'properties' properties,f->'geometry' geometry
FROM raw.zip_document CROSS JOIN LATERAL jsonb_array_elements(payload::jsonb->'features') f;
CREATE UNIQUE INDEX zip_key ON clean.zip_features(modzcta);
CREATE TABLE clean.neighbourhood_features AS
SELECT f->'properties'->>'neighbourhood_group' borough,f->'properties'->>'neighbourhood' neighbourhood,
 f->'geometry' geometry
FROM raw.neighbourhood_document CROSS JOIN LATERAL jsonb_array_elements(payload::jsonb->'features') f;
CREATE TABLE clean.neighbourhoods AS
SELECT nullif(upper(btrim(neighbourhood_group)),'') borough,nullif(btrim(neighbourhood),'') neighbourhood
FROM raw.neighbourhoods_20260914;
CREATE UNIQUE INDEX neighbourhood_key ON clean.neighbourhoods(borough,neighbourhood);

-- Retain all national ZIP rows; scope to NYC during later spatial integration.
CREATE TABLE clean.zori_monthly AS
SELECT z.regionid region_id,lpad(z.regionname,5,'0') zip,z.state,z.city,z.countyname,
 replace(e.key,'_','-')::date AS month,clean.number(e.value) zori_usd
FROM raw.zori z CROSS JOIN LATERAL jsonb_each_text(to_jsonb(z)) e
WHERE e.key ~ '^[0-9]{4}_[0-9]{2}_[0-9]{2}$';
CREATE UNIQUE INDEX zori_key ON clean.zori_monthly(region_id,month);

CREATE TABLE clean.complaint_census AS
SELECT j->>'complaint_type' complaint_type,j->>'descriptor' descriptor,clean.number(j->>'n') records
FROM raw.complaint_census_document CROSS JOIN LATERAL jsonb_array_elements(payload::jsonb) j;

CREATE TABLE audit.quality_issues (
 dataset text,check_name text,severity text,affected_rows bigint,decision text
);
INSERT INTO audit.quality_issues
SELECT 'listings','Missing price, latest snapshot','recoverable',count(*),'Keep NULL; exclude from price summaries only, never impute zero.' FROM clean.listings WHERE snapshot_date='2026-09-14' AND price_usd IS NULL
UNION ALL SELECT 'listings','Missing license, latest snapshot','recoverable',count(*),'Keep NULL; lack of an exact match does not prove illegal operation.' FROM clean.listings WHERE snapshot_date='2026-09-14' AND license IS NULL
UNION ALL SELECT 'listings','Missing last review, latest snapshot','recoverable',count(*),'Keep NULL; use availability OR review as activity proxy.' FROM clean.listings WHERE snapshot_date='2026-09-14' AND last_review IS NULL
UNION ALL SELECT 'listings','Invalid minimum nights','recoverable',count(*),'Flag records; do not infer stay category from invalid minimum nights.' FROM clean.listings WHERE invalid_minimum_nights
UNION ALL SELECT 'listings','Invalid or missing coordinates','recoverable',count(*),'Retain row; exclude from spatial joins until resolved.' FROM clean.listings WHERE invalid_coordinates
UNION ALL SELECT 'ose','Continuation rows','recoverable',count(*),'Fill registration context within ordered workbook blocks; retain source row.' FROM raw.ose_rows WHERE registration_number=''
UNION ALL SELECT 'ose','Missing registration after fill','critical',count(*),'Stop validation if any listing is unattached to a registration block.' FROM clean.ose_listings WHERE registration_number IS NULL
UNION ALL SELECT 'ose','Unparsed expiration date','recoverable',count(*),'Keep NULL; cannot establish validity from expiration date.' FROM clean.ose_listings WHERE expiration_date IS NULL
UNION ALL SELECT 'ose','Airbnb listing references not parsed','recoverable',count(*),'Keep original reference; leave unmatched for manual review.' FROM clean.ose_listings WHERE booking_service='AIRBNB' AND airbnb_listing_id IS NULL
UNION ALL SELECT 'calendar','Invalid date or availability','recoverable',count(*),'Retain NULL; exclude invalid field from calendar summaries.' FROM clean.calendar WHERE calendar_date IS NULL OR available IS NULL
UNION ALL SELECT 'calendar','Invalid minimum or maximum nights','recoverable',count(*),'Retain and flag; exclude invalid bounds from minimum-stay calculations.' FROM clean.calendar WHERE minimum_nights IS NULL OR maximum_nights IS NULL OR minimum_nights<1 OR maximum_nights<minimum_nights
UNION ALL SELECT 'reviews','Unparsed review date','recoverable',count(*),'Retain raw comment; exclude invalid date from time aggregations.' FROM clean.reviews WHERE review_date IS NULL
UNION ALL SELECT '311','Missing or non-five-digit ZIP','recoverable',count(*),'Keep record; omit only from ZIP aggregates until spatial recovery is implemented.' FROM clean.requests WHERE zip IS NULL
UNION ALL SELECT '311','Missing coordinates','recoverable',count(*),'Keep record; no spatial interpolation during initial cleaning.' FROM clean.requests WHERE latitude IS NULL OR longitude IS NULL
UNION ALL SELECT '311','Unparsed created date','critical',count(*),'Stop validation if temporal filtering cannot be verified.' FROM clean.requests WHERE created_at IS NULL
UNION ALL SELECT '311','Outside requested date window','critical',count(*),'Stop validation; inspect the downloaded API filter.' FROM clean.requests WHERE created_at < '2025-07-01' OR created_at >= '2026-11-09'
UNION ALL SELECT 'zori','Missing monthly rent observations','recoverable',count(*),'Keep NULL; never forward-fill or replace with zero.' FROM clean.zori_monthly WHERE zori_usd IS NULL
UNION ALL SELECT 'zori','Nonpositive rent','recoverable',count(*),'Retain and flag; omit from growth calculations.' FROM clean.zori_monthly WHERE zori_usd<=0
UNION ALL SELECT 'zip boundaries','Missing geometry','critical',count(*),'Stop validation; geometry required for spatial integration.' FROM clean.zip_features WHERE geometry IS NULL OR geometry='null'::jsonb
UNION ALL SELECT 'neighbourhood boundaries','Missing geometry','critical',count(*),'Stop validation; inspect GeoJSON source.' FROM clean.neighbourhood_features WHERE geometry IS NULL OR geometry='null'::jsonb
UNION ALL SELECT 'neighbourhoods','CSV names absent from GeoJSON','recoverable',count(*),'Preserve both source versions; inspect naming mismatch before joining.' FROM clean.neighbourhoods n WHERE NOT EXISTS (SELECT 1 FROM clean.neighbourhood_features g WHERE upper(g.borough)=n.borough AND g.neighbourhood=n.neighbourhood);

DO $$ BEGIN
 IF EXISTS (SELECT 1 FROM audit.quality_issues WHERE severity='critical' AND affected_rows>0) THEN
 RAISE EXCEPTION 'Critical quality check failed; review source and cleaning logic.';
 END IF;
END $$;
COMMIT;
ANALYZE;
