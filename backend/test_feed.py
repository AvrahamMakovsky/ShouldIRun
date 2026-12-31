import copy,json,hashlib,unittest
from unittest.mock import patch
from pathlib import Path
import web_candidate as w
from test_archive import O,D
class FeedTest(unittest.TestCase):
    def setUp(self):
        self.raw=Path("archive-progress-feed.json").read_bytes()
        self.obj=json.loads(self.raw)
    def decode(self,o):
        b=json.dumps(o,ensure_ascii=False).encode()
        return w.archive_feed_decode(b,hashlib.sha256(b).hexdigest())
    def test_exact_pinned(self):
        self.assertEqual(len(w.archive_feed_decode(self.raw,w.ARCHIVE_FEED_SHA256)),1)
    def test_edit_rejected_before_parse(self):
        self.assertIsNone(w.archive_feed_decode(self.raw.replace(b'4307',b'4308'),w.ARCHIVE_FEED_SHA256))
    def test_duplicate_key(self):
        b=b'{"schema":1,"schema":1,"records":[]}'
        self.assertIsNone(w.archive_feed_decode(b,hashlib.sha256(b).hexdigest()))
    def test_false_arrival(self):
        self.obj['records'][0]['actual_arrival']='16:23:00'
        self.assertIsNone(self.decode(self.obj))
    def test_bad_span(self):
        self.obj['records'][0]['progress_span_seconds']=123
        self.assertIsNone(self.decode(self.obj))
    def test_conflict(self):
        self.obj['records'].append(copy.deepcopy(self.obj['records'][0]))
        self.assertIsNone(self.decode(self.obj))
    def test_generic_new_route(self):
        self.obj['records'][0]['route']='999'
        self.obj['records'][0]['local_date']='2026-12-28'
        records=self.decode(self.obj)
        self.assertEqual(records[0]['route'],'999')
        with patch.object(w,'archive_feed_decode',return_value=records):
            self.assertEqual(w.archived_progress(O,D)['route'],'999')
    def test_ambiguous_same_endpoints(self):
        q=copy.deepcopy(self.obj['records'][0]);q['local_date']='2026-12-28'
        self.obj['records'].append(q)
        records=self.decode(self.obj)
        self.assertEqual(len(records),2)
        with patch.object(w,'archive_feed_decode',return_value=records):
            self.assertIsNone(w.archived_progress(O,D))
    def test_bad_source(self):
        self.obj['records'][0]['source_links'][0]='https://example.invalid/'
        self.assertIsNone(self.decode(self.obj))
    def test_feed_size(self):
        self.assertIsNone(w.archive_feed_decode(b'x'*65537,''))
if __name__=='__main__':unittest.main()
