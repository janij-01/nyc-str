\set ON_ERROR_STOP on
BEGIN;
-- These steps were added after inspecting the initial quality results.
ALTER TABLE clean.calendar ALTER COLUMN listing_id SET NOT NULL;
ALTER TABLE clean.calendar ALTER COLUMN calendar_date SET NOT NULL;
ALTER TABLE clean.calendar ADD COLUMN IF NOT EXISTS invalid_night_bounds boolean GENERATED ALWAYS AS
 (minimum_nights IS NULL OR maximum_nights IS NULL OR minimum_nights<1 OR maximum_nights<minimum_nights) STORED;
ALTER TABLE clean.reviews ALTER COLUMN review_id SET NOT NULL;
ALTER TABLE clean.requests ADD COLUMN IF NOT EXISTS invalid_resolution_time boolean GENERATED ALWAYS AS (closed_at<created_at) STORED;
INSERT INTO audit.quality_issues
SELECT '311','Closed before created','recoverable',count(*),'Retain and flag invalid_resolution_time; exclude from response-time calculations only.' FROM clean.requests WHERE invalid_resolution_time
UNION ALL SELECT 'listings','Missing price in oldest snapshot','recoverable',count(*),'No historical price comparison using this field; all source prices are blank in December 2025.' FROM clean.listings WHERE snapshot_date='2025-12-04' AND price_usd IS NULL
UNION ALL SELECT 'ose','Repeated parsed Airbnb listing IDs (extra rows)','recoverable',count(airbnb_listing_id)-count(DISTINCT airbnb_listing_id),'Keep all source associations; reconcile many-to-many links before compliance matching.' FROM clean.ose_listings
UNION ALL SELECT 'neighbourhood boundaries','Repeated borough/name feature keys (extra features)','recoverable',count(*)-count(DISTINCT(borough,neighbourhood)),'Keep all geometry features; dissolve components before any polygon join that assumes one geometry per neighbourhood.' FROM clean.neighbourhood_features
UNION ALL SELECT 'complaint census','Missing or negative group count','critical',count(*),'Stop validation; group counts must be usable for completeness reconciliation.' FROM clean.complaint_census WHERE records IS NULL OR records<0;
DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM audit.quality_issues WHERE severity='critical' AND affected_rows>0) THEN
 RAISE EXCEPTION 'Critical quality check failed'; END IF;
END $$;
COMMIT;
