import copy,json,unittest
from datetime import datetime
from unittest.mock import patch
from pathlib import Path
import web_candidate as w
from endpoint_evidence import classify_endpoint_summary
def stop(code,lat,lon,city="ירושלים",gtfs="fixture"):
    return w.StopCandidate(code,"",city,gtfs,"",lat,lon,0,"fixture")
O=stop("1094",31.805861,35.207931)
D=stop("3144",31.748571,35.186397)
class TestArchive(unittest.TestCase):
    def test_observed_summary_bound(self):
        f=json.loads(Path("endpoint_fixtures.json").read_text())
        a=w.archived_509_progress(O,D)
        self.assertEqual(classify_endpoint_summary(f["A"])["classification"],"PROGRESS_ONLY")
        self.assertEqual(classify_endpoint_summary(f["B"])["classification"],"NO_PROGRESS_EVIDENCE")
        def t(k):return datetime.fromisoformat("2026-12-29T"+f["A"][k])
        self.assertEqual(a["progress_span_seconds"],int((t("last_confirmed_progress")-t("later_observed")).total_seconds()))
        self.assertEqual(a["scheduled_seconds"],int((t("scheduled_end")-t("scheduled_start")).total_seconds()))
        self.assertEqual(a["second_location_groups"],f["B"]["unique_timestamp_location_groups"])
        self.assertTrue(all(a[x] is None for x in ("live_eta","actual_arrival","passenger_duration","passenger_wait","headway")))
    def test_reversed(self):self.assertIsNone(w.archived_509_progress(D,O))
    def test_wrong_stop_code(self):self.assertIsNone(w.archived_509_progress(stop("999",O.lat,O.lon),D))
    def test_reused_stop_code_moved(self):self.assertIsNone(w.archived_509_progress(stop("1094",O.lat+.01,O.lon),D))
    def test_unresolved_stop(self):self.assertIsNone(w.archived_509_progress(stop("1094",O.lat,O.lon,gtfs=""),D))
    def test_wrong_city(self):self.assertIsNone(w.archived_509_progress(stop("1094",O.lat,O.lon,"חיפה"),D))
    def test_bad_coordinates(self):
        for x in (float("nan"),float("inf"),None,True,180):
            self.assertIsNone(w.archived_509_progress(stop("1094",x,O.lon),D))
    def test_actual_route_response_with_no_live_proof(self):
        # The original verifier itself is called. No actual provider or server.
        with patch.object(w,"discover_stop",side_effect=lambda code: {"1094":O,"3144":D}[code]),patch.object(w,"fetch_planned_arrivals_for_stop",return_value=[]),patch.object(w.CLIENT,"get",side_effect=AssertionError("unexpected external call")):
            r=w.verify_route({"origin_code":"1094","dest_code":"3144","include_nearby":"0"})
        self.assertEqual(r["recommended_verified"],[])
        self.assertEqual(r["archived_progress_observations"]["evidence"],"ARCHIVED_PROGRESS_ONLY")
        self.assertIsNone(r["archived_progress_observations"]["live_eta"])
if __name__=="__main__":unittest.main()
