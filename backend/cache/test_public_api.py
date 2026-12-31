import hashlib
import http.client
import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from gtfs_cache import create as gtfs_create
from osm_places import create as osm_create
from test_gtfs_cache import fixture
from test_osm_places import XML
from public_api import make_server, ORIGIN

class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = TemporaryDirectory()
        d = Path(cls.tmp.name)
        feed, src = d/'feed.zip', d/'places.osm'
        fixture(feed); src.write_text(XML)
        cls.g, cls.o = d/'g.db', d/'o.db'
        gtfs_create(feed, cls.g, 'test-gtfs'); osm_create(src, cls.o, 'test-osm')
        cls.pins = [hashlib.sha256(f.read_bytes()).hexdigest() for f in (cls.g, cls.o)]
        cls.server = make_server(cls.g, cls.o, port=0)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.thread.join(timeout=3); cls.server.server_close()
        assert cls.pins == [hashlib.sha256(f.read_bytes()).hexdigest() for f in (cls.g, cls.o)]
        cls.tmp.cleanup()

    def request(self, method, path, raw=None, headers=None):
        h = {'Origin':ORIGIN}
        if headers is not None: h.update(headers)
        conn=http.client.HTTPConnection('127.0.0.1',self.server.server_address[1],timeout=3)
        try:
            conn.request(method,path,body=raw,headers=h)
            res=conn.getresponse();data=res.read()
            return res.status,dict(res.headers),json.loads(data) if data else None
        finally:conn.close()

    def post(self,path,obj,headers=None):
        h={'Content-Type':'application/json'}
        if headers:h.update(headers)
        return self.request('POST',path,json.dumps(obj),h)

    def test_health(self):
        c,h,v=self.request('GET','/health');self.assertEqual(c,200);self.assertEqual(v['status'],'ready')
        self.assertEqual(h['Access-Control-Allow-Origin'],ORIGIN);self.assertEqual(h['Cache-Control'],'no-store')
    def test_route_and_geometry(self):
        c,_,v=self.request('GET','/direct?from=1&to=2&date=2026-12-30&time=15%3A00%3A00')
        self.assertEqual(c,200);self.assertEqual(v['routes'][0]['number'],'509')
        c,_,v=self.request('GET','/shape?id=shape');self.assertEqual(c,200);self.assertEqual(v['coordinates'][0],[35.2,31.8])
    def test_post_searches(self):
        self.assertEqual(self.post('/stops',{'q':'ence camp jeru'})[2]['stops'][0]['code'],'1094')
        self.assertEqual(self.post('/places',{'q':'Test Square Jerusalem'})[2]['places'][0]['nearby_stops'][0]['code'],'1094')
        self.assertEqual(self.post('/nearby',{'lat':31.805861,'lon':35.207931,'radius':100})[2]['stops'][0]['code'],'1094')
    def test_sensitive_get_rejected(self):
        for path in ['/stops?q=foo','/places?q=test','/nearby?lat=31&lon=35']:
            self.assertEqual(self.request('GET',path)[0],405)
    def test_browser_origin(self):
        c,h,_=self.request('GET','/health',headers={'Origin':'https://example.invalid'});self.assertEqual(c,403)
        self.assertNotIn('Access-Control-Allow-Origin',h)
    def test_preflight(self):
        c,h,_=self.request('OPTIONS','/places',headers={'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'content-type'})
        self.assertEqual(c,204);self.assertEqual(h['Access-Control-Allow-Origin'],ORIGIN)
        self.assertEqual(self.request('OPTIONS','/places',headers={'Access-Control-Request-Method':'DELETE'})[0],403)
    def test_bounds(self):
        self.assertEqual(self.post('/stops',{'q':'a'*600})[0],413)
        self.assertEqual(self.post('/stops',{'q':'test','bad':'x'})[0],400)
        self.assertEqual(self.post('/stops',{'q':True})[0],400)
        self.assertEqual(self.request('POST','/stops','{"q":"a","q":"b"}',{'Content-Type':'application/json'})[0],400)
        self.assertEqual(self.request('POST','/nearby','{"lat":NaN,"lon":35}',{'Content-Type':'application/json'})[0],400)
    def test_concurrency_admission(self):
        # An HTTP response can reach the client immediately before its
        # worker's finally block releases the slot. Wait for that cleanup,
        # then occupy all four slots deterministically.
        acquired=0
        try:
            for _ in range(4):
                self.assertTrue(self.server.slots.acquire(timeout=3))
                acquired+=1
            self.assertEqual(self.request('GET','/health')[0],503)
        finally:
            for _ in range(acquired):self.server.slots.release()
        self.assertEqual(self.request('GET','/health')[0],200)
    def test_missing_endpoint(self):
        self.assertEqual(self.request('GET','/bad')[0],404)
        self.assertEqual(self.post('/health',{})[0],405)

if __name__ == '__main__': unittest.main()
