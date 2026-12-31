from pathlib import Path
import tempfile,unittest,sqlite3
from gtfs_cache import create as gtfs_create,open_readonly
from osm_places import create,search,search_with_stops
from test_gtfs_cache import fixture
from cache_api import query
XML='''<?xml version="1.0" encoding="UTF-8"?>
<osm version="0.6" generator="synthetic test">
<node id="1" lat="31.805861" lon="35.207931"><tag k="name" v="כיכר בדיקה"/><tag k="name:en" v="Test Square"/><tag k="place" v="square"/></node>
<node id="2" lat="31.8059" lon="35.2079"><tag k="addr:street" v="Test Street"/><tag k="addr:housenumber" v="42"/><tag k="addr:city" v="Jerusalem"/></node>
<node id="5" lat="31.8" lon="35.2"><tag k="name" v="ירושלים"/><tag k="name:en" v="Jerusalem"/><tag k="place" v="city"/></node>
<node id="3" lat="31.8059" lon="35.2079"/><node id="4" lat="31.806" lon="35.208"/>
<way id="11"><nd ref="3"/><nd ref="4"/><tag k="highway" v="residential"/><tag k="name" v="Test Street"/></way></osm>'''
class T(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.src=self.root/'test.osm';self.db=self.root/'osm.db';self.gtfs=self.root/'gtfs.db';self.src.write_text(XML);create(self.src,self.db,'test-osm');feed=self.root/'fixture.zip';fixture(feed);gtfs_create(feed,self.gtfs,'test-gtfs')
    def tearDown(self):self.tmp.cleanup()
    def test_partial_bilingual(self):
        with open_readonly(self.db) as d:
            self.assertEqual(search(d,'st squ')[0]['label'],'כיכר בדיקה');self.assertEqual(search(d,'כיכר בד')[0]['en'],'Test Square')
            self.assertEqual(search(d,'test street 42')[0]['category'],'address');self.assertEqual(search(d,'test square Jerusalem')[0]['locality_context'],'ירושלים')
            self.assertTrue(any(r['precision']=='approximate_way_point' for r in search(d,'test street')))
    def test_location_to_stop(self):
        with open_readonly(self.db) as d,open_readonly(self.gtfs) as g:
            self.assertEqual(search_with_stops(d,g,'test square')[0]['nearby_stops'][0]['code'],'1094')
    def test_api(self):
        self.assertEqual(query('/health',self.gtfs,self.db)['status'],'ready')
        self.assertEqual(query('/places?q=test+square',self.gtfs,self.db)['places'][0]['nearby_stops'][0]['code'],'1094')
        self.assertEqual(query('/direct?from=1&to=2&date=2026-12-30&time=15%3A00%3A00',self.gtfs,self.db)['routes'][0]['number'],'509')
        self.assertEqual(query('/shape?id=shape',self.gtfs,self.db)['coordinates'][0],[35.2,31.8])
        with self.assertRaises(ValueError):query('/stops?q=x&q=y',self.gtfs,self.db)
        with self.assertRaises(ValueError):query('/nearby?lat=nan&lon=15',self.gtfs,self.db)
        with self.assertRaises(LookupError):query('/unknown',self.gtfs,self.db)
if __name__=='__main__':unittest.main()
