import unittest
from unittest.mock import patch
import web_candidate as w
class PublicDefaults(unittest.TestCase):
    def test_no_personal_defaults(self):
        self.assertEqual(w.DEFAULT_ORIGIN_CODE,'')
        self.assertEqual(w.DEFAULT_DEST_CODE,'')
    def test_invalid_pair_no_provider_call(self):
        for params in ({},{'origin_code':'1094'},{'origin_code':'1094','dest_code':'1094'},{'origin_code':'bad','dest_code':'3144'}):
            with self.subTest(params=params),patch.object(w,'discover_stop') as f:
                with self.assertRaises(ValueError):w.verify_route(params)
                f.assert_not_called()
