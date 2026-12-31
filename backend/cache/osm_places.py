"""Bounded offline OSM place/address gazetteer, separate from GTFS database.
OSM data © OpenStreetMap contributors, ODbL https://www.openstreetmap.org/copyright.
Node points and approximate way representative points only; not a full street geocoder.
"""
import argparse,hashlib,math,os,sqlite3,tempfile,time
from pathlib import Path
import osmium
from gtfs_cache import fold,nearby,open_readonly

SCHEMA="""
CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE places(id INTEGER PRIMARY KEY,osm_kind TEXT NOT NULL,osm_id INTEGER NOT NULL,label TEXT NOT NULL,he TEXT NOT NULL,en TEXT NOT NULL,city TEXT NOT NULL,category TEXT NOT NULL,lat REAL NOT NULL,lon REAL NOT NULL,precision TEXT NOT NULL,terms TEXT NOT NULL,UNIQUE(osm_kind,osm_id));
CREATE VIRTUAL TABLE places_fts USING fts5(terms,tokenize='trigram',content='places',content_rowid='id');
"""
CATEGORIES=('place','amenity','tourism','shop','leisure','railway','public_transport','historic','office','healthcare','highway')
def clean(x):return str(x or '').strip()[:200]
def fields(tags):
    name=clean(tags.get('name'));he=clean(tags.get('name:he'));en=clean(tags.get('name:en'))
    street=clean(tags.get('addr:street'));number=clean(tags.get('addr:housenumber'));city=clean(tags.get('addr:city') or tags.get('is_in:city'))
    address=bool(street and number);category=next((k+':'+clean(tags.get(k)) for k in CATEGORIES if tags.get(k)), '')
    if not address and (not (name or he or en) or not category):return None
    if address:category='address'
    label=(street+' '+number) if address else name or he or en
    terms=fold(' '.join((label,name,he,en,street,number,city,clean(tags.get('alt_name')),clean(tags.get('official_name')))))
    return label,he,en,city,category,terms
class Handler(osmium.SimpleHandler):
    def __init__(self,db):
        super().__init__();self.db=db;self.batch=[];self.count=0;self.skipped_geometry=0
    def add(self,kind,obj,loc,attrs,precision):
        lat,lon=loc
        if not (-90<=lat<=90 and -180<=lon<=180 and math.isfinite(lat) and math.isfinite(lon)):return
        label,he,en,city,cat,terms=attrs
        self.batch.append((kind,obj.id,label,he,en,city,cat,lat,lon,precision,terms))
        if len(self.batch)>=10000:self.flush()
    def flush(self):
        if not self.batch:return
        self.db.executemany('INSERT INTO places(osm_kind,osm_id,label,he,en,city,category,lat,lon,precision,terms) VALUES(?,?,?,?,?,?,?,?,?,?,?)',self.batch)
        self.count+=len(self.batch);self.batch.clear();self.db.commit()
    def node(self,n):
        attrs=fields(n.tags)
        if attrs and n.location.valid():self.add('node',n,(n.location.lat,n.location.lon),attrs,'mapped_point')
    def way(self,w):
        attrs=fields(w.tags)
        if not attrs:return
        pts=[]
        for n in w.nodes:
            if not n.location.valid():self.skipped_geometry+=1;return
            pts.append((n.location.lat,n.location.lon))
        if not pts:return
        if len(pts)>2 and pts[0]==pts[-1]:pts.pop()
        # Mean of mapped vertices is a representative point, not a door, border or walking route.
        self.add('way',w,(sum(x[0] for x in pts)/len(pts),sum(x[1] for x in pts)/len(pts)),attrs,'approximate_way_point')
def create(source,target,revision):
    if target.exists() or not revision:raise ValueError('new immutable target and revision required')
    fd,tmp=tempfile.mkstemp(prefix=target.name+'.building-',dir=target.parent);os.close(fd);start=time.monotonic()
    try:
        with source.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
        with sqlite3.connect(tmp) as db:
            db.execute('PRAGMA synchronous=OFF');db.execute('PRAGMA cache_size=-32768');db.executescript(SCHEMA)
            h=Handler(db);h.apply_file(str(source),locations=True,idx='flex_mem');h.flush()
            print('indexed features',h.count,'skipped missing geometry',h.skipped_geometry,flush=True)
            db.execute("INSERT INTO places_fts(places_fts) VALUES('rebuild')")
            db.execute('CREATE INDEX place_category ON places(category)')
            db.executemany('INSERT INTO meta VALUES(?,?)',[('source_revision',revision),('source_sha256',digest),('license','ODbL'),('attribution','© OpenStreetMap contributors'),('count',str(h.count)),('skipped_geometry',str(h.skipped_geometry)),('complete','1')]);db.commit()
            if db.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:raise ValueError('database integrity failed')
        os.link(tmp,target);os.unlink(tmp);print('complete',target.stat().st_size,'bytes',round(time.monotonic()-start,2),'seconds',flush=True)
    except BaseException:
        Path(tmp).unlink(missing_ok=True);raise
def locality(db,city):
    if not city:return None
    q=fold(city)
    rows=db.execute("SELECT label,he,en,lat,lon,precision FROM places WHERE category IN ('place:city','place:town','place:village','place:municipality')").fetchall()
    matches=[dict(r) for r in rows if q in {fold(r['label']),fold(r['he']),fold(r['en'])}]
    if not matches:return None
    matches.sort(key=lambda r: r['precision']!='mapped_point')
    a=matches[0]
    # Multiple map representations of one city are okay; distant namesakes are not.
    if any(math.hypot((x['lat']-a['lat'])*111.2,(x['lon']-a['lon'])*111.2*math.cos(math.radians(a['lat'])))>5 for x in matches):return None
    return a
def search(db,q,limit=12,city=''):
    q=fold(q);tokens=q.split()
    if not tokens or len(q)<2 or len(q)>100 or len(tokens)>10 or not 1<=limit<=30:return []
    anchor=locality(db,city) if city else None
    if city and not anchor:return []
    if not city:
        # Recognize a fully named city suffix without requiring a separate field.
        for k in range(min(4,len(tokens)-1),0,-1):
            candidate=locality(db,' '.join(tokens[-k:]))
            if candidate:
                anchor=candidate;tokens=tokens[:-k];q=' '.join(tokens);break
    big=[t for t in tokens if len(t)>=3];small=[t for t in tokens if len(t)<3]
    filters=['p.terms LIKE ?' for _ in small];params=['%'+t+'%' for t in small]
    if big:
        filters.insert(0,'p.id IN (SELECT rowid FROM places_fts WHERE places_fts MATCH ?)')
        params.insert(0,' AND '.join('"'+t+'"' for t in big))
    if anchor:
        # 15 km search area around mapped settlement point, not city boundary proof.
        dy=15/111.2;dx=dy/max(.01,math.cos(math.radians(anchor['lat'])))
        filters.extend(['p.lat BETWEEN ? AND ?','p.lon BETWEEN ? AND ?'])
        params.extend([anchor['lat']-dy,anchor['lat']+dy,anchor['lon']-dx,anchor['lon']+dx])
    db.create_function('norm',1,fold,deterministic=True)
    sql="SELECT p.osm_kind,p.osm_id,p.label,p.he,p.en,p.city,p.category,p.lat,p.lon,p.precision FROM places p WHERE "+' AND '.join(filters)+" ORDER BY CASE WHEN norm(p.label)=? OR norm(p.he)=? OR norm(p.en)=? THEN 0 ELSE 1 END,CASE WHEN p.category LIKE 'place:%' THEN 0 WHEN p.category LIKE 'historic:%' OR p.category LIKE 'tourism:%' THEN 1 WHEN p.category='address' THEN 2 ELSE 3 END, length(p.label),p.id LIMIT ?"
    out=[dict(r) for r in db.execute(sql,(*params,q,q,q,limit))]
    if anchor:
        for r in out:r['locality_context']=anchor['label'];r['locality_context_kind']='15_km_mapped_settlement_area_not_boundary'
    return out
def search_with_stops(places,gtfs,q,limit=5,radius=500,city=''):
    result=[]
    for p in search(places,q,limit,city):
        stops=nearby(gtfs,p['lat'],p['lon'],radius,10)
        cities={s['city'] for s in stops[:3] if s['city']}
        inferred=next(iter(cities)) if len(cities)==1 else None
        result.append({**p,'nearby_stops':stops,'nearby_stop_city_hint':inferred})
    return result
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('pbf',type=Path);p.add_argument('target',type=Path);p.add_argument('revision');a=p.parse_args();create(a.pbf,a.target,a.revision)
