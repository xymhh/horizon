from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import backend.main as main


class Re0ApiTests(unittest.TestCase):
    def setUp(self):
        self.old = (main.ADMIN_PASSWORD, main.MOCK_DATA, main.PHASE1_STATE_FILE)
        main.services.ADMIN_PASSWORD = "unit-test-password"
        main.services.MOCK_DATA = False
        self.temp = tempfile.TemporaryDirectory()
        main.services.PHASE1_STATE_FILE = Path(self.temp.name) / "phase1.json"
        self.client = TestClient(main.app)
        self.assertEqual(self.client.post("/api/login", json={"username": main.ADMIN_USERNAME, "credential": main.ADMIN_PASSWORD}).status_code, 200)

    def tearDown(self):
        main.services.ADMIN_PASSWORD, main.services.MOCK_DATA, main.services.PHASE1_STATE_FILE = self.old
        self.temp.cleanup()

    def test_re0_status_reads_horizon_credentials(self):
        with patch.object(main.services.site_channels, "load_credentials", return_value={"re0_cookie": "x=1"}), \
             patch.object(main.services.site_channels, "re0_me", return_value={"username": "howard"}):
            response = self.client.get("/api/re0/status")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["connected"])

    def test_search_uses_tmdb_and_re0_source_without_mutation(self):
        calls = []
        def fake_search(params, media_type, tmdb_id):
            calls.append((media_type, tmdb_id))
            return [{"candidate_item_id": "candidate-1", "slug": "share-1", "title": "雪中悍刀行 S01E01-E08",
                     "episode_range": "E01-E08", "size": 1234, "points": 0, "pan_type": "115"}]
        with patch.object(main.services.site_channels, "load_credentials", return_value={"re0_cookie": "x=1"}), \
             patch.object(main.services.site_channels, "re0_search", fake_search):
            response = self.client.post("/api/re0/resources/search", json={"tmdb_id": 123, "media_type": "tv", "title": "雪中悍刀行", "year": "2021"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(calls, [("tv", 123)])
        item = response.json()["items"][0]
        self.assertEqual((item["source"], item["provider"], item["episode_range"], item["size"], item["points"]), ("re0", "115", "E01-E08", 1234, 0))

    def test_real_shape_unlock_points_and_size_string(self):
        rows = [{"title": "凡人修仙传 (2020)", "remark": "S01E01-E202 4K WEB-DL",
                 "episode": {"source_text": "S01E01-E202"}, "size": "421.36GB",
                 "unlock_points": 4, "is_unlocked": False, "slug": "abc", "pan_type": "115",
                 "published_at": "2025-10-10 19:30:32", "sharer": "花满楼",
                 "resolution_tags": ["4K"], "subtitle_languages": ["简中"],
                 "subtitle_types": ["内封"], "source_tags": ["WEB-DL/WEBRip"]}]
        with patch.object(main.services.site_channels, "load_credentials", return_value={"re0_cookie": "x=1"}), \
             patch.object(main.services.site_channels, "re0_search", return_value=rows):
            response = self.client.post("/api/re0/resources/search", json={"tmdb_id": 106449, "media_type": "tv", "title": "凡人修仙传", "year": "2020"})
        item = response.json()["items"][0]
        self.assertEqual(item["points"], 4)
        self.assertFalse(item["unlocked"])
        self.assertEqual(item["episode_range"], "S01E01-E202")
        self.assertGreater(item["size"], 400 * 1024**3)
        self.assertEqual(item["sharer"], "花满楼")
        self.assertEqual(item["resolution_tags"], ["4K"])

    def test_transfer_rejects_paid_by_default_and_receives_free_share(self):
        received = []
        async def fake_receive(url, password="", **kwargs):
            received.append((url, password)); return {"ok": True}
        paid = {"resource": {"slug": "paid-1", "title": "付费资源", "points": 5}}
        with patch.object(main.services, "receive_to_115", fake_receive):
            denied = self.client.post("/api/re0/resources/transfer", json=paid)
            self.assertEqual(denied.status_code, 400)
            free = self.client.post("/api/re0/resources/transfer", json={"resource": {"title": "免费资源", "points": 0, "share_url": "https://115.com/s/free?password=ab"}, "confirm_paid": False})
            self.assertEqual(free.status_code, 200, free.text)
        self.assertEqual(received, [("https://115.com/s/free?password=ab", "")])

    def test_confirmed_paid_transfer_not_blocked_by_point_cap(self):
        # 手动确认即授权该条积分，上限默认 0 不能拦
        async def fake_receive(url, password="", **kwargs):
            return {"ok": True}
        with patch.object(main.services.site_channels, "load_credentials", return_value={"re0_cookie": "x=1", "max_unlock_points": 0}), \
             patch.object(main.services.site_channels, "re0_unlock", return_value={"share_url": "https://115.com/s/demo", "password": "ab"}), \
             patch.object(main.services, "receive_to_115", fake_receive):
            response = self.client.post("/api/re0/resources/transfer", json={"resource": {"slug": "paid-1", "points": 4}, "confirm_paid": True})
        self.assertEqual(response.status_code, 200, response.text)

    def test_signal_and_zhetian_searches_return_resources_or_explicit_empty(self):
        responses = {64840: [{"slug": "signal-ep8", "title": "信号 E01-E08", "episodes": "E01-E08", "size": 3_000_000_000, "points": 0, "pan_type": "115"}], 224839: []}
        with patch.object(main.services.site_channels, "load_credentials", return_value={"re0_cookie": "x=1"}), \
             patch.object(main.services.site_channels, "re0_search", side_effect=lambda p, t, i: responses[i]):
            signal = self.client.post("/api/re0/resources/search", json={"tmdb_id": 64840, "media_type": "tv", "title": "信号", "year": "2024"})
            zhetian = self.client.post("/api/re0/resources/search", json={"tmdb_id": 224839, "media_type": "tv", "title": "遮天", "year": "2023"})
        self.assertEqual(signal.json()["items"][0]["title"], "信号 E01-E08")
        self.assertEqual(zhetian.json()["items"], [])
        self.assertFalse(zhetian.json()["upstream_unavailable"])

    def test_upstream_error_returned_as_explicit_unavailable_empty_result(self):
        with patch.object(main.services.site_channels, "load_credentials", return_value={"re0_cookie": "x=1"}), \
             patch.object(main.services.site_channels, "re0_search", side_effect=RuntimeError("provider busy")):
            response = self.client.post("/api/re0/resources/search", json={"tmdb_id": 64840, "media_type": "tv", "title": "信号"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["items"], [])
        self.assertTrue(response.json()["upstream_unavailable"])
        self.assertIn("provider busy", response.json()["error"])

    def test_log_sanitizer_keeps_error_and_redacts_credentials(self):
        diagnostic = main.sanitize_response_for_log('{"error":"bad request","access_token":"abc123","x-password-x":"do-not-log","Authorization":"Bearer secret-value"}')
        self.assertIn("bad request", diagnostic)
        self.assertNotIn("abc123", diagnostic)
        self.assertNotIn("do-not-log", diagnostic)
        self.assertNotIn("secret-value", diagnostic)

    def test_gopeed_marker_is_submission_only_and_final_name_stays_clean(self):
        marker_name = main.gopeed_reconciliation_name("abc-123", "Film.mkv")
        self.assertIn("[horizon-abc-123]", marker_name)
        self.assertTrue(marker_name.startswith("Film "))
        self.assertEqual(main.format_media_filename("Film", "2024", 1, 0, 0, ".mkv"), "Film (2024) {tmdb-1}.mkv")

    def test_gopeed_reconciliation_requires_one_exact_local_marker(self):
        from core.infra.sqlite_channel_repo import ChannelDatabase
        old_db = main.CHANNEL_DB
        main.services.CHANNEL_DB = ChannelDatabase(Path(self.temp.name) / "gopeed-reconcile.sqlite")
        task_id = "local-one"
        main.CHANNEL_DB.create_media_task({"task_id": task_id, "dedupe_key": "d1", "source_url": "https://source", "title": "Film", "planned_name": "Film.mkv", "status": "pending_reconciliation", "stage": "submit"})
        remote_name = main.gopeed_reconciliation_name(task_id, "Film.mkv")
        calls = []
        async def run_with(tasks):
            async def fake(method, path, payload=None, timeout=120):
                calls.append(path)
                return {"tasks": tasks}
            with patch.object(main.services, "gopeed_request", fake):
                return await main.reconcile_gopeed_submissions()
        try:
            self.assertEqual(asyncio.run(run_with([])), 0)
            self.assertEqual(main.CHANNEL_DB.get_media_task(task_id)["status"], "pending_reconciliation")
            unique = {"id": "remote-one", "name": remote_name, "meta": {"opts": {"name": remote_name}}}
            with patch.object(main.services.CHANNEL_DB, "update_media_task", side_effect=OSError("db unavailable")):
                self.assertEqual(asyncio.run(run_with([unique])), 0)
            self.assertEqual(main.CHANNEL_DB.get_media_task(task_id)["status"], "pending_reconciliation")
            self.assertEqual(asyncio.run(run_with([unique])), 1)
            self.assertEqual(main.CHANNEL_DB.get_media_task(task_id)["gopeed_task_id"], "remote-one")
            main.CHANNEL_DB.update_media_task(task_id, gopeed_task_id="", status="pending_reconciliation", stage="submit")
            duplicates = [dict(unique, id="remote-two"), dict(unique, id="remote-three")]
            self.assertEqual(asyncio.run(run_with(duplicates)), 0)
            self.assertEqual(main.CHANNEL_DB.get_media_task(task_id)["status"], "pending_reconciliation")
        finally:
            main.services.CHANNEL_DB = old_db




    def test_settings_has_no_black_white_list_keywords(self):
        import json
        from core.infra.sqlite_channel_repo import ChannelDatabase
        old_db = main.CHANNEL_DB
        main.services.CHANNEL_DB = ChannelDatabase(Path(self.temp.name) / "channels.sqlite")
        main.CHANNEL_DB.upsert_message("channel", {"id": 1, "title": "雪中悍刀行 (2021)", "matched_title": "雪中悍刀行", "tmdb_id": 2021, "media_type": "tv", "link": "https://example.test/1"})
        main.write_phase1_state({"settings_migrated_from_ttd": True, "settings": {**main.DEFAULT_SETTINGS}, "subscriptions_migrated_v2": True, "subscriptions": [{"title":"雪中悍刀行","tmdb_id":2021,"media_type":"tv"}]})
        try:
            settings = self.client.get("/api/settings")
            self.assertEqual(settings.status_code, 200, settings.text)
            self.assertNotIn("subscription_whitelist", settings.json())
            self.assertNotIn("subscription_blacklist", settings.json())
            saved = self.client.put("/api/settings", json={"subscription_whitelist":"遮天", "subscription_blacklist":"雪中悍刀行", "monitor_channels":"c1\nc2"})
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertNotIn("subscription_whitelist", saved.json())
            self.assertEqual(saved.json()["monitor_channels"], "c1\nc2")
            state = json.loads(main.PHASE1_STATE_FILE.read_text(encoding="utf-8"))
            self.assertEqual(state["subscriptions"], [{"title":"雪中悍刀行","tmdb_id":2021,"media_type":"tv"}])
            self.assertEqual(state["settings"]["monitor_channels"], "c1\nc2")
        finally:
            main.services.CHANNEL_DB = old_db

    def test_subscription_add_and_remove_is_horizon_owned_by_tmdb_id(self):
        import json
        main.write_phase1_state({"settings_migrated_from_ttd": True, "settings": {**main.DEFAULT_SETTINGS}, "subscriptions_migrated_v2": True, "subscriptions": []})
        added = self.client.post("/api/subscriptions", json={"title":"雪中悍刀行","tmdb_id":2021,"media_type":"tv"})
        self.assertEqual(added.status_code,200,added.text)
        items=self.client.get("/api/subscriptions").json()["items"]
        self.assertEqual([(i["title"],i["tmdb_id"],i["media_type"]) for i in items],[("雪中悍刀行",2021,"tv")])
        removed = self.client.request("DELETE","/api/subscriptions",json={"title":"雪中悍刀行","tmdb_id":2021})
        self.assertEqual(removed.status_code,200,removed.text)
        self.assertEqual(self.client.get("/api/subscriptions").json()["items"],[])
        state=json.loads(main.PHASE1_STATE_FILE.read_text(encoding="utf-8"))
        self.assertEqual(state["subscriptions"],[])

    def test_gopeed_ambiguous_submit_stays_local_and_is_not_recreated(self):
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from fastapi import HTTPException
        from unittest.mock import AsyncMock
        old_db = main.CHANNEL_DB
        main.services.CHANNEL_DB = ChannelDatabase(Path(self.temp.name) / "gopeed-uncertain.sqlite")
        submit = AsyncMock(side_effect=HTTPException(status_code=502, detail="timeout"))
        try:
            with patch.object(main.services, "transfer_policy_gate", AsyncMock(return_value=(True, ""))), \
                 patch.object(main.services, "task_embl_missing_gate", AsyncMock(return_value=(True, ""))), \
                 patch.object(main.services, "get_queues_data", AsyncMock(return_value={"download": [], "upload": []})), \
                 patch.object(main.services, "submit_gopeed_task", submit):
                with self.assertRaises(HTTPException) as error:
                    asyncio.run(main.create_media_transfer_task(source_url="https://pan.quark.cn/s/share", title="电影", source="manual"))
                duplicate = asyncio.run(main.create_media_transfer_task(source_url="https://pan.quark.cn/s/share", title="电影", source="manual"))
            self.assertEqual(error.exception.status_code, 503)
            self.assertEqual(duplicate["status"], "pending_reconciliation")
            self.assertTrue(duplicate["duplicate"])
            self.assertEqual(len(main.CHANNEL_DB.list_media_tasks()), 1)
            submit.assert_awaited_once()
        finally:
            main.services.CHANNEL_DB = old_db

    def test_gopeed_does_not_submit_when_local_task_write_fails(self):
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from unittest.mock import AsyncMock
        old_db = main.CHANNEL_DB
        main.services.CHANNEL_DB = ChannelDatabase(Path(self.temp.name) / "gopeed-write-fail.sqlite")
        submit = AsyncMock(return_value="remote-id")
        try:
            with patch.object(main.services, "transfer_policy_gate", AsyncMock(return_value=(True, ""))), \
                 patch.object(main.services, "task_embl_missing_gate", AsyncMock(return_value=(True, ""))), \
                 patch.object(main.services, "get_queues_data", AsyncMock(return_value={"download": [], "upload": []})), \
                 patch.object(main.services.CHANNEL_DB, "create_media_task", side_effect=OSError("disk full")), \
                 patch.object(main.services, "submit_gopeed_task", submit):
                with self.assertRaises(OSError):
                    asyncio.run(main.create_media_transfer_task(source_url="https://pan.quark.cn/s/share", title="电影", source="manual"))
            submit.assert_not_awaited()
        finally:
            main.services.CHANNEL_DB = old_db

    def test_owned_media_task_deduplicates_by_tmdb_episode_and_uses_gopeed_opts(self):
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        old_db = main.CHANNEL_DB
        main.services.CHANNEL_DB = ChannelDatabase(Path(self.temp.name) / "tasks.sqlite")
        files = [{"name": "S01E08.mkv", "path": "", "size": 10, "req": {"url": "https://file/8"}}]
        try:
            with patch.object(main.services, "resolve_gopeed_quark_share", AsyncMock(return_value=("", files))), \
                 patch.object(main.services, "get_emby_missing_data", AsyncMock(return_value={"configured": True, "matched": True, "missing": [{"season": 1, "episode": 8}]})), \
                 patch.object(main.services, "get_settings_data", AsyncMock(return_value={"max_downloads": 5})), \
                 patch.object(main.services, "EPISODE_COMPARE_WINDOW_SECONDS", 0), \
                 patch.object(main.services, "submit_gopeed_resolved_file", AsyncMock(return_value="owned-gopeed-1")) as submit, \
                 patch.object(main.services.shutil, "disk_usage", return_value=type("Usage", (), {"free": 100 * 1024**3})()):
                first = self.client.post("/api/media-tasks", json={"url": "https://pan.quark.cn/s/abc", "title": "信号", "tmdb_id": 64840, "media_type": "tv", "year": "2024", "episode": 8})
                second = self.client.post("/api/media-tasks", json={"url": "https://pan.quark.cn/s/other", "title": "信号", "tmdb_id": 64840, "media_type": "tv", "year": "2024", "episode": 8})
        finally:
            main.services.CHANNEL_DB = old_db
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["task"]["created_count"], 1)
        self.assertEqual(first.json()["task"]["created_episodes"], [{"season": 1, "episode": 8}])
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(second.json()["task"]["created_count"], 0)
        self.assertEqual(second.json()["task"]["skipped_count"], 1)
        submit.assert_awaited_once()
        self.assertEqual(submit.await_args.args[0], {"url": "https://file/8"})
        self.assertTrue(submit.await_args.args[1].startswith("信号 (2024) {tmdb-64840} S01E08 [horizon-"))
        self.assertTrue(submit.await_args.args[1].endswith("].mkv"))
        self.assertEqual(submit.await_args.args[2], "/app/Downloads")
        self.assertIn("[horizon-", submit.await_args.args[1])

    def test_manual_version_confirmation_persists_mapping_and_updates_pending_row(self):
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        old_db = main.CHANNEL_DB
        main.services.CHANNEL_DB = ChannelDatabase(Path(self.temp.name) / "confirmation.sqlite")
        main.CHANNEL_DB.upsert_message("channel", {"id": 9, "title": "同名剧 动漫 更新至EP90", "link": "https://pan.quark.cn/s/90", "match_status": "needs_confirmation", "match_candidates": [{"tmdb_id": 100002}]})
        try:
            response = self.client.post("/api/channel-actions", json={"channel_id": "channel", "message_id": 9, "action": "rematch", "title": "同名剧", "tmdb_id": 100002, "media_type": "tv", "year": "2022", "poster_url": "poster"})
            self.assertEqual(response.status_code, 200, response.text)
            row = main.CHANNEL_DB.get_message("channel", 9)
            self.assertEqual(row["tmdb_id"], 100002)
            self.assertEqual(row["match_status"], "matched")
            self.assertEqual(main.CHANNEL_DB.get_title_tmdb_mapping("同名剧")["tmdb_id"], 100002)
        finally:
            main.services.CHANNEL_DB = old_db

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
        with patch.object(main.services, "gopeed_request", fake_request):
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
        with patch.object(main.services, "get_settings_data", AsyncMock(return_value={"subscription_whitelist":"信号"})), patch.object(main.services, "load_canonical_subscriptions", subscriptions), patch.object(main.services, "task_embl_missing_gate", missing), patch.object(main.services, "create_media_transfer_task", create):
            import asyncio
            submitted = asyncio.run(main.auto_transfer_channel_rows(rows))
        self.assertEqual(len(submitted), 1)
        self.assertEqual(submitted[0]["tmdb_id"], 64840)
        missing.assert_not_awaited()

    def test_auto_transfer_setting_is_persisted_in_horizon_state(self):
        import json
        import backend.main as main
        from unittest.mock import patch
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
        # 第一序列第二季事故：文件名无季号时用频道标题季号，不能默认第一季
        self.assertEqual(main.parse_title_season("第一序列 第二季(2026) 更至03集"), 2)
        self.assertEqual(main.parse_title_season("某剧 第十二季"), 12)
        self.assertEqual(main.parse_title_season("某剧 (2026) 更至03集"), 0)
        self.assertEqual(main.parse_resolved_episode_file({"name": "01-第1话 滴水之恩-4K.mp4"}, 2), (2, 1))
        self.assertEqual(main.parse_resolved_episode_file({"name": "第2季第5集.mkv"}, 3), (2, 5))
        self.assertEqual(main.parse_media_episode("第二季第3集"), (2, 3))
        # 范围包取末集：信号 S02E01-E08 不能按 E01 判已覆盖
        self.assertEqual(main.parse_title_episode_max("信号 (2016) HMAX 1080P S02E01-E08 内封简中"), (2, 8))
        self.assertEqual(main.parse_title_episode_max("第二个信号 第二季 全08集"), (2, 8))
        self.assertEqual(main.parse_title_episode_max("某剧 第二季 更至07集"), (2, 7))
        self.assertEqual(main.parse_title_episode_max("某剧 S01E05"), (1, 5))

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
        with patch.object(main.services, "gopeed_request", fake_request):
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
        with patch.object(main.services, "gopeed_request", fake_request):
            result = asyncio.run(main.resolve_gopeed_quark_share("https://pan.quark.cn/s/without-id"))
        self.assertEqual(result, ("", files))

    def test_whole_share_task_still_requires_resolve_id(self):
        import asyncio
        import backend.main as main
        from fastapi import HTTPException
        from unittest.mock import AsyncMock, patch
        with patch.object(main.services, "resolve_gopeed_quark_share", AsyncMock(return_value=("", [{"req": {"url": "https://file/1"}}]))), \
             patch.object(main.services, "submit_gopeed_resolved_task", AsyncMock()) as submit:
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
        with patch.object(main.services, "gopeed_request", fake_request):
            first = asyncio.run(main.resolve_gopeed_quark_share("https://pan.quark.cn/s/one"))
            second = asyncio.run(main.resolve_gopeed_quark_share("https://pan.quark.cn/s/two"))
        self.assertEqual(first, ("deep-id", files))
        self.assertEqual(second, ("nested-id", files))

    def test_tv_share_creates_only_missing_episode_rows_with_limit(self):
        import asyncio
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db = main.CHANNEL_DB
            main.services.CHANNEL_DB = ChannelDatabase(Path(folder) / "messages.sqlite")
            files = [{"name": f"{episode:03d}.mkv", "path": "", "size": 100, "req": {"url": f"https://file/{episode}"}} for episode in range(1, 206)]
            missing = [{"season": 1, "episode": episode} for episode in range(101, 206)]
            submitted = []
            async def fake_submit(req, name, download_path=None):
                submitted.append((req, name))
                return f"gopeed-{len(submitted)}"
            try:
                with patch.object(main.services, "resolve_gopeed_quark_share", AsyncMock(return_value=("rid", files))), \
                     patch.object(main.services, "get_emby_missing_data", AsyncMock(return_value={"configured": True, "matched": True, "missing": missing, "present": [{"season": 1, "episode": episode} for episode in range(1, 101)]})), \
                     patch.object(main.services, "get_settings_data", AsyncMock(return_value={"max_downloads": 5})), \
                     patch.object(main.services, "EPISODE_COMPARE_WINDOW_SECONDS", 0), \
                     patch.object(main.services, "submit_gopeed_resolved_file", fake_submit), \
                     patch.object(main.services.shutil, "disk_usage", return_value=type("Usage", (), {"free": 100 * 1024**3})()):
                    result = asyncio.run(main.create_media_transfer_task(source_url="https://pan.quark.cn/s/share", title="凡人修仙传", tmdb_id=1234, media_type="tv", year="2020"))
                rows = main.CHANNEL_DB.list_media_tasks(500)
                self.assertEqual(result["created_count"], 105)
                self.assertEqual(result["skipped_count"], 100)
                self.assertEqual(len(rows), 105)
                self.assertEqual(len(submitted), 5)
                self.assertEqual(sum(row["status"] == "downloading" for row in rows), 5)
                self.assertEqual(sum(row["status"] == "pending_download" for row in rows), 100)
                self.assertEqual(submitted[0][0], {"url": "https://file/101"})
                self.assertTrue(submitted[0][1].startswith("凡人修仙传 (2020) {tmdb-1234} S01E101 [horizon-"))
                self.assertEqual(rows[0]["planned_name"], "凡人修仙传 (2020) {tmdb-1234} S01E205.mkv")
            finally:
                main.services.CHANNEL_DB = old_db

    def test_submit_resolved_file_preserves_req_and_uses_download_path(self):
        import asyncio
        import backend.main as main
        from unittest.mock import patch
        calls = []
        async def fake_request(method, path, payload=None, timeout=30):
            calls.append((method, path, payload))
            return {"id": "file-task"}
        req = {"url": "https://file/1", "headers": {"authorization": "opaque"}}
        with patch.object(main.services, "gopeed_request", fake_request):
            result = asyncio.run(main.submit_gopeed_resolved_file(req, "剧名 (2024) {tmdb-9} S01E01.mkv"))
        self.assertEqual(result, "file-task")
        self.assertEqual(calls, [("POST", "/api/v1/tasks", {"req": req, "opts": {"name": "剧名 (2024) {tmdb-9} S01E01.mkv", "path": "/app/Downloads"}})])

    def test_unavailable_emby_blocks_share_safely(self):
        import asyncio
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from fastapi import HTTPException
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db = main.CHANNEL_DB
            main.services.CHANNEL_DB = ChannelDatabase(Path(folder) / "messages.sqlite")
            files = [{"name": "001.mkv", "size": 1, "req": {"id": 1}}]
            try:
                with patch.object(main.services, "get_emby_missing_data", AsyncMock(return_value={"configured": False, "missing": []})), \
                     patch.object(main.services, "get_queues_data", AsyncMock(return_value={"download": [{"tmdb_id": 1234, "season": 1, "episode": 1, "status": "done"}], "upload": []})), \
                     patch.object(main.services, "start_pending_episode_downloads", AsyncMock()) as start:
                    with self.assertRaises(HTTPException) as error:
                        asyncio.run(main.enqueue_episode_share(source_url="https://pan.quark.cn/s/share", title="剧名", tmdb_id=1234, year="2024", channel_id="", message_id=None, source="telegram", resolved_files=files))
                self.assertEqual(error.exception.status_code, 503)
                start.assert_not_awaited()
                self.assertEqual(len(main.CHANNEL_DB.list_media_tasks()), 0)
            finally:
                main.services.CHANNEL_DB = old_db

    def test_resolved_file_req_is_not_exposed_in_task_apis(self):
        import asyncio
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        with tempfile.TemporaryDirectory() as folder:
            old_db, old_password = main.CHANNEL_DB, main.ADMIN_PASSWORD
            main.services.ADMIN_PASSWORD = "unit-test-password"
            main.services.CHANNEL_DB = ChannelDatabase(Path(folder) / "messages.sqlite")
            main.CHANNEL_DB.create_media_task({
                "task_id": "private-req", "dedupe_key": "tv:1:1:1", "source_url": "https://pan.quark.cn/s/share",
                "tmdb_id": 1, "media_type": "tv", "title": "剧名", "season": 1, "episode": 1,
                "gopeed_req": '{"headers":{"authorization":"secret"}}', "planned_name": "剧名 S01E01.mkv",
                "status": "pending_download", "stage": "download",
            })
            try:
                client = TestClient(main.app)
                client.post("/api/login", json={"username": main.ADMIN_USERNAME, "credential": main.ADMIN_PASSWORD})
                api_result = client.get("/api/media-tasks")
                queue_items = asyncio.run(main.get_queues_data())
                self.assertEqual(api_result.status_code, 200, api_result.text)
                self.assertNotIn("gopeed_req", api_result.text)
                self.assertNotIn("gopeed_req", repr(queue_items))
                self.assertNotIn("secret", api_result.text)
                self.assertNotIn("secret", repr(queue_items))
            finally:
                main.services.CHANNEL_DB, main.services.ADMIN_PASSWORD = old_db, old_password

    def test_disk_reserve_pauses_pending_episode_downloads(self):
        import asyncio
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db = main.CHANNEL_DB
            main.services.CHANNEL_DB = ChannelDatabase(Path(folder) / "messages.sqlite")
            main.CHANNEL_DB.create_media_task({
                "task_id": "pending-1", "dedupe_key": "tv:1:1:1", "source_url": "https://pan.quark.cn/s/share",
                "tmdb_id": 1, "media_type": "tv", "title": "剧名", "season": 1, "episode": 1,
                "gopeed_req": '{"url":"https://file/1"}', "planned_name": "剧名 S01E01.mkv", "size": 1024,
                "status": "pending_download", "stage": "download",
            })
            try:
                with patch.object(main.services, "get_settings_data", AsyncMock(return_value={"max_downloads": 5})), \
                     patch.object(main.services, "submit_gopeed_resolved_file", AsyncMock()) as submit, \
                     patch.object(main.services.shutil, "disk_usage", return_value=type("Usage", (), {"free": 19 * 1024**3})()):
                    started = asyncio.run(main.start_pending_episode_downloads())
                self.assertEqual(started, 0)
                submit.assert_not_awaited()
                self.assertEqual(main.CHANNEL_DB.get_media_task("pending-1")["status"], "pending_download")
            finally:
                main.services.CHANNEL_DB = old_db


if __name__ == "__main__":
    unittest.main()

class TaskCenterApiTests(unittest.TestCase):
    def setUp(self):
        self.old = (main.ADMIN_PASSWORD, main.MOCK_DATA, main.CHANNEL_DB)
        main.services.ADMIN_PASSWORD = "task-center-test"
        main.services.MOCK_DATA = False
        self.temp = tempfile.TemporaryDirectory()
        from core.infra.sqlite_channel_repo import ChannelDatabase
        main.services.CHANNEL_DB = ChannelDatabase(Path(self.temp.name) / "tasks.sqlite")
        self.client = TestClient(main.app)
        self.assertEqual(self.client.post("/api/login", json={"username": main.ADMIN_USERNAME, "credential": main.ADMIN_PASSWORD}).status_code, 200)

    def tearDown(self):
        main.services.ADMIN_PASSWORD, main.services.MOCK_DATA, main.services.CHANNEL_DB = self.old
        self.temp.cleanup()

    def test_task_center_groups_active_tasks_and_hides_done(self):
        from unittest.mock import AsyncMock, patch
        rows = [
            {"id": "d1", "tmdb_id": 11, "media_type": "tv", "title": "旧标题", "status": "downloading", "_kind": "download", "_source":"视界", "season": 1, "episode": 2, "planned_name": "old.mkv"},
            {"id": "d2", "tmdb_id": 12, "media_type": "tv", "status": "pending_download", "_kind": "download", "_source":"视界", "planned_name": "wait.mkv"},
            {"id": "u1", "tmdb_id": 13, "media_type": "movie", "status": "uploading", "_kind": "upload", "_source":"视界", "planned_name": "upload.mkv"},
            {"id": "f1", "tmdb_id": 14, "media_type": "movie", "status": "failed", "_kind": "download", "_source":"视界", "error": "network"},
            {"id": "done", "tmdb_id": 15, "media_type": "movie", "status": "done", "_kind": "download", "_source":"视界"},
        ]
        async def metadata(item, image_base="https://image.tmdb.org/t/p"):
            return {"tmdb_id": item["tmdb_id"], "media_type": item["media_type"], "title": f"规范-{item['tmdb_id']}", "year": "2024", "poster_url": f"poster-{item['tmdb_id']}"}
        async def missing(media_type, media_id):
            return {"configured": True, "matched": True, "missing": [{"season": 1, "episode": 99}], "count": 1}
        with patch.object(main.services, "get_owned_task_center_items", AsyncMock(return_value=rows)), \
             patch.object(main.services, "get_task_center_media_metadata", metadata), \
             patch.object(main.services, "get_emby_missing_data", missing), \
             patch.object(main.services, "get_cd2_task_center_items", AsyncMock(return_value=[])):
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
            {"id": "plugin", "tmdb_id": 20, "media_type": "tv", "season": 1, "episode": 3, "status": "downloading", "_kind": "download", "_source":"视界", "planned_name": "show.mkv"},
            {"id": "owned", "task_id": "owned", "tmdb_id": 20, "media_type": "tv", "season": 1, "episode": 3, "status": "downloading", "_kind": "download", "_source":"视界", "planned_name": "show.mkv", "gopeed_task_id": "gopeed"},
        ] + [
            {"id": f"x{i}", "tmdb_id": 30 + i, "media_type": "movie", "status": "failed", "_kind": "download", "_source":"视界", "planned_name": f"x{i}.mkv"}
            for i in range(12)
        ]
        with patch.object(main.services, "get_owned_task_center_items", AsyncMock(return_value=rows)), \
             patch.object(main.services, "get_task_center_media_metadata", AsyncMock(return_value={})), \
             patch.object(main.services, "get_emby_missing_data", AsyncMock(return_value={"configured": False, "missing": []})), \
             patch.object(main.services, "get_cd2_task_center_items", AsyncMock(return_value=[])):
            page = self.client.get("/api/tasks?group=failed&page=2&page_size=100")
            download = self.client.get("/api/tasks?group=download&page=1&page_size=10")
        self.assertEqual(page.status_code, 200, page.text)
        self.assertEqual(page.json()["page_size"], 10)
        self.assertEqual(page.json()["total"], 12)
        self.assertEqual(len(page.json()["items"]), 2)
        self.assertEqual(download.json()["total"], 1)
        self.assertEqual(len(download.json()["items"]), 1)

    def test_task_center_folds_all_queued_episodes_into_one_group(self):
        from unittest.mock import AsyncMock, patch
        rows = [
            {"id": "run1", "tmdb_id": 40, "media_type": "tv", "title": "凡人修仙传", "status": "downloading", "_kind": "download", "_source": "视界", "season": 1, "episode": 101, "speed": 1000, "planned_name": "e101.mkv"},
        ] + [
            {"id": f"q{i}", "task_id": f"q{i}", "tmdb_id": 40, "media_type": "tv", "title": "凡人修仙传", "status": "pending_download", "_kind": "download", "_source": "视界", "season": 1, "episode": i, "size": 100, "planned_name": f"e{i}.mkv"}
            for i in range(102, 192)
        ]
        with patch.object(main.services, "get_owned_task_center_items", AsyncMock(return_value=rows)), \
             patch.object(main.services, "get_task_center_media_metadata", AsyncMock(return_value={})), \
             patch.object(main.services, "get_emby_missing_data", AsyncMock(return_value={"configured": False, "missing": []})), \
             patch.object(main.services, "get_cd2_task_center_items", AsyncMock(return_value=[])):
            page = self.client.get("/api/tasks?group=download&page=1&page_size=10")
        self.assertEqual(page.status_code, 200, page.text)
        data = page.json()
        self.assertEqual(data["total"], 91)
        self.assertEqual(data["pages"], 1)
        self.assertEqual(len(data["items"]), 2)
        self.assertEqual(data["items"][0]["id"], "run1")
        group = data["items"][1]
        self.assertEqual(group["_unit"], "group")
        self.assertEqual(group["count"], 90)
        self.assertEqual((group["episode_min"], group["episode_max"]), (102, 191))
        self.assertEqual(len(group["items"]), 90)
        self.assertEqual(data["summary"]["download_speed"], 1000)

    def test_task_center_joins_cd2_progress_to_owned_upload_episode(self):
        import asyncio
        from unittest.mock import AsyncMock, patch
        owned = {
            "id": "owned-upload", "task_id": "owned-upload", "tmdb_id": 314,
            "media_type": "tv", "title": "剧集", "season": 2, "episode": 7,
            "planned_name": "剧集 (2024) {tmdb-314} S02E07.mkv",
            "status": "uploading", "_kind": "upload", "_source": "视界", "downloaded": 100, "size": 100,
        }
        cd2 = {
            "id": "cd2-upload", "name": "剧集 (2024) {tmdb-314} S02E07.mkv",
            "planned_name": "剧集 (2024) {tmdb-314} S02E07.mkv",
            "status": "uploading", "transferred": 75, "total_size": 100,
            "_kind": "upload", "_source": "CD2",
        }
        with patch.object(main.services, "get_owned_task_center_items", AsyncMock(return_value=[owned])), \
             patch.object(main.services, "get_cd2_task_center_items", AsyncMock(return_value=[cd2])), \
             patch.object(main.services, "GOPEED_TOKEN", ""):
            items = asyncio.run(main.get_task_center_items())
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["tmdb_id"], 314)
        self.assertEqual(items[0]["season"], 2)
        self.assertEqual(items[0]["episode"], 7)
        self.assertEqual(items[0]["transferred"], 75)
        self.assertEqual(items[0]["downloaded"], 75)  # CD2 upload progress, not local copy 100
        self.assertEqual(items[0]["_source"], "CD2")

    def test_task_center_failed_task_yields_to_active_and_done_same_episode(self):
        import asyncio
        from unittest.mock import AsyncMock, patch
        base = {"tmdb_id": 254364, "media_type": "tv", "title": "隐瞒之事", "season": 1, "episode": 18, "_source": "视界"}
        failed = {**base, "id": "old-failed", "task_id": "old-failed", "status": "failed", "_kind": "upload"}
        downloading = {**base, "id": "new-download", "task_id": "new-download", "status": "downloading", "_kind": "download"}
        with patch.object(main.services, "get_owned_task_center_items", AsyncMock(return_value=[failed, downloading])), \
             patch.object(main.services, "get_cd2_task_center_items", AsyncMock(return_value=[])), \
             patch.object(main.services, "GOPEED_TOKEN", ""):
            items = asyncio.run(main.get_task_center_items())
        self.assertEqual([item["task_id"] for item in items], ["new-download"])
        done = {**base, "id": "done", "task_id": "done", "status": "done", "_kind": "upload"}
        with patch.object(main.services, "get_owned_task_center_items", AsyncMock(return_value=[failed, done])), \
             patch.object(main.services, "get_cd2_task_center_items", AsyncMock(return_value=[])), \
             patch.object(main.services, "GOPEED_TOKEN", ""):
            items = asyncio.run(main.get_task_center_items())
        self.assertEqual(items, [])

    def test_task_center_metadata_fills_poster_when_cached_title_has_none(self):
        import asyncio
        from unittest.mock import AsyncMock, patch
        item = {"tmdb_id": 123, "media_type": "tv", "title": "旧标题"}
        with patch.object(main.services, "canonical_match_for_existing", AsyncMock(return_value={"tmdb_id": 123, "media_type": "tv", "title": "规范标题", "year": "2024", "poster_url": ""})), \
             patch.object(main.services, "tmdb_request", AsyncMock(return_value=({"name": "规范标题", "first_air_date": "2024-01-01", "poster_path": "/poster.jpg"}, "https://image.tmdb.org/t/p"))):
            metadata = asyncio.run(main.get_task_center_media_metadata(item))
        self.assertEqual(metadata["poster_url"], "https://image.tmdb.org/t/p/w500/poster.jpg")

class Cd2UploadPipelineTests(unittest.TestCase):
    def test_media_filename_uses_ttd_tmdb_brace_format(self):
        import backend.main as main
        self.assertEqual(main.format_media_filename("云初令", "2026", 310818, 1, 24, ".mkv"), "云初令 (2026) {tmdb-310818} S01E24.mkv")

    def test_upload_copies_to_cloud_mount_without_calling_cd2_copy_api(self):
        import asyncio
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old = (main.CHANNEL_DB, main.DOWNLOADS_DIR, main.CD2_TOKEN_FILE)
            downloads = Path(folder) / "downloads"
            cloud = Path(folder) / "cloud" / "频道"
            downloads.mkdir()
            source = downloads / "云初令 (2026) {tmdb-310818} S01E24.mkv"
            source.write_bytes(b"episode")
            main.services.CHANNEL_DB = ChannelDatabase(Path(folder) / "tasks.sqlite")
            main.services.DOWNLOADS_DIR = downloads
            main.services.CD2_TOKEN_FILE = Path(folder) / "missing-cd2.token"
            main.CHANNEL_DB.create_media_task({
                "task_id": "upload-1", "dedupe_key": "upload-1", "source_url": "https://pan.quark.cn/s/x",
                "tmdb_id": 310818, "media_type": "tv", "title": "云初令", "year": "2026", "season": 1, "episode": 24,
                "planned_name": source.name, "download_path": str(source), "size": source.stat().st_size,
                "status": "pending_upload", "stage": "upload",
            })
            try:
                with patch.object(main.services, "get_settings_data", AsyncMock(return_value={"cd2_upload_dir": str(cloud)})), \
                     patch.object(main.services.cd2_client, "copy_local_file", side_effect=AssertionError("CopyFile must not run")):
                    asyncio.run(main.copy_media_task_to_cd2("upload-1", source))
                row = main.CHANNEL_DB.get_media_task("upload-1")
                self.assertEqual(row["status"], "uploading")
                self.assertEqual(row["stage"], "cd2_copy")
                self.assertTrue(source.exists(), "local source is kept until remote upload completion is confirmed")
                self.assertEqual((cloud / source.name).read_bytes(), b"episode")
            finally:
                main.services.CHANNEL_DB, main.services.DOWNLOADS_DIR, main.services.CD2_TOKEN_FILE = old

    def test_remote_115_upload_status_strips_temporary_marker(self):
        import backend.main as main
        self.assertEqual(main.normalize_115_upload_state({"n": "episode.mkv**..uploading", "ico": "uploading"}), ("episode.mkv", "uploading"))
        self.assertEqual(main.normalize_115_upload_state({"n": "episode.mkv", "ico": "mkv"}), ("episode.mkv", "done"))

    def test_cd2_finish_error_and_fatal_error_status_mapping(self):
        from core.infra import cd2 as cd2_client
        from core.infra.cd2_proto import clouddrive_pb2
        cases = {
            "Finish": "done",
            "Error": "failed",
            "FatalError": "failed",
        }
        for enum_name, expected in cases.items():
            task = clouddrive_pb2.UploadFileInfo(statusEnum=clouddrive_pb2.UploadFileInfo.Status.Value(enum_name), key=f"/{enum_name}.mkv")
            self.assertEqual(cd2_client._task_status(task), expected)

    def test_cd2_upload_speed_from_transferred_delta_and_global(self):
        from core.infra import cd2 as cd2_client
        cd2_client._speed_samples.clear()
        first = [{"id": "a", "status": "uploading", "transferred": 1000},
                 {"id": "b", "status": "uploading", "transferred": 0},
                 {"id": "c", "status": "pending_upload", "transferred": 0}]
        cd2_client._apply_upload_speeds(first, 4000.0, now=100.0)
        self.assertEqual(first[0]["speed"], 2000.0)  # seeded: global / uploading
        self.assertEqual(first[2]["speed"], 0.0)
        self.assertEqual(cd2_client.last_global_speed(), 4000.0)
        second = [{"id": "a", "status": "uploading", "transferred": 5000},
                  {"id": "b", "status": "uploading", "transferred": 2000}]
        cd2_client._apply_upload_speeds(second, 3000.0, now=102.0)
        self.assertEqual(second[0]["speed"], 2000.0)  # 0.5*2000 + 0.5*(4000/2)
        self.assertEqual(second[1]["speed"], 1500.0)  # 0.5*2000 + 0.5*(2000/2)
        self.assertEqual(cd2_client.last_global_speed(), 3000.0)
        cd2_client._speed_samples.clear()

    def test_cd2_stage_is_done_only_after_115_file_stops_uploading(self):
        import asyncio
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db = main.CHANNEL_DB
            main.services.CHANNEL_DB = ChannelDatabase(Path(folder) / "tasks.sqlite")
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
                    with patch.object(main.services, "get_115_upload_states", AsyncMock(return_value=states)):
                        await main._owned_upload_step(main.CHANNEL_DB.get_media_task("upload-2"), asyncio.Semaphore(1), {}, states)
                    return main.CHANNEL_DB.get_media_task("upload-2")
                waiting = asyncio.run(progress({"episode.mkv": "uploading"}))
                self.assertEqual(waiting["status"], "uploading")
                self.assertTrue(source.exists())
                completed = asyncio.run(progress({"episode.mkv": "done"}))
                self.assertEqual(completed["status"], "done")
                self.assertFalse(source.exists())
            finally:
                main.services.CHANNEL_DB = old_db

    def test_reset_upload_for_redownload_clears_old_gopeed_state(self):
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        with tempfile.TemporaryDirectory() as folder:
            old_db = main.CHANNEL_DB
            main.services.CHANNEL_DB = ChannelDatabase(Path(folder) / "tasks.sqlite")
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
                main.services.CHANNEL_DB = old_db

    def test_pending_download_does_not_start_below_20gb_reserve(self):
        import asyncio
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db = main.CHANNEL_DB
            main.services.CHANNEL_DB = ChannelDatabase(Path(folder) / "tasks.sqlite")
            main.CHANNEL_DB.create_media_task({
                "task_id": "pending-1", "dedupe_key": "pending-1", "source_url": "https://pan.quark.cn/s/x",
                "tmdb_id": 8, "media_type": "tv", "title": "剧集", "season": 1, "episode": 1,
                "planned_name": "剧集.mkv", "gopeed_req": '{"url":"https://file"}', "size": 1024,
                "status": "pending_download", "stage": "download",
            })
            try:
                with patch.object(main.services, "get_settings_data", AsyncMock(return_value={"max_downloads": 5})), \
                     patch.object(main.services, "submit_gopeed_resolved_file", AsyncMock()) as submit, \
                     patch.object(main.services.shutil, "disk_usage", return_value=type("Usage", (), {"free": 19 * 1024**3})()):
                    started = asyncio.run(main.start_pending_episode_downloads())
                self.assertEqual(started, 0)
                submit.assert_not_awaited()
                self.assertEqual(main.CHANNEL_DB.get_media_task("pending-1")["status"], "pending_download")
            finally:
                main.services.CHANNEL_DB = old_db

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
            with patch.object(main.services, "DOWNLOADS_DIR", downloads), \
                 patch.object(main.services.os, "replace", side_effect=OSError(131, "State not recoverable")):
                asyncio.run(main._copy_file_to_shared_cloud(source, str(cloud)))
            self.assertTrue(source.exists())
            self.assertEqual((cloud / source.name).read_bytes(), b"cloudfs")

    def test_episode_parser_does_not_treat_calendar_year_as_episode_number(self):
        import backend.main as main
        self.assertEqual(main.parse_media_episode("现在就出发 (2026) S04E2026.mkv"), (4, 20))
        self.assertEqual(main.parse_media_episode("节目 S04E2026.mkv"), (0, 0))
        self.assertEqual(main.parse_resolved_episode_file({"name": "S04E2026.mkv", "path": "现在就出发 (2026)"}), (4, 20))

class TransferPolicyTests(unittest.TestCase):
    def test_auto_transfer_only_recognizes_subscribed_tmdb_id(self):
        import asyncio
        import backend.main as main
        from unittest.mock import patch
        with patch.object(main.services, "subscribed_tmdb_ids", return_value={310818}):
            subscribed = asyncio.run(main.transfer_policy_gate(source="auto", title="随便什么标题", tmdb_id=310818, media_type="tv"))
            unsubscribed = asyncio.run(main.transfer_policy_gate(source="auto", title="云初令", tmdb_id=999999, media_type="tv"))
            unmatched = asyncio.run(main.transfer_policy_gate(source="auto", title="云初令", tmdb_id=0, media_type="tv"))
            manual = asyncio.run(main.transfer_policy_gate(source="manual", title="某剧（24集）", tmdb_id=0, media_type="tv"))
        self.assertTrue(subscribed[0])
        self.assertFalse(unsubscribed[0])
        self.assertFalse(unmatched[0])
        self.assertTrue(manual[0])

    def test_episode_number_parser_uses_single_episode_after_sxxe_and_ignores_year(self):
        import backend.main as main
        self.assertEqual(main.parse_media_episode("现在就出发 (2026) S04E2026"), (4, 20))
        self.assertEqual(main.parse_media_episode("现在就出发 (2023) 2026-12-20 更新"), (0, 0))
        self.assertEqual(main.parse_resolved_episode_file({"name":"017.mkv"}), (1, 17))
        self.assertEqual(main.parse_resolved_episode_file({"name":"第18集.mkv"}), (1, 18))

    def test_emby_unavailable_blocks_transfer_safely(self):
        import asyncio
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from fastapi import HTTPException
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old = main.CHANNEL_DB
            main.services.CHANNEL_DB = ChannelDatabase(Path(folder) / "tasks.sqlite")
            try:
                files = [{"name":"001.mkv","size":10,"req":{"url":"https://file/1"}}]
                with patch.object(main.services, "resolve_gopeed_quark_share", AsyncMock(return_value=("rid",files))) as resolve, \
                     patch.object(main.services, "get_emby_missing_data", AsyncMock(return_value={"configured":False,"missing":[]})), \
                     patch.object(main.services, "get_queues_data", AsyncMock(return_value={"download":[{"tmdb_id":77,"season":1,"episode":1,"status":"done"}],"upload":[]})):
                    with self.assertRaises(HTTPException) as error:
                        asyncio.run(main.create_media_transfer_task(source_url="https://pan.quark.cn/s/share",title="剧集",tmdb_id=77,media_type="tv",year="2024",source="telegram"))
                self.assertEqual(error.exception.status_code, 503)
                resolve.assert_not_awaited()
                self.assertEqual(len(main.CHANNEL_DB.list_media_tasks()), 0)
            finally:
                main.services.CHANNEL_DB = old

    def test_emby_missing_allows_redownload_even_when_owned_task_was_done(self):
        import asyncio
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db = main.CHANNEL_DB
            main.services.CHANNEL_DB = ChannelDatabase(Path(folder) / "tasks.sqlite")
            main.CHANNEL_DB.create_media_task({"task_id":"old","dedupe_key":"tmdb:77:s1:e1","source_url":"https://old","tmdb_id":77,"media_type":"tv","title":"剧集","season":1,"episode":1,"status":"done","stage":"done","planned_name":"old.mkv"})
            files=[{"name":"S01E01.mkv","size":10,"req":{"url":"https://file/new"}}]
            try:
                with patch.object(main.services,"resolve_gopeed_quark_share",AsyncMock(return_value=("rid",files))), \
                     patch.object(main.services,"get_emby_missing_data",AsyncMock(return_value={"configured":True,"matched":True,"missing":[{"season":1,"episode":1}]})), \
                     patch.object(main.services,"get_settings_data",AsyncMock(return_value={"max_downloads":1})), \
                     patch.object(main.services,"EPISODE_COMPARE_WINDOW_SECONDS",0), \
                     patch.object(main.services,"submit_gopeed_resolved_file",AsyncMock(return_value="fresh")) as submit, \
                     patch.object(main.services.shutil,"disk_usage",return_value=type("Usage",(),{"free":100*1024**3})()):
                    result=asyncio.run(main.create_media_transfer_task(source_url="https://pan.quark.cn/s/new",title="剧集",tmdb_id=77,media_type="tv",year="2024",source="telegram"))
                self.assertEqual(result["created_count"],1)
                submit.assert_awaited_once()
            finally:
                main.services.CHANNEL_DB =old_db

    def test_episode_candidate_compare_waits_five_minutes_and_keeps_largest(self):
        import asyncio
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db=main.CHANNEL_DB
            main.services.CHANNEL_DB =ChannelDatabase(Path(folder)/"tasks.sqlite")
            files=[{"name":"S01E02-small.mkv","size":100,"req":{"url":"https://file/small"}}, {"name":"S01E02-large.mkv","size":200,"req":{"url":"https://file/large"}}]
            submitted=[]
            async def submit(req,name,download_path=None): submitted.append((req,name)); return "large-task"
            try:
                with patch.object(main.services,"get_emby_missing_data",AsyncMock(return_value={"configured":True,"matched":True,"missing":[{"season":1,"episode":2}]})), \
                     patch.object(main.services,"get_settings_data",AsyncMock(return_value={"max_downloads":1})), \
                     patch.object(main.services,"submit_gopeed_resolved_file",submit), \
                     patch.object(main.services.shutil,"disk_usage",return_value=type("Usage",(),{"free":100*1024**3})()):
                    result=asyncio.run(main.enqueue_episode_share(source_url="https://pan.quark.cn/s/share",title="剧集",tmdb_id=77,year="2024",channel_id="",message_id=None,source="auto",resolved_files=files))
                    before=main.CHANNEL_DB.list_media_tasks()[0]
                    self.assertEqual(before["stage"],"compare")
                    self.assertEqual(before["size"],200)
                    self.assertEqual(submitted,[])
                    main.CHANNEL_DB.update_media_task(before["task_id"],created_at="2020-01-01T00:00:00+00:00") if False else None
                    # Advancing the queue helper clock makes the same persisted candidate eligible.
                    with patch.object(main.services,"time") as clock:
                        clock.time.return_value=9999999999
                        asyncio.run(main.start_pending_episode_downloads())
                self.assertEqual(result["created_count"],1)
                self.assertEqual(len(submitted),1)
                self.assertEqual(submitted[0][0],{"url":"https://file/large"})
            finally:
                main.services.CHANNEL_DB =old_db

    def test_episode_beyond_tmdb_count_still_transfers(self):
        # 信号事故：TMDB 集数滞后，S02E08 不在缺集集也不在库里，不能跳过；
        # 已在库的 S02E07 才跳过。
        import asyncio
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db=main.CHANNEL_DB
            main.services.CHANNEL_DB =ChannelDatabase(Path(folder)/"tasks.sqlite")
            files=[{"name":"S02E07.mkv","size":100,"req":{"url":"https://file/7"}},
                   {"name":"S02E08.mkv","size":100,"req":{"url":"https://file/8"}}]
            try:
                with patch.object(main.services,"get_emby_missing_data",AsyncMock(return_value={
                        "configured":True,"matched":True,"missing":[],
                        "present":[{"season":2,"episode":e} for e in range(1,8)]})), \
                     patch.object(main.services,"get_settings_data",AsyncMock(return_value={"max_downloads":5})), \
                     patch.object(main.services,"submit_gopeed_resolved_file",AsyncMock(return_value="gopeed-8")), \
                     patch.object(main.services.shutil,"disk_usage",return_value=type("Usage",(),{"free":100*1024**3})()):
                    result=asyncio.run(main.enqueue_episode_share(source_url="https://pan.quark.cn/s/share",title="信号",tmdb_id=64840,year="2016",channel_id="-1",message_id=1,source="auto",resolved_files=files,emby_present={(2,e) for e in range(1,8)}))
                self.assertEqual(result["created_episodes"],[{"season":2,"episode":8}])
                self.assertEqual(result["skipped_episodes"],[{"season":2,"episode":7}])
            finally:
                main.services.CHANNEL_DB =old_db

    def test_zip_files_are_filtered_out(self):
        import asyncio
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db=main.CHANNEL_DB
            main.services.CHANNEL_DB =ChannelDatabase(Path(folder)/"tasks.sqlite")
            files=[{"name":"S01E01.zip","size":100,"req":{"url":"https://file/zip"}},
                   {"name":"S01E02.mkv","size":100,"req":{"url":"https://file/2"}}]
            try:
                with patch.object(main.services,"get_emby_missing_data",AsyncMock(return_value={
                        "configured":True,"matched":True,
                        "missing":[{"season":1,"episode":1},{"season":1,"episode":2}],
                        "present":[]})), \
                     patch.object(main.services,"get_settings_data",AsyncMock(return_value={"max_downloads":5})), \
                     patch.object(main.services,"submit_gopeed_resolved_file",AsyncMock(return_value="gopeed-2")), \
                     patch.object(main.services.shutil,"disk_usage",return_value=type("Usage",(),{"free":100*1024**3})()):
                    result=asyncio.run(main.enqueue_episode_share(source_url="https://pan.quark.cn/s/share",title="剧集",tmdb_id=77,year="2024",channel_id="-1",message_id=1,source="auto",resolved_files=files,emby_present=set()))
                self.assertEqual(result["created_episodes"],[{"season":1,"episode":2}])
            finally:
                main.services.CHANNEL_DB =old_db

    def test_manual_transfer_skips_compare_window_and_starts_now(self):
        import asyncio
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db=main.CHANNEL_DB
            main.services.CHANNEL_DB =ChannelDatabase(Path(folder)/"tasks.sqlite")
            files=[{"name":"S01E01.mkv","size":100,"req":{"url":"https://file/1"}}]
            try:
                with patch.object(main.services,"get_emby_missing_data",AsyncMock(return_value={"configured":True,"matched":True,"missing":[{"season":1,"episode":1}],"transferable_missing":[{"season":1,"episode":1}]})), \
                     patch.object(main.services,"get_settings_data",AsyncMock(return_value={"max_downloads":5})), \
                     patch.object(main.services,"submit_gopeed_resolved_file",AsyncMock(return_value="gopeed-1")) as submit, \
                     patch.object(main.services.shutil,"disk_usage",return_value=type("Usage",(),{"free":100*1024**3})()):
                    result=asyncio.run(main.enqueue_episode_share(source_url="https://pan.quark.cn/s/share",title="剧集",tmdb_id=77,year="2024",channel_id="-1",message_id=1,source="telegram",resolved_files=files))
                self.assertEqual(result["created_count"],1)
                submit.assert_awaited_once()
                row=main.CHANNEL_DB.list_media_tasks()[0]
                self.assertEqual((row["status"],row["stage"],row["gopeed_task_id"]),("downloading","download","gopeed-1"))
            finally:
                main.services.CHANNEL_DB =old_db

    def test_upload_organised_away_finishes_via_emby_presence(self):
        import asyncio
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db=main.CHANNEL_DB
            main.services.CHANNEL_DB =ChannelDatabase(Path(folder)/"tasks.sqlite")
            source=Path(folder)/"episode.mkv"; source.write_bytes(b"ready")
            main.CHANNEL_DB.create_media_task({
                "task_id":"upload-3","dedupe_key":"upload-3","source_url":"https://pan.quark.cn/s/x",
                "tmdb_id":106449,"media_type":"tv","title":"凡人修仙传","season":1,"episode":199,
                "planned_name":"episode.mkv","download_path":str(source),"size":source.stat().st_size,
                "status":"uploading","stage":"cd2_copy","error":"等待 115 云端上传完成",
            })
            try:
                emby={"configured":True,"matched":True,"missing":[],"transferable_missing":[]}
                with patch.object(main.services,"get_emby_missing_data",AsyncMock(return_value=emby)):
                    row=main.CHANNEL_DB.get_media_task("upload-3"); row["updated_at"]="2020-01-01T00:00:00+00:00"
                    asyncio.run(main._owned_upload_step(row,asyncio.Semaphore(1),{},{},True))
                row=main.CHANNEL_DB.get_media_task("upload-3")
                self.assertEqual((row["status"],row["stage"]),("done","done"))
                self.assertFalse(source.exists())
            finally:
                main.services.CHANNEL_DB =old_db

    def test_copy_blocked_duplicate_finishes_immediately_via_emby(self):
        import asyncio
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db=main.CHANNEL_DB
            main.services.CHANNEL_DB =ChannelDatabase(Path(folder)/"tasks.sqlite")
            source=Path(folder)/"episode.mkv"; source.write_bytes(b"ready")
            main.CHANNEL_DB.create_media_task({
                "task_id":"dup-1","dedupe_key":"tmdb:254364:s1:e14","source_url":"https://pan.quark.cn/s/x",
                "tmdb_id":254364,"media_type":"tv","title":"隐瞒之事","season":1,"episode":14,
                "planned_name":"episode.mkv","download_path":str(source),"size":source.stat().st_size,
                "status":"pending_upload","stage":"cd2_copy",
                "error":"挂载写入结果待对账（FileExistsError），保留本地文件，禁止自动覆盖",
            })
            try:
                emby={"configured":True,"matched":True,"missing":[],"transferable_missing":[]}
                with patch.object(main.services,"get_emby_missing_data",AsyncMock(return_value=emby)):
                    row=main.CHANNEL_DB.get_media_task("dup-1")
                    asyncio.run(main._owned_upload_step(row,asyncio.Semaphore(1),{},{},True))
                row=main.CHANNEL_DB.get_media_task("dup-1")
                self.assertEqual((row["status"],row["stage"]),("done","done"))
                self.assertFalse(source.exists())
            finally:
                main.services.CHANNEL_DB =old_db

    def test_auto_transfer_skips_recently_done_episode(self):
        import asyncio
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db=main.CHANNEL_DB
            main.services.CHANNEL_DB =ChannelDatabase(Path(folder)/"tasks.sqlite")
            main.CHANNEL_DB.create_media_task({"task_id":"old","dedupe_key":"tmdb:77:s1:e1","source_url":"https://old","tmdb_id":77,"media_type":"tv","title":"剧集","season":1,"episode":1,"status":"done","stage":"done","planned_name":"old.mkv"})
            files=[{"name":"S01E01.mkv","size":10,"req":{"url":"https://file/new"}}]
            try:
                with patch.object(main.services,"get_emby_missing_data",AsyncMock(return_value={"configured":True,"matched":True,"missing":[{"season":1,"episode":1}]})), \
                     patch.object(main.services,"submit_gopeed_resolved_file",AsyncMock(return_value="fresh")) as submit:
                    result=asyncio.run(main.enqueue_episode_share(source_url="https://pan.quark.cn/s/new",title="剧集",tmdb_id=77,year="2024",channel_id="-1",message_id=2,source="auto",resolved_files=files))
                self.assertEqual(result["created_count"],0)
                submit.assert_not_awaited()
            finally:
                main.services.CHANNEL_DB =old_db

    def test_auto_scan_newest_first_and_marked_rows_not_rescanned(self):
        # 回归：旧消息跳过后不建任务，正序扫描会每轮卡在同一批旧消息，
        # 新集永远排不到（2026-12-25 新聊斋 E26 未自动转存）。
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from datetime import datetime, timedelta, timezone
        with tempfile.TemporaryDirectory() as folder:
            db=ChannelDatabase(Path(folder)/"ch.sqlite")
            now=datetime.now(timezone.utc)
            for i in range(5):
                db.upsert_message("c1",{"id":i+1,
                    "date":(now-timedelta(days=5-i)).isoformat(),"text":"t",
                    "link":"https://pan.quark.cn/s/x","link_type":"quark",
                    "title":"剧集","matched_title":"剧集","tmdb_id":77,"media_type":"tv"})
            rows=db.list_recent_subscribed_unprocessed([77],7,3)
            self.assertEqual([r["message_id"] for r in rows],[5,4,3])
            db.mark_auto_processed("c1",5)
            rows=db.list_recent_subscribed_unprocessed([77],7,3)
            self.assertEqual([r["message_id"] for r in rows],[4,3,2])

    def test_auto_scan_retries_failed_episode_after_ten_minutes_using_iso_timestamp(self):
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from datetime import datetime, timedelta, timezone
        with tempfile.TemporaryDirectory() as folder:
            db=ChannelDatabase(Path(folder)/"ch.sqlite")
            now=datetime.now(timezone.utc)
            db.upsert_message("c1", {"id": 1, "date": now.isoformat(), "text": "t",
                "link": "https://pan.quark.cn/s/x", "link_type": "quark", "title": "剧集",
                "matched_title": "剧集", "tmdb_id": 77, "media_type": "tv"})
            base={"source":"auto", "source_url":"https://pan.quark.cn/s/x", "channel_id":"c1", "message_id":1,
                "tmdb_id":77, "media_type":"tv", "title":"剧集", "status":"failed", "stage":"download"}
            db.create_media_task({**base, "task_id":"failed-e2-1", "dedupe_key":"episode-2-attempt-1", "season":1, "episode":2})
            recent_iso=(now-timedelta(minutes=9)).isoformat()
            with db.connect() as conn:
                conn.execute("UPDATE media_transfer_tasks SET updated_at=? WHERE task_id='failed-e2-1'", (recent_iso,))
            self.assertEqual(db.list_recent_subscribed_unprocessed([77],7,3), [])
            old_iso=(now-timedelta(minutes=11)).isoformat()
            with db.connect() as conn:
                conn.execute("UPDATE media_transfer_tasks SET updated_at=? WHERE task_id='failed-e2-1'", (old_iso,))
            self.assertEqual([r["message_id"] for r in db.list_recent_subscribed_unprocessed([77],7,3)], [1])

            # A successful episode in the same message must not hide the failed episode.
            db.create_media_task({**base, "task_id":"done-e1", "dedupe_key":"episode-1-done", "season":1,
                "episode":1, "status":"done", "stage":"done"})
            self.assertEqual([r["message_id"] for r in db.list_recent_subscribed_unprocessed([77],7,3)], [1])

            # The retry ceiling is also episode-scoped. Three failures for E2
            # prevent another attempt even though E1 has a successful task.
            for attempt in (2, 3):
                db.create_media_task({**base, "task_id":f"failed-e2-{attempt}", "dedupe_key":f"episode-2-attempt-{attempt}",
                    "season":1, "episode":2})
                with db.connect() as conn:
                    conn.execute("UPDATE media_transfer_tasks SET updated_at=? WHERE task_id=?", (old_iso, f"failed-e2-{attempt}"))
            self.assertEqual(db.list_recent_subscribed_unprocessed([77],7,3), [])



class TaskActionApiTests(unittest.TestCase):
    def setUp(self):
        self.old = (main.ADMIN_PASSWORD, main.MOCK_DATA)
        main.services.ADMIN_PASSWORD = "task-action-test"
        main.services.MOCK_DATA = False
        self.client = TestClient(main.app)
        self.assertEqual(self.client.post("/api/login", json={"username": main.ADMIN_USERNAME, "credential": main.ADMIN_PASSWORD}).status_code, 200)

    def tearDown(self):
        main.services.ADMIN_PASSWORD, main.services.MOCK_DATA = self.old

    def test_failed_status_wins_over_upload_kind_during_task_grouping(self):
        import backend.main as main
        failed = {"id": "task-1", "tmdb_id": 10, "season": 1, "episode": 2, "status": "failed", "_kind": "upload"}
        self.assertEqual(main.task_center_group(failed), "failed")

    def test_task_actions_map_to_gopeed_control_routes(self):
        import backend.main as main
        from unittest.mock import AsyncMock, patch
        calls=[]
        async def fake(method,path,payload=None,timeout=120):
            calls.append((method,path,payload))
            if method == "GET": return [{"id":"one","status":"running","name":"one.mkv"}]
            return {"ok":True}
        with patch.object(main.services,"gopeed_request",fake):
            pause=self.client.post("/api/task-actions",json={"action":"pause","ids":["one"]})
            resume=self.client.post("/api/task-actions",json={"action":"continue","ids":["one"]})
            delete=self.client.post("/api/task-actions",json={"action":"delete","ids":["one"],"confirmed":True})
        self.assertEqual([pause.status_code,resume.status_code,delete.status_code],[200,200,200])
        self.assertEqual([item for item in calls if item[0] != "GET"],[
            ("PUT","/api/v1/tasks/one/pause",None),
            ("PUT","/api/v1/tasks/one/continue",None),
            ("DELETE","/api/v1/tasks/one?force=false",None),
        ])

    def test_task_delete_requires_confirmation(self):
        import backend.main as main
        from unittest.mock import AsyncMock, patch
        with patch.object(main.services,"gopeed_request",AsyncMock()) as request:
            response=self.client.post("/api/task-actions",json={"action":"delete","ids":["one"],"confirmed":False})
        self.assertEqual(response.status_code,400)
        request.assert_not_awaited()

    def test_gopeed_failed_status_wins_over_queued_queue_copy(self):
        import asyncio
        import backend.main as main
        from unittest.mock import AsyncMock, patch
        queued = {"id":"owned","task_id":"owned","gopeed_task_id":"g1","tmdb_id":0,"name":"episode.mkv","planned_name":"episode.mkv","status":"pending_download","_kind":"download","_source":"视界"}
        gopeed = {"id":"g1","name":"episode.mkv","status":"error","errorMessage":"source expired"}
        with patch.object(main.services,"GOPEED_TOKEN","token"), \
             patch.object(main.services,"get_owned_task_center_items",AsyncMock(return_value=[queued])), \
             patch.object(main.services,"gopeed_request",AsyncMock(return_value=[gopeed])), \
             patch.object(main.services,"get_cd2_task_center_items",AsyncMock(return_value=[])):
            rows=asyncio.run(main.get_task_center_items())
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["status"],"failed")
        self.assertEqual(rows[0]["error"],"source expired")

class HorizonSettingsOwnershipTests(unittest.TestCase):
    def setUp(self):
        self.old=(main.ADMIN_PASSWORD,main.MOCK_DATA,main.PHASE1_STATE_FILE,main.CHANNEL_DB)
        main.services.ADMIN_PASSWORD ="local-settings-test"
        main.services.MOCK_DATA =False
        self.temp=tempfile.TemporaryDirectory()
        main.services.PHASE1_STATE_FILE =Path(self.temp.name)/"state.json"
        from core.infra.sqlite_channel_repo import ChannelDatabase
        main.services.CHANNEL_DB =ChannelDatabase(Path(self.temp.name)/"tasks.sqlite")
        main.write_phase1_state({"settings_migrated_from_ttd":True,"settings":{"monitor_channels":"c1","max_downloads":3,"subscription_whitelist":"云初令"},"subscriptions":[{"title":"云初令","tmdb_id":310818,"media_type":"tv"}],"subscriptions_migrated_v2":True})
        self.client=TestClient(main.app)
        self.assertEqual(self.client.post("/api/login",json={"username": main.ADMIN_USERNAME, "credential": main.ADMIN_PASSWORD}).status_code,200)

    def tearDown(self):
        main.services.ADMIN_PASSWORD,main.services.MOCK_DATA,main.services.PHASE1_STATE_FILE,main.services.CHANNEL_DB =self.old
        self.temp.cleanup()

    def test_settings_and_subscriptions_do_not_depend_on_ttd_plugin(self):
        from unittest.mock import patch
        settings=self.client.get("/api/settings")
        saved=self.client.put("/api/settings",json={"max_downloads":4,"monitor_channels":"c1\nc2","subscription_whitelist":"云初令"})
        subscriptions=self.client.get("/api/subscriptions")
        self.assertEqual(settings.status_code,200,settings.text)
        self.assertEqual(settings.json()["max_downloads"],3)
        self.assertEqual(saved.status_code,200,saved.text)
        self.assertEqual(saved.json()["max_downloads"],4)
        self.assertEqual(self.client.get("/api/settings").json()["monitor_channels"],"c1\nc2")
        self.assertEqual(subscriptions.json()["items"][0]["tmdb_id"],310818)

    def test_remote_upload_completion_cleans_gopeed_task_before_local_file(self):
        import asyncio
        import backend.main as main
        from core.infra.sqlite_channel_repo import ChannelDatabase
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old=(main.CHANNEL_DB,main.DOWNLOADS_DIR)
            downloads=Path(folder)/"downloads"; downloads.mkdir()
            source=downloads/"episode.mkv"; source.write_bytes(b"uploaded")
            main.services.DOWNLOADS_DIR =downloads
            main.services.CHANNEL_DB =ChannelDatabase(Path(folder)/"tasks.sqlite")
            main.CHANNEL_DB.create_media_task({"task_id":"done-1","dedupe_key":"done-1","source_url":"https://share","tmdb_id":1,"media_type":"tv","title":"剧","season":1,"episode":1,"planned_name":source.name,"download_path":str(source),"gopeed_task_id":"gopeed-1","size":8,"status":"uploading","stage":"cd2_copy"})
            calls=[]
            async def gopeed(method,path,payload=None,timeout=120):
                calls.append((method,path))
                if method=="GET": return []
                return {}
            try:
                with patch.object(main.services,"gopeed_request",gopeed):
                    asyncio.run(main._finish_owned_upload("done-1",source,8))
                row=main.CHANNEL_DB.get_media_task("done-1")
                self.assertEqual(row["status"],"done")
                self.assertFalse(source.exists())
                self.assertEqual(calls,[ ("GET","/api/v1/tasks") ])
            finally:
                main.services.CHANNEL_DB,main.services.DOWNLOADS_DIR =old

class EmbyAliasAndAiSettingsTests(unittest.TestCase):
    def setUp(self):
        self.old = (main.ADMIN_PASSWORD, main.MOCK_DATA, main.PHASE1_STATE_FILE)
        main.services.ADMIN_PASSWORD = "test-admin"
        main.services.MOCK_DATA = False
        self.temp = tempfile.TemporaryDirectory()
        main.services.PHASE1_STATE_FILE = Path(self.temp.name) / "phase.json"
        self.client = TestClient(main.app)
        self.assertEqual(self.client.post("/api/login", json={"username": main.ADMIN_USERNAME, "credential": main.ADMIN_PASSWORD}).status_code, 200)

    def tearDown(self):
        main.services.ADMIN_PASSWORD, main.services.MOCK_DATA, main.services.PHASE1_STATE_FILE = self.old
        self.temp.cleanup()

    def test_emby_aliases_support_ttd_and_organize_strm_env_names(self):
        self.assertEqual(main.emby_settings_from_env({
            "EMBY_HOST": "http://emby:8096/", "EMBY_API_KEY": "secret", "EMBY_USER_ID": "user-1",
        }), ("http://emby:8096", "secret", "user-1"))
        parsed_ttd_env = main.parse_user_env(
            "EMBY_HOST='http://ttd-emby:8096/'\nEMBY_API_KEY=ttd-secret\nEMBY_USER_ID=ttd-user\n"
        )
        self.assertEqual(main.emby_settings_from_env(parsed_ttd_env),
                         ("http://ttd-emby:8096", "ttd-secret", "ttd-user"))
        self.assertEqual(main.emby_settings_from_env({
            **parsed_ttd_env, "ENV_EMBY_BASE_URL": "http://stale-emby:8096", "ENV_EMBY_API_KEY": "stale-key",
        }), ("http://ttd-emby:8096", "ttd-secret", "ttd-user"))
        self.assertEqual(main.emby_settings_from_env({
            "ENV_115_ORGANIZE_STRM_EMBY_HOST": "http://legacy:8096",
            "ENV_115_ORGANIZE_STRM_EMBY_API_KEY": "legacy-key",
            "ENV_115_ORGANIZE_STRM_EMBY_USER_ID": "legacy-user",
        }), ("http://legacy:8096", "legacy-key", "legacy-user"))

    def test_emby_missing_uses_container_environment_credentials(self):
        calls = []
        transport = httpx.MockTransport(lambda request: self._emby_mock_response(request, calls))
        real_async_client = httpx.AsyncClient

        def client_factory(*args, **kwargs):
            return real_async_client(*args, transport=transport, **kwargs)

        async def fake_read_user_env():
            return {"ENV_TMDB_API_KEY": "tmdb-key"}

        async def fake_tmdb_request(path, params=None):
            self.assertEqual(path, "tv/42")
            return ({"seasons": [{"season_number": 1, "episode_count": 3}]}, "")

        with patch.dict("os.environ", {"EMBY_HOST": "http://embyserver:8096", "EMBY_API_KEY": "emby-key"}), \
             patch.object(main.services, "read_horizon_env", fake_read_user_env), \
             patch.object(main.services, "tmdb_request", fake_tmdb_request), \
             patch.object(main.services.httpx, "AsyncClient", side_effect=client_factory):
            result = asyncio.run(main.get_emby_missing_data("tv", 42))

        self.assertTrue(result["configured"])
        self.assertTrue(result["matched"])
        self.assertEqual(result["missing"], [{"season": 1, "episode": 3}])
        self.assertTrue(calls[0]["url"].startswith("http://embyserver:8096/Items?"))
        self.assertEqual(calls[0]["token"], "emby-key")
        self.assertTrue(calls[1]["url"].startswith("http://embyserver:8096/Shows/series-42/Episodes?"))

    @staticmethod
    def _emby_mock_response(request, calls):
        calls.append({"url": str(request.url), "token": request.headers.get("x-emby-token")})
        if request.url.path == "/Items":
            return httpx.Response(200, json={"Items": [{"Id": "series-42", "ProviderIds": {"Tmdb": "42"}}]})
        return httpx.Response(200, json={"Items": [
            {"ParentIndexNumber": 1, "IndexNumber": 1},
            {"ParentIndexNumber": 1, "IndexNumber": 2},
        ]})

    def test_channel_title_cleanup_removes_variety_episode_date_and_subtitle(self):
        cases = {
            "喜人奇妙夜 第20241025期 笑点大赏": "喜人奇妙夜",
            "现在就出发 20240601": "现在就出发",
            "宇宙闪烁请注意 第12期：主题夜": "宇宙闪烁请注意",
            "音乐缘计划 2025-01-02 第3期": "音乐缘计划",
            "日落时分说爱你 EP08": "日落时分说爱你",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(main.clean_channel_title(raw), expected)

    def test_ai_settings_key_is_saved_but_never_returned(self):
        with tempfile.TemporaryDirectory() as folder:
            old = main.PHASE1_STATE_FILE
            main.services.PHASE1_STATE_FILE = Path(folder) / "phase.json"
            main.write_phase1_state({"settings_migrated_from_ttd": True, "settings": dict(main.DEFAULT_SETTINGS), "subscriptions_migrated_v2": True, "subscriptions": []})
            try:
                first = self.client.put("/api/settings", json={
                    "ai_identification_enabled": True,
                    "ai_api_base_url": "https://ai.example/v1",
                    "ai_api_key": "sensitive-key",
                    "ai_model": "model-x",
                })
                self.assertEqual(first.status_code, 200, first.text)
                self.assertEqual(first.json()["ai_api_key"], "")
                self.assertTrue(first.json()["ai_api_key_configured"])
                second = self.client.put("/api/settings", json={"max_downloads": 3, "ai_api_key": ""})
                self.assertTrue(second.json()["ai_api_key_configured"])
                saved = main.read_phase1_state()["settings"]
                self.assertEqual(saved["ai_api_key"], "sensitive-key")
                self.assertEqual(self.client.get("/api/settings").json()["ai_api_key"], "")
            finally:
                main.services.PHASE1_STATE_FILE = old

    def test_cd2_uploads_reports_missing_local_token_configuration(self):
        from unittest.mock import patch
        with patch.object(main.services, "CD2_TOKEN_FILE", Path(self.temp.name) / "no-token"):
            result = self.client.get("/api/cd2/uploads")
        self.assertEqual(result.status_code, 200)
        self.assertFalse(result.json()["configured"])
        self.assertIn("令牌未保存", result.json()["reason"])

    def test_ai_identification_is_disabled_by_default(self):
        import asyncio
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder:
            old = main.PHASE1_STATE_FILE
            main.services.PHASE1_STATE_FILE = Path(folder) / "phase.json"
            try:
                with patch.object(main.services, "httpx") as http:
                    self.assertIsNone(asyncio.run(main.ai_identify_channel_title("节目 第2期", "https://img")))
                    http.AsyncClient.assert_not_called()
            finally:
                main.services.PHASE1_STATE_FILE = old


class Re0AccountLoginTests(unittest.TestCase):
    def setUp(self):
        self.old = (main.ADMIN_PASSWORD, main.MOCK_DATA, main.CREDENTIALS_FILE)
        main.services.ADMIN_PASSWORD = "test-admin"
        main.services.MOCK_DATA = False
        self.temp = tempfile.TemporaryDirectory()
        main.services.CREDENTIALS_FILE = Path(self.temp.name) / "channel_credentials.json"
        self.client = TestClient(main.app)
        self.assertEqual(self.client.post("/api/login", json={"username": main.ADMIN_USERNAME, "credential": main.ADMIN_PASSWORD}).status_code, 200)

    def tearDown(self):
        main.services.ADMIN_PASSWORD, main.services.MOCK_DATA, main.services.CREDENTIALS_FILE = self.old
        self.temp.cleanup()

    def test_account_login_saves_cookie_and_verifies(self):
        with patch.object(main.services.re0_login, "login_and_verify", return_value=("token=t; refresh_token=r", {"account": "howard"})) as login, \
             patch.object(main.services.site_channels, "verify_channel") as verify:
            response = self.client.post("/api/channels/re0/login",
                                        json={"re0_username": "howard", "re0_password": "secret"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["account"], "howard")
        login.assert_called_once_with("howard", "secret")
        saved = main.site_channels.load_credentials(main.CREDENTIALS_FILE)
        self.assertEqual(saved["re0_cookie"], "token=t; refresh_token=r")
        verify.assert_not_called()
