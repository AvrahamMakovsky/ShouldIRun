import json,unittest, tempfile
from pathlib import Path
from unittest.mock import patch
import historical_hourly as m
import web_candidate as w
class Hourly(unittest.TestCase):
    def test_all_hours(self):
        d=m.hourly(1); b=d['buckets']
        self.assertEqual([x['hour'] for x in b],list(range(6,24)))
        self.assertEqual((sum(x['training_n'] for x in b),sum(x['holdout_n'] for x in b)),(265,261))
        self.assertEqual([x['median_seconds'] for x in b if x['hour'] in (14,15,16)],[2630,3002,2269.5])
        self.assertTrue(all(x['training_n']>=10 and x['holdout_n']>=10 and x['training_days']>=4 and x['holdout_days']>=4 for x in b))
        self.assertTrue(all(d[k] is None for k in ('live_eta','wait_seconds','segment_seconds')))
        self.assertFalse(d['calibrated_forecast'])
    def test_unsupported_and_corrupt(self):
        self.assertEqual(m.hourly(2)['buckets'],[])
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'test.json';p.write_bytes(b'falsified')
            with patch.object(m,'DATA',p):self.assertEqual(m.hourly(1)['coverage'],'UNAVAILABLE')
    def test_handler(self):
        for query,status in [('direction=1',200),('direction=2',200),('',400),('direction=1&direction=2',400),('direction=1&hour=14',400)]:
            h=object.__new__(w.Handler);h.path='/api/history/mot-509/hourly?'+query;out=[]
            h.send_json=lambda obj,status=200:out.append((obj,status));h.do_GET()
            self.assertEqual(out[0][1],status)
            if query=='direction=1':self.assertEqual(out[0][0],m.hourly(1))
