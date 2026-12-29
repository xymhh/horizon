from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.infra.sqlite_channel_repo import ChannelDatabase


class ChannelDatabaseTests(unittest.TestCase):
    def test_idempotent_upsert_pagination_and_delete(self):
        with tempfile.TemporaryDirectory() as folder:
            db = ChannelDatabase(Path(folder) / "messages.db")
            item = {"id": 10, "date": "2026-12-23T00:00:00+00:00", "text": "星际变种", "link": "https://pan.quark.cn/s/a", "link_type": "quark", "title": "星际变种", "matched_title": "星际变种", "tmdb_id": 1, "media_type": "movie", "link_status": "ok"}
            self.assertTrue(db.upsert_message("channel", item))
            self.assertFalse(db.upsert_message("channel", item))
            for index in range(11, 31):
                db.upsert_message("channel", {**item, "id": index, "title": f"消息 {index}", "date": f"2026-12-23T00:{index:02d}:00+00:00"})
            rows, total = db.list_messages("channel", page=2, page_size=10)
            self.assertEqual(total, 21)
            self.assertEqual(len(rows), 10)
            self.assertEqual(rows[0]["message_id"], 20)
            self.assertTrue(db.delete_message("channel", 20))
            self.assertEqual(db.list_messages("channel", page=1, page_size=100)[1], 20)

    def test_channel_page_tabs_no_merge_time_order(self):
        with tempfile.TemporaryDirectory() as folder:
            db = ChannelDatabase(Path(folder) / "messages.db")
            base = {"date": "2026-12-25T00:00:00+00:00", "text": "", "link_type": "quark", "media_type": "tv"}
            db.upsert_message("a", {**base, "id": 1, "title": "凡人修仙传 更205集", "link": "https://pan.quark.cn/s/x", "matched_title": "凡人修仙传", "tmdb_id": 106449})
            db.upsert_message("b", {**base, "id": 2, "title": "凡人修仙传 (2020) 更205集", "link": "https://pan.quark.cn/s/y", "matched_title": "凡人修仙传", "tmdb_id": 106449})
            db.upsert_message("a", {**base, "id": 3, "title": "新剧 更03集", "link": "https://pan.quark.cn/s/z", "matched_title": "新剧", "tmdb_id": 999})
            db.upsert_message("a", {**base, "id": 4, "title": "没匹配 更01集", "link": "https://pan.quark.cn/s/w", "media_type": None})
            matched = db.list_channel_page(["a", "b"], "matched", subscribed_ids={106449}, today_start="2026-12-24T16:00:00+00:00")
            self.assertEqual(matched["total"], 3)  # 同剧不合并,每条消息一行
            fanren = [i for i in matched["items"] if i["tmdb_id"] == 106449]
            self.assertEqual(len(fanren), 2)
            self.assertTrue(all(i["subscribed"] and i["task_state"] == "" for i in fanren))
            self.assertEqual(matched["counts"], {"matched": 3, "transferable": 1, "processed": 0, "unmatched": 1,
                                                 "unmatched_needs_confirmation": 0, "unmatched_failed": 0, "unmatched_other": 1})
            self.assertEqual(matched["today"]["unmatched"], 1)
            self.assertEqual(matched["today"]["matched"], 3)
            self.assertEqual(matched["today"]["transferable"], 1)
            with db.connect() as conn:
                indexes = {row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='media_transfer_tasks'")}
            self.assertIn("idx_media_transfer_channel_msg", indexes)
            self.assertEqual(db.list_channel_page(["a", "b"], "transferable", subscribed_ids={106449})["total"], 1)
            self.assertEqual(db.list_channel_page(["a", "b"], "unmatched")["total"], 1)

    def test_unmatched_status_filter_and_job_completed_cap(self):
        with tempfile.TemporaryDirectory() as folder:
            db = ChannelDatabase(Path(folder) / "messages.db")
            base = {"date": "2026-12-25T00:00:00+00:00", "text": "", "link_type": "quark"}
            db.upsert_message("a", {**base, "id": 1, "title": "待确认剧", "link": "https://pan.quark.cn/s/1", "match_status": "needs_confirmation"})
            db.upsert_message("a", {**base, "id": 2, "title": "失败剧", "link": "https://pan.quark.cn/s/2", "match_status": "failed"})
            db.upsert_message("a", {**base, "id": 3, "title": "没候选剧", "link": "https://pan.quark.cn/s/3", "match_status": "unmatched"})
            page = db.list_channel_page(["a"], "unmatched", status="needs_confirmation")
            self.assertEqual(page["total"], 1)
            self.assertEqual([item["message_id"] for item in page["items"]], [1])
            self.assertEqual(page["counts"]["unmatched_failed"], 1)
            self.assertEqual(page["counts"]["unmatched_other"], 1)
            self.assertEqual(db.list_channel_page(["a"], "unmatched", status="bogus")["total"], 3)
            db.save_identification_job({"job_id": "j", "status": "completed", "total": 10, "completed": 11})
            self.assertEqual(db.get_identification_job()["completed"], 10)

    def test_invalid_link_is_not_listed_after_delete(self):
        with tempfile.TemporaryDirectory() as folder:
            db = ChannelDatabase(Path(folder) / "messages.db")
            db.upsert_message("channel", {"id": 1, "title": "bad", "link": "https://pan.quark.cn/s/b", "tmdb_id": 3, "link_status": "invalid"})
            self.assertEqual(db.list_messages("channel")[1], 0)

    def test_existing_sync_schema_migrates_without_clearing_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "messages.db"
            import sqlite3
            with sqlite3.connect(path) as db:
                db.executescript("""
                    CREATE TABLE channel_messages (channel_id TEXT NOT NULL, message_id INTEGER NOT NULL, date TEXT, text TEXT NOT NULL DEFAULT '', link TEXT NOT NULL DEFAULT '', link_type TEXT NOT NULL DEFAULT 'unknown', extract_code TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', matched_title TEXT, tmdb_id INTEGER, media_type TEXT, poster_url TEXT, rating REAL, link_status TEXT NOT NULL DEFAULT 'unknown', created_at TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(channel_id,message_id));
                    CREATE TABLE channel_sync_state (channel_id TEXT PRIMARY KEY, oldest_message_id INTEGER NOT NULL DEFAULT 0, newest_message_id INTEGER NOT NULL DEFAULT 0, stored_count INTEGER NOT NULL DEFAULT 0, backfill_complete INTEGER NOT NULL DEFAULT 0, last_sync_at TEXT, last_error TEXT NOT NULL DEFAULT '');
                """)
                db.execute("INSERT INTO channel_sync_state(channel_id, stored_count) VALUES('legacy', 3)")
                db.commit()
            db = ChannelDatabase(path)
            state = db.get_sync("legacy")
            self.assertEqual(state["stored_count"], 3)
            self.assertIn("title", state)
            self.assertIn("username", state)
            with path.open("rb"):
                pass
            with db.connect() as connection:
                self.assertIn("matched_year", {row[1] for row in connection.execute("PRAGMA table_info(channel_messages)").fetchall()})

    def test_subscription_title_can_resolve_to_cached_tmdb_id(self):
        with tempfile.TemporaryDirectory() as folder:
            db = ChannelDatabase(Path(folder) / "messages.db")
            db.upsert_message("channel", {"id": 1, "title": "原始标题 (2026)", "matched_title": "规范剧名", "tmdb_id": 123, "media_type": "tv", "link": "https://example.test", "link_status": "ok"})
            match = db.find_tmdb_by_title("规范剧名")
            self.assertEqual(match["tmdb_id"], 123)
            self.assertIsNone(db.find_tmdb_by_title("原始标题"))

    def test_tmdb_name_cache_repairs_all_rows_for_one_id(self):
        with tempfile.TemporaryDirectory() as folder:
            db = ChannelDatabase(Path(folder) / "messages.db")
            for message_id in (1, 2):
                db.upsert_message("channel", {"id": message_id, "title": "旧标题 (2024) 4K", "matched_title": "旧标题 (2024) 4K", "tmdb_id": 99, "media_type": "tv", "link": f"https://example.test/{message_id}", "link_status": "ok"})
            db.save_tmdb_name_cache("tv", 99, "牧神记", "2024")
            rows, total = db.list_messages("channel", page=1, page_size=10)
            self.assertEqual(total, 2)
            self.assertEqual({row["matched_title"] for row in rows}, {"牧神记"})
            self.assertEqual({row["matched_year"] for row in rows}, {"2024"})
            matches = db.search_resource_groups("牧神记", ["channel"])
            self.assertEqual(matches[0]["share_count"], 2)

    def test_same_title_subscriptions_are_isolated_by_tmdb_id(self):
        import json
        import tempfile
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        import backend.main as main

        settings = {"subscription_whitelist": "雪中悍刀行"}
        async def get_settings(**kwargs): return dict(settings)
        async def persist(current, payload, **kwargs):
            settings.update(payload)
            return dict(settings)
        old = (main.ADMIN_PASSWORD, main.MOCK_DATA, main.PHASE1_STATE_FILE, main.CHANNEL_DB)
        with tempfile.TemporaryDirectory() as folder:
            main.services.ADMIN_PASSWORD = "unit-test-password"
            main.services.MOCK_DATA = True
            main.services.PHASE1_STATE_FILE = Path(folder) / "state.json"
            main.services.CHANNEL_DB = ChannelDatabase(Path(folder) / "messages.db")
            for message_id, tmdb_id, year in ((1, 2021, "2021"), (2, 2026, "2026")):
                main.CHANNEL_DB.upsert_message("channel", {"id": message_id, "title": f"雪中悍刀行 ({year})", "matched_title": "雪中悍刀行", "matched_year": year, "tmdb_id": tmdb_id, "media_type": "tv", "link": f"https://example.test/{message_id}"})
            try:
                client = TestClient(main.app)
                self.assertEqual(client.post("/api/login", json={"username": main.ADMIN_USERNAME, "credential": main.ADMIN_PASSWORD}).status_code, 200)
                with patch.object(main.services, "get_settings_data", get_settings):
                    # A legacy title is ambiguous across two channel-confirmed TMDB IDs.
                    legacy = client.get("/api/subscriptions").json()["items"]
                    self.assertEqual(legacy, [])
                    added = client.post("/api/subscriptions", json={"title": "雪中悍刀行", "tmdb_id": 2026, "media_type": "tv"})
                    self.assertEqual(added.status_code, 200, added.text)
                    items = client.get("/api/subscriptions").json()["items"]
                    self.assertEqual([(item["tmdb_id"], item["title"]) for item in items], [(2026, "雪中悍刀行")])
                    removed = client.request("DELETE", "/api/subscriptions", json={"title": "雪中悍刀行", "tmdb_id": 2026})
                    self.assertEqual(removed.status_code, 200, removed.text)
                    self.assertEqual(client.get("/api/subscriptions").json()["items"], [])
                    self.assertEqual(settings["subscription_whitelist"], "雪中悍刀行")
                    self.assertEqual(json.loads(main.PHASE1_STATE_FILE.read_text(encoding="utf-8"))["subscriptions"], [])
            finally:
                main.services.ADMIN_PASSWORD, main.services.MOCK_DATA, main.services.PHASE1_STATE_FILE, main.services.CHANNEL_DB = old

    def test_legacy_whitelist_maps_only_unique_channel_tmdb_match(self):
        with tempfile.TemporaryDirectory() as folder:
            db = ChannelDatabase(Path(folder) / "messages.db")
            db.upsert_message("channel", {"id": 1, "title": "雪中悍刀行 (2021)", "matched_title": "雪中悍刀行", "tmdb_id": 2021, "media_type": "tv", "link": "https://example.test/2021"})
            self.assertEqual(db.find_tmdb_by_title("雪中悍刀行")["tmdb_id"], 2021)
            db.upsert_message("channel", {"id": 2, "title": "雪中悍刀行 (2026)", "matched_title": "雪中悍刀行", "tmdb_id": 2026, "media_type": "tv", "link": "https://example.test/2026"})
            self.assertIsNone(db.find_tmdb_by_title("雪中悍刀行"))

    def test_preset_frh_mapping_and_manual_title_mapping_persist(self):
        with tempfile.TemporaryDirectory() as folder:
            db = ChannelDatabase(Path(folder) / "messages.db")
            preset = db.get_title_tmdb_mapping("凡人修仙传")
            self.assertIsNotNone(preset)
            self.assertEqual(preset["tmdb_id"], 106449)
            db.save_title_tmdb_mapping("同名剧", {"tmdb_id": 100002, "media_type": "tv", "title": "同名剧", "year": "2022", "poster_url": "poster"})
            reopened = ChannelDatabase(Path(folder) / "messages.db")
            self.assertEqual(reopened.get_title_tmdb_mapping("同名剧")["tmdb_id"], 100002)

    def test_ambiguous_rematch_clears_existing_wrong_tmdb_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            db = ChannelDatabase(Path(folder) / "messages.db")
            db.upsert_message("channel", {"id": 8, "title": "凡人修仙传 动漫 更新至EP120", "matched_title": "凡人修仙传", "matched_year": "2020", "tmdb_id": 999, "media_type": "tv", "link": "https://pan.quark.cn/s/8"})
            db.upsert_message("channel", {"id": 8, "title": "凡人修仙传 动漫 更新至EP120", "match_status": "needs_confirmation", "match_reason": "选择版本", "match_candidates": [{"tmdb_id": 106449}]})
            row = db.get_message("channel", 8)
            self.assertIsNone(row["tmdb_id"])
            self.assertEqual(row["match_status"], "needs_confirmation")
            self.assertEqual(len(db.list_match_confirmations()), 0)
            db.request_manual_transfer_confirmation("channel", 8)
            self.assertEqual(len(db.list_match_confirmations()), 1)

    def test_ambiguous_match_is_persisted_as_confirmation_without_tmdb_id(self):
        with tempfile.TemporaryDirectory() as folder:
            db = ChannelDatabase(Path(folder) / "messages.db")
            db.upsert_message("channel", {"id": 8, "title": "同名剧 更新至EP8", "link": "https://pan.quark.cn/s/8"})
            matched = {"match_status": "needs_confirmation", "match_reason": "同名版本待确认", "match_candidates": [{"tmdb_id": 100001, "title": "同名剧", "year": "2021", "media_type": "tv", "episode_count": 12, "media_label": "电视剧"}, {"tmdb_id": 100002, "title": "同名剧", "year": "2022", "media_type": "tv", "episode_count": 150, "media_label": "动画剧集"}]}
            self.assertEqual(db.apply_tmdb_match([("channel", 8)], matched), 1)
            row = db.get_message("channel", 8)
            self.assertIsNone(row["tmdb_id"])
            self.assertEqual(row["match_status"], "needs_confirmation")
            self.assertEqual(len(db.list_match_confirmations()), 0)
            db.request_manual_transfer_confirmation("channel", 8)
            self.assertEqual(len(db.list_match_confirmations()), 1)

    def test_queue_time_parsing_and_persistent_observation_fallback(self):
        from backend.main import normalize_queue_item, parse_task_time
        self.assertEqual(parse_task_time("2026-12-23T01:02:03Z"), "2026-12-23T01:02:03+00:00")
        self.assertEqual(parse_task_time(1766451723000), "2025-12-23T01:02:03+00:00")
        self.assertEqual(normalize_queue_item({"status": "done", "created_at": "2026-12-23T01:02:03Z"})["task_time"], "2026-12-23T01:02:03+00:00")
        self.assertEqual(normalize_queue_item({"status": "waiting"})["status"], "pending_download")
        self.assertEqual(normalize_queue_item({"status": "waiting", "_task_type": "match_confirmation"})["status"], "waiting")
        with tempfile.TemporaryDirectory() as folder:
            db = ChannelDatabase(Path(folder) / "messages.db")
            first = db.observe_task("queue:task")
            self.assertEqual(db.observe_task("queue:task"), first)

    def test_search_resource_groups_matches_raw_and_matched_titles_and_exact_tmdb(self):
        with tempfile.TemporaryDirectory() as folder:
            db = ChannelDatabase(Path(folder) / "messages.db")
            db.update_sync("c1", title="华语影视频道")
            db.update_sync("c2", title="剧集更新")
            base = {"date":"2026-12-23T00:00:00+00:00","link_type":"quark","link_status":"ok","tmdb_id":777,"media_type":"tv","matched_title":"牧神记","matched_year":"2024","poster_url":"poster"}
            db.upsert_message("c1", {**base,"id":1,"title":"牧神记 (2024) 4K S01E114","link":"https://pan.quark.cn/s/a"})
            db.upsert_message("c2", {**base,"id":2,"title":"牧神记 年番 更新EP114","link":"https://pan.quark.cn/s/b"})
            by_raw = db.search_resource_groups("更新EP114", ["c1","c2"])
            self.assertEqual(len(by_raw), 1)
            self.assertEqual(by_raw[0]["share_count"], 1)
            by_tmdb = db.search_resource_groups("", ["c1","c2"], tmdb_id=777)
            self.assertEqual(by_tmdb[0]["share_count"], 2)
            self.assertEqual(set(by_tmdb[0]["channels"]), {"c1","c2"})
            self.assertEqual(by_tmdb[0]["title"], "牧神记")

    def test_unmatched_title_groups_and_variety_cleanup_batchable(self):
        from backend.main import clean_channel_title, normalize_media_name
        with tempfile.TemporaryDirectory() as folder:
            db = ChannelDatabase(Path(folder) / "messages.db")
            for message_id, title in ((1, "现在就出发 第2季 第4期 2026-12-23"), (2, "现在就出发 第2季 第5期 2026-12-24")):
                db.upsert_message("channel", {"id": message_id, "title": title, "link": f"https://example.test/{message_id}", "link_status": "ok"})
            groups = db.unmatched_title_groups()
            normalized = {normalize_media_name(clean_channel_title(item["title"])) for item in groups}
            self.assertEqual(normalized, {normalize_media_name("现在就出发")})
            self.assertEqual(sum(len(item["message_refs"]) for item in groups), 2)

    def test_detail_resources_falls_back_to_unmatched_channel_title(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        import backend.main as main
        async def channels():
            return {"channel": {"title": "频道名", "username": "feed"}}
        with tempfile.TemporaryDirectory() as folder:
            old=(main.CHANNEL_DB,main.ADMIN_PASSWORD,main.MOCK_DATA)
            main.services.CHANNEL_DB =ChannelDatabase(Path(folder)/"messages.db")
            main.CHANNEL_DB.upsert_message("channel", {"id":4,"title":"现在就出发 第2季 第4期 2026-12-23","link":"https://example.test/share","link_type":"quark","link_status":"ok"})
            main.services.ADMIN_PASSWORD ="unit-test-password";main.services.MOCK_DATA =False
            try:
                client=TestClient(main.app);self.assertEqual(client.post("/api/login",json={"username": main.ADMIN_USERNAME, "credential": main.ADMIN_PASSWORD}).status_code,200)
                with patch.object(main.services,"get_channels_data",channels):
                    response=client.get("/api/media-resources/777?title=%E7%8E%B0%E5%9C%A8%E5%B0%B1%E5%87%BA%E5%8F%91&media_type=tv")
                self.assertEqual(response.status_code,200,response.text)
                self.assertEqual(response.json()["items"][0]["title"],"现在就出发 第2季 第4期 2026-12-23")
                self.assertEqual(response.json()["items"][0]["channel_title"],"频道名")
            finally:
                main.services.CHANNEL_DB,main.services.ADMIN_PASSWORD,main.services.MOCK_DATA =old

    def test_detail_resources_finds_tmdb_match_in_inactive_channel_history(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        import backend.main as main
        async def channels():
            return {"active-channel": {"title": "当前频道"}}
        with tempfile.TemporaryDirectory() as folder:
            old=(main.CHANNEL_DB,main.ADMIN_PASSWORD,main.MOCK_DATA)
            main.services.CHANNEL_DB =ChannelDatabase(Path(folder)/"messages.db")
            for message_id in range(73):
                main.CHANNEL_DB.upsert_message("removed-channel", {"id":message_id+1,"title":f"遮天 (2023) 更新第{message_id+1}集","matched_title":"遮天","matched_year":"2023","tmdb_id":224839,"media_type":"tv","link":f"https://example.test/{message_id}","link_type":"quark","link_status":"ok"})
            main.CHANNEL_DB.upsert_message("removed-channel", {"id":100,"title":"现在就出发 第2季 第1期 2026-12-23","link":"https://example.test/variety","link_type":"quark","link_status":"ok"})
            main.services.ADMIN_PASSWORD ="unit-test-password";main.services.MOCK_DATA =False
            try:
                client=TestClient(main.app);self.assertEqual(client.post("/api/login",json={"username": main.ADMIN_USERNAME, "credential": main.ADMIN_PASSWORD}).status_code,200)
                with patch.object(main.services,"get_channels_data",channels):
                    covered=client.get("/api/media-resources/224839")
                    variety=client.get("/api/media-resources/330000?title=%E7%8E%B0%E5%9C%A8%E5%B0%B1%E5%87%BA%E5%8F%91&media_type=tv")
                self.assertEqual(covered.status_code,200,covered.text)
                self.assertEqual(len(covered.json()["items"]),73)
                self.assertEqual(variety.status_code,200,variety.text)
                self.assertEqual(len(variety.json()["items"]),1)
            finally:
                main.services.CHANNEL_DB,main.services.ADMIN_PASSWORD,main.services.MOCK_DATA =old


    def test_upsert_canonical_tmdb_name_overwrites_legacy_raw_match(self):
        with tempfile.TemporaryDirectory() as folder:
            db = ChannelDatabase(Path(folder) / "messages.db")
            db.upsert_message("channel", {"id": 1, "title": "家在澳门 (2026) 4K 更新EP8", "matched_title": "家在澳门 (2026) 4K 更新EP8", "tmdb_id": 555, "media_type": "tv", "link": "https://example.test/a"})
            db.upsert_message("channel", {"id": 1, "title": "家在澳门 (2026) 4K 更新EP8", "matched_title": "家在澳门", "matched_year": "2026", "tmdb_id": 555, "media_type": "tv", "link": "https://example.test/a"})
            rows, count = db.list_messages("channel")
            self.assertEqual(count, 1)
            self.assertEqual(rows[0]["matched_title"], "家在澳门")
            self.assertEqual(rows[0]["matched_year"], "2026")

    def test_channel_list_excludes_tmdb_rows_without_canonical_name(self):
        with tempfile.TemporaryDirectory() as folder:
            db = ChannelDatabase(Path(folder) / "messages.db")
            db.upsert_message("channel", {"id": 1, "title": "家在澳门 原始标题", "tmdb_id": 555, "media_type": "tv", "link": "https://example.test/a"})
            self.assertEqual(db.list_messages("channel")[1], 0)

    def test_tmdb_backfill_reapplies_existing_name_cache_to_rows(self):
        import asyncio
        from unittest.mock import patch
        import backend.main as main
        with tempfile.TemporaryDirectory() as folder:
            old=main.CHANNEL_DB; main.services.CHANNEL_DB =ChannelDatabase(Path(folder)/"messages.db")
            try:
                for mid in (1,2):
                    main.CHANNEL_DB.upsert_message("c", {"id":mid,"title":"家在澳门 (2026) 4K 更新EP8","matched_title":"家在澳门 (2026) 4K 更新EP8","tmdb_id":555,"media_type":"tv","link":f"https://example.test/{mid}"})
                main.CHANNEL_DB.save_tmdb_name_cache("tv",555,"家在澳门","2026")
                with main.CHANNEL_DB.connect() as db:
                    db.execute("UPDATE channel_messages SET matched_title='家在澳门 (2026) 4K 更新EP8',matched_year='' WHERE tmdb_id=555")
                async def env(): return {"ENV_TMDB_IMAGE_BASE_URL":"https://image.tmdb.org/t/p"}
                calls=[]
                async def refresh_tmdb(path,params=None):
                    calls.append(path)
                    return ({"id":555,"name":"家在澳门","first_air_date":"2026-01-01"},"https://image.tmdb.org/t/p")
                with patch.object(main.services,"read_horizon_env",env),patch.object(main.services,"tmdb_request",refresh_tmdb):
                    asyncio.run(main.backfill_tmdb_names())
                self.assertEqual(calls,["tv/555"])
                rows,total=main.CHANNEL_DB.list_messages("c",page_size=10)
                self.assertEqual(total,2)
                self.assertEqual({r["matched_title"] for r in rows},{"家在澳门"})
                self.assertEqual({r["matched_year"] for r in rows},{"2026"})
            finally: main.services.CHANNEL_DB =old

    def test_channel_message_list_hides_unmatched_confirmation_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            db = ChannelDatabase(Path(folder) / "messages.db")
            db.upsert_message("channel", {"id": 1, "title": "未匹配综艺 第1期", "match_status": "needs_confirmation", "link": "https://example.test/1"})
            db.upsert_message("channel", {"id": 2, "title": "已匹配剧 第1集", "matched_title": "已匹配剧", "tmdb_id": 10, "media_type": "tv", "link": "https://example.test/2"})
            items, total = db.list_messages("channel")
            self.assertEqual(total, 1)
            self.assertEqual([item["message_id"] for item in items], [2])

    def test_backfill_force_refreshes_bad_cached_ids_and_clears_title_equals_raw(self):
        import asyncio
        from unittest.mock import patch
        import backend.main as main
        canonical={285710:("幻想水浒传","2000"),306565:("黑暗机器","2025"),326991:("欲望的陷阱","2024")}
        with tempfile.TemporaryDirectory() as folder:
            old=main.CHANNEL_DB;main.services.CHANNEL_DB =ChannelDatabase(Path(folder)/"messages.db")
            try:
                for tmdb_id,(name,year) in canonical.items():
                    for message_id in ((1, 2, 3) if tmdb_id in (285710, 306565) else (1, 2)):
                        raw=f"{name} ({year}) 4K SDR 更新EP{message_id}"
                        main.CHANNEL_DB.upsert_message("channel", {"id":tmdb_id*10+message_id,"title":raw,"matched_title":raw,"matched_year":"","tmdb_id":tmdb_id,"media_type":"tv","link":f"https://example.test/{tmdb_id}/{message_id}"})
                    # Simulate a stale cache row: its existence must not suppress repair.
                    main.CHANNEL_DB.save_tmdb_name_cache("tv",tmdb_id,"旧缓存原始标题","")
                    with main.CHANNEL_DB.connect() as db:
                        db.execute("UPDATE channel_messages SET matched_title=title,matched_year='' WHERE tmdb_id=?",(tmdb_id,))
                calls=[]
                async def env(): return {"ENV_TMDB_IMAGE_BASE_URL":"https://image.tmdb.org/t/p"}
                async def fake_tmdb(path,params=None):
                    tmdb_id=int(path.split("/")[-1]);calls.append(tmdb_id)
                    name,year=canonical[tmdb_id]
                    return ({"id":tmdb_id,"name":name,"first_air_date":year+"-01-01"},"https://image.tmdb.org/t/p")
                with patch.object(main.services,"read_horizon_env",env),patch.object(main.services,"tmdb_request",fake_tmdb):
                    asyncio.run(main.backfill_tmdb_names())
                self.assertCountEqual(calls,list(canonical))
                with main.CHANNEL_DB.connect() as db:
                    bad=db.execute("SELECT COUNT(*) FROM channel_messages WHERE tmdb_id IS NOT NULL AND (matched_title=title OR matched_year='')").fetchone()[0]
                    for tmdb_id,(name,year) in canonical.items():
                        expected = 3 if tmdb_id in (285710, 306565) else 2
                        self.assertEqual(db.execute("SELECT COUNT(*) FROM channel_messages WHERE tmdb_id=? AND matched_title=? AND matched_year=?",(tmdb_id,name,year)).fetchone()[0],expected)
                self.assertEqual(bad,0)
            finally: main.services.CHANNEL_DB =old

    def test_task_logs_include_channel_name(self):
        with tempfile.TemporaryDirectory() as folder:
            db = ChannelDatabase(Path(folder) / "messages.db")
            db.update_sync("-1001", title="夸克网盘", username="Quark_Movies")
            with self.assertLogs(level="INFO") as logs:
                db.create_media_task({"task_id": "t1", "dedupe_key": "k1", "source": "auto",
                    "source_url": "https://pan.quark.cn/s/x", "channel_id": "-1001", "message_id": 42,
                    "tmdb_id": 229192, "title": "沧元图", "season": 1, "episode": 82,
                    "status": "pending_download", "stage": "compare"})
                db.update_media_task("t1", status="failed", stage="naming", error="zip 失败")
            joined = "\n".join(logs.output)
            self.assertIn("任务创建 title=沧元图", joined)
            self.assertIn("channel=夸克网盘(@Quark_Movies)", joined)
            self.assertIn("任务失败 title=沧元图", joined)
            self.assertEqual(db.channel_label(""), "无频道")


if __name__ == "__main__":
    unittest.main()
