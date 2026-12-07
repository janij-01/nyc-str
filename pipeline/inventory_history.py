from pathlib import Path
import csv,gzip,hashlib,json,shutil
root=Path(__file__).resolve().parents[1];items=[]
for p in sorted((root/'data/raw/inside-airbnb').glob('nyc-*-listings.csv.gz')):
 count=priced=0;dates=set()
 with gzip.open(p,'rt',encoding='utf-8-sig') as fh:
  reader=csv.DictReader(fh)
  for r in reader:
   count+=1;dates.add(r.get('last_scraped',''))
   try:priced+=float((r.get('price') or '').replace('$','').replace(',',''))>0
   except ValueError:pass
 date=p.name[4:14];items.append({'snapshot_date':date,'rows':count,'positive_price_quotes':priced,'count_history_usable':True,'price_history_usable':priced>0,'scraped_from':min(dates),'scraped_to':max(dates),'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'file':str(p.relative_to(root)),'url':f'https://data.insideairbnb.com/united-states/ny/new-york-city/{date}/data/listings.csv.gz'})
report=root/'data/reports/historical-download-inventory.csv'
with report.open('w',newline='') as fh:
 writer=csv.DictWriter(fh,fieldnames=list(items[0]));writer.writeheader();writer.writerows(items)
old=root/'data/raw/manifest.json';m=json.loads(old.read_text());paths={r['path'] for r in m['files']}
for r in items:
 if r['file'] not in paths:m['files'].append({'path':r['file'],'sha256':r['sha256'],'bytes':r['bytes'],'source_url':r['url']})
old.write_text(json.dumps(m,indent=2))
p=root/'data/raw/sources.json';s=json.loads(p.read_text());s['inside_airbnb']['historical_coverage']=f"{len(items)} verified snapshots, {items[0]['snapshot_date']} through {items[-1]['snapshot_date']}; irregular spacing; price availability varies. No pre-September-2023 listing snapshot secured.";p.write_text(json.dumps(s,indent=2))
shutil.copy2('/Users/an/Documents/Fall26/data-engineering/project/rawdata/manifest.csv',root/'data/raw/catalogs/earlier-project-manifest.csv')
(root/'data/reports/historical-download-status.json').write_text(json.dumps({'snapshots':len(items),'listing_snapshot_rows':sum(r['rows'] for r in items),'price_usable_snapshots':sum(r['price_history_usable'] for r in items),'missing_pre_enforcement_listings':True,'database_modified':False,'ose_reports':'Attempted published FY2023–FY2026 XLSX report downloads; no files retrieved; batch encountered HTTP 403.','scope':'Raw historical sources downloaded and validated. Newest raw additions are not yet cleaned or imported.'},indent=2))
print((root/'data/reports/historical-download-status.json').read_text())
