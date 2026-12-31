import unittest
from unittest.mock import patch
import web_candidate as w
import historical_prior as h

def stop(code,gtfs='123'):
    return w.StopCandidate(code,'synthetic','Jerusalem',gtfs,'',None,None,None,'synthetic')
class HistoricalReference(unittest.TestCase):
    def test_exact(self):
        self.assertEqual(w.historical_route_reference(stop('1094'), stop('3144')),h.prior(1,15))
    def test_reverse_unrelated_and_unresolved(self):
        for a,b in [(stop('3144'),stop('1094')),(stop('1094'),stop('3145')),(stop('1095'),stop('3144')),(stop('1094',''),stop('3144')),(stop('1094'),stop('3144',''))]:
            with self.subTest(a=a.code,b=b.code),patch('historical_prior.prior') as p:
                self.assertIsNone(w.historical_route_reference(a,b));p.assert_not_called()
    def test_unavailable(self):
        with patch('historical_prior.prior',return_value={'coverage':'UNAVAILABLE','live_eta':None}):
            self.assertEqual(w.historical_route_reference(stop('1094'),stop('3144'))['coverage'],'UNAVAILABLE')
    def test_verify_includes_exact_reference(self):
        with patch.object(w,'discover_stop',side_effect=lambda c:stop(c)),patch.object(w,'fetch_planned_arrivals_for_stop',return_value=[]),patch.object(w,'archived_progress',return_value=None):
            r=w.verify_route({'origin_code':'1094','dest_code':'3144','include_nearby':'0'})
            self.assertEqual(r['historical_route_reference'],h.prior(1,15))
            self.assertEqual(r['recommended_verified'],[])
            self.assertEqual(r['planned_ghost'],[])
if __name__=='__main__':unittest.main()
