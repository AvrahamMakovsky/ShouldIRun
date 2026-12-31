import hashlib,json,unittest,tempfile
from pathlib import Path
from unittest.mock import patch
import historical_prior as m
import web_candidate as w

class PriorTests(unittest.TestCase):
    def test_expected_sample(self):
        r=m.prior(1,15)
        self.assertEqual((r['median_seconds'],r['observed_range_seconds'],r['training_sample_count'],r['holdout_sample_count'],r['holdout_range_hits']),(3002,[2364,4297],15,15,12))
        self.assertEqual((r['median_absolute_error_seconds'],r['scheduled_baseline_median_absolute_error_seconds']),(463,1460))
        self.assertEqual(r['coverage'],'PARTIAL');self.assertFalse(r['calibrated_forecast'])
    def test_bound_direction_hour_no_generalization(self):
        for direction in (1,2):
            for hour in range(24):
                if (direction,hour)==(1,15):continue
                with self.subTest(direction=direction,hour=hour):
                    r=m.prior(direction,hour);self.assertEqual(r['coverage'],'UNAVAILABLE');self.assertIsNone(r['median_seconds']);self.assertIsNone(r['observed_range_seconds'])
    def test_no_passenger_eta_wait_segment(self):
        for d,h in ((1,15),(2,15),(1,14)):
            r=m.prior(d,h);self.assertTrue(all(r[k] is None for k in ('live_eta','wait_seconds','segment_seconds')));self.assertFalse(r['calibrated_forecast'])
    def test_bad_input(self):
        for d,h in ((True,15),(1,True),(0,15),(1,24),(1,-1),('1',15),(1,'15')):
            with self.subTest(d=d,h=h),self.assertRaises(ValueError):m.prior(d,h)
    def test_pin_and_fail_closed(self):
        self.assertEqual(hashlib.sha256(m.PRIOR.read_bytes()).hexdigest(),m.PRIOR_SHA256)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'prior.json'
            with patch.object(m,'PRIOR',p):
                self.assertEqual(m.prior(1,15)['coverage'],'UNAVAILABLE')
                p.write_bytes(b'{"median_seconds":1}')
                self.assertEqual(m.prior(1,15)['coverage'],'UNAVAILABLE')
                p.write_bytes(b'x'*8193)
                self.assertEqual(m.prior(1,15)['coverage'],'UNAVAILABLE')
    def handler(self,q):
        h=object.__new__(w.Handler);h.path='/api/history/mot-509/prior?'+q;out=[];h.send_json=lambda r,status=200:out.append((r,status));return h,out
    def test_actual_handler_supported(self):
        h,out=self.handler('direction=1&hour=15');h.do_GET();self.assertEqual(out,[(m.prior(1,15),200)])
    def test_actual_handler_unsupported_scope(self):
        for q in ('direction=2&hour=15','direction=1&hour=14'):
            h,out=self.handler(q);h.do_GET();self.assertEqual(out[0][1],200);self.assertEqual(out[0][0]['coverage'],'UNAVAILABLE')
    def test_actual_handler_rejects_malformed(self):
        for q in ('','direction=1','hour=15','direction=01&hour=15','direction=1&hour=5','direction=1&hour=24','direction=1&hour=15&hour=16','direction=1&direction=2&hour=15','direction=1&hour=15&date=2026-12-31','direction=1&hour='):
            h,out=self.handler(q)
            with patch('historical_prior.prior') as f:h.do_GET();f.assert_not_called()
            self.assertEqual(out[0][1],400)
if __name__=='__main__':unittest.main()
