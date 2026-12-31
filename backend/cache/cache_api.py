"""Read-only local API prototype for the offline GTFS and OSM caches.
Run after both validated snapshots are available. Loopback only by default;
public hosting, refresh automation and mobile/frontend hookup are separate gates.
"""
from __future__ import annotations
import argparse,json,re,time
from contextlib import closing
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from gtfs_cache import open_readonly,search as stop_search,nearby,direct
from osm_places import search_with_stops
def lookup(db,key):
    row=db.execute('SELECT value FROM meta WHERE key=?',(key,)).fetchone();return row[0] if row else None
def deadline(db):
    end=time.monotonic()+5
    db.set_progress_handler(lambda:int(time.monotonic()>end),10000)
def query(path,gtfs,osm):
    if len(path)>1024:raise ValueError('query too long')
    url=urlsplit(path);p=parse_qs(url.query,strict_parsing=bool(url.query),max_num_fields=8,keep_blank_values=True)
    def only(*fields):
        if set(p)-set(fields) or any(len(v)!=1 for v in p.values()):raise ValueError('invalid query parameters')
    def val(k):
        if k not in p or not p[k][0]:raise ValueError('missing parameter '+k)
        return p[k][0]
    with closing(open_readonly(gtfs)) as g,closing(open_readonly(osm)) as o:
        deadline(g);deadline(o)
        out={'gtfs_revision':lookup(g,'source_revision'),'osm_revision':lookup(o,'source_revision'),'attribution':'© OpenStreetMap contributors (ODbL): https://www.openstreetmap.org/copyright','data_kind':'STATIC_SNAPSHOT_NOT_LIVE_ETA'}
        if url.path=='/health':
            only();out['status']='ready';out['invalid_trips']=int(lookup(g,'rows_invalid_trip') or 0)
        elif url.path=='/stops':
            only('q');out['stops']=stop_search(g,val('q'))
        elif url.path=='/places':
            only('q','city');out['places']=search_with_stops(o,g,val('q'),city=p.get('city',[''])[0]);out['distance_kind']='straight_line_not_walking'
        elif url.path=='/nearby':
            only('lat','lon','radius');out['stops']=nearby(g,float(val('lat')),float(val('lon')),int(p.get('radius',['500'])[0]));out['distance_kind']='straight_line_not_walking'
        elif url.path=='/direct':
            only('from','to','date','time');out['routes']=direct(g,int(val('from')),int(val('to')),val('date'),val('time'));out['coverage']='direct scheduled bus rides on selected GTFS service day; no transfers, walking, or observed arrival time'
        elif url.path=='/shape':
            only('id');key=val('id')
            if not re.fullmatch(r'[a-zA-Z0-9_\-]{1,60}',key):raise ValueError('invalid shape ID')
            rows=g.execute('SELECT lat,lon FROM shapes WHERE shape=? ORDER BY seq LIMIT 10001',(key,)).fetchall();out['complete']=len(rows)<=10000;out['coordinates']=[[r['lon'],r['lat']] for r in rows[:10000]]
        else:raise LookupError('unknown endpoint')
        return out
def serve(gtfs,osm,port=8082):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass # don't store place/address queries or coordinates
        def do_GET(self):
            try:data=query(self.path,gtfs,osm);status=200
            except ValueError:data={'error':'invalid query'};status=400
            except LookupError:data={'error':'not found'};status=404
            except Exception:data={'error':'cache unavailable'};status=503
            body=json.dumps(data,ensure_ascii=False,separators=(',',':')).encode()
            self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    ThreadingHTTPServer(('127.0.0.1',port),Handler).serve_forever()
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('gtfs',type=Path);p.add_argument('osm',type=Path);p.add_argument('--port',type=int,default=8082);a=p.parse_args();serve(a.gtfs,a.osm,a.port)
