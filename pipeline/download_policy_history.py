from pathlib import Path
import concurrent.futures,hashlib,json,urllib.request,zipfile
root=Path(__file__).resolve().parents[1];folder=root/'data/raw/ose-history';folder.mkdir(exist_ok=True)
def download(year):
 url=f'https://www.nyc.gov/assets/specialenforcement/downloads/excel/ose-local-law-18-report-FY{year}.xlsx';target=folder/f'ose-local-law-18-report-FY{year}.xlsx'
 if not target.exists():
  with urllib.request.urlopen(url,timeout=60) as response:content=response.read()
  temp=target.with_suffix('.download');temp.write_bytes(content)
  if not zipfile.is_zipfile(temp):temp.unlink();raise ValueError('Not a valid XLSX file')
  temp.rename(target)
 return {'year':year,'url':url,'path':str(target.relative_to(root)),'bytes':target.stat().st_size,'sha256':hashlib.sha256(target.read_bytes()).hexdigest()}
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:items=list(pool.map(download,[2023,2024,2025,2026]))
(root/'data/reports/policy-history-downloads.json').write_text(json.dumps(items,indent=2));print(json.dumps(items,indent=2))
