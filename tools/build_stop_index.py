"""Build a compact public stop index from official GTFS stops.txt/translations.txt.
Published aliases are display/search only; the planner resolves each selected code against dated STRIDE.
"""
import csv, json, gzip, re, sys, collections, pathlib
source=pathlib.Path(sys.argv[1])
target=pathlib.Path(sys.argv[2])
def read(name):
    with (source/name).open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))
translation=collections.defaultdict(set)
for r in read('translations.txt'):
    if r['lang']=='EN' and r['translation'].strip(): translation[r['trans_id']].add(r['translation'])
def en(s):
    a=translation.get(s,set())
    return next(iter(a)) if len(a)==1 else ''
def city(s):
    m=re.search(r'עיר:\s*(.*?)\s+רציף:',s)
    return m.group(1).strip() if m else ''
rows=set()
for r in read('stops.txt'):
    if r['location_type']!='0' or not r['stop_code'].isdigit():continue
    code=int(r['stop_code']); name=r['stop_name'].strip(); c=city(r['stop_desc'])
    if not 0<code<10000000000 or not name or not c:continue
    rows.add((code,name,en(name),c,en(c)))
result={'version':'2026-12-30T17:39:59Z','rows':sorted(rows)}
payload=json.dumps(result,ensure_ascii=False,separators=(',',':')).encode()
target.write_bytes(gzip.compress(payload,compresslevel=9,mtime=0))
print(len(rows),sum(bool(r[2]) for r in rows),len(payload),target.stat().st_size)
