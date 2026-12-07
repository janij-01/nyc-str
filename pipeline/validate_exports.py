"""Check exported CSV integrity without connecting to or modifying any database."""
import csv,hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def validate(root=ROOT):
    folder=root/'data/clean';manifest=json.loads((folder/'csv-manifest.json').read_text());loaded={}
    for f in manifest['files']:
        path=folder/f['file'];assert hashlib.sha256(path.read_bytes()).hexdigest()==f['sha256'],f['file']+' checksum mismatch'
        with path.open(encoding='utf-8',newline='') as fh:
            reader=csv.DictReader(fh);assert reader.fieldnames==f['fields'];rows=list(reader)
        assert len(rows)==f['rows'],f['file']+' row count mismatch'
        assert all(None not in r for r in rows),'CSV parsing shifted a quoted column'
        loaded[f['file']]=rows
    neighborhoods=loaded['neighborhoods.csv'];nids={r['neighborhood_id'] for r in neighborhoods};assert len(nids)==len(neighborhoods)==230
    for r in neighborhoods:
        g=json.loads(r['boundary_geojson']);assert g['type']=='MultiPolygon' and g['coordinates']
        for poly in g['coordinates']:
            for ring in poly:assert len(ring)>=4 and ring[0]==ring[-1]
    for name,rows in loaded.items():
        if name.startswith('listings-'):
            keys={(r['source_key'],r['listing_id']) for r in rows};assert len(keys)==len(rows)
            assert all(r['neighborhood_id'] in nids for r in rows)
            assert all(not r['nightly_price'] or float(r['nightly_price'])>0 for r in rows)
            assert all(r['listing_id'].isdigit() for r in rows)
    areas={r['area_id'] for r in loaded['market_areas.csv']};assert len(areas)==182
    market=loaded['residential_monthly.csv'];keys={(r['source_key'],r['area_id'],r['bedroom_category'],r['month']) for r in market};assert len(keys)==len(market)
    assert all(r['area_id'] in areas for r in market)
    assert all(not r['listing_inventory'] or int(r['listing_inventory'])>=0 for r in market)
    assert all(r['month'].endswith('-01') for r in market)
    print('PASS: CSV checksums, headers, exact row counts, quoting, unique keys, foreign keys, prices, monthly dates, and closed polygon rings.')
    print('Database import and PostGIS execution have not been run by this local check.')
if __name__=='__main__':validate()
