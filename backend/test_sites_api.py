from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import backend.main as main


class SitesApiTests(unittest.TestCase):
    def setUp(self):
        self.old = (main.ADMIN_PASSWORD, main.MOCK_DATA, main.PHASE1_STATE_FILE)
        main.ADMIN_PASSWORD = "test-password"
        main.MOCK_DATA = False
        self.temp = tempfile.TemporaryDirectory()
        main.PHASE1_STATE_FILE = Path(self.temp.name) / "phase1.json"
        self.client = TestClient(main.app)
        self.assertEqual(
            self.client.post("/api/login", json={"credential": main.ADMIN_PASSWORD}).status_code,
            200,
        )

    def tearDown(self):
        main.ADMIN_PASSWORD, main.MOCK_DATA, main.PHASE1_STATE_FILE = self.old
        self.temp.cleanup()

    def test_site_search_uses_plugin_source_without_provider_filter(self):
        calls = []

        async def fake_ttd(method, path, payload=None, timeout=12):
            calls.append((method, path, payload))
            return {"success": True, "data": {"items": [{
                "title": "[S01E01-E204] 凡人修仙传",
                "share_url": "https://m.dian115.com/",
                "link_type": "page",
                "remark": "需10积分 · 未解锁 · 共204集 · horizon-ref=632665:286",
                "size": "215.16 GB",
                "sharer": "某人",
                "resolution_tags": ["4K"],
                "episode": {"source_text": "S01E01-E204"},
            }], "errors": []}}

        with patch.object(main, "ttd_request", fake_ttd):
            response = self.client.post("/api/sites/resources/search", json={
                "site": "dian115", "tmdb_id": 106449, "title": "凡人修仙传",
                "year": "2020", "media_type": "tv",
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(calls[0][2]["sources"], ["plugin:horizon-sites:dian115"])
        self.assertNotIn("provider", calls[0][2])
        item = response.json()["items"][0]
        self.assertEqual(item["source"], "dian115")
        self.assertEqual(item["title"], "[S01E01-E204] 凡人修仙传")
        self.assertEqual(item["points"], 10)
        self.assertFalse(item["unlocked"])
        self.assertEqual(item["ref"], "632665:286")
        self.assertEqual(item["share_url"], "")
        self.assertEqual(item["episode_range"], "S01E01-E204")

    def test_site_search_surfaces_plugin_error(self):
        async def fake_ttd(method, path, payload=None, timeout=12):
            return {"success": True, "data": {"items": [], "errors": [
                {"source": "plugin:horizon-sites:hdhaven",
                 "code": "PLUGIN_SEARCH_FAILED", "error": "未填 hdhaven Cookie"},
            ]}}

        with patch.object(main, "ttd_request", fake_ttd):
            response = self.client.post("/api/sites/resources/search", json={
                "site": "hdhaven", "tmdb_id": 106449, "title": "凡人修仙传",
                "media_type": "tv",
            })
        self.assertEqual(response.status_code, 200)
        self.assertIn("Cookie", response.json()["error"])

    def test_paid_transfer_requires_confirmation(self):
        response = self.client.post("/api/sites/resources/transfer", json={
            "site": "dian115", "confirm_paid": False, "tmdb_id": 106449,
            "media_type": "tv",
            "resource": {"points": 10, "unlocked": False, "ref": "632665:286",
                         "share_url": "", "remark": "需10积分 · 未解锁 · horizon-ref=632665:286"},
        })
        self.assertEqual(response.status_code, 400)

    def test_paid_transfer_unlocks_via_plugin_then_transfers(self):
        calls = []

        async def fake_ttd(method, path, payload=None, timeout=12):
            calls.append((path, payload))
            if path == "/api/media/resources/search":
                self.assertEqual(payload["title"], "horizon-unlock:632665:286:10")
                return {"success": True, "data": {"items": [{
                    "title": "凡人修仙传",
                    "share_url": "https://115.com/s/demo?password=abcd",
                    "remark": "需10积分 · 已解锁 · horizon-ref=632665:286",
                }], "errors": []}}
            return {"ok": True, "message": "已提交"}

        with patch.object(main, "ttd_request", fake_ttd):
            response = self.client.post("/api/sites/resources/transfer", json={
                "site": "dian115", "confirm_paid": True, "tmdb_id": 106449,
                "media_type": "tv",
                "resource": {"points": 10, "unlocked": False, "ref": "632665:286",
                             "share_url": "", "remark": "需10积分 · 未解锁 · horizon-ref=632665:286"},
            })
        self.assertEqual(response.status_code, 200)
        transfer = [c for c in calls if c[0] == "/api/media/resources/transfer"][0][1]
        self.assertEqual(transfer["share_url"], "https://115.com/s/demo?password=abcd")
        self.assertEqual(transfer["source"], "plugin:horizon-sites:dian115")
        self.assertEqual(transfer["max_points"], 0)


if __name__ == "__main__":
    unittest.main()
