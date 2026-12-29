"""Approved examples 01–48. UI counterparts live in frontend/test_channel_identification.py.

Run with python -m pytest from the repo root so conftest isolates all on-disk state.
The GET/POST contract uses /api/channel-identification for progress and submission.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from collections import Counter
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import main


JOB = "/api/channel-identification"
ACTION = "/api/channel-actions"
REF = {"channel_id": "a", "message_id": 1}
BIND = {**REF, "action": "rematch", "media_type": "tv", "tmdb_id": 101}
NAME = "示例剧"
IMAGE = "https://image.invalid"


def tv(ident=101, year=2024, *, name=NAME, episodes=12, genre=18):
    return {"id": ident, "name": name, "first_air_date": f"{year}-01-01", "media_type": "tv",
            "genre_ids": [genre], "genres": [{"id": genre}], "number_of_episodes": episodes}


def version(ident=101, year=2024):
    return {"tmdb_id": ident, "title": NAME, "media_type": "tv", "year": str(year)}


def seed(title=NAME, mid=1, channel="a", **fields):
    item = {"id": mid, "title": title, "text": title, "link_status": "ok", "link_type": "quark",
            "link": f"https://pan.quark.cn/s/{channel}{mid}", **fields}
    main.CHANNEL_DB.upsert_message(channel, item)
    return item


def row(mid=1, channel="a"):
    return main.CHANNEL_DB.get_message(channel, mid)


def pending():
    seed(match_status="needs_confirmation", match_reason="同名版本",
         match_candidates=[version(), version(102, 2020)])


def candidates(result):
    items = result.get("match_candidates", [])
    return json.loads(items) if isinstance(items, str) else items


def confirm(result, *ids):
    assert result and result.get("match_status") == "needs_confirmation"
    assert result.get("tmdb_id") is None and result.get("match_reason")
    assert {c["tmdb_id"] for c in candidates(result)} == set(ids)


def matched(result, ident, year=2024, title=NAME):
    assert result and result.get("match_status") == "matched"
    assert (result["tmdb_id"], result["media_type"]) == (ident, "tv")
    assert (result["matched_title"], result["matched_year"]) == (title, str(year))
    assert not candidates(result)


def match(title=NAME, text=""):
    return asyncio.run(main.match_channel_message({"id": 1, "title": title, "text": text}, IMAGE))


def scan():
    asyncio.run(main.backfill_unmatched_channel_messages())


def reopen():
    main._CHANNEL_MATCH_CACHE.clear()
    main.services.CHANNEL_DB = main.ChannelDatabase(main.CHANNEL_DB_FILE)


def ok(response):
    assert response.status_code in (200, 202), response.text
    assert "application/json" in response.headers.get("content-type", ""), f"{response.url} returned the SPA instead of JSON"
    return response.json()


def status(client):
    return ok(client.get(JOB))


class Providers:
    """Scripted TMDB search + detail, and an offline OpenAI-compatible transport."""

    def __init__(self):
        self.settings = dict(main.DEFAULT_SETTINGS)
        self.search = {NAME: [tv()]}
        self.details = {}
        self.requests = []
        self.queries = []
        self.ai_requests = []
        self.ai_answer = {"title": NAME, "year": 2024, "season": 2, "episode": 8, "tmdb_id": 999999}
        self.transfer = AsyncMock(return_value={"created_count": 1})
        self.hook = None
        self.elapsed = 0
        self.duration = 15

    def configure(self, **settings):
        self.settings.update(settings)
        main.write_phase1_state({**main.read_phase1_state(), "settings": self.settings})

    def enable_fake_ai(self, **overrides):
        self.configure(**{"ai_identification_enabled": True, "ai_model": "fixture", "identification_ai_rps": 1000,
                          "ai_api_base_url": "https://ai.invalid/v1", "ai_api_key": "fixture-only", **overrides})

    async def tmdb(self, path, params=None):
        self.requests.append((path, params, time.monotonic()))
        if self.hook:
            await self.hook(path, params)
        if path == "search/multi":
            query = params["query"]
            self.queries.append(query)
            results = self.search.get(query, [])
            if isinstance(results, Exception):
                raise results
            return {"results": results}, IMAGE
        detail = self.details.get(path)
        if detail is None:
            for group in self.search.values():
                if isinstance(group, list):
                    detail = next((v for v in group if path == f"{v.get('media_type')}/{v.get('id')}"), None)
                    if detail:
                        break
        if not detail:
            raise main.HTTPException(404, "missing TMDB fixture")
        return detail, IMAGE

    async def send(self, request, **kwargs):
        assert request.url.host == "ai.invalid" and request.method == "POST", request.url
        self.ai_requests.append((json.loads(request.content), time.monotonic()))
        answer = self.ai_answer
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, int):
            return httpx.Response(answer, request=request, text="fixture-only")
        content = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
        return httpx.Response(200, request=request, json={"choices": [{"message": {"content": content}}]})


@pytest.fixture(autouse=True)
def remote(monkeypatch):
    providers = Providers()
    monkeypatch.setattr(main.services, "_CHANNEL_MATCH_CACHE", {})
    monkeypatch.setattr(main.services, "tmdb_request", providers.tmdb)
    monkeypatch.setattr(main.services, "read_horizon_env", AsyncMock(return_value={}))
    monkeypatch.setattr(main.services, "get_settings_data", AsyncMock(return_value=providers.settings))
    monkeypatch.setattr(main.services, "get_channels_data", AsyncMock(return_value={"a": {}, "b": {}}))
    monkeypatch.setattr(main.services, "ensure_channel_db_sync", Mock())
    monkeypatch.setattr(main.services, "create_media_transfer_task", providers.transfer)
    monkeypatch.setattr(main.services, "get_emby_missing_data", AsyncMock(return_value={"configured": False}))
    async def advance(seconds):
        providers.elapsed += seconds
        await asyncio.sleep(0)

    async def scripted_transport(_transport, request, **kwargs):
        try:
            return await providers.send(request, **kwargs)
        finally:
            providers.elapsed += providers.duration

    monkeypatch.setattr(main.services.channel_ai, 'now', lambda: time.time() + providers.elapsed)
    monkeypatch.setattr(main.services.channel_ai, 'sleep', advance)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", scripted_transport)
    return providers


@pytest.fixture
def client():
    # No lifespan: the production sync and download workers must stay stopped.
    client = TestClient(main.app)
    ok(client.post("/api/login", json={"username": main.ADMIN_USERNAME, "credential": main.ADMIN_PASSWORD}))
    yield client
    client.close()


def test_01_clean_query_and_quality(remote):
    raw = "《示例剧》 (2024) 4K HDR 更新至 EP08 [中字]"
    assert main.clean_channel_title(raw) == NAME
    result = match(raw)
    assert remote.queries == [NAME]
    matched(result, 101)
    evidence = result.get("evidence", {})
    assert (str(evidence.get("year")), evidence.get("episode")) == ("2024", 8)
    assert {"4K", "HDR"} <= set(evidence["quality"])


@pytest.mark.parametrize("title,text,source", [("更新 EP08", "示例剧 第二季 2024", "text"),
                                               ("示例剧 第二季 (2024) EP08", "广告 另一部剧 2022", "title")])
def test_02_body_fallback(remote, title, text, source):
    remote.search[NAME].append(tv(102, 2022))
    result = match(title, text)
    assert remote.queries == [NAME]
    matched(result, 101)
    evidence = result.get("evidence", {})
    assert (evidence.get("source"), evidence.get("season"), evidence.get("episode")) == (source, 2, 8)


@pytest.mark.parametrize("suffix,year", [("（2024）", "2024"), (" [2024]", "2024"), (" 2024", "2024"),
                                         (" EP2024", ""), (" S01E2024", "")])
def test_03_year_formats(suffix, year):
    assert main.explicit_title_year(NAME + suffix) == year
    assert main.clean_channel_title(NAME + suffix) == NAME


def test_04_season_year_hit(remote):
    remote.search[NAME] = [tv(102, 2019), tv(103, 2022), tv()]
    result = match("示例剧 2024 第2季 更新至第8集")
    assert remote.queries == [NAME]
    matched(result, 101)
    assert "2024" in result["match_reason"]


def test_05_season_year_conflict(remote):
    remote.search[NAME] = [tv(102, 2022), tv(103, 2023)]
    result = match("示例剧 第二季 (2024)")
    confirm(result, 102, 103)
    assert "年份" in result["match_reason"] and "2024" in result["match_reason"]


def test_06_no_year(remote):
    remote.search[NAME].append(tv(102, 2022))
    result = match("示例剧 更新 EP08")
    assert remote.queries == [NAME]
    confirm(result, 101, 102)


@pytest.mark.parametrize("hint,ident,reason", [("动漫", 102, "动画|动漫"), ("真人版", 101, "真人")])
def test_07_unique_type(remote, hint, ident, reason):
    remote.search[NAME].append(tv(102, genre=16))
    result = match(f"示例剧 {hint}")
    matched(result, ident)
    assert re.search(reason, result["match_reason"])


@pytest.mark.parametrize("hint,genres", [("动漫 真人版", [16, 18]), ("动漫", [16, 16]), ("真人版", [18, 18])])
def test_08_uncertain_type(remote, hint, genres):
    remote.search[NAME] = [tv(101 + i, genre=g) for i, g in enumerate(genres)]
    confirm(match(f"示例剧 {hint} 更新至EP8"), 101, 102)


@pytest.mark.parametrize("short,long,unique", [(12, 150, True), (12, 80, True), (80, 150, False),
                                               (12, None, False), (None, 150, False)])
def test_09_episode_bounds(remote, short, long, unique):
    remote.search[NAME] = [tv(101, episodes=short), tv(102, episodes=long, genre=16)]
    result = match("示例剧 更新至第80集")
    if unique:
        matched(result, 102)
    else:
        confirm(result, 101, 102)


def filtered(remote, reason):
    scan()
    assert not remote.requests and not remote.ai_requests
    assert row()["tmdb_id"] is None and row()["match_status"] in {"unmatched", "filtered"}
    assert re.search(reason, row()["match_reason"])


@pytest.mark.parametrize("title", ["短剧合集（100集）", "霸总归来 (80集)"])
def test_10_short_drama(remote, title):
    remote.search["霸总归来"] = [tv(name="霸总归来", episodes=150)]
    seed(title)
    filtered(remote, "短剧|集数")


@pytest.mark.parametrize("title,reason", [("某歌手 音乐专辑 FLAC", "音乐|非影视"), ("电子书 EPUB 小说", "书|非影视"),
                                           ("影视合集 100部", "合集"), ("本周合集", None)])
def test_11_resource_class(remote, title, reason):
    seed(title, text=title if reason else "片名：《示例剧》 第二季 (2024) EP08")
    if reason:
        filtered(remote, reason)
    else:
        scan()
        assert remote.queries == [NAME]
        matched(row(), 101)


@pytest.mark.parametrize("noise", ["", "https://example.invalid/ab12", "提取码: ab12 4K HDR"])
def test_12_no_title(remote, noise):
    seed(noise, text=noise)
    filtered(remote, "无.*标题|没有.*标题|标题.*空")


def test_13_persist_identity():
    seed("示例剧 (2024) 4K")
    scan()
    reopen()
    matched(row(), 101)
    assert row()["title"] == "示例剧 (2024) 4K"


@pytest.mark.parametrize("reverse", [False, True])
def test_14_popularity_and_ai_id(remote, reverse):
    remote.enable_fake_ai()
    remote.ai_answer = {"title": NAME, "tmdb_id": 102}
    remote.search[NAME] = [{**tv(102, 2021), "popularity": 99999}, tv()]
    if reverse:
        remote.search[NAME].reverse()
    seed()
    scan()
    reopen()
    confirm(row(), 101, 102)
    remote.transfer.assert_not_called()


def test_15_mapping_first(remote):
    db = main.CHANNEL_DB
    db.save_title_tmdb_mapping(NAME, version(102, 2021))
    remote.details["tv/102"] = tv(102, 2021)
    before = db.get_title_tmdb_mapping(NAME)
    seed("示例剧 1080P")
    scan()
    matched(row(), 102, 2021)
    assert db.get_title_tmdb_mapping(NAME) == before
    assert not remote.queries


@pytest.mark.parametrize("multiple", [False, True])
def test_16_subscription_priority(remote, multiple):
    entries = [version(102, 2021)] + ([version()] if multiple else [])
    main.write_phase1_state({"subscriptions": entries})
    remote.details["tv/102"] = tv(102, 2021)
    result = match()
    if multiple:
        confirm(result, 101, 102)
    else:
        matched(result, 102, 2021)
        assert "tv/102" in [path for path, *_ in remote.requests]
        assert "订阅" in result["match_reason"]


def test_17_ai_off(remote):
    assert not main.DEFAULT_SETTINGS["ai_identification_enabled"]
    remote.enable_fake_ai(ai_identification_enabled=False)
    remote.search[NAME].append(tv(102, 2021))
    seed()
    scan()
    assert not remote.ai_requests
    confirm(row(), 101, 102)


@pytest.mark.parametrize("missing", ["ai_api_base_url", "ai_api_key", "ai_model"])
def test_18_ai_incomplete(remote, missing):
    remote.enable_fake_ai(**{missing: ""})
    remote.search[NAME].append(tv(102, 2021))
    seed()
    scan()
    assert not remote.ai_requests
    confirm(row(), 101, 102)
    assert main.ai_usage_snapshot()['waiting'] == 1
    assert not remote.ai_requests


@pytest.mark.parametrize("has_results", [False, True])
def test_19_validate_ai_fields(remote, has_results):
    remote.enable_fake_ai()
    remote.search[NAME] = [tv(102, 2022), tv(103, episodes=6), tv()] if has_results else []
    seed("未知资源名 EP08")
    scan()
    assert remote.ai_requests and remote.queries == ["未知资源名", NAME]
    if has_results:
        matched(row(), 101)
    else:
        assert row()["tmdb_id"] is None and not candidates(row())
    assert all("999999" not in path for path, *_ in remote.requests)
    assert not main.CHANNEL_DB.get_tmdb_name_cache("tv", 999999)
    assert not main.CHANNEL_DB.get_title_tmdb_mapping("未知资源名")


@pytest.mark.parametrize("years", [(2021, 2022), (2024, 2024), (2021,)])
def test_20_ai_still_ambiguous(remote, years):
    remote.enable_fake_ai()
    remote.search[NAME] = [tv(i, y) for i, y in enumerate(years, 101)]
    seed("未知资源名")
    scan()
    assert remote.ai_requests and NAME in remote.queries
    confirm(row(), *range(101, 101 + len(years)))
    remote.transfer.assert_not_called()


def failed(mid, stage):
    item = row(mid)
    assert item["tmdb_id"] is None and item["match_status"] in {"unmatched", "failed", "needs_confirmation"}
    reason = item["match_reason"]
    assert re.search(stage, reason, re.I) and "fixture-only" not in reason
    assert len(reason.strip()) > 4


@pytest.mark.parametrize("answer", ["{broken", {"title": NAME, "year": [2024]}, 503, httpx.ReadTimeout("fixture-only")])
def test_21_ai_failure_isolation(remote, answer):
    remote.enable_fake_ai()
    remote.configure(identification_workers=1)
    remote.ai_answer = answer
    seed("未知资源名", 2, date="2024-01-02")
    seed(date="2024-01-01")
    scan()
    assert remote.ai_requests
    matched(row(), 101)
    failed(2, "AI")
    assert not main.CHANNEL_DB.get_title_tmdb_mapping("未知资源名")


@pytest.mark.parametrize("error", [httpx.ReadTimeout("fixture-only"), main.HTTPException(503, "fixture-only"), []])
def test_22_tmdb_failure(remote, error):
    main.write_phase1_state({"subscriptions": [version()]})
    main.CHANNEL_DB.save_title_tmdb_mapping(NAME, version())
    seed(tmdb_id=101, media_type="tv", matched_title=NAME, matched_year="2024")
    before = row(), main.CHANNEL_DB.get_title_tmdb_mapping(NAME), main.read_phase1_state()
    remote.search["故障剧"] = error
    seed("故障剧", 2)
    scan()
    assert remote.queries == ["故障剧"]
    assert (row(), main.CHANNEL_DB.get_title_tmdb_mapping(NAME), main.read_phase1_state()) == before
    failed(2, "TMDB")
    if error == []:
        assert re.search("无结果|未找到|无候选|未命中|没有", row(2)["match_reason"])


def test_23_invalid_candidates(remote):
    bad = [tv(i) for i in (0, -2, "123", True, 1.5, "not-an-id")]
    bad.extend([{"name": NAME, "media_type": "tv"}, {**tv(888), "media_type": "person"}])
    remote.search[NAME] = bad
    assert main.normalize_tmdb_results({"results": bad}, IMAGE) == []
    seed()
    scan()
    assert not row()["tmdb_id"] and not candidates(row())
    assert not main.CHANNEL_DB.get_title_tmdb_mapping(NAME)
    assert not main.CHANNEL_DB.list_tmdb_name_cache()
    assert all(path == "search/multi" for path, *_ in remote.requests)


@pytest.mark.parametrize("other_hint", [None, "真人版", "更新至第80集"])
def test_24_cross_channel_dedup(remote, other_hint):
    if other_hint:
        remote.search[NAME].append(tv(102, genre=16, episodes=150))
        seed("示例剧 动漫" if other_hint == "真人版" else "示例剧 更新至第8集")
        seed(f"示例剧 {other_hint}", channel="b")
        scan()
        if other_hint == "真人版":
            matched(row(), 102)
            matched(row(1, "b"), 101)
        else:
            confirm(row(), 101, 102)
            matched(row(1, "b"), 102)
    else:
        seed("示例剧（2024） EP08")
        seed("示例剧 (2024) EP08", channel="b")
        seed("示例剧 [2024] EP08", 2)
        scan()
        assert remote.queries == [NAME]
        for item in (row(), row(1, "b"), row(2)):
            matched(item, 101)


def test_25_year_isolation(remote):
    remote.search[NAME].append(tv(102, 2021))
    seed("示例剧 (2021)")
    seed("示例剧 (2024)", 2)
    scan()
    matched(row(), 102, 2021)
    matched(row(2), 101)
    assert remote.queries == [NAME, NAME]


@pytest.mark.parametrize("negative", [False, True])
@pytest.mark.parametrize("change", ["expiry", "rules", "input"])
def test_26_persistent_cache(remote, negative, change):
    remote.configure(identification_cache_ttl=1 if change == "expiry" else 3600,
                     identification_rules_version="a")
    remote.search[NAME] = [] if negative else [tv()]
    seed()
    scan()
    assert remote.queries == [NAME]
    reopen()
    remote.search[NAME] = [tv(102)]
    seed(mid=2)
    scan()
    assert remote.queries == [NAME], "reopening SQLite lost the fresh cache entry"
    if negative:
        failed(2, "TMDB")
    else:
        matched(row(2), 101)
    if change == "expiry":
        time.sleep(1.1)
    if change == "rules":
        remote.configure(identification_rules_version="b")
    seed("示例剧 (2024)" if change == "input" else NAME, 3)
    reopen()
    scan()
    assert remote.queries == [NAME, NAME]
    matched(row(3), 102)


async def wait_until(condition):
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


def local_api(client):
    # Preserve the caller's event loop for in-flight submissions and polling.
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver",
                             cookies=client.cookies)


def test_27_competing_sources(remote, client):
    item = seed()
    seed(mid=2)
    with main.CHANNEL_DB.connect() as db:
        db.executescript('''CREATE TABLE writes(mid INTEGER);
            CREATE TRIGGER count_writes AFTER UPDATE OF tmdb_id ON channel_messages
            WHEN NEW.tmdb_id IS NOT NULL BEGIN INSERT INTO writes VALUES(NEW.message_id); END;''')

    async def race():
        entered, release = asyncio.Event(), asyncio.Event()

        async def pause(path, params):
            if path == "search/multi":
                entered.set()
                await release.wait()

        remote.hook = pause
        async with local_api(client) as api:
            scheduled = asyncio.create_task(main.backfill_unmatched_channel_messages())
            await asyncio.wait_for(entered.wait(), 3)
            live = asyncio.create_task(main.match_synced_channel_message(item, None, IMAGE))
            try:
                response = await asyncio.wait_for(api.post(JOB, json=REF), 2)
                main.CHANNEL_DB.apply_manual_match("a", 2, version(102, 2021))
                assert ok(response)["status"] in {"running", "queued"}
            finally:
                release.set()
                await asyncio.gather(scheduled, live)

    asyncio.run(race())
    assert remote.queries == [NAME]
    matched(row(), 101)
    matched(row(2), 102, 2021)
    with main.CHANNEL_DB.connect() as db:
        assert sorted(x[0] for x in db.execute("SELECT mid FROM writes")) == [1, 2]


def test_28_capacity_and_rate(remote, client):
    remote.enable_fake_ai(identification_workers=2, identification_queue_size=3, identification_batch_size=4,
                          identification_tmdb_rps=20, identification_ai_rps=10)
    remote.ai_answer = [{"input_index": i, "title": "未收录剧"} for i in range(20)]
    for i in range(1, 41):
        seed(f"独立标题{i}", i)
    active = peak = 0

    async def measure(path, params):
        nonlocal active, peak
        active += 1
        peak = max(active, peak)
        await asyncio.sleep(0.005)
        active -= 1

    remote.hook = measure
    scan()
    assert 1 <= peak <= 2
    stamps = [t for _, _, t in remote.requests]
    assert len(stamps) == 80 and len(remote.ai_requests) == 4
    assert min(b - a for a, b in zip(stamps, stamps[1:])) >= 0.045
    report = status(client)
    assert report["total"] == report["completed"] == 40
    assert 0 < report["peak_queued"] <= 3 and 0 < report["peak_workers"] <= 2
    assert 0 < report["peak_batch"] <= 4


def test_29_resume_after_cancel(remote, client):
    remote.configure(identification_workers=1, identification_batch_size=1)
    for i in range(1, 4):
        seed(f"恢复剧{i}", i)
        remote.search[f"恢复剧{i}"] = [tv(i, name=f"恢复剧{i}")]

    async def interrupt():
        blocked = asyncio.Event()

        async def pause_second(path, params):
            if path == "search/multi" and remote.queries:
                blocked.set()
                await asyncio.Event().wait()

        remote.hook = pause_second
        task = asyncio.create_task(main.backfill_unmatched_channel_messages())
        await asyncio.wait_for(blocked.wait(), 3)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(interrupt())
    assert sum(bool(row(i)["tmdb_id"]) for i in range(1, 4)) == 1
    remote.hook = None
    reopen()
    scan()
    assert Counter(remote.queries) == Counter(["恢复剧1", "恢复剧2", "恢复剧3"])
    assert [row(i)["tmdb_id"] for i in range(1, 4)] == [1, 2, 3]
    assert status(client)["completed"] == 3


def test_30_exhaust_all_pages(remote):
    # Cross the legacy LIMIT 5000. All newest rows remain pending, even on a second pass.
    remote.configure(identification_batch_size=100)
    remote.search[NAME].append(tv(102, 2021))
    with main.CHANNEL_DB.connect() as db:
        db.executemany('''INSERT INTO channel_messages
            (channel_id,message_id,title,link,link_status,date,created_at,updated_at)
            VALUES('a',?,?,?,'ok','2025-01-01','2025-01-01','2025-01-01')''',
                       ((i, NAME, f"https://pan.quark.cn/s/a{i}") for i in range(1, 5001)))
    seed("示例剧 (2024)", 1, "b", date="2020-01-01")
    seed("故障剧", 2, "b", date="2020-01-01")
    page_sizes = []
    original_page = main.CHANNEL_DB.unmatched_identification_page
    def tracked_page(limit=100, after=None, retry_failed=True, **kwargs):
        page = original_page(limit, after, retry_failed, **kwargs)
        page_sizes.append((limit, len(page)))
        return page
    main.CHANNEL_DB.unmatched_identification_page = tracked_page
    scan()
    assert len(page_sizes) >= 51 and max(limit for limit, _ in page_sizes) <= 100
    assert max(size for _, size in page_sizes) <= 100
    matched(row(1, "b"), 101)
    assert row(2, "b")["match_reason"] and not row(2, "b")["tmdb_id"]
    with main.CHANNEL_DB.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM channel_messages WHERE match_status='needs_confirmation'").fetchone()[0] == 5000


def test_31_skip_invalid(remote):
    seed("无效分享", link_status="invalid")
    before = row()
    seed(mid=2)
    scan()
    assert remote.queries == [NAME] and row() == before
    matched(row(2), 101)


def test_32_partial_batch_failure(remote):
    remote.configure(identification_workers=1)
    seed("异常剧", 2, date="2025-01-01")
    seed(date="2024-01-01")
    remote.search["异常剧"] = ValueError("malformed provider data")
    scan()
    matched(row(), 101)
    failed(2, "解析|TMDB|识别")
    remote.search["异常剧"] = [tv(102, name="异常剧")]
    scan()
    matched(row(2), 102, title="异常剧")
    assert remote.queries.count(NAME) == 1


def test_33_empty_job(client, remote):
    current = ok(client.post(JOB, json={}))
    assert current["status"] in {"idle", "completed"}
    assert current["total"] == current["completed"] == current["queued"] == current["running"] == 0
    assert status(client)["running"] == 0 and not remote.requests


def test_34_running_job_reused(client, remote):
    seed()

    async def duplicate():
        blocked, release = asyncio.Event(), asyncio.Event()

        async def hold(path, params):
            blocked.set()
            await release.wait()

        remote.hook = hold
        async with local_api(client) as api:
            try:
                first = ok(await asyncio.wait_for(api.post(JOB, json={}), 2))
                await asyncio.wait_for(blocked.wait(), 2)
                second = ok(await asyncio.wait_for(api.post(JOB, json={}), 2))
                assert first["job_id"] and first["job_id"] == second["job_id"]
                assert second["status"] == "running" and second["running"] == 1
            finally:
                release.set()
            assert (await wait_for_job(api))["status"] == "completed"

    asyncio.run(duplicate())
    assert remote.queries == [NAME]


def test_35_global_pause(remote, client):
    remote.configure(tmdb_auto_match_enabled=False)
    item = seed()
    scan()
    asyncio.run(main.match_synced_channel_message(item, None, IMAGE))
    assert not remote.requests
    for result in (ok(client.post(JOB, json={})), status(client)):
        assert result["status"] == "paused" and result["last_error"]
    assert not remote.requests and not remote.ai_requests and not row()["tmdb_id"]


def test_35b_sync_gate_and_resource_classification(remote):
    remote.configure(tmdb_auto_match_enabled=False)
    main.write_phase1_state({**main.read_phase1_state(), "subscriptions": [version()]})
    item = {"id": 1, "title": NAME, "text": NAME, "link_status": "ok"}
    result = asyncio.run(main.match_synced_channel_message(item, None, IMAGE))
    assert result is None and not remote.requests

    remote.configure(tmdb_auto_match_enabled=True)
    item = {"id": 2, "title": NAME, "text": "音乐专辑 FLAC", "link_status": "ok"}
    result = asyncio.run(main.match_synced_channel_message(item, None, IMAGE))
    assert result and result["match_status"] == "filtered"
    assert "音乐" in result["match_reason"] and not remote.requests


def test_35c_single_identification_shares_scheduler(client, remote):
    seed()
    async def run():
        entered, release = asyncio.Event(), asyncio.Event()
        async def pause(path, params):
            if path == "search/multi":
                entered.set()
                await release.wait()
        remote.hook = pause
        async with local_api(client) as api:
            first = ok(await api.post(JOB, json=REF))
            await asyncio.wait_for(entered.wait(), 2)
            second = ok(await api.post(JOB, json=REF))
            full = ok(await api.post(JOB, json={}))
            assert second["job_id"] == full["job_id"] == first["job_id"]
            assert second["status"] == "running" and second["running"] == 1
            release.set()
            await wait_until(lambda: row()["tmdb_id"] == 101)
    asyncio.run(run())
    assert remote.queries == [NAME]
    assert status(client)["status"] == "completed"


def test_36_progress_snapshot(remote, client):
    remote.configure(identification_workers=2, identification_queue_size=2, identification_batch_size=40,
                     identification_tmdb_rps=500)
    for i in range(1, 101):
        title = f"进度剧{i}"
        seed(title, i, date=f"2025-01-01T00:{i // 60:02}:{i % 60:02}Z")
        remote.search[title] = [tv(i, name=title)]

    async def observe():
        count = 0
        release = asyncio.Event()

        async def scripted(path, params):
            nonlocal count
            if path != "search/multi":
                return
            count += 1
            if 25 < count <= 35:
                remote.search[params["query"]].append(tv(200 + count, name=params["query"]))
            elif 35 < count <= 38:
                raise main.HTTPException(503, "offline")
            elif count > 38:
                await release.wait()

        remote.hook = scripted
        async with local_api(client) as api:
            task = asyncio.create_task(main.backfill_unmatched_channel_messages())
            try:
                await wait_until(lambda: count >= 39)
                # A second worker may still be committing the last item in this batch.
                async with asyncio.timeout(4):
                    while ok(await api.get(JOB))["completed"] < 38:
                        await asyncio.sleep(0.02)
                previous = 0
                for _ in range(2):
                    report = ok(await api.get(JOB))
                    assert report["status"] == "running" and report["total"] == 100
                    assert report["completed"] >= previous
                    previous = report["completed"]
                assert previous == 38 and report["queued"] + report["running"] >= 2
                assert (report["matched"], report["needs_confirmation"], report["failed"]) == (25, 10, 3)
                assert report["last_error"]
            finally:
                release.set()
                await task

    asyncio.run(observe())
    reopen()
    assert status(client)["completed"] == 100


async def wait_for_job(api):
    async with asyncio.timeout(5):
        while True:
            report = ok(await api.get(JOB))
            if report["status"] in {"failed", "completed"}:
                return report
            await asyncio.sleep(0.02)


def test_37_failed_job_and_retry(remote, client):
    seed()
    remote.search[NAME] = main.HTTPException(503, "offline")
    scan()
    report = status(client)
    assert report["status"] == "failed" and report["failed"] == 1
    assert report["stage"].lower() == "tmdb" and report["last_error"]
    remote.search[NAME] = [tv()]

    async def retry():
        async with local_api(client) as api:
            ok(await api.post(JOB, json={"retry_failed": True}))
            await wait_until(lambda: row()["tmdb_id"] == 101)
            result = await wait_for_job(api)
            assert result["status"] == "completed" and result["matched"] == 1
            assert result["failed"] == result["needs_confirmation"] == 0

    asyncio.run(retry())


def test_37_mixed_retry_only_failed_rows(remote, client):
    seed()
    seed("故障剧", mid=2)
    remote.search["故障剧"] = main.HTTPException(503, "offline")

    async def submit(payload):
        async with local_api(client) as api:
            ok(await api.post(JOB, json=payload))
            return await wait_for_job(api)

    first = asyncio.run(submit({}))
    assert first["status"] == "completed" and first["completed"] == first["total"] == 2
    assert first["matched"] == first["failed"] == 1 and first["last_error"]
    matched(row(), 101)
    assert row(2)["match_status"] == "failed"
    completed_before = row()

    # A new arrival distinguishes a failed-only retry from another full backfill.
    seed("新到剧", mid=3)
    new_before = row(3)
    remote.search["新到剧"] = [tv(303, name="新到剧")]
    remote.search["故障剧"] = [tv(202, name="故障剧")]
    remote.queries.clear()
    retry = asyncio.run(submit({"retry_failed": True}))
    assert retry["status"] == "completed" and retry["failed"] == 0
    matched(row(2), 202, title="故障剧")
    assert row() == completed_before
    assert remote.queries == ["故障剧"]
    assert row(3) == new_before
    assert retry["total"] == retry["completed"] == retry["matched"] == 1


def test_38_scope_and_counts(remote, client):
    pending()
    seed(mid=2, channel="b")
    url = "/api/channel-messages?tab=unmatched&page_size=1"
    data = ok(client.get(url))
    assert data["total"] == data["pages"] == 2

    async def single():
        async with local_api(client) as api:
            assert ok(await api.post(JOB, json=REF))["total"] == 1
            assert (await wait_for_job(api))["status"] == "completed"

    asyncio.run(single())
    assert not row(2, "b")["tmdb_id"]
    data = ok(client.get(url))
    assert data["total"] == data["counts"]["unmatched"] == data["pages"] == 1
    assert data["items"][0]["channel_id"] == "b"


def database_dump():
    # Includes future job/queue tables without requiring their implementation names.
    with main.CHANNEL_DB.connect() as db:
        return list(db.iterdump())


def snapshot():
    db = main.CHANNEL_DB
    with db.connect() as con:
        mappings = [tuple(r) for r in con.execute("SELECT * FROM title_tmdb_mapping ORDER BY normalized_title")]
        messages = [tuple(r) for r in con.execute("SELECT * FROM channel_messages ORDER BY channel_id,message_id")]
    return messages, mappings, db.list_tmdb_name_cache(), main.read_phase1_state(), db.list_media_tasks()


def test_39_confirm_candidate(client):
    pending()
    ok(client.post(ACTION, json={**BIND, **version()}))
    reopen()
    matched(row(), 101)
    mapping = main.CHANNEL_DB.get_title_tmdb_mapping(NAME)
    assert (mapping["tmdb_id"], mapping["media_type"], mapping["year"]) == (101, "tv", "2024")


@pytest.mark.parametrize("search", [False, True])
@pytest.mark.parametrize("exists", [False, True])
def test_40_verified_correction(client, remote, search, exists):
    pending()
    before = snapshot()
    body = {**BIND, "tmdb_id": 303}
    if search:
        body.update(title="旧搜索标题", year="2000")
    if exists:
        remote.details["tv/303"] = tv(303, 2023, name="规范片名")
    response = client.post(ACTION, json=body)
    assert "tv/303" in [path for path, *_ in remote.requests]
    if exists:
        ok(response)
        matched(row(), 303, 2023, "规范片名")
        assert main.CHANNEL_DB.get_title_tmdb_mapping(NAME)["tmdb_id"] == 303
    else:
        assert response.status_code == 404
        assert snapshot() == before


@pytest.mark.parametrize("ident,kind", [(999, "tv"), (0, "tv"), (-1, "tv"), ("101", "tv"),
                                        (True, "tv"), (101, "person"), (102, "movie")])
def test_41_reject_bad_binding(client, remote, ident, kind):
    pending()
    before = snapshot()
    result = client.post(ACTION, json={**BIND, "tmdb_id": ident, "media_type": kind, "title": "伪造标题"})
    assert result.status_code in (400, 404, 409)
    assert snapshot() == before and not remote.transfer.called


def test_42_confirm_then_explicit_transfer(remote, client):
    pending()
    ok(client.post(ACTION, json=BIND))
    matched(row(), 101)
    assert not main.read_phase1_state().get("subscriptions")
    assert not main.CHANNEL_DB.list_media_tasks()
    remote.transfer.assert_not_called()
    response = ok(client.post(ACTION, json={**REF, "action": "transfer"}))
    assert response["queued"] and response["status"] == "queued"
    remote.transfer.assert_awaited_once()
    assert remote.transfer.await_args.kwargs["tmdb_id"] == 101


def test_43_transfer_waits(remote, client):
    pending()
    before = main.read_phase1_state().get("subscriptions", [])
    result = ok(client.post(ACTION, json={**REF, "action": "transfer"}))
    assert result["status"] == "waiting" and "版本" in result["message"]
    confirm(row(), 101, 102)
    assert len(main.CHANNEL_DB.list_match_confirmations()) == 1
    assert main.read_phase1_state().get("subscriptions", []) == before
    assert not main.CHANNEL_DB.list_media_tasks()
    remote.transfer.assert_not_called()


@pytest.mark.parametrize("subscribed,ai", [(False, False), (False, True), (True, False)])
def test_44_transfer_rules(remote, subscribed, ai):
    entries = [version()] if subscribed else []
    main.write_phase1_state({"subscriptions": entries})
    if ai:
        remote.enable_fake_ai()
    seed("未知资源名" if ai else NAME)
    scan()
    matched(row(), 101)
    assert bool(remote.ai_requests) == ai
    assert main.read_phase1_state()["subscriptions"] == entries
    if not remote.transfer.called:
        # Exercise the normal automatic transfer pass even if backfill only populates matches.
        asyncio.run(main.auto_transfer_channel_rows([row()]))
    if subscribed:
        remote.transfer.assert_awaited_once()
        assert remote.transfer.await_args.kwargs["tmdb_id"] == 101
        assert remote.transfer.await_args.kwargs["source"] == "auto"
    else:
        remote.transfer.assert_not_called()
    assert main.read_phase1_state()["subscriptions"] == entries


def test_45_preserve_until_correction(remote, client):
    main.CHANNEL_DB.save_title_tmdb_mapping(NAME, version(102, 2021))
    remote.details["tv/102"] = tv(102, 2021)
    seed(tmdb_id=102, matched_title=NAME, media_type="tv", matched_year="2021", match_status="matched")
    before = snapshot()
    scan()
    scan()
    assert snapshot() == before
    assert main.CHANNEL_DB.apply_tmdb_match([("a", 1)], version()) == 0
    assert snapshot() == before
    ok(client.post(ACTION, json=BIND))
    matched(row(), 101)
    assert main.CHANNEL_DB.get_title_tmdb_mapping(NAME)["tmdb_id"] == 101


def test_46_sqlite_retry(remote):
    seed("写入故障剧", 2, date="2025-01-01")
    seed(date="2024-01-01")
    remote.search["写入故障剧"] = [tv(102, name="写入故障剧")]
    with main.CHANNEL_DB.connect() as db:
        db.executescript('''CREATE TABLE attempted(mid INTEGER);
            CREATE TRIGGER fail_match AFTER UPDATE ON channel_messages
            WHEN NEW.message_id=2 AND NEW.tmdb_id IS NOT NULL BEGIN
              INSERT INTO attempted VALUES(2);
              SELECT RAISE(ABORT, 'database is locked');
            END;''')
    scan()
    matched(row(), 101)
    failed(2, "数据库|SQLite|写入")
    with main.CHANNEL_DB.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM attempted").fetchone()[0] == 0
        db.execute("DROP TRIGGER fail_match")
    reopen()
    scan()
    matched(row(2), 102, title="写入故障剧")
    assert remote.queries.count(NAME) == 1


@pytest.mark.parametrize("method,url,payload", [("GET", JOB, None), ("POST", JOB, {}), ("POST", ACTION, BIND)])
def test_47_requires_auth(remote, method, url, payload):
    pending()
    before = snapshot()
    original = database_dump()
    guest = TestClient(main.app)
    try:
        response = guest.request(method, url, json=payload)
    finally:
        guest.close()
    assert response.status_code == 401
    assert snapshot() == before and not remote.requests
    remote.transfer.assert_not_called()
    assert database_dump() == original


@pytest.mark.parametrize("path,payload,code", [
    (ACTION, {**BIND, "channel_id": ""}, 400), (ACTION, {**BIND, "message_id": None}, 400),
    (ACTION, {**BIND, "message_id": 999}, 404), (ACTION, {**BIND, "action": "unknown"}, 400),
    (ACTION, {**BIND, "media_type": "person"}, 400), (JOB, {"channel_id": "a"}, 400),
    (JOB, {"message_id": 1}, 400), (JOB, {**REF, "message_id": 999}, 404),
])
def test_48_invalid_request(client, remote, path, payload, code):
    pending()
    before = snapshot()
    original = database_dump()
    response = client.post(path, json=payload)
    assert response.status_code == code and response.json()["detail"]
    assert snapshot() == before and not remote.transfer.called
    assert database_dump() == original


def ai_inputs(remote, request=0):
    prompt = remote.ai_requests[request][0]['messages'][0]['content']
    return json.loads(prompt.splitlines()[-1])


def test_backfill_identifies_same_show_group_once(remote):
    remote.enable_fake_ai(identification_batch_size=1)
    remote.search[NAME] = [tv(101, episodes=12), tv(102, episodes=150)]
    seed('待识别剧 S01E08')
    seed('待识别剧 S02E80', 2)
    seed('待识别剧 S02E81', 3)
    scan()
    assert len(remote.ai_requests) == 1
    assert ai_inputs(remote) == [{'input_index': 0, 'title': '待识别剧'}]
    assert remote.queries == ['待识别剧', NAME]
    confirm(row(), 101, 102)
    matched(row(2), 102)
    matched(row(3), 102)
    assert main.CHANNEL_DB.get_identification_job()['completed'] == 3


def test_ai_year_evidence_is_not_shared(remote):
    remote.enable_fake_ai()
    remote.search[NAME].append(tv(102, 2025))
    seed('年播剧 2024 第3集')
    seed('年播剧 2025 第4集', 2)
    scan()
    assert len(remote.ai_requests) == len(ai_inputs(remote)) == 1
    matched(row(), 101)
    matched(row(2), 102, 2025)


def test_ai_batch_maps_results_by_explicit_input_index(remote):
    remote.enable_fake_ai(ai_batch_initial_size=10, ai_batch_min_size=5, ai_batch_max_size=50, identification_batch_size=3, identification_queue_size=2, identification_tmdb_rps=1000)
    for i in range(20):
        seed(f'来源剧{i}', i + 1)
        remote.search[f'正式剧{i}'] = [tv(i + 100, name=f'正式剧{i}')]
    async def batch_answer(request, **kwargs):
        payload = json.loads(request.content)
        remote.ai_requests.append((payload, time.monotonic()))
        inputs = json.loads(payload["messages"][0]["content"].splitlines()[-1])
        content = [{"input_index": item["input_index"], "title": f"正式剧{item['title'].removeprefix('来源剧')}"} for item in reversed(inputs)]
        return httpx.Response(200, request=request, json={"choices": [{"message": {"content": json.dumps(content, ensure_ascii=False)}}]})
    remote.send = batch_answer
    scan()
    assert len(remote.ai_requests) == 2 and len(ai_inputs(remote)) == 10
    for i in range(20):
        matched(row(i + 1), i + 100, title=f'正式剧{i}')
    assert main.ai_usage_snapshot()['identified_titles'] == 20


@pytest.mark.parametrize('indexes', [[0, 0], [0], [1, 2], [False, 1]])
def test_only_unambiguous_indices_bind(remote, indexes):
    remote.enable_fake_ai()
    remote.ai_answer = [{'input_index': index, 'title': NAME} for index in indexes]
    seed('待识别甲')
    seed('待识别乙', 2)
    scan()
    assert len(remote.ai_requests) == 3
    expected = [101, None] if indexes == [0] else [None, 101] if indexes == [False, 1] else [None, None]
    assert [row(i)['tmdb_id'] for i in (1, 2)] == expected
    assert not main.CHANNEL_DB.get_title_tmdb_mapping("待识别甲")


def test_ai_budget_stops_requests_at_limit(remote, monkeypatch, client):
    day = '2026-01-01'
    monkeypatch.setattr(main.services.channel_ai, 'usage_day', lambda: day)
    remote.enable_fake_ai(ai_daily_request_budget=1, identification_ai_rps=1000)
    remote.ai_answer = [{'input_index': i, 'title': NAME} for i in range(20)]
    results = asyncio.run(main.ai_identify_channel_titles([f'预算剧{i}' for i in range(21)], IMAGE))
    assert len(remote.ai_requests) == 1 and results[-1]['deferred']
    usage = ok(client.get('/api/diagnostics'))['ai_usage']
    assert usage['requests'] == 1 and usage['remaining'] == 0 and usage['paused_reason']
    day = '2026-01-02'
    remote.ai_answer = {'title': NAME}
    assert asyncio.run(main.ai_identify_channel_title('预算剧20', IMAGE))['title'] == NAME
    assert len(remote.ai_requests) == 2 and main.ai_usage_snapshot()['requests'] == 1


def test_ai_transient_failures_are_not_cached(remote, monkeypatch):
    remote.enable_fake_ai(identification_ai_rps=1000)
    remote.ai_answer = 503
    now = time.time()
    monkeypatch.setattr(time, 'time', lambda: now)
    assert asyncio.run(main.ai_identify_channel_title('缓存剧 2024 EP02', IMAGE))['error']
    assert len(remote.ai_requests) == 3
    reopen()
    remote.elapsed += 300
    now += 1
    assert asyncio.run(main.ai_identify_channel_title('缓存剧 2025 EP03', IMAGE))['error']
    assert len(remote.ai_requests) == 6 and main.ai_usage_snapshot()['cache_hits'] == 0


def test_filtered_channel_message_never_calls_ai(remote):
    remote.enable_fake_ai()
    seed('已滤剧', match_status='filtered')
    seed('待识别剧 第2集', 2, text='音乐专辑 FLAC')
    seed(NAME, 3)
    scan()
    asyncio.run(main.match_synced_channel_message({'title': '已滤剧'}, row(), IMAGE))
    assert remote.ai_requests == []
    assert row()['match_status'] == row(2)['match_status'] == 'filtered'
    matched(row(3), 101)


@pytest.mark.parametrize('code, calls', [(429, 1), (503, 2)])
def test_ai_pauses_round(remote, code, calls):
    remote.enable_fake_ai(ai_failure_threshold=2, identification_ai_rps=1000)
    remote.ai_answer = code
    results = asyncio.run(main.ai_identify_channel_titles([f'熔断剧{i}' for i in range(41)], IMAGE))
    assert len(remote.ai_requests) == calls and results[-1]['deferred']
    assert '暂停' in main.ai_usage_snapshot()['paused_reason']
    remote.elapsed += 300
    remote.ai_answer = {'title': NAME}
    seed('熔断剧40')
    scan()
    matched(row(), 101)
    assert len(remote.ai_requests) == calls + 1 and not main.ai_usage_snapshot()['paused_reason']


def test_ai_priority_and_pending_preservation(remote):
    remote.enable_fake_ai()
    main.write_phase1_state({**main.read_phase1_state(), 'subscriptions': [{'title': '订阅剧', 'tmdb_id': 999, 'media_type': 'tv'}]})
    seed('旧失败', match_status='failed')
    seed('待确认剧', 2, match_status='needs_confirmation', match_reason='同名版本', match_candidates=[version()])
    seed('最近剧', 3, date=main.datetime.now(main.timezone.utc).isoformat(), match_status='failed')
    seed('订阅剧', 4, match_status='failed')
    remote.ai_answer = 429
    scan()
    assert [x['title'] for x in ai_inputs(remote)] == ['订阅剧', '最近剧', '待确认剧', '旧失败']
    confirm(row(2), 101)


def test_ai_settings_validation_and_zero_budget(client, remote):
    remote.enable_fake_ai()
    assert main.DEFAULT_SETTINGS['ai_daily_request_budget'] == 300
    for invalid in [{'ai_daily_request_budget': -1}, {'ai_failure_threshold': 0}, {'ai_daily_request_budget': True}]:
        assert client.put('/api/settings', json=invalid).status_code == 400
    settings = ok(client.put('/api/settings', json={'ai_daily_request_budget': 0, 'ai_failure_threshold': 2}))
    assert settings['ai_failure_threshold'] == 2 and main.ai_usage_snapshot()['budget_exhausted']
    assert asyncio.run(main.ai_identify_channel_title('零额度剧', IMAGE))['deferred']
    assert not remote.ai_requests
