"""Immutable, versioned SQLite cache for a downloaded public GTFS snapshot.
No network, database server, API credentials, or live-ETA claims.
"""
from __future__ import annotations
import argparse,csv,datetime as dt,hashlib,io,math,os,re,sqlite3,tempfile,time,unicodedata,zipfile
from pathlib import Path
from collections import defaultdict

SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE agency(id INTEGER PRIMARY KEY,name TEXT NOT NULL);
CREATE TABLE routes(id INTEGER PRIMARY KEY,agency INTEGER NOT NULL,number TEXT NOT NULL,label TEXT NOT NULL,description TEXT NOT NULL,kind INTEGER NOT NULL);
CREATE TABLE calendar(id INTEGER PRIMARY KEY,days INTEGER NOT NULL,start TEXT NOT NULL,end TEXT NOT NULL);
CREATE TABLE exceptions(service INTEGER NOT NULL,day TEXT NOT NULL,kind INTEGER NOT NULL,PRIMARY KEY(service,day)) WITHOUT ROWID;
CREATE TABLE stops(id INTEGER PRIMARY KEY,code TEXT NOT NULL,name TEXT NOT NULL,english TEXT NOT NULL,city TEXT NOT NULL,city_en TEXT NOT NULL,lat REAL,lon REAL,kind INTEGER NOT NULL,parent TEXT NOT NULL,description TEXT NOT NULL,search TEXT NOT NULL);
CREATE VIRTUAL TABLE stop_geo USING rtree(id,min_lon,max_lon,min_lat,max_lat);
CREATE TABLE trips(id INTEGER PRIMARY KEY,trip_key TEXT NOT NULL UNIQUE,route INTEGER NOT NULL,service INTEGER NOT NULL,headsign TEXT NOT NULL,direction TEXT NOT NULL,shape TEXT NOT NULL);
CREATE TABLE invalid_trip(trip INTEGER PRIMARY KEY,reason TEXT NOT NULL);
CREATE TABLE times(trip INTEGER NOT NULL,seq INTEGER NOT NULL,stop INTEGER NOT NULL,arr INTEGER NOT NULL,dep INTEGER NOT NULL,pick INTEGER NOT NULL,dropoff INTEGER NOT NULL);
CREATE TABLE shapes(shape TEXT NOT NULL,seq INTEGER NOT NULL,lat REAL NOT NULL,lon REAL NOT NULL);
"""
INDICES = """
CREATE INDEX stop_code ON stops(code);
CREATE INDEX routes_number ON routes(number,agency);
CREATE INDEX trip_route ON trips(route,service);
CREATE UNIQUE INDEX time_trip_seq ON times(trip,seq);
CREATE INDEX time_origin ON times(stop,dep,trip);
CREATE INDEX time_destination ON times(stop,trip,seq);
CREATE UNIQUE INDEX shape_seq ON shapes(shape,seq);
"""
FILES={'agency.txt','routes.txt','calendar.txt','stops.txt','translations.txt','trips.txt','stop_times.txt','shapes.txt'}
def fold(s):
    return ' '.join(''.join(c if c.isalnum() else ' ' for c in unicodedata.normalize('NFKD',s.casefold()) if not unicodedata.combining(c)).split())
def city(desc):
    m=re.search(r'עיר:\s*(.*?)\s+רציף:',desc)
    return m.group(1).strip() if m else ''
def sec(s):
    v=s.split(':')
    if len(v)!=3 or not all(x.isdigit() for x in v):raise ValueError('invalid GTFS time')
    h,m,t=map(int,v)
    if h>71 or m>=60 or t>=60:raise ValueError('invalid GTFS time')
    return h*3600+m*60+t
def coord(v,lo,hi):
    if v=='':return None
    x=float(v)
    if not math.isfinite(x) or not lo<=x<=hi:raise ValueError('invalid coordinate')
    return x
def day(s):
    if len(s)!=8 or dt.datetime.strptime(s,'%Y%m%d').strftime('%Y%m%d')!=s:raise ValueError('invalid GTFS day')
    return s
def rows(z,name):
    with z.open(name) as f,io.TextIOWrapper(f,encoding='utf-8-sig',newline='') as txt:
        for r in csv.DictReader(txt):
            if None in r or None in r.values():raise ValueError('invalid CSV shape: '+name)
            yield r
def insert(db,table,values,arity):
    sql='INSERT INTO '+table+' VALUES('+','.join('?'*arity)+')'
    count=0;batch=[]
    for r in values:
        batch.append(r)
        if len(batch)>=20000:
            db.executemany(sql,batch);count+=len(batch);batch.clear()
    if batch:db.executemany(sql,batch);count+=len(batch)
    db.commit();print(table,count,flush=True);return count
def create(source:Path,target:Path,revision:str):
    if not revision or target.exists():raise ValueError('new immutable target and source revision required')
    fd,tmp=tempfile.mkstemp(prefix=target.name+'.building-',dir=target.parent);os.close(fd)
    start=time.monotonic()
    try:
        with source.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
        with zipfile.ZipFile(source) as z,sqlite3.connect(tmp) as db:
            if not FILES<=set(z.namelist()) or len(z.namelist())!=len(set(z.namelist())):raise ValueError('required or unique source members missing')
            db.execute('PRAGMA journal_mode=DELETE');db.execute('PRAGMA synchronous=OFF');db.execute('PRAGMA temp_store=FILE');db.execute('PRAGMA cache_size=-65536')
            db.executescript(SCHEMA)
            counts={}
            english=defaultdict(set)
            for r in rows(z,'translations.txt'):
                if r['lang']=='EN' and r['translation'].strip():english[r['trans_id']].add(r['translation'])
            def en(s):
                v=english.get(s,set());return next(iter(v)) if len(v)==1 else ''
            counts['agency']=insert(db,'agency',((int(r['agency_id']),r['agency_name']) for r in rows(z,'agency.txt')),2)
            counts['routes']=insert(db,'routes',((int(r['route_id']),int(r['agency_id']),r['route_short_name'],r['route_long_name'],r['route_desc'],int(r['route_type'])) for r in rows(z,'routes.txt')),6)
            def cal():
                for r in rows(z,'calendar.txt'):
                    bits=0
                    for i,w in enumerate(('monday','tuesday','wednesday','thursday','friday','saturday','sunday')):
                        if r[w] not in ('0','1'):raise ValueError('invalid service day')
                        bits|=int(r[w])<<i
                    a,b=day(r['start_date']),day(r['end_date'])
                    if a>b:raise ValueError('invalid calendar range')
                    yield int(r['service_id']),bits,a,b
            counts['calendar']=insert(db,'calendar',cal(),4)
            if 'calendar_dates.txt' in z.namelist():
                counts['exceptions']=insert(db,'exceptions',((int(r['service_id']),day(r['date']),int(r['exception_type'])) for r in rows(z,'calendar_dates.txt')),3)
                if db.execute('SELECT 1 FROM exceptions WHERE kind NOT IN (1,2) LIMIT 1').fetchone():raise ValueError('invalid calendar exception')
            def stop():
                for r in rows(z,'stops.txt'):
                    n=r['stop_name'];c=city(r['stop_desc']);e,ce=en(n),en(c)
                    yield int(r['stop_id']),r['stop_code'],n,e,c,ce,coord(r['stop_lat'],-90,90),coord(r['stop_lon'],-180,180),int(r['location_type'] or '0'),r['parent_station'],r['stop_desc'],fold(' '.join((n,e,c,ce,r['stop_desc'],r['stop_code'])))
            counts['stops']=insert(db,'stops',stop(),12)
            db.execute('INSERT INTO stop_geo SELECT id,lon,lon,lat,lat FROM stops WHERE lat IS NOT NULL AND lon IS NOT NULL AND kind=0');db.commit()
            trip_map={}
            def trips():
                for i,r in enumerate(rows(z,'trips.txt'),1):
                    k=r['trip_id']
                    if k in trip_map:raise ValueError('duplicate trip ID')
                    trip_map[k]=i
                    yield i,k,int(r['route_id']),int(r['service_id']),r['trip_headsign'],r['direction_id'],r['shape_id']
            counts['trips']=insert(db,'trips',trips(),7)
            stop_ids={r[0] for r in db.execute('SELECT id FROM stops')}
            last={};bad=set();unordered=set()
            def times():
                for r in rows(z,'stop_times.txt'):
                    a,d=sec(r['arrival_time']),sec(r['departure_time']);stop=int(r['stop_id'])
                    if stop not in stop_ids or d<a:raise ValueError('invalid stop-time endpoint or chronology')
                    pickup,drop=int(r['pickup_type'] or '0'),int(r['drop_off_type'] or '0')
                    if pickup not in (0,1,2,3) or drop not in (0,1,2,3):raise ValueError('invalid stop-time boarding rule')
                    tid,sequence=trip_map[r['trip_id']],int(r['stop_sequence'])
                    prev=last.get(tid)
                    if prev:
                        if sequence<=prev[0]:unordered.add(tid)
                        elif a<prev[1]:bad.add(tid)
                    last[tid]=(sequence,d)
                    yield tid,sequence,stop,a,d,pickup,drop
            counts['times']=insert(db,'times',times(),7)
            counts['shapes']=insert(db,'shapes',((r['shape_id'],int(r['shape_pt_sequence']),coord(r['shape_pt_lat'],-90,90),coord(r['shape_pt_lon'],-180,180)) for r in rows(z,'shapes.txt')),4)
            print('building indexes',flush=True);db.executescript(INDICES)
            if db.execute('SELECT 1 FROM routes r LEFT JOIN agency a ON a.id=r.agency WHERE a.id IS NULL LIMIT 1').fetchone():raise ValueError('orphan agency')
            if db.execute('SELECT 1 FROM trips t LEFT JOIN routes r ON r.id=t.route LEFT JOIN calendar c ON c.id=t.service WHERE r.id IS NULL OR (c.id IS NULL AND NOT EXISTS(SELECT 1 FROM exceptions x WHERE x.service=t.service AND x.kind=1)) LIMIT 1').fetchone():raise ValueError('orphan route or service')
            # Recompute any trips supplied out of sequence in sorted order.
            for tid in unordered:
                bad.discard(tid);prev=None
                for seq,a,d in db.execute('SELECT seq,arr,dep FROM times WHERE trip=? ORDER BY seq',(tid,)):
                    if prev is not None and a<prev:bad.add(tid)
                    prev=d
            db.executemany('INSERT INTO invalid_trip VALUES(?,?)',((tid,'nonmonotonic source trip') for tid in sorted(bad)))
            counts['invalid_trip']=len(bad);counts['unordered_source_trips']=len(unordered)
            print('quarantined trips',len(bad),'reordered source trips',len(unordered),flush=True)
            db.commit();db.execute('PRAGMA synchronous=FULL')
            db.executemany('INSERT INTO meta VALUES(?,?)',[('source_revision',revision),('source_sha256',digest),('created_utc',dt.datetime.now(dt.timezone.utc).isoformat()),('complete','1')]+[('rows_'+k,str(v)) for k,v in counts.items()])
            db.commit()
            if db.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:raise ValueError('database integrity failed')
        # Only publish after successful checks, with no replacement of existing snapshot.
        os.link(tmp,target);os.unlink(tmp)
        print('complete',target.stat().st_size,'bytes',round(time.monotonic()-start,2),'seconds',flush=True)
        return counts
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
def open_readonly(path):
    db=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro&immutable=1',uri=True)
    db.row_factory=sqlite3.Row
    if db.execute("SELECT value FROM meta WHERE key='complete'").fetchone()[0]!='1':db.close();raise ValueError('incomplete cache')
    return db
def search(db,q,limit=20):
    tokens=fold(q).split()
    if not tokens or len(q)>80 or not 1<=limit<=30:return []
    return [dict(r) for r in db.execute('SELECT id,code,name,english,city,city_en,lat,lon FROM stops WHERE kind=0 AND '+ ' AND '.join('search LIKE ?' for _ in tokens)+' ORDER BY CASE WHEN code=? THEN 0 ELSE 1 END,city,name,code LIMIT ?',(*['%'+x+'%' for x in tokens],q,limit))]
def nearby(db,lat,lon,radius=500,limit=12):
    if not -90<=lat<=90 or not -180<=lon<=180 or not 1<=radius<=2000 or not 1<=limit<=30:raise ValueError('invalid search')
    dy=radius/111195;dx=dy/max(.01,math.cos(math.radians(lat)))
    candidates=db.execute('SELECT s.id,s.code,s.name,s.english,s.city,s.lat,s.lon FROM stop_geo g JOIN stops s ON s.id=g.id WHERE g.max_lat>=? AND g.min_lat<=? AND g.max_lon>=? AND g.min_lon<=?',(lat-dy,lat+dy,lon-dx,lon+dx))
    result=[]
    for r in candidates:
        a=math.sin(math.radians(r['lat']-lat)/2)**2+math.cos(math.radians(lat))*math.cos(math.radians(r['lat']))*math.sin(math.radians(r['lon']-lon)/2)**2
        distance=2*6371000*math.asin(min(1,math.sqrt(a)))
        if distance<=radius:result.append({**dict(r),'distance_m':round(distance)})
    return sorted(result,key=lambda x:(x['distance_m'],x['id']))[:limit]
def direct(db,origin_id,dest_id,service_date,leave,limit=12):
    d=dt.date.fromisoformat(service_date);stamp=d.strftime('%Y%m%d');after=sec(leave)
    if origin_id==dest_id or not 1<=limit<=30:return []
    sql="""SELECT t.trip_key,r.id route_id,r.number,r.label,r.description,r.agency,a.dep,b.arr,t.direction,t.shape
    FROM times a JOIN times b ON a.trip=b.trip AND a.seq<b.seq JOIN trips t ON t.id=a.trip
    JOIN routes r ON r.id=t.route LEFT JOIN calendar c ON c.id=t.service
    LEFT JOIN exceptions ex ON ex.service=t.service AND ex.day=?
    WHERE a.stop=? AND b.stop=? AND a.dep BETWEEN ? AND ? AND b.arr>a.dep
    AND b.arr<=? AND a.pick=0 AND b.dropoff=0 AND r.kind=3 AND NOT EXISTS(SELECT 1 FROM invalid_trip bad WHERE bad.trip=t.id)
    AND (ex.kind=1 OR (ex.kind IS NULL AND c.start<=? AND c.end>=? AND (c.days & ?) !=0))
    ORDER BY b.arr,a.dep,t.id LIMIT ?"""
    return [dict(r) for r in db.execute(sql,(stamp,origin_id,dest_id,after,after+7200,after+14400,stamp,stamp,1<<d.weekday(),limit))]
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('zip',type=Path);p.add_argument('target',type=Path);p.add_argument('revision');a=p.parse_args();create(a.zip,a.target,a.revision)
