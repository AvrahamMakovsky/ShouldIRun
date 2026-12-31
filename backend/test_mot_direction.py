import copy,json,unittest
from pathlib import Path
from unittest.mock import patch
import mot_history as m
import web_candidate as w
DAY='2026-02-22'
class DirectionTests(unittest.TestCase):
    def setUp(self): self.outbound=json.loads(Path('mot-509-20260222-direction1-sample.json').read_text());self.returning=json.loads(Path('mot-509-20260222-api-sample.json').read_text())
    def test_correct_outbound(self):
        x=m.summarize(self.outbound,DAY,1);self.assertEqual(x['counts'],dict(returned=59,recorded=53,not_operated=1,incomplete=0,invalid=5,duplicate_or_conflict=0));self.assertEqual(x['duration_statistics']['median_seconds'],1980);self.assertEqual(x['coverage'],'PARTIAL');self.assertEqual(next(a for a in x['hourly_statistics'] if a['scheduled_hour']=='15')['median_seconds'],2482)
    def test_outbound_endpoints(self):
        x=m.summarize(self.outbound,DAY,1);p=x['route_endpoint_metadata'];self.assertEqual((p['origin_code'],p['destination_code'],p['line_ref'],p['licensed_trips']),('1094','3144',20272,54));self.assertFalse(p['licensed_trip_count_matches_reported']);self.assertEqual(x['endpoint_stop_join'],'UNVERIFIED');self.assertIsNone(x['live_eta'])
    def test_return_endpoints(self):
        p=m.summarize(self.returning,DAY,2)['route_endpoint_metadata'];self.assertEqual((p['origin_code'],p['destination_code'],p['line_ref']),('5853','6116',20273))
    def test_wrong_direction_never_mixes(self):
        x=m.summarize(self.outbound,DAY,2);self.assertEqual(x['counts']['invalid'],59);self.assertIsNone(x['duration_statistics'])
    def test_metadata_never_extrapolates_date(self): self.assertIsNone(m.summarize({'success':False},'2026-02-23',1)['route_endpoint_metadata'])
    def test_invalid_direction(self):
        for d in (0,3,True,'1',None):
            with self.subTest(d=d),self.assertRaises(ValueError):m.summarize(self.outbound,DAY,d)
    def handler(self,query):
        h=object.__new__(w.Handler);h.path='/api/history/mot-509?'+query;out=[];h.send_json=lambda p,status=200:out.append((p,status));return h,out
    def test_explicit_direction(self):
        h,out=self.handler('date='+DAY+'&direction=1')
        with patch('mot_history.fetch_day',return_value=m.summarize(self.outbound,DAY,1)) as f:h.do_GET();f.assert_called_once_with(DAY,direction=1)
        self.assertEqual(out[0][1],200)
    def test_invalid_queries(self):
        for q in ('direction=3','direction=','direction=1&direction=2','direction=01','direction=1&extra=x'):
            h,out=self.handler('date='+DAY+'&'+q)
            with patch('mot_history.fetch_day') as f:h.do_GET();f.assert_not_called()
            self.assertEqual(out[0][1],400)
if __name__=='__main__':unittest.main()
