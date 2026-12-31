import copy, hashlib, json, unittest
from pathlib import Path
import web_candidate as w

class SourcePairTest(unittest.TestCase):
    def setUp(self):
        self.doc=json.loads(Path("archive-progress-feed.json").read_text())
    def decode(self):
        b=json.dumps(self.doc,ensure_ascii=False).encode()
        return w.archive_feed_decode(b,hashlib.sha256(b).hexdigest())
    def sources(self):
        return self.doc["records"][0]["source_links"]
    def test_real_reviewed_sources(self):
        self.assertEqual(len(self.decode()),1)
    def test_wrong_query_parameter(self):
        self.sources()[0]=self.sources()[0].replace("siri_rides__ids","gtfs_ride_ids")
        self.assertIsNone(self.decode())
    def test_wrong_endpoint_order(self):
        self.sources()[0],self.sources()[1]=self.sources()[1],self.sources()[0]
        self.assertIsNone(self.decode())
    def test_missing_second_timetable(self):
        self.sources().pop()
        self.assertIsNone(self.decode())
    def test_duplicate_ride_id_different_limit(self):
        self.sources()[2]=self.sources()[0].replace("limit=150","limit=151")
        self.assertIsNone(self.decode())
    def test_duplicate_schedule_id_different_limit(self):
        self.sources()[3]=self.sources()[1].replace("limit=25","limit=26")
        self.assertIsNone(self.decode())
    def test_zero_limit(self):
        self.sources()[1]=self.sources()[1].replace("limit=25","limit=0")
        self.assertIsNone(self.decode())
    def test_zero_id(self):
        self.sources()[1]=self.sources()[1].replace("167711925","0")
        self.assertIsNone(self.decode())
    def test_valid_single_sample(self):
        r=self.doc["records"][0]
        for k in ("second_sample","second_raw_records","second_location_groups"):r[k]=None
        del r["source_links"][2:]
        self.assertEqual(len(self.decode()),1)
    def test_extra_links_for_single_sample(self):
        r=self.doc["records"][0]
        for k in ("second_sample","second_raw_records","second_location_groups"):r[k]=None
        self.assertIsNone(self.decode())
if __name__=="__main__":unittest.main()
