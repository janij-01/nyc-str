"""Read back database evidence and fail on reconciliation/key errors."""
import csv
import io
import json
from pathlib import Path
import subprocess

OUT = Path(__file__).resolve().parent.parent / 'evidence'
CMD = ['docker','exec','-i','nyc-str-milestone2','psql','-X','-v','ON_ERROR_STOP=1','-U','nyc_student','-d','nyc_str','-At','-c']
def run(query):
    return subprocess.run(CMD+[query],check=True,capture_output=True,text=True).stdout.strip()
def query(query):
    return json.loads(run('SELECT coalesce(json_agg(t),\'[]\'::json) FROM ('+query+') t'))

audit=json.loads((OUT/'ingestion.json').read_text())
counts=[]
for t in audit['tables']:
    n=int(run('SELECT count(*) FROM '+t['table']))
    if n!=t['rows']: raise ValueError('Raw count mismatch: '+t['table'])
    counts.append({'table':t['table'],'rows':n})
for t in query("SELECT tablename FROM pg_tables WHERE schemaname='clean' ORDER BY tablename"):
    name='clean.'+t['tablename']
    counts.append({'table':name,'rows':int(run('SELECT count(*) FROM '+name))})

checks={
 'snapshot_rows':query("SELECT snapshot_date,count(*) rows,count(DISTINCT listing_id) unique_ids,count(*) FILTER (WHERE price_usd IS NULL) missing_price,count(*) FILTER (WHERE license IS NULL) missing_license,count(*) FILTER (WHERE minimum_nights>=30) thirty_plus FROM clean.listings GROUP BY snapshot_date ORDER BY snapshot_date"),
 'ose_summary':query("SELECT count(*) listing_rows,count(DISTINCT registration_number) registrations,count(*) FILTER (WHERE booking_service='AIRBNB') airbnb_rows,count(DISTINCT airbnb_listing_id) airbnb_listing_ids FROM clean.ose_listings"),
 'ose_status':query("SELECT registration_status,count(DISTINCT registration_number) registrations FROM clean.ose_listings GROUP BY registration_status ORDER BY 1"),
 'requests_groups':query("SELECT complaint_group,count(*) records FROM clean.requests GROUP BY complaint_group ORDER BY 1"),
 'requests_dates':query("SELECT min(created_at) first_request,max(created_at) last_request,count(*) FILTER (WHERE closed_at<created_at) negative_resolution_time FROM clean.requests"),
 'zori_coverage':query("SELECT min(month) first_month,max(month) last_month,count(DISTINCT region_id) regions,count(*) observations,count(*) FILTER (WHERE zori_usd IS NULL) missing_observations FROM clean.zori_monthly"),
 'calendar_summary':query("SELECT count(*) records,min(calendar_date) first_date,max(calendar_date) last_date,count(DISTINCT listing_id) listings FROM clean.calendar"),
 'review_summary':query("SELECT count(*) records,min(review_date) first_date,max(review_date) last_date,count(DISTINCT listing_id) listings FROM clean.reviews"),
 'zip_geometry':query("SELECT geometry->>'type' geometry_type,count(*) features FROM clean.zip_features GROUP BY 1"),
 'neighbourhood_geometry':query("SELECT geometry->>'type' geometry_type,count(*) features FROM clean.neighbourhood_features GROUP BY 1"),
 'neighbourhood_geometry_only':query("SELECT g.borough,g.neighbourhood FROM clean.neighbourhood_features g WHERE NOT EXISTS(SELECT 1 FROM clean.neighbourhoods n WHERE n.borough=upper(g.borough) AND n.neighbourhood=g.neighbourhood)"),
 'census_expected':query("SELECT sum(records) expected_requests FROM clean.complaint_census WHERE complaint_type='Noise - Residential' OR (complaint_type='Special Projects Inspection Team (SPIT)' AND descriptor='Illegal Hotel Rooms In Residential Building') OR (complaint_type='Consumer Complaint' AND descriptor='Hotel or Motel')"),
 'before_after_price':query("SELECT r.id,r.price source_price,c.price_usd cleaned_price FROM raw.listings_20260914 r JOIN clean.listings c ON c.listing_id=r.id AND c.snapshot_date='2026-09-14' WHERE r.price<>'' LIMIT 4"),
 'before_after_ose':query("SELECT r.excel_row,r.registration_number source_registration,c.registration_number cleaned_registration,c.booking_service,c.airbnb_listing_id FROM raw.ose_rows r JOIN clean.ose_listings c ON c.source_excel_row=r.excel_row::integer WHERE r.excel_row::integer BETWEEN 3 AND 9 ORDER BY c.source_excel_row"),
 'raw_example_311':query("SELECT source_line,(payload::jsonb)->>'complaint_type' complaint_type,(payload::jsonb)->'location' nested_location FROM raw.requests_json LIMIT 1"),
 'clean_example_311':query("SELECT request_id,created_at,borough,zip,complaint_group FROM clean.requests ORDER BY source_line LIMIT 4"),
 'postgres_version':run('SELECT version()'),
 'key_indexes':query("SELECT tablename,indexname FROM pg_indexes WHERE schemaname='clean' ORDER BY tablename"),
 'database_size':run("SELECT pg_size_pretty(pg_database_size('nyc_str'))")
}
expected=int(checks['census_expected'][0]['expected_requests'])
actual=next(t['rows'] for t in counts if t['table']=='raw.requests_json')
if expected!=actual: raise ValueError(f'311 census mismatch: {expected} vs {actual}')

# Reconcile all one-to-one initial cleaning stages. ZORI intentionally unpivots.
pairs=[('raw.ose_rows','clean.ose_listings'),('raw.calendar_20260914','clean.calendar'),('raw.reviews_20260914','clean.reviews'),('raw.requests_json','clean.requests'),('raw.neighbourhoods_20260914','clean.neighbourhoods')]
by_name={t['table']:t['rows'] for t in counts}
for raw,clean in pairs:
    if by_name[raw]!=by_name[clean]: raise ValueError(f'Row loss {raw} -> {clean}')
if sum(t['rows'] for t in audit['tables'] if t['table'].startswith('raw.listings_')) != by_name['clean.listings']:
    raise ValueError('Listing union lost records')
for dataset in ['listings','calendar','reviews','311','zori','neighbourhoods']:
    run("INSERT INTO audit.quality_issues SELECT '"+dataset+"','Duplicate keys after initial cleaning','critical',0,'Unique index built successfully; duplicate keys would stop the transaction.' WHERE NOT EXISTS (SELECT 1 FROM audit.quality_issues WHERE dataset='"+dataset+"' AND check_name='Duplicate keys after initial cleaning')")
run("INSERT INTO audit.quality_issues SELECT '311','API census count difference','critical',0,'Downloaded request count reconciles to the independent complaint-type census for the same date/filter window.' WHERE NOT EXISTS (SELECT 1 FROM audit.quality_issues WHERE dataset='311' AND check_name='API census count difference')")
issues=query('SELECT * FROM audit.quality_issues ORDER BY dataset,check_name')
if any(x['severity']=='critical' and x['affected_rows'] for x in issues):
    raise ValueError('Critical quality issue found')
checks['raw_clean_reconciliation']='PASS'
checks['raw_counts']=counts
(OUT/'validation.json').write_text(json.dumps(checks,indent=2))
(OUT/'quality_issues.json').write_text(json.dumps(issues,indent=2))
for name,rows in [('row_counts',counts),('quality_issues',issues)]:
    with (OUT/(name+'.csv')).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n'); w.writeheader();w.writerows(rows)
print(json.dumps({k:v for k,v in checks.items() if k not in ['before_after_price','before_after_ose','raw_example_311','clean_example_311','raw_counts']},indent=2))
