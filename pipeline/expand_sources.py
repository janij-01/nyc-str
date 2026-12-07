from pathlib import Path
import csv,gzip,hashlib,json,shutil,urllib.request,urllib.error
from datetime import datetime,timezone
root=Path(__file__).resolve().parents[1];old=Path('/Users/an/Documents/Fall26/data-engineering/project/rawdata');dest=root/'data/raw/inside-airbnb';log=[]
for p in sorted((old/'insideairbnb').glob('*/listings.csv.gz')):
 target=dest/('nyc-'+p.parent.name+'-listings.csv.gz')
 if not target.exists():shutil.copy2(p,target)
 assert hashlib.sha256(p.read_bytes()).digest()==hashlib.sha256(target.read_bytes()).digest()
 log.append({'date':p.parent.name,'method':'verified existing local source','file':str(target.relative_to(root))})
for date in ['2026-10-04','2025-06-04','2026-01-15','2026-04-14','2026-05-14','2025-10-01','2025-03-01']:
 url=f'https://data.insideairbnb.com/united-states/ny/new-york-city/{date}/data/listings.csv.gz';target=dest/f'nyc-{date}-listings.csv.gz';temp=target.with_suffix('.download')
 try:
  if not target.exists():
   with urllib.request.urlopen(url,timeout=60) as response,temp.open('wb') as output:shutil.copyfileobj(response,output)
   with gzip.open(temp,'rt') as f:
    reader=csv.DictReader(f);assert {'id','price','bedrooms','room_type','minimum_nights'}.issubset(reader.fieldnames);n=sum(1 for _ in reader)
   temp.rename(target)
  else:
   with gzip.open(target,'rt') as f:n=sum(1 for _ in csv.DictReader(f))
  log.append({'date':date,'method':'downloaded detailed snapshot','url':url,'file':str(target.relative_to(root)),'rows':n,'sha256':hashlib.sha256(target.read_bytes()).hexdigest()})
 except (urllib.error.URLError,AssertionError,EOFError,OSError) as e:
  temp.unlink(missing_ok=True);log.append({'date':date,'url':url,'status':'unavailable','reason':str(e)})
(root/'data/reports/source-expansion.json').write_text(json.dumps({'checked_at':datetime.now(timezone.utc).isoformat(),'sources':log},indent=2));print(json.dumps(log,indent=2))
