from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import backend.main as main


class Re0ApiTests(unittest.TestCase):
    def setUp(self):
        self.old = (main.ADMIN_PASSWORD, main.MOCK_DATA, main.PHASE1_STATE_FILE)
        main.ADMIN_PASSWORD = "unit-test-password"
        main.MOCK_DATA = False
        self.temp = tempfile.TemporaryDirectory()
        main.PHASE1_STATE_FILE = Path(self.temp.name) / "phase1.json"
        self.client = TestClient(main.app)
        self.assertEqual(self.client.post("/api/login", json={"credential": main.ADMIN_PASSWORD}).status_code, 200)

    def tearDown(self):
        main.ADMIN_PASSWORD, main.MOCK_DATA, main.PHASE1_STATE_FILE = self.old
        self.temp.cleanup()

    def test_re0_status_reads_existing_ttd_authorization(self):
        async def fake_ttd(method, path, payload=None):
            self.assertEqual((method, path), ("GET", "/api/re0/status"))
            return {"account": {"authorized": True}}

        with patch.object(main, "ttd_request", fake_ttd):
            response = self.client.get("/api/re0/status")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["connected"])

    def test_search_uses_tmdb_and_hdhive_source_without_mutation(self):
        calls = []

        async def fake_ttd(method, path, payload=None):
            calls.append((method, path, payload))
            return {"resources": [{
                "candidate_item_id": "candidate-1", "slug": "share-1", "title": "雪中悍刀行 S01E01-E08",
                "episode_range": "E01-E08", "size": 1234, "points": 0, "share_url": "https://re0.example/share",
            }]}

        with patch.object(main, "ttd_request", fake_ttd):
            response = self.client.post("/api/re0/resources/search", json={"tmdb_id": 123, "media_type": "tv", "title": "雪中悍刀行", "year": "2021"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(calls[0][0:2], ("POST", "/api/media/resources/search"))
        self.assertEqual(calls[0][2]["tmdb_id"], 123)
        self.assertEqual(calls[0][2]["sources"], ["hdhive"])
        item = response.json()["items"][0]
        self.assertEqual((item["source"], item["provider"], item["episode_range"], item["size"], item["points"]), ("hdhive", "115", "E01-E08", 1234, 0))

    def test_transfer_rejects_paid_by_default_and_caps_free_at_zero_points(self):
        calls = []

        async def fake_ttd(method, path, payload=None):
            calls.append((method, path, payload))
            return {"ok": True, "message": "accepted"}

        paid = {"resource": {"id": "candidate-2", "candidate_item_id": "candidate-2", "title": "付费资源", "points": 5, "source": "hdhive"}}
        with patch.object(main, "ttd_request", fake_ttd):
            denied = self.client.post("/api/re0/resources/transfer", json=paid)
            self.assertEqual(denied.status_code, 400)
            free = self.client.post("/api/re0/resources/transfer", json={"resource": {"candidate_item_id": "candidate-free", "title": "免费资源", "points": 0}, "confirm_paid": False})
            self.assertEqual(free.status_code, 200, free.text)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], "/api/media/resources/transfer")
        self.assertEqual(calls[0][2]["provider"], "115")
        self.assertEqual(calls[0][2]["source"], "hdhive")
        self.assertTrue(calls[0][2]["enforce_points_limit"])
        self.assertEqual(calls[0][2]["max_points"], 0)

    def test_confirmed_paid_transfer_sends_explicit_point_cap(self):
        calls = []

        async def fake_ttd(method, path, payload=None):
            calls.append(payload)
            return {"ok": True}

        with patch.object(main, "ttd_request", fake_ttd):
            response = self.client.post("/api/re0/resources/transfer", json={"resource": {"candidate_item_id": "paid-1", "points": 4}, "confirm_paid": True})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(calls[0]["max_points"], 4)

    def test_signal_and_zhetian_searches_return_resources_or_explicit_empty(self):
        responses = {
            64840: {"items": [{"candidate_item_id": "signal-ep8", "title": "信号 E01-E08", "episodes": "E01-E08", "size": 3_000_000_000, "points": 0}]},
            224839: {"data": {"items": []}},
        }
        calls = []

        async def fake_ttd(method, path, payload=None):
            calls.append((method, path, payload))
            return responses[payload["tmdb_id"]]

        with patch.object(main, "ttd_request", fake_ttd):
            signal = self.client.post("/api/re0/resources/search", json={"tmdb_id": 64840, "media_type": "tv", "title": "信号", "year": "2024"})
            zhetian = self.client.post("/api/re0/resources/search", json={"tmdb_id": 224839, "media_type": "tv", "title": "遮天", "year": "2023"})
        self.assertEqual(signal.status_code, 200, signal.text)
        self.assertEqual(signal.json()["items"][0]["title"], "信号 E01-E08")
        self.assertEqual(zhetian.status_code, 200, zhetian.text)
        self.assertEqual(zhetian.json()["items"], [])
        self.assertFalse(zhetian.json()["upstream_unavailable"])
        self.assertEqual([call[2]["tmdb_id"] for call in calls], [64840, 224839])

    def test_upstream_502_is_logged_and_returned_as_explicit_unavailable_empty_result(self):
        async def fail_ttd(method, path, payload=None):
            raise main.HTTPException(status_code=502, detail="TTD POST /api/media/resources/search 返回 HTTP 502: provider busy")

        with patch.object(main, "ttd_request", fail_ttd), self.assertLogs(level="WARNING") as logs:
            response = self.client.post("/api/re0/resources/search", json={"tmdb_id": 64840, "media_type": "tv", "title": "信号"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["items"], [])
        self.assertTrue(response.json()["upstream_unavailable"])
        self.assertIn("provider busy", response.json()["error"])
        self.assertIn("tmdb_id=64840", logs.output[0])

    def test_ttd_log_sanitizer_keeps_error_and_redacts_credentials(self):
        diagnostic = main.sanitize_ttd_response_for_log('{"error":"bad request","access_token":"abc123","x-password-x":"do-not-log","Authorization":"Bearer secret-value"}')
        self.assertIn("bad request", diagnostic)
        self.assertNotIn("abc123", diagnostic)
        self.assertNotIn("do-not-log", diagnostic)
        self.assertNotIn("secret-value", diagnostic)

    def test_settings_whitelist_is_horizon_source_and_syncs_to_plugin(self):
        import json
        from backend.channel_db import ChannelDatabase
        old_db = main.CHANNEL_DB
        main.CHANNEL_DB = ChannelDatabase(Path(self.temp.name) / "channels.sqlite")
        main.CHANNEL_DB.upsert_message("channel", {"id": 1, "title": "雪中悍刀行 (2021)", "matched_title": "雪中悍刀行", "tmdb_id": 2021, "media_type": "tv", "link": "https://example.test/1"})
        plugin = {"subscription_whitelist": "雪中悍刀行", "max_downloads": 5}
        persisted = []
        async def get_plugin(**kwargs): return dict(plugin)
        async def persist(current, payload, **kwargs):
            plugin.update(payload)
            persisted.append(dict(payload))
            return dict(plugin)
        try:
            with patch.object(main, "get_plugin_settings_params", get_plugin), patch.object(main, "persist_plugin_settings", persist):
                settings = self.client.get("/api/settings")
                self.assertEqual(settings.status_code, 200, settings.text)
                self.assertEqual(settings.json()["subscription_whitelist"], "雪中悍刀行")
                items = self.client.get("/api/subscriptions").json()["items"]
                self.assertEqual(items, [{"title": "雪中悍刀行", "tmdb_id": 2021, "media_type": "tv"}])
                saved = self.client.put("/api/settings", json={"subscription_whitelist": "遮天"})
                self.assertEqual(saved.status_code, 200, saved.text)
                self.assertEqual(plugin["subscription_whitelist"], "遮天")
                self.assertEqual(self.client.get("/api/subscriptions").json()["items"], [{"title": "遮天", "tmdb_id": None, "media_type": None}])
                state = json.loads(main.PHASE1_STATE_FILE.read_text(encoding="utf-8"))
                self.assertEqual(state["subscriptions"], [{"title": "遮天", "tmdb_id": None, "media_type": None}])
                self.assertEqual(persisted[-1]["subscription_whitelist"], "遮天")
        finally:
            main.CHANNEL_DB = old_db

    def test_subscription_add_and_remove_syncs_plugin_projection_by_tmdb_id(self):
        from unittest.mock import patch
        plugin = {"subscription_whitelist": "", "max_downloads": 5}
        async def get_plugin(**kwargs): return dict(plugin)
        async def persist(current, payload, **kwargs):
            plugin.update(payload)
            return dict(plugin)
        with patch.object(main, "get_plugin_settings_params", get_plugin), patch.object(main, "persist_plugin_settings", persist):
            added = self.client.post("/api/subscriptions", json={"title": "雪中悍刀行", "tmdb_id": 2021, "media_type": "tv"})
            self.assertEqual(added.status_code, 200, added.text)
            self.assertEqual(plugin["subscription_whitelist"], "雪中悍刀行")
            removed = self.client.request("DELETE", "/api/subscriptions", json={"title": "雪中悍刀行", "tmdb_id": 2021})
            self.assertEqual(removed.status_code, 200, removed.text)
            self.assertEqual(plugin["subscription_whitelist"], "")
            self.assertEqual(self.client.get("/api/subscriptions").json()["items"], [])

    def test_owned_media_task_deduplicates_by_tmdb_episode_and_uses_gopeed_opts(self):
        import backend.main as main
        from backend.channel_db import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        old_db = main.CHANNEL_DB
        main.CHANNEL_DB = ChannelDatabase(Path(self.temp.name) / "tasks.sqlite")
        files = [{"name": "S01E08.mkv", "path": "", "size": 10, "req": {"url": "https://file/8"}}]
        try:
            with patch.object(main, "resolve_gopeed_quark_share", AsyncMock(return_value=("", files))), \
                 patch.object(main, "get_emby_missing_data", AsyncMock(return_value={"configured": True, "matched": True, "missing": [{"season": 1, "episode": 8}]})), \
                 patch.object(main, "get_settings_data", AsyncMock(return_value={"max_downloads": 5})), \
                 patch.object(main, "submit_gopeed_resolved_file", AsyncMock(return_value="owned-gopeed-1")) as submit, \
                 patch.object(main.shutil, "disk_usage", return_value=type("Usage", (), {"free": 100 * 1024**3})()):
                first = self.client.post("/api/media-tasks", json={"url": "https://pan.quark.cn/s/abc", "title": "信号", "tmdb_id": 64840, "media_type": "tv", "year": "2024", "episode": 8})
                second = self.client.post("/api/media-tasks", json={"url": "https://pan.quark.cn/s/other", "title": "信号", "tmdb_id": 64840, "media_type": "tv", "year": "2024", "episode": 8})
        finally:
            main.CHANNEL_DB = old_db
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["task"]["created_count"], 1)
        self.assertEqual(first.json()["task"]["created_episodes"], [{"season": 1, "episode": 8}])
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(second.json()["task"]["created_count"], 0)
        self.assertEqual(second.json()["task"]["skipped_count"], 1)
        submit.assert_awaited_once_with({"url": "https://file/8"}, "信号 (2024) {tmdb-64840} S01E08.mkv")

    def test_manual_version_confirmation_persists_mapping_and_updates_pending_row(self):
        import backend.main as main
        from backend.channel_db import ChannelDatabase
        old_db = main.CHANNEL_DB
        main.CHANNEL_DB = ChannelDatabase(Path(self.temp.name) / "confirmation.sqlite")
        main.CHANNEL_DB.upsert_message("channel", {"id": 9, "title": "同名剧 动漫 更新至EP90", "link": "https://pan.quark.cn/s/90", "match_status": "needs_confirmation", "match_candidates": [{"tmdb_id": 100002}]})
        try:
            response = self.client.post("/api/channel-actions", json={"channel_id": "channel", "message_id": 9, "action": "rematch", "title": "同名剧", "tmdb_id": 100002, "media_type": "tv", "year": "2022", "poster_url": "poster"})
            self.assertEqual(response.status_code, 200, response.text)
            row = main.CHANNEL_DB.get_message("channel", 9)
            self.assertEqual(row["tmdb_id"], 100002)
            self.assertEqual(row["match_status"], "matched")
            self.assertEqual(main.CHANNEL_DB.get_title_tmdb_mapping("同名剧")["tmdb_id"], 100002)
        finally:
            main.CHANNEL_DB = old_db

    def test_quark_resolve_raises_extension_limit_and_accepts_205_files(self):
        import backend.main as main
        from unittest.mock import patch
        calls = []
        async def fake_request(method, path, payload=None, timeout=120):
            calls.append((method, path, payload))
            if method == "GET" and path == "/api/v1/extensions":
                return [
                    {"identity": main.GOPEED_QUARK_EXTENSION_ID, "settings": [{"name": "max_file_count", "value": "100"}, {"name": "cookie", "value": "secret-must-not-be-copied"}]},
                    {"identity": "muyan556@gopeed-extension-quark", "settings": [{"name": "max_file_count", "value": "500"}, {"name": "cookie", "value": "also-secret"}]},
                ]
            if method == "PUT":
                self.assertIn(path, {
                    "/api/v1/extensions/Gwkang%40gopeed-extension-quark/settings",
                    "/api/v1/extensions/muyan556%40gopeed-extension-quark/settings",
                })
                self.assertEqual(payload, {"settings": {"max_file_count": "2000"}})
                return {}
            if method == "POST" and path == "/api/v1/resolve":
                self.assertEqual(payload, {"req": {"url": "https://pan.quark.cn/s/094d52802c52"}})
                folders = [(1,17),(18,21),(22,46),(47,60),(61,72),(73,76),(77,124),(125,152),(153,176)]
                files = []
                for start, end in folders:
                    for number in range(start, end + 1):
                        files.append({"name": f"EP{number:03d}.mkv", "path": f"{start:03d}-{end:03d}"})
                files.extend({"name": f"EP{number:03d}.mkv", "path": ""} for number in range(177,206))
                return {"id": "resolved-share-1", "res": {"name": "凡人修仙传", "files": files}}
            raise AssertionError((method,path,payload))
        import asyncio
        with patch.object(main, "gopeed_request", fake_request):
            resolved_id, files = asyncio.run(main.resolve_gopeed_quark_share("https://pan.quark.cn/s/094d52802c52"))
        self.assertEqual((resolved_id,len(files)), ("resolved-share-1",205))
        self.assertEqual(sum(1 for call in calls if call[0] == "POST"), 1)
        self.assertEqual([call[0] for call in calls], ["GET","PUT","PUT","POST"])
        self.assertEqual({call[1] for call in calls if call[0] == "PUT"}, {
            "/api/v1/extensions/Gwkang%40gopeed-extension-quark/settings",
            "/api/v1/extensions/muyan556%40gopeed-extension-quark/settings",
        })
        self.assertNotIn("secret-must-not-be-copied", repr(calls[1][2]))
        self.assertNotIn("also-secret", repr(calls[2][2]))

    def test_auto_transfer_only_submits_new_subscribed_missing_rows(self):
        import backend.main as main
        from unittest.mock import AsyncMock, patch
        rows = [
            {"channel_id": "c1", "message_id": 1, "link": "https://pan.quark.cn/s/a", "title": "信号 (2024) 更新EP8", "matched_title": "信号", "matched_year": "2024", "tmdb_id": 64840, "media_type": "tv"},
            {"channel_id": "c1", "message_id": 2, "link": "https://pan.quark.cn/s/b", "title": "遮天 (2023) 更新EP8", "matched_title": "遮天", "matched_year": "2023", "tmdb_id": 224839, "media_type": "tv"},
        ]
        async def subscriptions(current=None): return {}, [{"title": "信号", "tmdb_id": 64840, "media_type": "tv"}]
        missing = AsyncMock(return_value=(True, ""))
        async def create(**kwargs): return {"task_id": "owned-1", "tmdb_id": kwargs["tmdb_id"]}
        with patch.object(main, "get_plugin_settings_params", AsyncMock(return_value={})), patch.object(main, "load_canonical_subscriptions", subscriptions), patch.object(main, "task_embl_missing_gate", missing), patch.object(main, "create_media_transfer_task", create):
            import asyncio
            submitted = asyncio.run(main.auto_transfer_channel_rows(rows))
        self.assertEqual(len(submitted), 1)
        self.assertEqual(submitted[0]["tmdb_id"], 64840)
        missing.assert_not_awaited()

    def test_auto_transfer_setting_is_persisted_in_horizon_state(self):
        import json
        import backend.main as main
        from unittest.mock import patch
        async def get_plugin(**kwargs): return {"max_downloads": 5, "subscription_whitelist": ""}
        async def persist(current, payload, **kwargs): return {**current, **payload}
        with patch.object(main, "get_plugin_settings_params", get_plugin), patch.object(main, "persist_plugin_settings", persist):
            saved = self.client.put("/api/settings", json={"auto_transfer_enabled": False})
            self.assertEqual(saved.status_code, 200, saved.text)
            read = self.client.get("/api/settings")
        self.assertFalse(read.json()["auto_transfer_enabled"])
        state = json.loads(main.PHASE1_STATE_FILE.read_text(encoding="utf-8"))
        self.assertFalse(state["preferences"]["auto_transfer_enabled"])


class EpisodeFileTransferTests(unittest.TestCase):
    def test_parse_episode_from_numeric_resolved_file_name(self):
        import backend.main as main
        self.assertEqual(main.parse_resolved_episode_file({"name": "001.mkv"}), (1, 1))
        self.assertEqual(main.parse_resolved_episode_file({"name": "177.mkv"}), (1, 177))
        self.assertEqual(main.parse_resolved_episode_file({"name": "189-重制版.mkv"}), (1, 189))
        self.assertEqual(main.parse_resolved_episode_file({"name": "S02E03.mkv"}), (2, 3))
        self.assertEqual(main.parse_resolved_episode_file({"name": "第4季第5集.mkv"}), (4, 5))
        self.assertEqual(main.parse_resolved_episode_file({"name": "008.mkv", "path": "Season 2"}), (2, 8))

    def test_resolve_returns_files_with_original_req(self):
        import asyncio
        import backend.main as main
        from unittest.mock import patch
        files = [{"name": "001.mkv", "path": "剧集", "size": 123, "req": {"url": "https://file/1", "headers": {"x": "y"}}}]
        async def fake_request(method, path, payload=None, timeout=120):
            if method == "GET":
                return [{"identity": main.GOPEED_QUARK_EXTENSION_ID, "settings": [{"name": "max_file_count", "value": "2000"}]}]
            if method == "POST":
                return {"id": "rid", "res": {"files": files}}
            raise AssertionError((method, path))
        with patch.object(main, "gopeed_request", fake_request):
            resolved_id, resolved_files = asyncio.run(main.resolve_gopeed_quark_share("https://pan.quark.cn/s/x"))
        self.assertEqual(resolved_id, "rid")
        self.assertEqual(resolved_files, files)

    def test_resolve_accepts_empty_id_when_files_have_individual_requests(self):
        import asyncio
        import backend.main as main
        from unittest.mock import patch
        files = [{"name": "001.mkv", "size": 1, "req": {"url": "https://file/1"}}]
        async def fake_request(method, path, payload=None, timeout=120):
            if method == "GET":
                return [{"identity": main.GOPEED_QUARK_EXTENSION_ID, "settings": [{"name": "max_file_count", "value": "2000"}]}]
            if method == "POST":
                return {"id": "", "res": {"files": files}}
            raise AssertionError((method, path))
        with patch.object(main, "gopeed_request", fake_request):
            result = asyncio.run(main.resolve_gopeed_quark_share("https://pan.quark.cn/s/without-id"))
        self.assertEqual(result, ("", files))

    def test_whole_share_task_still_requires_resolve_id(self):
        import asyncio
        import backend.main as main
        from fastapi import HTTPException
        from unittest.mock import AsyncMock, patch
        with patch.object(main, "resolve_gopeed_quark_share", AsyncMock(return_value=("", [{"req": {"url": "https://file/1"}}]))), \
             patch.object(main, "submit_gopeed_resolved_task", AsyncMock()) as submit:
            with self.assertRaises(HTTPException) as error:
                asyncio.run(main.submit_gopeed_task("https://pan.quark.cn/s/movie", "电影"))
        self.assertIn("未返回 ID", error.exception.detail)
        submit.assert_not_awaited()

    def test_resolve_accepts_nested_data_response_and_id_locations(self):
        import asyncio
        import backend.main as main
        from unittest.mock import patch
        files = [{"name": "001.mkv", "path": "", "size": 10, "req": {"url": "https://file/1"}}]
        responses = [
            {"data": {"data": {"id": "deep-id", "res": {"files": files}}}},
            {"data": {"id": "nested-id", "res": {"files": files}}},
        ]
        async def fake_request(method, path, payload=None, timeout=120):
            if method == "GET":
                return [{"identity": main.GOPEED_QUARK_EXTENSION_ID, "settings": [{"name": "max_file_count", "value": "2000"}]}]
            if method == "POST":
                return responses.pop(0)
            raise AssertionError((method, path))
        with patch.object(main, "gopeed_request", fake_request):
            first = asyncio.run(main.resolve_gopeed_quark_share("https://pan.quark.cn/s/one"))
            second = asyncio.run(main.resolve_gopeed_quark_share("https://pan.quark.cn/s/two"))
        self.assertEqual(first, ("deep-id", files))
        self.assertEqual(second, ("nested-id", files))

    def test_tv_share_creates_only_missing_episode_rows_and_starts_with_limit(self):
        import asyncio
        import backend.main as main
        from backend.channel_db import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db = main.CHANNEL_DB
            main.CHANNEL_DB = ChannelDatabase(Path(folder) / "messages.sqlite")
            files = [{"name": f"{episode:03d}.mkv", "path": "", "size": 100, "req": {"url": f"https://file/{episode}"}} for episode in range(1, 206)]
            missing = [{"season": 1, "episode": episode} for episode in range(101, 206)]
            submitted = []
            async def fake_submit(req, name):
                submitted.append((req, name))
                return f"gopeed-{len(submitted)}"
            try:
                with patch.object(main, "resolve_gopeed_quark_share", AsyncMock(return_value=("rid", files))), \
                     patch.object(main, "get_emby_missing_data", AsyncMock(return_value={"configured": True, "matched": True, "missing": missing})), \
                     patch.object(main, "get_settings_data", AsyncMock(return_value={"max_downloads": 5})), \
                     patch.object(main, "submit_gopeed_resolved_file", fake_submit), \
                     patch.object(main.shutil, "disk_usage", return_value=type("Usage", (), {"free": 100 * 1024**3})()):
                    result = asyncio.run(main.create_media_transfer_task(source_url="https://pan.quark.cn/s/share", title="凡人修仙传", tmdb_id=1234, media_type="tv", year="2020"))
                rows = main.CHANNEL_DB.list_media_tasks(500)
                self.assertEqual(result["created_count"], 105)
                self.assertEqual(result["skipped_count"], 100)
                self.assertEqual(len(rows), 105)
                self.assertEqual(len(submitted), 5)
                self.assertEqual(sum(row["status"] == "downloading" for row in rows), 5)
                self.assertEqual(sum(row["status"] == "pending_download" for row in rows), 100)
                self.assertEqual(submitted[0][0], {"url": "https://file/101"})
                self.assertEqual(submitted[0][1], "凡人修仙传 (2020) {tmdb-1234} S01E101.mkv")
                self.assertEqual(rows[0]["planned_name"], "凡人修仙传 (2020) {tmdb-1234} S01E205.mkv")
            finally:
                main.CHANNEL_DB = old_db

    def test_submit_resolved_file_preserves_req_and_uses_download_path(self):
        import asyncio
        import backend.main as main
        from unittest.mock import patch
        calls = []
        async def fake_request(method, path, payload=None, timeout=30):
            calls.append((method, path, payload))
            return {"id": "file-task"}
        req = {"url": "https://file/1", "headers": {"authorization": "opaque"}}
        with patch.object(main, "gopeed_request", fake_request):
            result = asyncio.run(main.submit_gopeed_resolved_file(req, "剧名 (2024) {tmdb-9} S01E01.mkv"))
        self.assertEqual(result, "file-task")
        self.assertEqual(calls, [("POST", "/api/v1/tasks", {"req": req, "opts": {"name": "剧名 (2024) {tmdb-9} S01E01.mkv", "path": "/app/Downloads"}})])

    def test_unavailable_emby_uses_done_plugin_episode_fallback(self):
        import asyncio
        import backend.main as main
        from backend.channel_db import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db = main.CHANNEL_DB
            main.CHANNEL_DB = ChannelDatabase(Path(folder) / "messages.sqlite")
            files = [{"name": "001.mkv", "size": 1, "req": {"id": 1}}, {"name": "002.mkv", "size": 1, "req": {"id": 2}}]
            try:
                with patch.object(main, "get_emby_missing_data", AsyncMock(return_value={"configured": False, "missing": []})), \
                     patch.object(main, "get_queues_data", AsyncMock(return_value={"download": [{"tmdb_id": 1234, "season": 1, "episode": 1, "status": "done"}], "upload": []})), \
                     patch.object(main, "get_settings_data", AsyncMock(return_value={"max_downloads": 1})), \
                     patch.object(main, "submit_gopeed_resolved_file", AsyncMock(return_value="gopeed-2")), \
                     patch.object(main.shutil, "disk_usage", return_value=type("Usage", (), {"free": 100 * 1024**3})()):
                    result = asyncio.run(main.enqueue_episode_share(source_url="https://pan.quark.cn/s/share", title="剧名", tmdb_id=1234, year="2024", channel_id="", message_id=None, source="telegram", resolved_files=files))
                self.assertEqual(result["created_count"], 1)
                self.assertEqual(result["skipped_count"], 1)
                self.assertEqual(main.CHANNEL_DB.list_media_tasks()[0]["episode"], 2)
            finally:
                main.CHANNEL_DB = old_db

    def test_resolved_file_req_is_not_exposed_in_task_apis(self):
        import asyncio
        import backend.main as main
        from backend.channel_db import ChannelDatabase
        with tempfile.TemporaryDirectory() as folder:
            old_db, old_password = main.CHANNEL_DB, main.ADMIN_PASSWORD
            main.ADMIN_PASSWORD = "unit-test-password"
            main.CHANNEL_DB = ChannelDatabase(Path(folder) / "messages.sqlite")
            main.CHANNEL_DB.create_media_task({
                "task_id": "private-req", "dedupe_key": "tv:1:1:1", "source_url": "https://pan.quark.cn/s/share",
                "tmdb_id": 1, "media_type": "tv", "title": "剧名", "season": 1, "episode": 1,
                "gopeed_req": '{"headers":{"authorization":"secret"}}', "planned_name": "剧名 S01E01.mkv",
                "status": "pending_download", "stage": "download",
            })
            try:
                client = TestClient(main.app)
                client.post("/api/login", json={"credential": main.ADMIN_PASSWORD})
                api_result = client.get("/api/media-tasks")
                queue_items = asyncio.run(main.get_queues_data())
                self.assertEqual(api_result.status_code, 200, api_result.text)
                self.assertNotIn("gopeed_req", api_result.text)
                self.assertNotIn("gopeed_req", repr(queue_items))
                self.assertNotIn("secret", api_result.text)
                self.assertNotIn("secret", repr(queue_items))
            finally:
                main.CHANNEL_DB, main.ADMIN_PASSWORD = old_db, old_password

    def test_disk_reserve_pauses_pending_episode_downloads(self):
        import asyncio
        import backend.main as main
        from backend.channel_db import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db = main.CHANNEL_DB
            main.CHANNEL_DB = ChannelDatabase(Path(folder) / "messages.sqlite")
            main.CHANNEL_DB.create_media_task({
                "task_id": "pending-1", "dedupe_key": "tv:1:1:1", "source_url": "https://pan.quark.cn/s/share",
                "tmdb_id": 1, "media_type": "tv", "title": "剧名", "season": 1, "episode": 1,
                "gopeed_req": '{"url":"https://file/1"}', "planned_name": "剧名 S01E01.mkv", "size": 1024,
                "status": "pending_download", "stage": "download",
            })
            try:
                with patch.object(main, "get_settings_data", AsyncMock(return_value={"max_downloads": 5})), \
                     patch.object(main, "submit_gopeed_resolved_file", AsyncMock()) as submit, \
                     patch.object(main.shutil, "disk_usage", return_value=type("Usage", (), {"free": 19 * 1024**3})()):
                    started = asyncio.run(main.start_pending_episode_downloads())
                self.assertEqual(started, 0)
                submit.assert_not_awaited()
                self.assertEqual(main.CHANNEL_DB.get_media_task("pending-1")["status"], "pending_download")
            finally:
                main.CHANNEL_DB = old_db


if __name__ == "__main__":
    unittest.main()

class TaskCenterApiTests(unittest.TestCase):
    def setUp(self):
        self.old = (main.ADMIN_PASSWORD, main.MOCK_DATA, main.CHANNEL_DB)
        main.ADMIN_PASSWORD = "task-center-test"
        main.MOCK_DATA = False
        self.temp = tempfile.TemporaryDirectory()
        from backend.channel_db import ChannelDatabase
        main.CHANNEL_DB = ChannelDatabase(Path(self.temp.name) / "tasks.sqlite")
        self.client = TestClient(main.app)
        self.assertEqual(self.client.post("/api/login", json={"credential": "task-center-test"}).status_code, 200)

    def tearDown(self):
        main.ADMIN_PASSWORD, main.MOCK_DATA, main.CHANNEL_DB = self.old
        self.temp.cleanup()

    def test_task_center_groups_active_tasks_and_hides_done(self):
        from unittest.mock import AsyncMock, patch
        rows = [
            {"id": "d1", "tmdb_id": 11, "media_type": "tv", "title": "旧标题", "status": "downloading", "_kind": "download", "season": 1, "episode": 2, "planned_name": "old.mkv"},
            {"id": "d2", "tmdb_id": 12, "media_type": "tv", "status": "pending_download", "_kind": "download", "planned_name": "wait.mkv"},
            {"id": "u1", "tmdb_id": 13, "media_type": "movie", "status": "uploading", "_kind": "upload", "planned_name": "upload.mkv"},
            {"id": "f1", "tmdb_id": 14, "media_type": "movie", "status": "failed", "_kind": "download", "error": "network"},
            {"id": "done", "tmdb_id": 15, "media_type": "movie", "status": "done", "_kind": "download"},
        ]
        async def metadata(item, image_base="https://image.tmdb.org/t/p"):
            return {"tmdb_id": item["tmdb_id"], "media_type": item["media_type"], "title": f"规范-{item['tmdb_id']}", "year": "2024", "poster_url": f"poster-{item['tmdb_id']}"}
        async def missing(media_type, media_id):
            return {"configured": True, "matched": True, "missing": [{"season": 1, "episode": 99}], "count": 1}
        with patch.object(main, "get_queues_data", AsyncMock(return_value={"download": rows, "upload": rows})), \
             patch.object(main, "get_task_center_media_metadata", metadata), \
             patch.object(main, "get_emby_missing_data", missing), \
             patch.object(main, "get_cd2_task_center_items", AsyncMock(return_value=[])):
            download = self.client.get("/api/tasks?group=download&page=1&page_size=10")
            upload = self.client.get("/api/tasks?group=upload&page=1&page_size=10")
            failed = self.client.get("/api/tasks?group=failed&page=1&page_size=10")
        self.assertEqual(download.status_code, 200, download.text)
        self.assertEqual([item["id"] for item in download.json()["items"]], ["d1", "d2"])
        self.assertEqual([item["status_label"] for item in download.json()["items"]], ["下载中", "排队中"])
        self.assertEqual(download.json()["items"][0]["title"], "规范-11")
        self.assertEqual(download.json()["items"][0]["missing_count"], 1)
        self.assertEqual([item["id"] for item in upload.json()["items"]], ["u1"])
        self.assertEqual([item["id"] for item in failed.json()["items"]], ["f1"])

    def test_task_center_caps_page_size_and_deduplicates_same_episode(self):
        from unittest.mock import AsyncMock, patch
        rows = [
            {"id": "plugin", "tmdb_id": 20, "media_type": "tv", "season": 1, "episode": 3, "status": "downloading", "_kind": "download", "planned_name": "show.mkv"},
            {"id": "owned", "task_id": "owned", "tmdb_id": 20, "media_type": "tv", "season": 1, "episode": 3, "status": "downloading", "_kind": "download", "planned_name": "show.mkv", "gopeed_task_id": "gopeed"},
        ] + [
            {"id": f"x{i}", "tmdb_id": 30 + i, "media_type": "movie", "status": "failed", "_kind": "download", "planned_name": f"x{i}.mkv"}
            for i in range(12)
        ]
        with patch.object(main, "get_queues_data", AsyncMock(return_value={"download": rows, "upload": rows})), \
             patch.object(main, "get_task_center_media_metadata", AsyncMock(return_value={})), \
             patch.object(main, "get_emby_missing_data", AsyncMock(return_value={"configured": False, "missing": []})), \
             patch.object(main, "get_cd2_task_center_items", AsyncMock(return_value=[])):
            page = self.client.get("/api/tasks?group=failed&page=2&page_size=100")
            download = self.client.get("/api/tasks?group=download&page=1&page_size=10")
        self.assertEqual(page.status_code, 200, page.text)
        self.assertEqual(page.json()["page_size"], 10)
        self.assertEqual(page.json()["total"], 12)
        self.assertEqual(len(page.json()["items"]), 2)
        self.assertEqual(download.json()["total"], 1)
        self.assertEqual(len(download.json()["items"]), 1)

    def test_task_center_metadata_fills_poster_when_cached_title_has_none(self):
        import asyncio
        from unittest.mock import AsyncMock, patch
        item = {"tmdb_id": 123, "media_type": "tv", "title": "旧标题"}
        with patch.object(main, "canonical_match_for_existing", AsyncMock(return_value={"tmdb_id": 123, "media_type": "tv", "title": "规范标题", "year": "2024", "poster_url": ""})), \
             patch.object(main, "tmdb_request", AsyncMock(return_value=({"name": "规范标题", "first_air_date": "2024-01-01", "poster_path": "/poster.jpg"}, "https://image.tmdb.org/t/p"))):
            metadata = asyncio.run(main.get_task_center_media_metadata(item))
        self.assertEqual(metadata["poster_url"], "https://image.tmdb.org/t/p/w500/poster.jpg")

class Cd2UploadPipelineTests(unittest.TestCase):
    def test_media_filename_uses_ttd_tmdb_brace_format(self):
        import backend.main as main
        self.assertEqual(main.format_media_filename("云初令", "2026", 310818, 1, 24, ".mkv"), "云初令 (2026) {tmdb-310818} S01E24.mkv")

    def test_upload_copies_to_cloud_mount_without_calling_cd2_copy_api(self):
        import asyncio
        import backend.main as main
        from backend.channel_db import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old = (main.CHANNEL_DB, main.DOWNLOADS_DIR, main.CD2_TOKEN_FILE)
            downloads = Path(folder) / "downloads"
            cloud = Path(folder) / "cloud" / "频道"
            downloads.mkdir()
            source = downloads / "云初令 (2026) {tmdb-310818} S01E24.mkv"
            source.write_bytes(b"episode")
            main.CHANNEL_DB = ChannelDatabase(Path(folder) / "tasks.sqlite")
            main.DOWNLOADS_DIR = downloads
            main.CD2_TOKEN_FILE = Path(folder) / "missing-cd2.token"
            main.CHANNEL_DB.create_media_task({
                "task_id": "upload-1", "dedupe_key": "upload-1", "source_url": "https://pan.quark.cn/s/x",
                "tmdb_id": 310818, "media_type": "tv", "title": "云初令", "year": "2026", "season": 1, "episode": 24,
                "planned_name": source.name, "download_path": str(source), "size": source.stat().st_size,
                "status": "pending_upload", "stage": "upload",
            })
            try:
                with patch.object(main, "get_settings_data", AsyncMock(return_value={"cd2_upload_dir": str(cloud)})), \
                     patch.object(main.cd2_client, "copy_local_file", side_effect=AssertionError("CopyFile must not run")):
                    asyncio.run(main.copy_media_task_to_cd2("upload-1", source))
                row = main.CHANNEL_DB.get_media_task("upload-1")
                self.assertEqual(row["status"], "uploading")
                self.assertEqual(row["stage"], "cd2_copy")
                self.assertTrue(source.exists(), "local source is kept until remote upload completion is confirmed")
                self.assertEqual((cloud / source.name).read_bytes(), b"episode")
            finally:
                main.CHANNEL_DB, main.DOWNLOADS_DIR, main.CD2_TOKEN_FILE = old

    def test_remote_115_upload_status_strips_temporary_marker(self):
        import backend.main as main
        self.assertEqual(main.normalize_115_upload_state({"n": "episode.mkv**..uploading", "ico": "uploading"}), ("episode.mkv", "uploading"))
        self.assertEqual(main.normalize_115_upload_state({"n": "episode.mkv", "ico": "mkv"}), ("episode.mkv", "done"))

    def test_cd2_stage_is_done_only_after_115_file_stops_uploading(self):
        import asyncio
        import backend.main as main
        from backend.channel_db import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db = main.CHANNEL_DB
            main.CHANNEL_DB = ChannelDatabase(Path(folder) / "tasks.sqlite")
            source = Path(folder) / "episode.mkv"
            source.write_bytes(b"ready")
            main.CHANNEL_DB.create_media_task({
                "task_id": "upload-2", "dedupe_key": "upload-2", "source_url": "https://pan.quark.cn/s/x",
                "tmdb_id": 310818, "media_type": "tv", "title": "云初令", "season": 1, "episode": 1,
                "planned_name": "episode.mkv", "download_path": str(source), "size": source.stat().st_size,
                "status": "uploading", "stage": "cd2_copy",
            })
            try:
                async def progress(states):
                    with patch.object(main, "get_115_upload_states", AsyncMock(return_value=states)):
                        await main._owned_upload_step(main.CHANNEL_DB.get_media_task("upload-2"), asyncio.Semaphore(1), {}, states)
                    return main.CHANNEL_DB.get_media_task("upload-2")
                waiting = asyncio.run(progress({"episode.mkv": "uploading"}))
                self.assertEqual(waiting["status"], "uploading")
                self.assertTrue(source.exists())
                completed = asyncio.run(progress({"episode.mkv": "done"}))
                self.assertEqual(completed["status"], "done")
                self.assertFalse(source.exists())
            finally:
                main.CHANNEL_DB = old_db

    def test_reset_upload_for_redownload_clears_old_gopeed_state(self):
        import backend.main as main
        from backend.channel_db import ChannelDatabase
        with tempfile.TemporaryDirectory() as folder:
            old_db = main.CHANNEL_DB
            main.CHANNEL_DB = ChannelDatabase(Path(folder) / "tasks.sqlite")
            main.CHANNEL_DB.create_media_task({
                "task_id": "redo-1", "dedupe_key": "redo-1", "source_url": "https://pan.quark.cn/s/x",
                "tmdb_id": 310818, "media_type": "tv", "title": "云初令", "year": "2026", "season": 1, "episode": 1,
                "gopeed_req": '{"url":"https://source"}', "planned_name": "云初令 (2026) [tmdbid-310818] S01E01.mkv",
                "download_path": "/app/Downloads/old.mkv", "gopeed_task_id": "old-gopeed", "size": 100,
                "downloaded": 100, "speed": 0, "status": "done", "stage": "done",
            })
            try:
                main.reset_media_task_for_redownload("redo-1")
                row = main.CHANNEL_DB.get_media_task("redo-1")
                self.assertEqual((row["status"], row["stage"], row["gopeed_task_id"], row["download_path"]), ("pending_download", "download", "", ""))
                self.assertEqual(row["gopeed_req"], '{"url":"https://source"}')
                self.assertEqual(row["downloaded"], 0)
            finally:
                main.CHANNEL_DB = old_db

    def test_pending_download_does_not_start_below_20gb_reserve(self):
        import asyncio
        import backend.main as main
        from backend.channel_db import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db = main.CHANNEL_DB
            main.CHANNEL_DB = ChannelDatabase(Path(folder) / "tasks.sqlite")
            main.CHANNEL_DB.create_media_task({
                "task_id": "pending-1", "dedupe_key": "pending-1", "source_url": "https://pan.quark.cn/s/x",
                "tmdb_id": 8, "media_type": "tv", "title": "剧集", "season": 1, "episode": 1,
                "planned_name": "剧集.mkv", "gopeed_req": '{"url":"https://file"}', "size": 1024,
                "status": "pending_download", "stage": "download",
            })
            try:
                with patch.object(main, "get_settings_data", AsyncMock(return_value={"max_downloads": 5})), \
                     patch.object(main, "submit_gopeed_resolved_file", AsyncMock()) as submit, \
                     patch.object(main.shutil, "disk_usage", return_value=type("Usage", (), {"free": 19 * 1024**3})()):
                    started = asyncio.run(main.start_pending_episode_downloads())
                self.assertEqual(started, 0)
                submit.assert_not_awaited()
                self.assertEqual(main.CHANNEL_DB.get_media_task("pending-1")["status"], "pending_download")
            finally:
                main.CHANNEL_DB = old_db

    def test_upload_enqueue_respects_existing_remote_uploads(self):
        import backend.main as main
        rows = [
            {"task_id": "remote-a", "stage": "cd2_copy", "planned_name": "a.mkv"},
            {"task_id": "remote-b", "stage": "cd2_copy", "planned_name": "b.mkv"},
            {"task_id": "new-a", "stage": "upload", "planned_name": "c.mkv"},
            {"task_id": "new-b", "stage": "upload", "planned_name": "d.mkv"},
        ]
        self.assertEqual(main.pending_uploads_to_start(rows, 2, {"a.mkv": "uploading", "b.mkv": "uploading"}), [])
        self.assertEqual([row["task_id"] for row in main.pending_uploads_to_start(rows, 3, {"a.mkv": "uploading", "b.mkv": "done"})], ["new-a", "new-b"])

    def test_shared_cloud_copy_handles_cloudfs_rename_error(self):
        import asyncio
        import backend.main as main
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder:
            downloads = Path(folder) / "downloads"
            cloud = Path(folder) / "cloud"
            downloads.mkdir(); cloud.mkdir()
            source = downloads / "episode.mkv"
            source.write_bytes(b"cloudfs")
            with patch.object(main, "DOWNLOADS_DIR", downloads), \
                 patch.object(main.os, "replace", side_effect=OSError(131, "State not recoverable")):
                asyncio.run(main._copy_file_to_shared_cloud(source, str(cloud)))
            self.assertTrue(source.exists())
            self.assertEqual((cloud / source.name).read_bytes(), b"cloudfs")

    def test_episode_parser_does_not_treat_calendar_year_as_episode_number(self):
        import backend.main as main
        self.assertEqual(main.parse_media_episode("现在就出发 (2026) S04E2026.mkv"), (4, 20))
        self.assertEqual(main.parse_media_episode("节目 S04E2026.mkv"), (0, 0))
        self.assertEqual(main.parse_resolved_episode_file({"name": "S04E2026.mkv", "path": "现在就出发 (2026)"}), (4, 20))
