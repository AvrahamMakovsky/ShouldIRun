import copy, json, unittest
from pathlib import Path
from unittest.mock import patch
import mot_history as m
import web_candidate as w

DAY = "2026-02-22"

class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.p = json.loads(Path("mot-509-20260222-api-sample.json").read_text())

    def result(self):
        return m.summarize(self.p, DAY)

    def test_real_day(self):
        x = self.result()
        self.assertEqual(x["counts"], dict(returned=59, recorded=58, not_operated=1, incomplete=0, invalid=0, duplicate_or_conflict=0))
        self.assertEqual(x["reported_total"],59)
        self.assertEqual(x["duration_statistics"]["median_seconds"],1884)
        self.assertEqual(x["coverage"],"BOUNDED_COMPLETE")
        self.assertTrue(x["hourly_statistics"])
        self.assertTrue(all(item["sample_count"]>=3 for item in x["hourly_statistics"]))
        for k in ("wait_seconds","segment_seconds","live_eta"): self.assertIsNone(x[k])
        self.assertEqual(x["endpoint_stop_join"],"UNVERIFIED")
    def test_wrong_version(self):
        self.p["result"]["resource_id"]="unexpected"
        self.assertEqual(self.result()["coverage"],"UNAVAILABLE")
    def test_wrong_direction(self):
        self.p["result"]["records"][0]["Direction"]=1
        self.assertEqual(self.result()["counts"]["invalid"],1)
        self.assertEqual(self.result()["coverage"],"PARTIAL")
    def test_wrong_date(self):
        self.p["result"]["records"][0]["trip_dt"]="2026-02-23"
        self.assertEqual(self.result()["counts"]["invalid"],1)
    def test_wrong_route(self):
        self.p["result"]["records"][0]["OfficeLineId"]=999
        self.assertEqual(self.result()["counts"]["invalid"],1)
    def test_duplicate(self):
        rows=self.p["result"]["records"]
        rows.append(copy.deepcopy(rows[0]));self.p["result"]["total"]+=1
        self.assertEqual(self.result()["counts"]["duplicate_or_conflict"],2)
    def test_conflict(self):
        rows=self.p["result"]["records"];x=copy.deepcopy(rows[0]);x["trip_time"]="07:00"
        rows.append(x);self.p["result"]["total"]+=1
        self.assertEqual(self.result()["counts"]["duplicate_or_conflict"],2)
    def test_one_endpoint_missing(self):
        self.p["result"]["records"][0]["bitzua_history_end_dt"]=None
        self.assertEqual(self.result()["counts"]["incomplete"],1)
    def test_both_missing(self):
        r=self.p["result"]["records"][0]
        r["bitzua_history_start_dt"]=r["bitzua_history_end_dt"]=None
        self.assertEqual(self.result()["counts"]["not_operated"],2)
    def test_time_reversed(self):
        r=self.p["result"]["records"][0]
        r["bitzua_history_end_dt"]="2026-02-22 01:00:00"
        self.assertEqual(self.result()["counts"]["invalid"],1)
    def test_capped(self):
        self.p["result"]["total"]+=2
        self.assertEqual(self.result()["coverage"],"PARTIAL")
    def test_empty(self):
        self.p["result"]["records"]=[];self.p["result"]["total"]=0
        x=self.result()
        self.assertIsNone(x["duration_statistics"])
        self.assertEqual(x["counts"]["recorded"],0)
    def test_provider_error(self):
        self.p["success"]=False
        self.assertEqual(self.result()["coverage"],"UNAVAILABLE")
    def test_dst_overlap(self):
        with self.assertRaises(ValueError):m._local_stamp("2026-10-25 01:30:00")
    def test_date_input(self):
        for v in ("2027-01-01","20260222","../",None):
            with self.subTest(v=v),self.assertRaises(ValueError):m.fetch_day(v)
    def test_http_handler_uses_separate_history(self):
        h=object.__new__(w.Handler);h.path="/api/history/mot-509?date="+DAY
        calls=[];h.send_json=lambda payload,status=200:calls.append((payload,status))
        with patch("mot_history.fetch_day",return_value=self.result()) as f:
            h.do_GET()
            f.assert_called_once_with(DAY)
        self.assertEqual(calls[0][1],200);self.assertIsNone(calls[0][0]["live_eta"])
    def test_bad_http_request_does_not_fetch(self):
        h=object.__new__(w.Handler);h.path="/api/history/mot-509?date="+DAY+"&date="+DAY
        calls=[];h.send_json=lambda payload,status=200:calls.append((payload,status))
        with patch("mot_history.fetch_day") as f:
            h.do_GET();f.assert_not_called()
        self.assertEqual(calls[0][1],400)
if __name__ == "__main__":unittest.main()
