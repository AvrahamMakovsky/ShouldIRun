import csv,io,sqlite3,tempfile,unittest,zipfile
from pathlib import Path
from gtfs_cache import create,open_readonly,search,nearby,direct,sec

def fixture(path,invalid=False):
    files={
      'agency.txt':[['agency_id','agency_name'],['2','Superbus'],['3','Other']],
      'routes.txt':[['route_id','agency_id','route_short_name','route_long_name','route_desc','route_type'],['1','2','509','A-B','x-1-#','3'],['2','3','509','Other','y-2-#','3']],
      'calendar.txt':[['service_id','sunday','monday','tuesday','wednesday','thursday','friday','saturday','start_date','end_date'],['1',1,1,1,1,1,0,0,'20261228','20270104']],
      'calendar_dates.txt':[['service_id','date','exception_type'],['1','20261231',2],['1','20270101',1]],
      'stops.txt':[['stop_id','stop_code','stop_name','stop_desc','stop_lat','stop_lon','location_type','parent_station'],['1','1094','קרית מדע ב','רחוב: א עיר: ירושלים רציף: ','31.805861','35.207931','0',''],['2','3144','מלחה','רחוב: ב עיר: ירושלים רציף: ','31.748571','35.186397','0',''],['3','99','Other','רחוב: ג עיר: חיפה רציף: ','32.8','35','0','']],
      'translations.txt':[['trans_id','lang','translation'],['קרית מדע ב','EN','Science Campus B'],['מלחה','EN','Malha'],['ירושלים','EN','Jerusalem']],
      'trips.txt':[['route_id','service_id','trip_id','trip_headsign','direction_id','shape_id'],['1','1','trip1','Malha','1','shape'],['2','1','trip2','Other','0','shape']],
      'stop_times.txt':[['trip_id','arrival_time','departure_time','stop_id','stop_sequence','pickup_type','drop_off_type'],['trip1','15:10:00','15:10:00','1','1','0','1'],['trip1','15:36:00','15:36:00','2','2','1','0'],['trip2','15:20:00','15:20:00','3','1','0','1'],['trip2','15:40:00','15:40:00','2','2','1','0']],
      'shapes.txt':[['shape_id','shape_pt_sequence','shape_pt_lat','shape_pt_lon'],['shape','1','31.8','35.2'],['shape','2','31.7','35.1']]
    }
    if invalid=='chronology':files['stop_times.txt'][2][1:3]=['15:00:00','15:00:00']
    elif invalid:files['stop_times.txt'][2][3]='999'
    with zipfile.ZipFile(path,'w') as z:
        for name,rows in files.items():
            f=io.StringIO(newline='');csv.writer(f).writerows(rows);z.writestr(name,f.getvalue())
class T(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.source=self.root/'feed.zip';self.dest=self.root/'test.db'
        fixture(self.source);create(self.source,self.dest,'fixture');self.db=open_readonly(self.dest)
    def tearDown(self):self.db.close();self.tmp.cleanup()
    def test_search_bilingual(self):
        self.assertEqual(search(self.db,'ence camp jeru')[0]['code'],'1094')
        self.assertEqual(search(self.db,'מלחה Jerusalem')[0]['code'],'3144')
        self.assertEqual(search(self.db,'מלחה חיפה'),[])
    def test_nearby(self):
        self.assertEqual(nearby(self.db,31.805861,35.207931)[0]['code'],'1094')
        self.assertEqual(nearby(self.db,31.805861,35.207931)[0]['distance_m'],0)
        self.assertEqual(nearby(self.db,31.805861,35.207931,100),[nearby(self.db,31.805861,35.207931,100)[0]])
    def test_route_exact_identity(self):
        rows=direct(self.db,1,2,'2026-12-30','15:00:00');self.assertEqual(len(rows),1);self.assertEqual(rows[0]['agency'],2);self.assertEqual(rows[0]['arr']-rows[0]['dep'],1560)
        self.assertEqual(direct(self.db,1,2,'2026-12-31','15:00:00'),[])
        self.assertEqual(len(direct(self.db,1,2,'2027-01-01','15:00:00')),1)
        self.assertEqual(direct(self.db,2,1,'2026-12-30','15:00:00'),[])
        self.assertEqual(direct(self.db,1,2,'2026-12-30','16:00:00'),[])
    def test_time(self):
        self.assertEqual(sec('25:02:03'),90123)
        with self.assertRaises(ValueError):sec('25:62:03')
    def test_immutable(self):
        with self.assertRaises(ValueError):create(self.source,self.dest,'second')
        with self.assertRaises(sqlite3.OperationalError):self.db.execute("DELETE FROM stops")
    def test_chronology_quarantine(self):
        fixture(self.source,'chronology');target=self.root/'quarantined.db'
        self.assertEqual(create(self.source,target,'quarantine')['invalid_trip'],1)
        with open_readonly(target) as db:
            self.assertEqual(direct(db,1,2,'2026-12-30','15:00:00'),[])
            self.assertEqual(len(direct(db,3,2,'2026-12-30','15:00:00')),1)
    def test_reject_bad_source(self):
        fixture(self.source,True);target=self.root/'bad.db'
        with self.assertRaises(ValueError):create(self.source,target,'bad')
        self.assertFalse(target.exists());self.assertFalse(list(self.root.glob('bad.db.building-*')))
if __name__=='__main__':unittest.main()
