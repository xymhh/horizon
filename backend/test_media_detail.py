from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import backend.main as main


class MediaDetailTests(unittest.TestCase):
    def setUp(self):
        self.old = (main.ADMIN_PASSWORD, main.MOCK_DATA, main.PHASE1_STATE_FILE)
        main.services.ADMIN_PASSWORD = "test-password"
        main.services.MOCK_DATA = False
        self.temp = tempfile.TemporaryDirectory()
        main.services.PHASE1_STATE_FILE = Path(self.temp.name) / "phase1.json"
        self.client = TestClient(main.app)
        self.assertEqual(
            self.client.post("/api/login", json={"username": main.ADMIN_USERNAME, "credential": main.ADMIN_PASSWORD}).status_code, 200
        )

    def tearDown(self):
        main.services.ADMIN_PASSWORD, main.services.MOCK_DATA, main.services.PHASE1_STATE_FILE = self.old
        self.temp.cleanup()

    def test_detail_includes_cast_crew_original_title_and_recommendations(self):
        calls = []

        async def fake_tmdb(path, params=None):
            calls.append((path, params))
            return ({
                "id": 42, "name": "测试剧", "original_name": "Test Show",
                "first_air_date": "2024-01-02", "vote_average": 8.5, "vote_count": 123,
                "overview": "简介", "poster_path": "/p.jpg", "backdrop_path": "/b.jpg",
                "genres": [{"id": 18, "name": "剧情"}],
                "seasons": [{"season_number": 1, "episode_count": 10}],
                "number_of_episodes": 10, "number_of_seasons": 1, "status": "Returning Series",
                "episode_run_time": [45], "original_language": "zh",
                "production_countries": [{"name": "中国"}],
                "created_by": [{"name": "主创甲", "profile_path": "/c.jpg"}],
                "credits": {
                    "cast": [{"name": "演员甲", "character": "主角", "profile_path": "/a.jpg"},
                             {"name": "", "character": "无名"}],
                    "crew": [{"name": "导演乙", "job": "Director"},
                             {"name": "制片丙", "job": "Producer"}],
                },
                "recommendations": {"results": [
                    {"id": 43, "name": "相关剧", "first_air_date": "2023-05-01",
                     "poster_path": "/r.jpg", "vote_average": 7.9},
                ]},
            }, "https://image.tmdb.org/t/p")

        with patch.object(main.services, "tmdb_request", fake_tmdb):
            response = self.client.get("/api/media/tv/42")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(calls[0][1].get("append_to_response"), "credits,recommendations")
        self.assertEqual(data["original_title"], "Test Show")
        self.assertEqual(data["cast"], [{"name": "演员甲", "character": "主角",
                                         "profile_url": "https://image.tmdb.org/t/p/w500/a.jpg"}])
        self.assertEqual([x["name"] for x in data["crew"]], ["主创甲", "导演乙"])
        self.assertEqual(data["recommendations"][0]["tmdb_id"], 43)
        self.assertEqual(data["recommendations"][0]["media_type"], "tv")
        self.assertEqual(data["runtime"], 45)
        self.assertEqual(data["countries"], ["中国"])

    def test_detail_without_credits_returns_empty_lists_not_fabricated(self):
        async def fake_tmdb(path, params=None):
            return ({"id": 7, "title": "测试片", "release_date": "2020-01-01"}, "")

        with patch.object(main.services, "tmdb_request", fake_tmdb):
            data = self.client.get("/api/media/movie/7").json()
        self.assertEqual(data["cast"], [])
        self.assertEqual(data["crew"], [])
        self.assertEqual(data["recommendations"], [])
        self.assertEqual(data["original_title"], "")

    def test_emby_movie_matched_and_web_url_only_from_public_env(self):
        def handler(request):
            self.assertIn("IncludeItemTypes=Movie", str(request.url))
            return httpx.Response(200, json={"Items": [{"Id": "movie-9", "ProviderIds": {"Tmdb": "9"}}]})

        real = httpx.AsyncClient

        async def fake_env():
            return {"EMBY_HOST": "http://embyserver:8096", "EMBY_API_KEY": "k"}

        with patch.dict("os.environ", {"EMBY_WEB_URL": "https://emby.example.org/"}), \
             patch.object(main.services, "read_horizon_env", fake_env), \
             patch.object(main.services.httpx, "AsyncClient",
                          side_effect=lambda *a, **kw: real(*a, transport=httpx.MockTransport(handler), **kw)):
            result = asyncio.run(main.get_emby_missing_data("movie", 9))
        self.assertTrue(result["matched"])
        self.assertEqual(result["emby_url"], "https://emby.example.org/web/index.html#!/item?id=movie-9")

    def test_emby_web_url_empty_without_public_env(self):
        self.assertEqual(main.emby_web_url({"EMBY_HOST": "http://embyserver:8096"}, "x1"), "")


if __name__ == "__main__":
    unittest.main()
