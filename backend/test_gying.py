import json, unittest
from unittest.mock import patch
from core.infra.channels import gying

SEARCH_PAGE = '<script>_obj.header={"u":{"n":"tester"}};_obj.search={"l":{"title":["蜘蛛侠","蜘蛛侠"],"year":[1978,2002],"d":["tv","mv"],"i":["dlDE","Mw47"]}};_obj.page={};</script>'
PAN = {"code":200,"panlist":{"id":["a","b","c"],"name":["115版","夸克版","百度版"],
  "p":["","pwd1",""],"url":["https://115.com/s/aaa","https://pan.quark.cn/s/bbb","https://pan.baidu.com/s/ccc"],
  "type":[4,2,1],"user":["u1","u2","u3"],"time":["今天","昨天","昨天"],
  "tname":["迅雷网盘","百度网盘","夸克网盘","天翼网盘","115网盘","阿里网盘","光鸭网盘"]}}

class GyingTests(unittest.TestCase):
    def test_search_matches_title_year_type_and_filters_pans(self):
        pages = [("https://x", SEARCH_PAGE), ("https://x", json.dumps(PAN))]
        with patch.object(gying, "fetch_page", side_effect=pages):
            items = gying.search_resources("cookie", "蜘蛛侠", "2002", "movie")
        self.assertEqual([i["provider"] for i in items], ["115", "夸克"])
        self.assertEqual(items[1]["password"], "pwd1")
    def test_profile_account_from_header(self):
        with patch.object(gying, "fetch_page", return_value=("https://x", SEARCH_PAGE)):
            self.assertEqual(gying.profile("cookie")["account"], "tester")

class SupportedShareTests(unittest.TestCase):
    def test_only_quark_and_115(self):
        from backend.main import supported_share_url
        self.assertEqual(supported_share_url("https://pan.quark.cn/s/abc"), "夸克")
        self.assertEqual(supported_share_url("https://115.com/s/abc"), "115")
        self.assertEqual(supported_share_url("https://anxia.com/s/abc"), "115")
        self.assertEqual(supported_share_url("https://pan.baidu.com/s/abc"), "")
        self.assertEqual(supported_share_url("magnet:?xt=urn:btih:abc"), "")
        self.assertEqual(supported_share_url("https://t.me/abc"), "")

class QuarkCheckTests(unittest.TestCase):
    def test_dead_link_404_and_cache(self):
        import urllib.error
        from unittest.mock import patch as mock_patch
        from core.infra import quark_check
        quark_check._CACHE.clear()
        with mock_patch.object(quark_check.urllib.request, "urlopen",
                               side_effect=urllib.error.HTTPError("u", 404, "nf", None, None)) as opener:
            self.assertFalse(quark_check.check_quark_link("https://pan.quark.cn/s/dead123"))
            self.assertFalse(quark_check.check_quark_link("https://pan.quark.cn/s/dead123"))
            self.assertEqual(opener.call_count, 1)
