"""Normalize immutable source files for PostgreSQL import; no dashboard runtime imports."""
from __future__ import annotations
import argparse,csv,gzip,hashlib,io,json,re,unicodedata,zipfile
from collections import Counter
from datetime import date,datetime,timezone
from decimal import Decimal,InvalidOperation
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def text(value):
    return unicodedata.normalize('NFC',str(value or '').strip())

def integer(value,minimum=None,maximum=None):
    try:
        v=Decimal(text(value))
        if not v.is_finite() or v!=v.to_integral_value():return None
        n=int(v)
        if minimum is not None and n<minimum:return None
        if maximum is not None and n>maximum:return None
        return n
    except (InvalidOperation,ValueError):return None

def price(value):
    try:
        n=Decimal(text(value).replace('$','').replace(',',''))
        if not n.is_finite() or n<=0:return None
        rounded=n.quantize(Decimal('.01'))
        return float(rounded) if rounded>0 else None
    except InvalidOperation:return None

def nullable_number(value):
    try:
        n=Decimal(text(value))
        return float(n) if n.is_finite() else None
    except InvalidOperation:return None

def key(borough,name):return text(borough)+'|'+text(name)

def write_lines(path,rows):
    with path.open('w',encoding='utf-8') as out:
        for row in rows:out.write(json.dumps(row,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n')

def nested_csv(master,name):
    with zipfile.ZipFile(io.BytesIO(master.read(name+'.zip'))) as inner:
        raw=inner.read(name+'.csv').decode('utf-8-sig')
    return list(csv.DictReader(io.StringIO(raw)))

def clean(root=ROOT):
    raw=root/'data/raw';out=root/'data/clean';reports=root/'data/reports'
    out.mkdir(parents=True,exist_ok=True);reports.mkdir(parents=True,exist_ok=True)
    qa={'created_at':datetime.now(timezone.utc).isoformat(),'synthetic_records':0,'airbnb':{},'streeteasy':{},'sources':[]}
    catalog=json.loads((raw/'sources.json').read_text())
    boundary_path=raw/'inside-airbnb/nyc-2026-09-14-neighborhoods.geojson'
    geometry=json.loads(boundary_path.read_text());grouped={};ids=set()
    for f in geometry['features']:
        p=f['properties'];nid=key(p['neighbourhood_group'],p['neighbourhood'])
        if f['geometry']['type'] not in ['Polygon','MultiPolygon']:raise ValueError('Unsupported boundary geometry')
        ids.add(nid)
        row=grouped.setdefault(nid,{'id':nid,'name':text(p['neighbourhood']),'borough':text(p['neighbourhood_group']),'geometry':{'type':'MultiPolygon','coordinates':[]},'source_feature_count':0})
        coords=f['geometry']['coordinates']
        row['geometry']['coordinates'].extend(coords if f['geometry']['type']=='MultiPolygon' else [coords])
        row['source_feature_count']+=1
    neighborhoods=list(grouped.values())
    qa['geography']={'source_features':len(geometry['features']),'unique_neighborhoods':len(neighborhoods),'multipart_names_combined':sum(r['source_feature_count']>1 for r in neighborhoods)}
    write_lines(out/'neighborhoods.jsonl',neighborhoods)
    listing_outputs=[];all_dates=[]
    inputs=[(p,None) for p in sorted((raw/'inside-airbnb').glob('nyc-*-listings.csv.gz'))]
    inputs += [(raw/'external-airbnb-history/kaggle-NYC-Airbnb-2023.csv','2023-03-06'),
               (raw/'external-airbnb-history/20231204-listings-detailed.csv','2023-12-04')]
    for source,external_date in inputs:
        match=re.fullmatch(r'nyc-(\d{4}-\d{2}-\d{2})-listings\.csv\.gz',source.name)
        if not match and not external_date:raise ValueError('Snapshot date must be encoded in listing filename')
        snapshot=date.fromisoformat(external_date or match.group(1)).isoformat();all_dates.append(snapshot)
        rows=[];seen=set();rejected=[];counts=Counter();room_counts=Counter();scrape_dates=set()
        opener=gzip.open if source.suffix=='.gz' else open
        with opener(source,'rt',encoding='utf-8-sig',newline='') as fh:
            for lineno,r in enumerate(csv.DictReader(fh),2):
                counts['source_rows']+=1;lid=text(r.get('id'));nid=key(r.get('neighbourhood_group_cleansed') or r.get('neighbourhood_group'),r.get('neighbourhood_cleansed') or r.get('neighbourhood'))
                reason=None
                if not re.fullmatch(r'\d+',lid):reason='invalid_listing_id'
                elif lid in seen:raise ValueError('Duplicate listing ID in source snapshot: '+lid)
                elif nid not in ids:reason='unmatched_neighborhood'
                if reason:rejected.append({'source_row':lineno,'reason':reason});continue
                seen.add(lid);quote=price(r.get('price'));minimum=integer(r.get('minimum_nights'),1)
                lat=nullable_number(r.get('latitude'));lon=nullable_number(r.get('longitude'))
                if lat is None or lon is None or not (40.4<=lat<=41.0 and -74.5<=lon<=-73.5):lat=lon=None;counts['missing_or_invalid_coordinates']+=1
                if quote is None:counts['missing_or_nonpositive_price']+=1
                if minimum is None:counts['unknown_minimum_nights']+=1
                scraped=text(r.get('last_scraped'))
                try:scraped=date.fromisoformat(scraped[:10]).isoformat();scrape_dates.add(scraped)
                except ValueError:scraped=None;counts['invalid_scrape_date']+=1
                row={'listing_id':lid,'neighborhood_id':nid,'room_type':text(r.get('room_type')),'bedrooms':integer(r.get('bedrooms'),0,100),'accommodates':integer(r.get('accommodates'),1,100),'nightly_price':quote,'minimum_nights':minimum,'maximum_nights':integer(r.get('maximum_nights'),1),'latitude':lat,'longitude':lon,'availability_365':integer(r.get('availability_365'),0,365),'last_scraped':scraped}
                rows.append(row);room_counts[row['room_type']]+=1
                if minimum is not None and minimum<30:
                    counts['advertised_under_30']+=1
                    if quote is not None:counts['advertised_under_30_with_price']+=1
                    if row['bedrooms']==1 and row['room_type'] in ['Private room','Entire home/apt']:
                        counts['dashboard_filter_rows']+=1
                        if quote is not None:counts['dashboard_filter_priced']+=1
        filename='listings-'+snapshot+'.jsonl';write_lines(out/filename,rows)
        rejected_file=reports/('rejected-listings-'+snapshot+'.jsonl');write_lines(rejected_file,rejected)
        sha=hashlib.sha256(source.read_bytes()).hexdigest()
        counts['clean_rows']=len(rows);counts['rejected_rows']=len(rejected)
        assert counts['source_rows']==counts['clean_rows']+counts['rejected_rows']
        qa['airbnb'][snapshot]={**dict(counts),'room_types':dict(room_counts),'last_scraped_dates':sorted(scrape_dates)}
        inferred=source.name=='kaggle-NYC-Airbnb-2023.csv'
        source_url=('https://www.kaggle.com/datasets/godofoutcasts/new-york-city-airbnb-2023-public-data' if inferred else 'https://huggingface.co/datasets/michaelmallari/airbnb-usa-ny-newyork/resolve/965bb58d7f99f418f9a3d3d0a7c30091075a1776/20231204-listings-detailed.csv' if external_date else catalog['inside_airbnb']['listings_url'].replace('2026-09-14',snapshot))
        listing_outputs.append({'date_basis':'inferred' if inferred else 'source_release', 'date_note':'March 2023 inferred from latest review and contemporaneous Cornell dataset with matching row count; March 6 is provisional, not verified scrape date. Published July 6, 2023. No bedrooms/accommodates fields.' if inferred else 'Release date; actual per-listing scrape dates retained separately.', 'provider':'Kaggle / Inside Airbnb mirror' if inferred else 'Hugging Face / Inside Airbnb mirror' if external_date else 'Inside Airbnb','snapshot_date':snapshot,'file':filename,'raw_sha256':sha,'rows':len(rows),'source_url':source_url})
    market=[];seen_market=set();master_path=raw/'streeteasy/master-report-2026-12-06.zip'
    with zipfile.ZipFile(master_path) as master:
        for suffix,bedrooms in [('All','all'),('Studio','studio'),('OneBd','one'),('TwoBd','two'),('ThreePlusBd','three_plus')]:
            rent=nested_csv(master,'medianAskingRent_'+suffix);inventory=nested_csv(master,'rentalInventory_'+suffix)
            inv={(text(r['areaType']),text(r['Borough']),text(r['areaName'])):r for r in inventory}
            for r in rent:
                area=(text(r['areaType']),text(r['Borough']),text(r['areaName']))
                if area not in inv:raise ValueError('StreetEasy rent/inventory geography mismatch')
                for month,value in r.items():
                    if not re.fullmatch(r'\d{4}-\d{2}',month):continue
                    asking=price(value);stock=integer(inv[area].get(month),0)
                    if asking is None and stock is None:continue
                    pk=(*area,bedrooms,month)
                    if pk in seen_market:raise ValueError('Duplicate residential market key')
                    seen_market.add(pk);market.append({'area_type':area[0],'borough':area[1] or None,'area_name':area[2],'bedroom_category':bedrooms,'month':month+'-01','median_asking_rent':asking,'listing_inventory':stock})
    write_lines(out/'residential-monthly.jsonl',market)
    months=sorted({r['month'] for r in market})
    qa['streeteasy']={'clean_rows':len(market),'first_observation':months[0],'last_observation':months[-1],'area_types':dict(Counter(r['area_type'] for r in market)),'bedroom_categories':sorted({r['bedroom_category'] for r in market}),'neighborhood_crosswalk':'unverified; dashboard uses borough context only'}
    manifest={'created_at':qa['created_at'],'geography_file':'neighborhoods.jsonl','geography_sha256':hashlib.sha256(boundary_path.read_bytes()).hexdigest(),'geography_rows':len(neighborhoods),'airbnb':listing_outputs,'residential':{'file':'residential-monthly.jsonl','raw_sha256':hashlib.sha256(master_path.read_bytes()).hexdigest(),'rows':len(market),'source_url':catalog['streeteasy']['download_url']},'historical_short_term_snapshots':len(all_dates),'historical_limit':'Do not create missing snapshots or substitute prototype data.'}
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2))
    (reports/'quality-report.json').write_text(json.dumps(qa,indent=2))
    print(json.dumps({'neighborhoods':len(neighborhoods),'airbnb':qa['airbnb'],'residential_rows':len(market),'synthetic_records':0},indent=2))
    return qa

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,default=ROOT);args=parser.parse_args();clean(args.root)
