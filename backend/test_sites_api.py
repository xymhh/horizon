from __future__ import annotations
import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
import backend.main as main

class SitesApiTests(unittest.TestCase):
    def setUp(self):
        self.old=(main.ADMIN_PASSWORD,main.MOCK_DATA,main.PHASE1_STATE_FILE,main.CREDENTIALS_FILE)
        main.services.ADMIN_PASSWORD ="unit-test-password"; main.services.MOCK_DATA =False
        self.temp=tempfile.TemporaryDirectory()
        main.services.PHASE1_STATE_FILE =Path(self.temp.name)/"phase1.json"
        main.services.CREDENTIALS_FILE =Path(self.temp.name)/"creds.json"
        main.site_channels.save_credentials(main.CREDENTIALS_FILE,{"dian115_email":"a@b.c","hdhaven_cookie":"s=1"})
        self.client=TestClient(main.app)
        self.assertEqual(self.client.post("/api/login",json={"username": main.ADMIN_USERNAME, "credential": main.ADMIN_PASSWORD}).status_code,200)
    def tearDown(self):
        main.services.ADMIN_PASSWORD,main.services.MOCK_DATA,main.services.PHASE1_STATE_FILE,main.services.CREDENTIALS_FILE =self.old
        self.temp.cleanup()
    def test_site_search_direct(self):
        rows=[{"title":"[S01E01-E204] 凡人修仙传","url":"https://m.dian115.com/","link_type":"page",
               "remark":"需10积分 · 未解锁 · 共204集 · horizon-ref=632665:286","size":"215.16 GB",
               "sharer":"某人","resolution":["4K"],"episode":{"source_text":"S01E01-E204"}}]
        with patch.object(main.services.site_channels,"search_site",return_value=rows):
            r=self.client.post("/api/sites/resources/search",json={"site":"dian115","tmdb_id":106449,"title":"凡人修仙传","media_type":"tv"})
        self.assertEqual(r.status_code,200,r.text)
        item=r.json()["items"][0]
        self.assertEqual((item["source"],item["points"],item["ref"],item["share_url"]),("dian115",10,"632665:286",""))
        self.assertFalse(item["unlocked"])
    def test_site_search_surfaces_error(self):
        with patch.object(main.services.site_channels,"search_site",side_effect=RuntimeError("未填 hdhaven Cookie")):
            r=self.client.post("/api/sites/resources/search",json={"site":"hdhaven","tmdb_id":106449,"title":"凡人修仙传","media_type":"tv"})
        self.assertEqual(r.status_code,200)
        self.assertIn("Cookie",r.json()["error"])
    def test_paid_transfer_requires_confirmation(self):
        r=self.client.post("/api/sites/resources/transfer",json={"site":"dian115","confirm_paid":False,"tmdb_id":106449,"media_type":"tv",
            "resource":{"points":10,"unlocked":False,"ref":"632665:286","share_url":"","remark":"需10积分 · 未解锁 · horizon-ref=632665:286"}})
        self.assertEqual(r.status_code,400)
    def test_paid_transfer_unlocks_then_receives_115(self):
        received=[]
        async def fake_receive(url,password="",**kwargs):
            received.append((url,password)); return {"ok":True}
        row={"title":"凡人修仙传","url":"https://115.com/s/demo","password":"ab",
             "remark":"需10积分 · 已解锁 · horizon-ref=632665:286"}
        seen={}
        def fake_unlock(site,ref,points,media_type,tmdb_id,params):
            seen.update(params); return row
        with patch.object(main.services.site_channels,"unlock_site",side_effect=fake_unlock), patch.object(main.services,"receive_to_115",fake_receive):
            r=self.client.post("/api/sites/resources/transfer",json={"site":"dian115","confirm_paid":True,"tmdb_id":106449,"media_type":"tv",
                "resource":{"points":10,"unlocked":False,"ref":"632665:286","share_url":"","remark":"需10积分 · 未解锁 · horizon-ref=632665:286"}})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(received,[("https://115.com/s/demo","ab")])
        # 手动确认即授权该条积分，上限默认 0 也不能拦
        self.assertGreaterEqual(seen.get("max_unlock_points") or 0,10)
    def test_transfer_error_is_422_with_detail(self):
        with patch.object(main.services.site_channels,"unlock_site",side_effect=RuntimeError("dian115 解锁失败原因")):
            r=self.client.post("/api/sites/resources/transfer",json={"site":"dian115","confirm_paid":True,"tmdb_id":106449,"media_type":"tv",
                "resource":{"points":10,"unlocked":False,"ref":"632665:286","share_url":"","remark":"需10积分 · 未解锁 · horizon-ref=632665:286"}})
        self.assertEqual(r.status_code,422)
        self.assertIn("解锁失败原因",r.json()["detail"])
    def test_hdhaven_solver_credentials_are_masked_and_saved(self):
        r=self.client.put("/api/channels/credentials",json={
            "hdhaven_turnstile_solver_url":"https://solver.example",
            "hdhaven_turnstile_solver_key":"solver-secret",
        })
        self.assertEqual(r.status_code,200,r.text)
        body=r.json()
        self.assertEqual(body["hdhaven_turnstile_solver_url"],"https://solver.example")
        self.assertEqual(body["hdhaven_turnstile_solver_key"],"")
        self.assertTrue(body["hdhaven_turnstile_solver_key_configured"])

    def test_hdhaven_login_uses_configured_solver_and_persists_cookie(self):
        from unittest.mock import AsyncMock
        async def fake_login(username,password,**kwargs):
            self.assertEqual((username,password),("user","pass"))
            self.assertEqual(kwargs["solver_url"],"https://solver.example")
            self.assertEqual(kwargs["solver_key"],"key-value")
            return {"ok":True,"cookie":"hdh_session=fresh"}
        with patch.object(main.services.hdhaven_login,"get_cookie",new=AsyncMock(side_effect=fake_login)), \
             patch.object(main.services.site_channels,"verify_channel",return_value={"account":"user"}):
            r=self.client.post("/api/channels/hdhaven/login",json={
                "hdhaven_username":"user","hdhaven_password":"pass",
                "hdhaven_turnstile_solver_url":"https://solver.example",
                "hdhaven_turnstile_solver_key":"key-value",
            })
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(main.site_channels.load_credentials(main.CREDENTIALS_FILE)["hdhaven_cookie"],"hdh_session=fresh")

    def test_credentials_masked_roundtrip(self):
        r=self.client.put("/api/channels/credentials",json={"dian115_email":"a@b.c","dian115_password":"secret","max_unlock_points":20})
        self.assertEqual(r.status_code,200,r.text)
        body=r.json(); self.assertEqual(body["dian115_email"],"a@b.c")
        self.assertEqual(body["dian115_password"],""); self.assertTrue(body["dian115_password_configured"])
        self.assertEqual(body["max_unlock_points"],20)
if __name__=="__main__": unittest.main()

class ChannelIsolationTests(unittest.TestCase):
    def test_dian_search_not_blocked_by_hdhaven_login(self):
        import asyncio
        from unittest.mock import AsyncMock, patch as _patch
        creds = {"hdhaven_username": "u", "hdhaven_password": "p", "hdhaven_cookie": ""}
        with _patch.object(main.services.site_channels, "load_credentials", return_value=dict(creds)), \
             _patch.object(main.services.hdhaven_login, "get_cookie", new=AsyncMock(side_effect=AssertionError("不应触发 hdhaven 登录"))):
            params = asyncio.run(main.channel_params("dian115"))
        self.assertEqual(params["hdhaven_username"], "u")

    def test_hdhaven_search_refreshes_expired_session_once(self):
        from unittest.mock import AsyncMock
        from core.infra.channels.sites import HdhavenAuthError
        from fastapi.testclient import TestClient as _TC
        old_password=main.ADMIN_PASSWORD
        main.services.ADMIN_PASSWORD ="sites-refresh-test"
        client=_TC(main.app)
        client.post("/api/login",json={"username":main.ADMIN_USERNAME,"credential":main.ADMIN_PASSWORD})
        rows=[]
        with patch.object(main.services.site_channels,"load_credentials",return_value={"hdhaven_cookie":"old"}), \
             patch.object(main.services,"channel_params",new=AsyncMock(side_effect=[{"hdhaven_cookie":"old"},{"hdhaven_cookie":"new"}])) as params, \
             patch.object(main.services.site_channels,"search_site",side_effect=[HdhavenAuthError("expired"),rows]) as search:
            response=client.post("/api/sites/resources/search",json={"site":"hdhaven","tmdb_id":106449,"title":"凡人修仙传","media_type":"tv"})
        main.services.ADMIN_PASSWORD =old_password
        self.assertEqual(response.status_code,200,response.text)
        self.assertFalse(response.json()["upstream_unavailable"])
        self.assertEqual(params.await_count,2)
        self.assertEqual(search.call_count,2)
        self.assertEqual(search.call_args.args[3]["hdhaven_cookie"],"new")

    def test_re0_cookie_search_uses_web_group_data(self):
        import json as _json
        from core.infra.channels import sites as channels
        group = {"115": [{"slug": "abc", "title": "凡人", "remark": "4K", "unlock_points": 4,
                          "is_unlocked": False, "share_size": "10GB", "website": "115",
                          "video_resolution": ["4K"], "subtitle_language": ["简中"],
                          "subtitle_type": ["内封"], "source": "WEB-DL",
                          "user": {"username": "花满楼"}, "submitted_at": "2026-01-01"}],
                 "quark": [{"slug": "q1"}]}
        fragment = _json.dumps({"groupData": group}, ensure_ascii=False)
        page = "<script>self.__next_f.push(" + _json.dumps([1, fragment], ensure_ascii=False) + ")</script>"
        entry = 'NEXT_REDIRECT;replace;/tv/xyz123;307;'
        pages = {"/tmdb/tv/106449": entry, "/tv/xyz123": page}
        with patch.object(channels, "_re0_fetch_page", side_effect=lambda c, p: pages[p]), \
             patch.object(channels, "_re0_call", side_effect=AssertionError("不应调 OpenAPI")):
            rows = channels.re0_search({"re0_cookie": "token=x"}, "tv", 106449)
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[0]["slug"], rows[0]["sharer"], rows[0]["resolution_tags"]), ("abc", "花满楼", ["4K"]))
        self.assertEqual((rows[1]["slug"], rows[1]["pan_type"]), ("q1", "quark"))

class Receive115ShareTests(unittest.TestCase):
    def test_receive_uses_real_top_level_file_ids(self):
        import io, json as _json, urllib.parse
        from core.infra.channels import sites as channels
        bodies = []
        class Resp(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *args): self.close()
        def fake_urlopen(request, timeout=0):
            if "/share/snap" in request.full_url:
                payload = {"state": True, "data": {"count": 2, "list": [
                    {"fid": "111", "cid": 0}, {"fid": "", "cid": "222"}]}}
            else:
                bodies.append(urllib.parse.parse_qs(request.data.decode()))
                payload = {"state": True, "data": {"recv_file_count": 1}}
            return Resp(_json.dumps(payload).encode())
        with patch.object(channels.urllib.request, "urlopen", side_effect=fake_urlopen):
            result = channels.receive_115_share(
                "UID=x", "https://115cdn.com/s/abc123?password=xy12", "", "999")
        self.assertTrue(result["ok"])
        self.assertEqual(bodies[0]["file_id"], ["111,222"])
        self.assertEqual(bodies[0]["receive_code"], ["xy12"])

    def test_receive_wraps_folder_and_renames_inside(self):
        import io, json as _json, urllib.parse
        from core.infra.channels import sites as channels
        renames, bodies = [], []
        listings = [
            [],  # 目标目录还没有套文件夹
            [{"cid": "dir1", "n": "第二季", "fc": "1"}],  # 套文件夹内
            [{"fid": "new1", "n": "01.mkv", "fc": "0"},
             {"fid": "new2", "n": "说明.txt", "fc": "0"}],
        ]
        class Resp(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *args): self.close()
        def fake_urlopen(request, timeout=0):
            if "/share/snap" in request.full_url:
                payload = {"state": True, "data": {"count": 1, "list": [{"cid": "dir1"}]}}
            elif "/files/add" in request.full_url:
                bodies.append(("add", urllib.parse.parse_qs(request.data.decode())))
                payload = {"state": True, "cid": "wrap1"}
            elif "/files/edit" in request.full_url:
                renames.append(urllib.parse.parse_qs(request.data.decode()))
                payload = {"state": True}
            elif "/files?" in request.full_url:
                payload = {"state": True, "data": listings.pop(0)}
            else:
                bodies.append(("receive", urllib.parse.parse_qs(request.data.decode())))
                payload = {"state": True, "data": {"recv_file_count": 1}}
            return Resp(_json.dumps(payload).encode())
        def rename_file(name, folder_path):
            return "信号 (2016) {tmdb-64840} S02E01.mkv" if name == "01.mkv" else ""
        with patch.object(channels.urllib.request, "urlopen", side_effect=fake_urlopen):
            result = channels.receive_115_share(
                "UID=x", "https://115cdn.com/s/abc123?password=<redacted>", "", "999",
                rename_file=rename_file, wrap_folder_name="信号 (2016) {tmdb-64840}")
        self.assertTrue(result["ok"])
        self.assertEqual(result["renamed"], 1)
        self.assertEqual(bodies[0][1]["cname"], ["信号 (2016) {tmdb-64840}"])
        self.assertEqual(bodies[1][1]["cid"], ["wrap1"])
        self.assertEqual(renames[0]["fid"], ["new1"])

    def test_receive_already_exists_still_renames_in_wrap_folder(self):
        import io, json as _json, urllib.parse
        from core.infra.channels import sites as channels
        renames = []
        listings = [
            [{"cid": "wrap1", "n": "信号 (2016) {tmdb-64840}", "fc": "1"}],
            [{"fid": "f1", "n": "01.mkv", "fc": "0"}],
        ]
        class Resp(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *args): self.close()
        def fake_urlopen(request, timeout=0):
            if "/share/snap" in request.full_url:
                payload = {"state": True, "data": {"count": 1, "list": [{"fid": "f1"}]}}
            elif "/files/edit" in request.full_url:
                renames.append(urllib.parse.parse_qs(request.data.decode()))
                payload = {"state": True}
            elif "/files?" in request.full_url:
                payload = {"state": True, "data": listings.pop(0)}
            else:
                payload = {"state": False, "error": "文件已存在"}
            return Resp(_json.dumps(payload).encode())
        with patch.object(channels.urllib.request, "urlopen", side_effect=fake_urlopen):
            result = channels.receive_115_share(
                "UID=x", "https://115cdn.com/s/abc123?password=<redacted>", "", "999",
                rename_file=lambda name, path: "信号 (2016) {tmdb-64840} S02E01.mkv",
                wrap_folder_name="信号 (2016) {tmdb-64840}")
        self.assertTrue(result["ok"])
        self.assertTrue(result["already"])
        self.assertEqual(result["renamed"], 1)
        self.assertEqual(renames[0]["fid"], ["f1"])

class ChannelStatusTests(unittest.TestCase):
    def test_status_isolates_channel_errors(self):
        from fastapi.testclient import TestClient as _TC
        old = (main.ADMIN_PASSWORD, main.MOCK_DATA, main.PHASE1_STATE_FILE)
        main.services.ADMIN_PASSWORD = "test-admin"; main.services.MOCK_DATA = False
        try:
            client = _TC(main.app)
            client.post("/api/login", json={"username": main.ADMIN_USERNAME, "credential": main.ADMIN_PASSWORD})
            creds = {"re0_cookie": "x=1", "dian115_email": "a@b.c",
                     "hdhaven_username": "u", "hdhaven_password": "p"}
            def fake_profile(site, params):
                if site == "hdhaven":
                    raise RuntimeError("未拿到登录态")
                return {"account": site + "-user", "points": 123}
            with patch.object(main.services.site_channels, "load_credentials", return_value=creds), \
                 patch.object(main.services.site_channels, "channel_profile", side_effect=fake_profile):
                r = client.get("/api/channels/status")
            self.assertEqual(r.status_code, 200, r.text)
            body = r.json()
            self.assertEqual(body["re0"]["points"], 123)
            self.assertTrue(body["dian115"]["logged"])
            self.assertFalse(body["hdhaven"]["logged"])
            self.assertIn("登录态", body["hdhaven"]["error"])
        finally:
            main.services.ADMIN_PASSWORD, main.services.MOCK_DATA, main.services.PHASE1_STATE_FILE = old


class ChannelToggleTests(SitesApiTests):
    def test_disable_channel_skips_search_and_status(self):
        r=self.client.put("/api/channels/hdhaven/enabled",json={"enabled":False})
        self.assertEqual((r.status_code,r.json()["enabled"]),(200,False),r.text)
        with patch.object(main.services.site_channels,"search_site",side_effect=AssertionError("停用渠道不应搜索")):
            r=self.client.post("/api/sites/resources/search",json={"site":"hdhaven","tmdb_id":1,"media_type":"tv"})
        self.assertEqual((r.json()["items"],r.json()["error"]),([],None))
        status=self.client.get("/api/channels/status").json()
        self.assertEqual(status["hdhaven"]["enabled"],False)
        self.assertNotIn("error",status["hdhaven"])
        # 凭据保留,重新打开即恢复
        self.assertTrue(main.site_channels.load_credentials(main.CREDENTIALS_FILE)["hdhaven_cookie"])
        self.client.put("/api/channels/hdhaven/enabled",json={"enabled":True})
        self.assertTrue(main.site_channels.channel_enabled(
            main.site_channels.load_credentials(main.CREDENTIALS_FILE),"hdhaven"))

    def test_unconfigured_channel_search_is_silent(self):
        main.site_channels.save_credentials(main.CREDENTIALS_FILE,{"hdhaven_cookie":None})
        with patch.object(main.services.site_channels,"search_site",side_effect=AssertionError("未配置不应搜索")):
            r=self.client.post("/api/sites/resources/search",json={"site":"hdhaven","tmdb_id":1,"media_type":"tv"})
        self.assertEqual((r.json()["items"],r.json()["error"]),([],None))
