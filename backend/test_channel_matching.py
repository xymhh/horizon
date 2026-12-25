import unittest

from backend.main import clean_channel_title, normalize_media_name


class ChannelTitleCleaningTests(unittest.TestCase):
    def test_real_channel_titles_reduce_to_tmdb_names(self):
        samples = {
            "星际变种 (2025)": "星际变种",
            "广州风云（2026）4K 60FPS S01E01-E16": "广州风云",
            "家在澳门 (2026) 更至EP8": "家在澳门",
            "新聊斋 (2026) 更至19集 [4K][志怪]": "新聊斋",
            "心诉 (2026) 更至12集": "心诉",
            "心诉/心的诉说 (2026) 1080p S01E01-E12": "心诉",
            # Cast/genre tag groups must not truncate the title at their slash.
            "明日乐园 (2026) 【钟楚曦 /尹昉 】【悬疑/奇幻】【4K SDR】【更新EP04】": "明日乐园",
            "隐瞒之事 (2026)【陈晓 /杨子姗】【爱情 /悬疑】【4K SDR】【更EP13】": "隐瞒之事",
            "隐瞒之事(2026)【4K.HDR.60fps】【内封简中】【更13集】【爱情/犯罪】【陈晓/杨子姗】": "隐瞒之事",
            "冬季 (2026) S01全10集 1080P SDR 内封简繁字幕": "冬季",
            "聊斋奇女子(2007)【38集全】【4K.SDR】【内嵌简中】【爱情/恐怖】": "聊斋奇女子",
            "【原盘】国产零零柒 (1994) 1080P REMUX 国粤多音轨": "国产零零柒",
            "凡人修仙传 年番4 (2026) 4K SDR 高码率 更 EP205": "凡人修仙传",
            "明日乐园 (2026)悬疑 奇幻 钟楚曦 4KHDR60FPS 更新04集": "明日乐园",
            "隐瞒之事 (2026)爱情 悬疑 犯罪 杨子姗 4KHQHDR60FPS 更新13集": "隐瞒之事",
            "隐瞒之事\u200e (2026) 【更12集】【4K.SDR】【陈晓/杨子姗】": "隐瞒之事",
            "隐瞒之事 4K高码率 [2026][HQ][60fps][更新至12集]": "隐瞒之事",
            "第一序列 第二季(2026) 更至03集": "第一序列",
        }
        for raw, expected in samples.items():
            with self.subTest(raw=raw):
                self.assertEqual(clean_channel_title(raw), expected)
                self.assertEqual(normalize_media_name(raw), normalize_media_name(expected))

    def test_short_drama_directory_titles_are_rejected(self):
        for raw in ("短剧合集（100集）", "都市短剧目录 [全集]", "霸总归来 (80集)"):
            with self.subTest(raw=raw):
                self.assertEqual(clean_channel_title(raw), "")
                self.assertEqual(normalize_media_name(raw), "")


class ChannelMatchingTests(unittest.TestCase):
    def test_match_searches_with_cleaned_title_and_keeps_match(self):
        import asyncio
        from unittest.mock import patch
        import backend.main as main

        async def fake_tmdb(path, params=None):
            self.assertEqual(path, "search/multi")
            self.assertEqual(params["query"], "广州风云")
            return ({"results": [{"id": 77, "title": "广州风云", "release_date": "2026-01-01", "media_type": "movie"}]}, "https://image.tmdb.org/t/p")

        item = {"id": 1, "title": "广州风云（2026）4K 60FPS S01E01-E16"}
        with patch.object(main, "tmdb_request", fake_tmdb):
            result = asyncio.run(main.match_channel_message(item, "https://image.tmdb.org/t/p"))
        self.assertIsNotNone(result)
        self.assertEqual(result["tmdb_id"], 77)


    def test_new_message_with_tmdb_id_is_written_with_canonical_name_and_year(self):
        import asyncio
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import backend.main as main
        from backend.channel_db import ChannelDatabase
        async def fake_tmdb(path, params=None):
            if path == "search/multi":
                return ({"results": [{"id": 64840, "name": "信号", "first_air_date": "2024-01-01", "media_type": "tv", "poster_path": "/poster.jpg", "vote_average": 8.2}]}, "https://image.tmdb.org/t/p")
            return ({"id": 64840, "name": "信号", "first_air_date": "2024-01-01", "number_of_episodes": 8, "genres": [{"id": 16}]}, "https://image.tmdb.org/t/p")
        with tempfile.TemporaryDirectory() as folder:
            old = main.CHANNEL_DB
            main.CHANNEL_DB = ChannelDatabase(Path(folder) / "messages.db")
            try:
                main._CHANNEL_MATCH_CACHE.clear()
                item = {"id": 101, "title": "信号 (2024) 更新EP8", "link": "https://pan.quark.cn/s/signal", "text": "信号 (2024) 更新EP8"}
                with patch.object(main, "tmdb_request", fake_tmdb):
                    matched = asyncio.run(main.match_channel_message(item, "https://image.tmdb.org/t/p"))
                main.CHANNEL_DB.upsert_message("channel", main.db_item_from_match(item, matched))
                row = main.CHANNEL_DB.get_message("channel", 101)
                self.assertEqual(row["matched_title"], "信号")
                self.assertEqual(row["matched_year"], "2024")
                self.assertEqual(row["tmdb_id"], 64840)
            finally:
                main.CHANNEL_DB = old

    def test_tg_session_is_copied_to_writable_directory_without_touching_source(self):
        import asyncio
        import tempfile
        from pathlib import Path
        import backend.main as main
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "readonly" / "user_session.session"
            source.parent.mkdir()
            source.write_bytes(b"session-data")
            (source.parent / "user_session.session-wal").write_bytes(b"wal-data")
            target_root = root / "secrets"
            old_root = main.TG_SESSION_WORK_ROOT
            main.TG_SESSION_WORK_ROOT = target_root
            try:
                work_dir, local = asyncio.run(main.copy_tg_session_to_writable(source, "test"))
                self.assertEqual(local.read_bytes(), b"session-data")
                self.assertEqual((work_dir / "tg_session.session-wal").read_bytes(), b"wal-data")
                self.assertEqual(source.read_bytes(), b"session-data")
                self.assertTrue(str(local).startswith(str(target_root)))
            finally:
                main.TG_SESSION_WORK_ROOT = old_root

    def test_same_name_animation_is_disambiguated_or_waits_for_confirmation(self):
        import asyncio
        from unittest.mock import patch
        import backend.main as main
        async def fake_tmdb(path, params=None):
            return ({"results": [
                {"id": 106449, "name": "凡人修仙传", "first_air_date": "2020-01-01", "media_type": "tv", "genre_ids": [16], "poster_path": "/anime"},
                {"id": 999001, "name": "凡人修仙传", "first_air_date": "2025-01-01", "media_type": "tv", "genre_ids": [18], "poster_path": "/live"},
            ]}, "https://image.tmdb.org/t/p")
        with patch.object(main, "tmdb_request", fake_tmdb):
            result = asyncio.run(main.match_channel_title("凡人修仙传 动漫 更新至EP120", "https://image.tmdb.org/t/p"))
        self.assertEqual(result["tmdb_id"], 106449)
        self.assertEqual(result["match_status"], "matched")

    def test_subscription_tmdb_id_wins_over_ambiguous_same_title_candidates(self):
        import asyncio
        from unittest.mock import patch
        import backend.main as main
        async def fake_tmdb(path, params=None):
            if path == "search/multi":
                return ({"results": [
                    {"id": 100001, "name": "同名剧", "first_air_date": "2021-01-01", "media_type": "tv", "genre_ids": [18]},
                ]}, "https://image.tmdb.org/t/p")
            ident=int(path.split("/")[-1])
            return ({"id":ident,"name":"同名剧","first_air_date":"2021-01-01" if ident==100001 else "2022-01-01","number_of_episodes":12}, "https://image.tmdb.org/t/p")
        with patch.object(main, "read_phase1_state", return_value={"subscriptions":[{"title":"同名剧","tmdb_id":100002,"media_type":"tv"}]}), patch.object(main, "tmdb_request", fake_tmdb):
            result = asyncio.run(main.match_channel_title("同名剧 更新至EP8", "https://image.tmdb.org/t/p"))
        self.assertEqual(result["tmdb_id"], 100002)
        self.assertEqual(result["match_reason"], "按视界订阅 TMDB ID 精确选择")

    def test_existing_wrong_channel_match_is_overridden_by_subscribed_tmdb_id(self):
        import asyncio
        from unittest.mock import patch
        import backend.main as main
        async def fake_tmdb(path, params=None):
            if path == "search/multi":
                return ({"results": [{"id": 100001, "name": "同名剧", "first_air_date": "2021-01-01", "media_type": "tv", "genre_ids": [18]}]}, "https://image.tmdb.org/t/p")
            self.assertEqual(path, "tv/100002")
            return ({"id": 100002, "name": "同名剧", "first_air_date": "2022-01-01", "number_of_episodes": 100, "genres": [{"id": 16}]}, "https://image.tmdb.org/t/p")
        item = {"id": 19, "title": "同名剧 动漫 更新至EP90", "link": "https://pan.quark.cn/s/ep90"}
        existing = {"tmdb_id": 100001, "media_type": "tv", "matched_title": "同名剧", "matched_year": "2021", "title": item["title"]}
        with patch.object(main, "read_phase1_state", return_value={"subscriptions": [{"title": "同名剧", "tmdb_id": 100002, "media_type": "tv"}]}), patch.object(main, "tmdb_request", fake_tmdb):
            result = asyncio.run(main.match_synced_channel_message(item, existing, "https://image.tmdb.org/t/p"))
        self.assertEqual(result["tmdb_id"], 100002)
        self.assertEqual(result["match_reason"], "按视界订阅 TMDB ID 精确选择")

    def test_explicit_title_year_selects_unique_tmdb_version(self):
        import asyncio
        from unittest.mock import patch
        import backend.main as main
        async def fake_tmdb(path, params=None):
            if path == "search/multi":
                return ({"results": [
                    {"id": 1990, "title": "大鼻子情圣", "release_date": "1990-01-01", "media_type": "movie"},
                    {"id": 1950, "title": "大鼻子情圣", "release_date": "1950-01-01", "media_type": "movie"},
                    {"id": 2020, "title": "大鼻子情圣", "release_date": "2020-01-01", "media_type": "movie"},
                ]}, "https://image.tmdb.org/t/p")
            raise AssertionError("Movie candidates need no TV detail request")
        with patch.object(main, "read_phase1_state", return_value={}), patch.object(main, "tmdb_request", fake_tmdb):
            result = asyncio.run(main.match_channel_title("大鼻子情圣 (1990)", "https://image.tmdb.org/t/p"))
        self.assertEqual(result["tmdb_id"], 1990)
        self.assertEqual(result["year"], "1990")
        self.assertEqual(result["match_status"], "matched")
        self.assertIn("标题年份 1990", result["match_reason"])

    def test_backfill_keeps_title_year_so_same_name_resolves(self):
        import asyncio
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import backend.main as main
        from backend.channel_db import ChannelDatabase
        async def fake_tmdb(path, params=None):
            if path == "search/multi":
                self.assertEqual(params["query"], "冬季")
                return ({"results": [
                    {"id": 322052, "name": "冬季", "first_air_date": "2026-01-01", "media_type": "tv", "genre_ids": [18]},
                    {"id": 111, "name": "冬季", "first_air_date": "2020-01-01", "media_type": "tv", "genre_ids": [18]},
                ]}, "https://image.tmdb.org/t/p")
            ident = int(path.split("/")[-1])
            return ({"id": ident, "name": "冬季", "first_air_date": "2026-01-01" if ident == 322052 else "2020-01-01", "number_of_episodes": 10}, "https://image.tmdb.org/t/p")
        with tempfile.TemporaryDirectory() as folder:
            old = main.CHANNEL_DB
            main.CHANNEL_DB = ChannelDatabase(Path(folder) / "messages.db")
            try:
                main._CHANNEL_MATCH_CACHE.clear()
                main.CHANNEL_DB.upsert_message("channel", {"id": 1, "title": "冬季 (2026) S01全10集 1080P SDR 内封简繁字幕", "link": "https://pan.quark.cn/s/winter", "link_status": "ok", "date": "2026-12-24T16:08:29+00:00"})
                with patch.object(main, "read_phase1_state", return_value={}), patch.object(main, "tmdb_request", fake_tmdb):
                    asyncio.run(main.backfill_unmatched_channel_messages())
                row = main.CHANNEL_DB.get_message("channel", 1)
                self.assertEqual(row["tmdb_id"], 322052)
                self.assertEqual(row["match_status"], "matched")
                self.assertIn("标题年份 2026", row["match_reason"])
            finally:
                main.CHANNEL_DB = old

    def test_double_name_title_retries_first_name_with_year(self):
        import asyncio
        from unittest.mock import patch
        import backend.main as main
        async def fake_tmdb(path, params=None):
            if path == "search/multi":
                if params["query"] != "明日乐园":
                    return ({"results": []}, "https://image.tmdb.org/t/p")
                return ({"results": [
                    {"id": 294484, "name": "明日乐园", "first_air_date": "2026-01-01", "media_type": "tv", "genre_ids": [18]},
                    {"id": 222, "name": "明日乐园", "first_air_date": "2020-01-01", "media_type": "tv", "genre_ids": [18]},
                ]}, "https://image.tmdb.org/t/p")
            ident = int(path.split("/")[-1])
            return ({"id": ident, "name": "明日乐园", "first_air_date": "2026-01-01" if ident == 294484 else "2020-01-01", "number_of_episodes": 4}, "https://image.tmdb.org/t/p")
        main._CHANNEL_MATCH_CACHE.clear()
        with patch.object(main, "read_phase1_state", return_value={}), patch.object(main, "tmdb_request", fake_tmdb):
            result = asyncio.run(main.match_channel_title("明日乐园 末日乐园(2026)【更04集】【钟楚曦/尹昉】", "https://image.tmdb.org/t/p"))
        self.assertEqual(result["tmdb_id"], 294484)
        self.assertEqual(result["match_status"], "matched")

    def test_title_year_is_part_of_match_cache_key(self):
        import asyncio
        from unittest.mock import patch
        import backend.main as main
        async def fake_tmdb(path, params=None):
            return ({"results": [
                {"id": 1990, "title": "大鼻子情圣", "release_date": "1990-01-01", "media_type": "movie"},
                {"id": 1950, "title": "大鼻子情圣", "release_date": "1950-01-01", "media_type": "movie"},
            ]}, "https://image.tmdb.org/t/p")
        main._CHANNEL_MATCH_CACHE.clear()
        with patch.object(main, "read_phase1_state", return_value={}), patch.object(main, "tmdb_request", fake_tmdb):
            first = asyncio.run(main.match_channel_title("大鼻子情圣 (1990)", "https://image.tmdb.org/t/p"))
            second = asyncio.run(main.match_channel_title("大鼻子情圣 (1950)", "https://image.tmdb.org/t/p"))
        self.assertEqual(first["tmdb_id"], 1990)
        self.assertEqual(second["tmdb_id"], 1950)

    def test_ambiguous_same_name_returns_confirmation_candidates(self):
        import asyncio
        from unittest.mock import patch
        import backend.main as main
        async def fake_tmdb(path, params=None):
            if path == "search/multi":
                return ({"results": [
                    {"id": 100001, "name": "同名剧", "first_air_date": "2021-01-01", "media_type": "tv", "genre_ids": [18]},
                    {"id": 100002, "name": "同名剧", "first_air_date": "2022-01-01", "media_type": "tv", "genre_ids": [18]},
                ]}, "https://image.tmdb.org/t/p")
            ident=int(path.split("/")[-1])
            return ({"id":ident,"name":"同名剧","first_air_date":"2021-01-01" if ident==100001 else "2022-01-01","number_of_episodes":12}, "https://image.tmdb.org/t/p")
        with patch.object(main, "tmdb_request", fake_tmdb):
            result = asyncio.run(main.match_channel_title("同名剧 更新至EP8", "https://image.tmdb.org/t/p"))
        self.assertEqual(result["match_status"], "needs_confirmation")
        self.assertEqual(len(result["match_candidates"]), 2)


class ManualInboxTests(unittest.TestCase):
    def test_manual_inbox_deduplicates_and_writes_atomic_json_shape(self):
        import json
        import tempfile
        from pathlib import Path
        from backend.main import enqueue_manual_inbox

        with tempfile.TemporaryDirectory() as folder:
            data_dir = Path(folder)
            self.assertTrue(enqueue_manual_inbox(data_dir, "https://pan.quark.cn/s/abc", "原始频道消息"))
            self.assertFalse(enqueue_manual_inbox(data_dir, "https://pan.quark.cn/s/abc", "原始频道消息"))
            entries = json.loads((data_dir / "manual_inbox.json").read_text(encoding="utf-8"))
            self.assertEqual(entries, [{"url": "https://pan.quark.cn/s/abc", "text": "原始频道消息"}])

    def test_transfer_action_creates_owned_gopeed_task_and_syncs_whitelist(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        import backend.main as main

        async def fake_ttd_request(method, path, payload=None, timeout=12):
            if method == "PUT":
                self.assertEqual(payload["params"]["subscription_whitelist"], "星际变种")
                return {"params": payload["params"]}
            self.assertEqual((method, path), ("GET", "/api/toolbox/plugins/quark-to-115/settings"))
            return {"params": {"subscription_whitelist": "星际变种", "max_downloads": 4}}

        async def fake_submit(url, name, download_path=None):
            self.assertEqual(url, "https://pan.quark.cn/s/abc")
            self.assertIn("星际变种", name)
            return "gopeed-owned-1"

        with tempfile.TemporaryDirectory() as folder:
            old = (main.ADMIN_PASSWORD, main.MOCK_DATA, main.DATA_DIR, main.PHASE1_STATE_FILE, main.CHANNEL_DB)
            main.ADMIN_PASSWORD = "unit-test-password"
            main.MOCK_DATA = False
            main.DATA_DIR = Path(folder) / "plugin-data"
            main.PHASE1_STATE_FILE = Path(folder) / "state.json"
            from backend.channel_db import ChannelDatabase
            main.CHANNEL_DB = ChannelDatabase(Path(folder) / "messages.db")
            main.CHANNEL_DB.upsert_message("channel-1", {"id": 19, "title": "星际变种 (2025) 4K S01E01", "matched_title": "星际变种", "link": "https://pan.quark.cn/s/abc", "text": "原始频道消息全文", "tmdb_id": 77, "media_type": "movie", "link_status": "ok"})
            try:
                client = TestClient(main.app)
                self.assertEqual(client.post("/api/login", json={"credential": "unit-test-password"}).status_code, 200)
                with patch.object(main, "ttd_request", fake_ttd_request), patch.object(main, "submit_gopeed_task", fake_submit):
                    response = client.post("/api/channel-actions", json={"channel_id": "channel-1", "message_id": 19, "action": "transfer", "title": "星际变种 (2025) 4K S01E01"})
                self.assertEqual(response.status_code, 200, response.text)
                body = response.json()
                self.assertEqual(body["title"], "星际变种")
                self.assertTrue(body["queued"])
                self.assertEqual(body["status"], "queued")
                self.assertEqual(body["task"]["gopeed_task_id"], "gopeed-owned-1")
                self.assertEqual(main.CHANNEL_DB.list_media_tasks()[0]["tmdb_id"], 77)
                self.assertFalse((main.DATA_DIR / "manual_inbox.json").exists())
            finally:
                main.ADMIN_PASSWORD, main.MOCK_DATA, main.DATA_DIR, main.PHASE1_STATE_FILE, main.CHANNEL_DB = old

    def test_unsubscribed_ambiguous_transfer_only_enters_manual_confirmation(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        import backend.main as main
        from backend.channel_db import ChannelDatabase
        with tempfile.TemporaryDirectory() as folder:
            old = (main.ADMIN_PASSWORD, main.MOCK_DATA, main.PHASE1_STATE_FILE, main.CHANNEL_DB)
            main.ADMIN_PASSWORD = "unit-test-password"
            main.MOCK_DATA = True
            main.PHASE1_STATE_FILE = Path(folder) / "state.json"
            main.CHANNEL_DB = ChannelDatabase(Path(folder) / "messages.sqlite")
            main.CHANNEL_DB.upsert_message("c", {"id": 9, "title": "大鼻子情圣", "link": "https://pan.quark.cn/s/share", "match_status": "needs_confirmation", "match_reason": "版本待确认", "match_candidates": [{"tmdb_id": 1, "title": "候选", "year": "2021", "media_type": "movie"}]})
            try:
                client = TestClient(main.app)
                self.assertEqual(client.post("/api/login", json={"credential": "unit-test-password"}).status_code, 200)
                with patch.object(main, "get_settings_data", return_value={"monitor_channels": "c"}):
                    response = client.post("/api/channel-actions", json={"channel_id": "c", "message_id": 9, "action": "transfer"})
                    queues = client.get("/api/queues")
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["status"], "waiting")
                confirmations = [item for item in queues.json()["download"] if item.get("_task_type") == "match_confirmation"]
                self.assertEqual(len(confirmations), 1)
                self.assertEqual(confirmations[0]["status"], "waiting")
                self.assertEqual(main.CHANNEL_DB.list_media_tasks(), [])
            finally:
                main.ADMIN_PASSWORD, main.MOCK_DATA, main.PHASE1_STATE_FILE, main.CHANNEL_DB = old


if __name__ == "__main__":
    unittest.main()
