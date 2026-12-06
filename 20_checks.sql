-- 20_checks.sql : numbers quoted in the slides and the report, all from the serving tables
\pset footer off
SELECT 'Q1 citywide' AS check, sum(active_short_listings) AS active_short, sum(valid_registrations) AS valid_regs_in_zip_areas FROM serving.q1_zip_supply;
SELECT borough, sum(active_short_listings) AS active_short FROM serving.q1_zip_supply GROUP BY borough ORDER BY 2 DESC;
SELECT r.borough, count(*) AS valid_registrations FROM clean.ose_registrations r WHERE status='Registered' GROUP BY 1 ORDER BY 2 DESC;
SELECT match_category, count(*), round(100.0*count(*)/sum(count(*)) OVER (),1) AS pct FROM serving.q2_short_listings GROUP BY 1 ORDER BY 2 DESC;
SELECT match_method, count(*) FROM serving.q2_short_listings GROUP BY 1;
SELECT host_size, round(100.0*avg((match_category='potentially unregistered')::int),1) AS pct_unreg, count(*) FROM serving.q2_short_listings GROUP BY 1 ORDER BY 1;
SELECT room_type, round(100.0*avg((match_category='potentially unregistered')::int),1) AS pct_unreg, count(*) FROM serving.q2_short_listings GROUP BY 1 ORDER BY 3 DESC;
SELECT match_category, percentile_cont(.5) WITHIN GROUP (ORDER BY price_usd) AS median_price FROM serving.q2_short_listings GROUP BY 1;
SELECT count(*) FILTER (WHERE borough='Manhattan' AND room_type='Private room') AS unreg_mn_private, count(*) AS unreg FROM serving.q2_short_listings WHERE match_category='potentially unregistered';
SELECT snapshot_date, sum(active_listings) AS active, sum(active_30plus) AS a30, round(100.0*sum(active_30plus)/sum(active_listings),1) AS share30
FROM serving.q3_midterm_supply WHERE group_type='neighbourhood' GROUP BY 1 ORDER BY 1;
SELECT group_key, active_30plus, share_30plus FROM serving.q3_midterm_supply WHERE group_type='neighbourhood' AND snapshot_date='2026-09-14' ORDER BY active_30plus DESC LIMIT 5;
WITH h AS (SELECT active_30plus FROM serving.q3_midterm_supply WHERE group_type='host' AND snapshot_date='2026-09-14')
SELECT round(100.0*(SELECT sum(active_30plus) FROM (SELECT active_30plus FROM h ORDER BY 1 DESC LIMIT 20) t)/sum(active_30plus),1) AS top20_host_share FROM h;
SELECT count(*) AS zips, sum(unregistered_short) AS unreg, sum(active_30plus) AS a30, sum(illegal_hotel_complaints) AS hotel, sum(noise_complaints) AS noise, count(zori_growth) AS zips_with_rent FROM serving.q4_zip_outcomes;
SELECT (SELECT count(*) FROM staging.listing_zip WHERE modzcta IS NULL) AS listings_without_zip,
       (SELECT count(*) FROM staging.complaint_zip WHERE modzcta IS NULL) AS complaints_without_zip;
SELECT borough, sum(active_short_listings) AS active_short, sum(valid_registrations) AS valid_regs,
       round(sum(active_short_listings)::numeric/NULLIF(sum(valid_registrations),0),2) AS per_reg
FROM serving.q1_zip_supply GROUP BY 1 ORDER BY 2 DESC;
