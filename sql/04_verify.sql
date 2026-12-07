-- Historical import verification. All expected counts come from the source manifest.
SELECT 'neighborhoods' AS dataset,count(*) AS rows FROM rental.neighborhoods
UNION ALL SELECT 'listing_snapshots',count(*) FROM rental.listing_snapshots
UNION ALL SELECT 'market_areas',count(*) FROM rental.market_areas
UNION ALL SELECT 'residential_monthly',count(*) FROM rental.residential_monthly;
SELECT l.snapshot_date,s.date_basis,s.expected_rows,count(*) AS imported_rows,
 count(l.nightly_price) AS priced_rows,
 count(*) FILTER (WHERE minimum_nights BETWEEN 1 AND 29) AS under_30_night_listings,
 count(*) FILTER (WHERE bedrooms IS NULL) AS unknown_bedrooms
FROM rental.listing_snapshots l JOIN rental.source_files s USING(source_key)
GROUP BY l.snapshot_date,s.date_basis,s.expected_rows ORDER BY l.snapshot_date;
SELECT source_key,date_basis,date_note FROM rental.source_files WHERE date_basis='inferred';
SELECT count(*) AS invalid_boundaries FROM rental.neighborhoods
WHERE boundary IS NULL OR NOT ST_IsValid(boundary) OR ST_IsEmpty(boundary);
SELECT source_key,status,expected_rows,imported_at FROM rental.source_files ORDER BY collected_on,source_key;
