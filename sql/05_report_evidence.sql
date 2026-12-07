-- All statements are read-only. Use pgAdmin Query Tool on nyc_rental_explorer.
BEGIN READ ONLY;

-- table_counts
SELECT 'listing_snapshots' AS dataset,count(*)::integer AS rows FROM rental.listing_snapshots UNION ALL SELECT 'neighborhoods',count(*)::integer FROM rental.neighborhoods UNION ALL SELECT 'market_areas',count(*)::integer FROM rental.market_areas UNION ALL SELECT 'residential_monthly',count(*)::integer FROM rental.residential_monthly;

-- sources
SELECT source_key,provider,dataset_kind,collected_on::text,raw_sha256,expected_rows,status,date_basis,date_note FROM rental.source_files ORDER BY collected_on,source_key;

-- city_history
SELECT l.snapshot_date::text AS date,l.room_type,count(*)::integer AS listings,count(l.nightly_price)::integer AS priced,percentile_cont(.5) WITHIN GROUP (ORDER BY l.nightly_price::float) AS median_price FROM rental.listing_snapshots l JOIN rental.source_files s USING(source_key) WHERE s.status='ready' AND minimum_nights BETWEEN 1 AND 29 AND room_type IN ('Entire home/apt','Private room') GROUP BY l.snapshot_date,l.room_type ORDER BY l.snapshot_date,l.room_type;

-- snapshot_counts
SELECT snapshot_date::text AS date,count(*)::integer AS all_listings,count(nightly_price)::integer AS priced,count(*) FILTER(WHERE minimum_nights BETWEEN 1 AND 29)::integer AS under30,count(*) FILTER(WHERE minimum_nights>=30)::integer AS min30plus,count(*) FILTER(WHERE minimum_nights IS NULL)::integer AS unknown_min,count(*) FILTER(WHERE bedrooms IS NULL)::integer AS unknown_bedrooms FROM rental.listing_snapshots l JOIN rental.source_files s USING(source_key) WHERE s.status='ready' GROUP BY snapshot_date ORDER BY snapshot_date;

-- latest_borough
SELECT n.borough,l.room_type,count(*)::integer AS listings,count(l.nightly_price)::integer AS priced,percentile_cont(.5) WITHIN GROUP (ORDER BY l.nightly_price::float) AS median_price FROM rental.listing_snapshots l JOIN rental.neighborhoods n USING(neighborhood_id) JOIN rental.source_files s ON s.source_key=l.source_key WHERE s.status='ready' AND snapshot_date='2026-10-04' AND minimum_nights BETWEEN 1 AND 29 AND room_type IN ('Entire home/apt','Private room') GROUP BY n.borough,l.room_type ORDER BY l.room_type,listings DESC;

-- latest_neighborhoods
SELECT n.neighborhood_id,n.neighborhood_name,n.borough,n.area_km2,l.room_type,count(*)::integer AS listings,count(l.nightly_price)::integer AS priced,count(*)/n.area_km2 AS density,CASE WHEN count(l.nightly_price)>=10 THEN percentile_cont(.5) WITHIN GROUP(ORDER BY l.nightly_price::float) END AS median_price,CASE WHEN count(l.nightly_price)>=10 THEN percentile_cont(.25) WITHIN GROUP(ORDER BY l.nightly_price::float) END AS p25,CASE WHEN count(l.nightly_price)>=10 THEN percentile_cont(.75) WITHIN GROUP(ORDER BY l.nightly_price::float) END AS p75 FROM rental.listing_snapshots l JOIN rental.neighborhoods n USING(neighborhood_id) WHERE snapshot_date='2026-10-04' AND minimum_nights BETWEEN 1 AND 29 AND room_type IN ('Entire home/apt','Private room') GROUP BY n.neighborhood_id,l.room_type ORDER BY listings DESC;

-- residential
SELECT borough,month::text,median_asking_rent,listing_inventory FROM rental.residential_latest WHERE area_type='borough' AND bedroom_category='one' AND month IN ('2022-01-01','2025-09-01','2026-09-01') ORDER BY borough,month;

-- residential_coverage
SELECT min(month)::text,max(month)::text,count(*)::int FROM rental.residential_monthly;

-- boundaries
SELECT count(*) FILTER(WHERE boundary IS NULL OR NOT ST_IsValid(boundary) OR ST_IsEmpty(boundary))::int AS invalid,count(*)::int AS rows FROM rental.neighborhoods;

-- sample_records
SELECT snapshot_date::text,listing_id,neighborhood_id,room_type,bedrooms,nightly_price,minimum_nights,availability_365 FROM rental.listing_snapshots ORDER BY snapshot_date,listing_id LIMIT 5;

ROLLBACK;
