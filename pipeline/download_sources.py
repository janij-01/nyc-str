"""Restore exactly the sources used for the final report; fail on changed bytes."""
from pathlib import Path
import argparse,hashlib,io,json,urllib.request,zipfile
ROOT=Path(__file__).resolve().parents[1]
def run(check_only=False):
    catalog=json.loads((ROOT/'config/source-downloads.json').read_text())
    for item in catalog['files']:
        target=(ROOT/item['path']).resolve()
        if not target.is_relative_to(ROOT/'data/raw'):raise ValueError('Invalid raw destination')
        if target.exists():raw=target.read_bytes()
        elif check_only:raise FileNotFoundError(item['path'])
        else:
            with urllib.request.urlopen(item['url'],timeout=120) as response:raw=response.read()
            if item.get('zip_member'):
                with zipfile.ZipFile(io.BytesIO(raw)) as archive:raw=archive.read(item['zip_member'])
        if hashlib.sha256(raw).hexdigest()!=item['sha256']:
            raise ValueError('Source changed: '+item['path']+'. Restore original bytes; do not substitute an updated release.')
        if not target.exists():
            target.parent.mkdir(parents=True,exist_ok=True)
            temporary=target.with_suffix(target.suffix+'.download');temporary.write_bytes(raw);temporary.replace(target)
        print('VERIFIED',item['path'])
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--check-only',action='store_true');args=parser.parse_args();run(args.check_only)
