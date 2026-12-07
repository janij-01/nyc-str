-- Validate counts and canonical geometry before marking any source ready.
DO $checks$
DECLARE s record; actual bigint;
BEGIN
  FOR s IN SELECT * FROM rental.source_files LOOP
    IF s.dataset_kind='listings' THEN
      SELECT count(*) INTO actual FROM rental.listing_snapshots WHERE source_key=s.source_key;
    ELSIF s.dataset_kind='geography' THEN
      SELECT count(*) INTO actual FROM rental.neighborhoods WHERE source_key=s.source_key;
    ELSE
      SELECT count(*) INTO actual FROM rental.residential_monthly WHERE source_key=s.source_key;
    END IF;
    IF actual <> s.expected_rows THEN
      RAISE EXCEPTION 'Incomplete import for %: expected %, got %',s.source_key,s.expected_rows,actual;
    END IF;
  END LOOP;
END $checks$;

-- Source files can represent one neighborhood with several separate features.
-- The cleaner groups those features; PostGIS unions their polygon components.
UPDATE rental.neighborhoods
SET boundary=ST_Multi(ST_CollectionExtract(ST_UnaryUnion(ST_MakeValid(
  ST_SetSRID(ST_GeomFromGeoJSON(boundary_geojson::text),4326))),3));
UPDATE rental.neighborhoods SET area_km2=ST_Area(boundary::geography)/1000000.0;
DO $checks$ BEGIN
  IF EXISTS (SELECT 1 FROM rental.neighborhoods WHERE boundary IS NULL
      OR ST_IsEmpty(boundary) OR NOT ST_IsValid(boundary) OR area_km2 IS NULL OR area_km2 <= 0) THEN
    RAISE EXCEPTION 'Boundary validation failed; do not publish density metrics.';
  END IF;
END $checks$;

UPDATE rental.source_files SET status='ready',imported_at=coalesce(imported_at,now()) WHERE status='prepared';

CREATE OR REPLACE VIEW rental.neighborhood_snapshot_metrics AS
SELECT l.source_key,l.snapshot_date,l.neighborhood_id,n.neighborhood_name,n.borough,
       l.room_type,l.bedrooms,n.area_km2,
       count(*)::integer AS listing_count,
       count(l.nightly_price)::integer AS priced_count,
       CASE WHEN n.area_km2 >= 0.05 THEN count(*)/n.area_km2 END AS listings_per_km2,
       CASE WHEN count(l.nightly_price)>=10 THEN
         percentile_cont(0.5) WITHIN GROUP (ORDER BY l.nightly_price::double precision) END AS median_nightly_price,
       CASE WHEN count(l.nightly_price)>=10 THEN
         percentile_cont(0.25) WITHIN GROUP (ORDER BY l.nightly_price::double precision) END AS price_p25,
       CASE WHEN count(l.nightly_price)>=10 THEN
         percentile_cont(0.75) WITHIN GROUP (ORDER BY l.nightly_price::double precision) END AS price_p75
FROM rental.listing_snapshots l
JOIN rental.neighborhoods n USING (neighborhood_id)
JOIN rental.source_files s ON s.source_key=l.source_key AND s.status='ready'
JOIN rental.source_files g ON g.source_key=n.source_key AND g.status='ready'
WHERE l.minimum_nights BETWEEN 1 AND 29
GROUP BY l.source_key,l.snapshot_date,l.neighborhood_id,n.neighborhood_name,n.borough,
         l.room_type,l.bedrooms,n.area_km2;

-- Preserve imported revisions; expose the latest source release for each series.
CREATE OR REPLACE VIEW rental.residential_latest AS
SELECT DISTINCT ON (r.area_id,r.bedroom_category,r.month)
       r.area_id,a.area_type,a.borough,a.area_name,r.bedroom_category,r.month,
       r.median_asking_rent,r.listing_inventory,r.source_key
FROM rental.residential_monthly r
JOIN rental.market_areas a USING (area_id)
JOIN rental.source_files s ON s.source_key=r.source_key AND s.status='ready'
ORDER BY r.area_id,r.bedroom_category,r.month,s.collected_on DESC,r.source_key DESC;

COMMENT ON VIEW rental.neighborhood_snapshot_metrics IS
  'Advertised minimum stay 1-29 nights; prices are asking quotes, not booking totals. Fewer than 10 positive quotes suppresses percentiles. Density denominator is polygon km2, not homes.';
COMMENT ON VIEW rental.residential_latest IS
  'Residential market series. Join the dashboard to borough rows only until a neighborhood boundary crosswalk is verified.';

-- Comparable across summary and detailed archives: deliberately no bedroom filter.
CREATE OR REPLACE VIEW rental.historical_neighborhood_metrics AS
SELECT l.source_key,l.snapshot_date,s.date_basis,s.date_note,l.neighborhood_id,
 n.neighborhood_name,n.borough,l.room_type,
 CASE WHEN l.minimum_nights BETWEEN 1 AND 29 THEN 'under_30_nights'
      WHEN l.minimum_nights>=30 THEN '30_plus_nights' ELSE 'unknown' END AS stay_category,
 count(*)::integer AS listing_count,count(l.nightly_price)::integer AS priced_count,
 CASE WHEN count(l.nightly_price)>=10 THEN percentile_cont(0.5)
 WITHIN GROUP (ORDER BY l.nightly_price::double precision) END AS median_nightly_price
FROM rental.listing_snapshots l JOIN rental.source_files s USING(source_key)
JOIN rental.neighborhoods n USING(neighborhood_id)
WHERE s.status='ready'
GROUP BY l.source_key,l.snapshot_date,s.date_basis,s.date_note,l.neighborhood_id,
 n.neighborhood_name,n.borough,l.room_type,
 CASE WHEN l.minimum_nights BETWEEN 1 AND 29 THEN 'under_30_nights'
      WHEN l.minimum_nights>=30 THEN '30_plus_nights' ELSE 'unknown' END;
COMMENT ON VIEW rental.historical_neighborhood_metrics IS
 'All bedroom sizes for comparable summary/detailed historical coverage. Inferred dates disclosed. Advertised prices, not bookings. Airbnb 30+ nights is not conventional residential rental supply.';
