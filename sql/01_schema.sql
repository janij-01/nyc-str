-- Run only in the dedicated nyc_rental_explorer database.
DO $guard$ BEGIN
  IF current_database() <> 'nyc_rental_explorer' THEN
    RAISE EXCEPTION 'Connect to nyc_rental_explorer before running this script.';
  END IF;
END $guard$;

-- On Amazon RDS this requires a role permitted to install PostGIS.
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE SCHEMA IF NOT EXISTS rental;

CREATE TABLE IF NOT EXISTS rental.source_files (
  source_key text PRIMARY KEY,
  provider text NOT NULL,
  dataset_kind text NOT NULL CHECK (dataset_kind IN ('geography','listings','residential')),
  collected_on date NOT NULL,
  raw_sha256 text NOT NULL CHECK (raw_sha256 ~ '^[a-f0-9]{64}$'),
  source_url text NOT NULL,
  expected_rows integer NOT NULL CHECK (expected_rows >= 0),
  status text NOT NULL DEFAULT 'prepared' CHECK (status IN ('prepared','ready')),
  imported_at timestamptz
);

CREATE TABLE IF NOT EXISTS rental.neighborhoods (
  neighborhood_id text PRIMARY KEY,
  neighborhood_name text NOT NULL,
  borough text NOT NULL CHECK (borough IN ('Bronx','Brooklyn','Manhattan','Queens','Staten Island')),
  source_feature_count integer NOT NULL CHECK (source_feature_count > 0),
  boundary_geojson jsonb NOT NULL,
  source_key text NOT NULL REFERENCES rental.source_files(source_key),
  boundary geometry(MultiPolygon,4326),
  area_km2 double precision CHECK (area_km2 IS NULL OR area_km2 > 0),
  UNIQUE (borough,neighborhood_name)
);

CREATE TABLE IF NOT EXISTS rental.listing_snapshots (
  source_key text NOT NULL REFERENCES rental.source_files(source_key),
  snapshot_date date NOT NULL,
  listing_id text NOT NULL CHECK (listing_id ~ '^[0-9]+$'),
  neighborhood_id text NOT NULL REFERENCES rental.neighborhoods(neighborhood_id),
  room_type text NOT NULL,
  bedrooms integer CHECK (bedrooms BETWEEN 0 AND 100),
  accommodates integer CHECK (accommodates BETWEEN 1 AND 100),
  nightly_price numeric(14,2) CHECK (nightly_price > 0),
  minimum_nights integer CHECK (minimum_nights > 0),
  maximum_nights integer CHECK (maximum_nights > 0),
  latitude double precision CHECK (latitude BETWEEN 40.4 AND 41.0),
  longitude double precision CHECK (longitude BETWEEN -74.5 AND -73.5),
  availability_365 integer CHECK (availability_365 BETWEEN 0 AND 365),
  last_scraped date,
  PRIMARY KEY (source_key,listing_id)
);
CREATE INDEX IF NOT EXISTS listing_snapshot_filter_idx
  ON rental.listing_snapshots(snapshot_date,room_type,bedrooms,neighborhood_id)
  WHERE minimum_nights BETWEEN 1 AND 29;

CREATE TABLE IF NOT EXISTS rental.market_areas (
  area_id text PRIMARY KEY,
  area_type text NOT NULL CHECK (area_type IN ('neighborhood','borough','city')),
  borough text,
  area_name text NOT NULL
);
CREATE TABLE IF NOT EXISTS rental.residential_monthly (
  source_key text NOT NULL REFERENCES rental.source_files(source_key),
  area_id text NOT NULL REFERENCES rental.market_areas(area_id),
  bedroom_category text NOT NULL CHECK (bedroom_category IN ('all','studio','one','two','three_plus')),
  month date NOT NULL CHECK (extract(day FROM month) = 1),
  median_asking_rent numeric(14,2) CHECK (median_asking_rent > 0),
  listing_inventory integer CHECK (listing_inventory >= 0),
  CHECK (median_asking_rent IS NOT NULL OR listing_inventory IS NOT NULL),
  PRIMARY KEY (source_key,area_id,bedroom_category,month)
);
CREATE INDEX IF NOT EXISTS residential_history_idx
  ON rental.residential_monthly(area_id,bedroom_category,month);

-- Additive migration for historical archive provenance.
ALTER TABLE rental.source_files ADD COLUMN IF NOT EXISTS date_basis text NOT NULL DEFAULT 'source_release';
ALTER TABLE rental.source_files ADD COLUMN IF NOT EXISTS date_note text;
COMMENT ON COLUMN rental.source_files.date_basis IS 'inferred dates must be disclosed in historical comparisons; collected_on and snapshot_date are provisional for those sources.';
