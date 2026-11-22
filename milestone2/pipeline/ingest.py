"""Load unchanged source values into an isolated PostgreSQL raw schema.

Requires Python 3 + openpyxl, Docker, and the container in compose.yaml.
Run: python ingest.py /path/to/rawdata
Reruns fail if raw tables already exist, protecting completed work.
"""
import csv
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from datetime import datetime, timezone

import openpyxl

ROOT = Path(sys.argv[1]).resolve()
OUT = Path(__file__).resolve().parent.parent / 'evidence'
OUT.mkdir(exist_ok=True)
CONTAINER = os.environ.get('NYC_CONTAINER', 'nyc-str-milestone2')
CMD = ['docker', 'exec', '-i', CONTAINER, 'psql', '-X', '-v', 'ON_ERROR_STOP=1', '-U', 'nyc_student', '-d', 'nyc_str']

def sql(s):
    return subprocess.run(CMD + ['-At', '-c', s], check=True, capture_output=True, text=True).stdout.strip()

def ident(s):
    return '"' + s.replace('"', '""') + '"'

def lit(s):
    return "'" + str(s).replace("'", "''") + "'"

def columns(headers):
    names = [re.sub(r'[^a-z0-9_]', '_', str(h).lower()).strip('_') for h in headers]
    if len(set(names)) != len(names) or any(not n for n in names):
        raise ValueError('Empty or duplicate normalized column names')
    return names

def copy_stream(table, names, chunks, header=False):
    # Text source values, including blanks, remain strings. No rejection rules.
    sql('CREATE TABLE raw.' + ident(table) + ' (' + ','.join(ident(n) + ' text' for n in names) + ')')
    command = 'COPY raw.' + ident(table) + ' FROM STDIN WITH (FORMAT csv, HEADER ' + str(header).lower() + ', FORCE_NOT_NULL (' + ','.join(ident(n) for n in names) + '))'
    p = subprocess.Popen(CMD + ['-c', command], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for chunk in chunks:
            p.stdin.write(chunk)
        p.stdin.close()
        p.stdin = None
        out, err = p.communicate()
    except BaseException:
        p.kill()
        p.wait()
        raise
    if p.returncode:
        raise RuntimeError(err.decode())
    count = int(out.decode().strip().split()[-1])
    print(table, count, flush=True)
    return count

def file_chunks(path):
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rb') as f:
        yield from iter(lambda: f.read(1024 * 1024), b'')

def csv_chunks(rows):
    buf = io.StringIO(newline='')
    # QUOTE_ALL distinguishes source empty strings from SQL NULL.
    writer = csv.writer(buf, quoting=csv.QUOTE_ALL)
    for row in rows:
        writer.writerow(['' if v is None else str(v) for v in row])
        if buf.tell() > 1024 * 1024:
            yield buf.getvalue().encode('utf-8')
            buf.seek(0); buf.truncate(0)
    if buf.tell():
        yield buf.getvalue().encode('utf-8')

manifest = list(csv.DictReader((ROOT / 'manifest.csv').open()))
verified = []
for r in manifest:
    path = ROOT / r['file']
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda: f.read(4 * 1024 * 1024), b''):
            h.update(b)
    ok = path.stat().st_size == int(r['bytes']) and h.hexdigest() == r['sha256']
    verified.append(dict(r, verified=ok))
    if not ok:
        raise ValueError('Checksum/size mismatch: ' + r['file'])
sql('CREATE SCHEMA raw; CREATE SCHEMA clean; CREATE SCHEMA audit;')
audit = {'executed_at_utc': datetime.now(timezone.utc).isoformat(), 'source_root': str(ROOT), 'files': verified, 'tables': []}

for r in manifest:
    path = ROOT / r['file']
    if path.name.endswith('.csv') or path.name.endswith('.csv.gz'):
        opener = gzip.open if path.suffix == '.gz' else open
        with opener(path, 'rt', newline='', encoding='utf-8-sig') as f:
            headers = next(csv.reader(f))
        if r['source'] == 'insideairbnb':
            date = path.parent.name.replace('-', '')
            table = path.name.split('.')[0] + '_' + date
        else:
            table = 'zori'
        count = copy_stream(table, columns(headers), file_chunks(path), header=True)
        audit['tables'].append({'table': 'raw.' + table, 'file': r['file'], 'rows': count, 'columns': len(headers), 'headers': headers})
    elif path.suffix == '.xlsx':
        w = openpyxl.load_workbook(path, read_only=True, data_only=False)
        for sheet in w:
            rows = sheet.iter_rows(values_only=True)
            title = next(rows)
            headers = next(rows)
            count = copy_stream('ose_rows', ['excel_row'] + columns(headers), csv_chunks(([i] + list(row) for i, row in enumerate(rows, 3))))
            audit['tables'].append({'table':'raw.ose_rows', 'file': r['file'], 'rows': count, 'columns':len(headers), 'headers':list(headers), 'sheet':sheet.title, 'title':title[0]})
    elif path.suffix == '.ndjson':
        def lines():
            with path.open() as f:
                for i, line in enumerate(f, 1):
                    json.loads(line)  # Fail visibly on malformed JSON; preserve exact line.
                    yield [i, line.rstrip('\r\n')]
        count = copy_stream('requests_json', ['source_line', 'payload'], csv_chunks(lines()))
        audit['tables'].append({'table':'raw.requests_json', 'file':r['file'], 'rows':count, 'columns':2})
    else:
        # Exact document text plus parsed JSONB (created in cleaning.sql).
        text = path.read_text()
        json.loads(text)
        table = {'modzcta.geojson':'zip_document', 'neighbourhoods.geojson':'neighbourhood_document'}.get(path.name, 'complaint_census_document')
        count = copy_stream(table, ['payload'], csv_chunks([[text]]))
        audit['tables'].append({'table':'raw.'+table, 'file':r['file'], 'rows':count, 'columns':1})

copy_stream('manifest', columns(list(manifest[0])), csv_chunks([list(r.values()) for r in manifest]))
(OUT / 'ingestion.json').write_text(json.dumps(audit, indent=2))
print('INGESTION COMPLETE', flush=True)
