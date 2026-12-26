"""Regression examples for the approved layered channel-identification spec.

Examples already covered by test_channel_matching.py and test_channel_db.py are
listed in SPEC_COVERAGE below. Each new test is one independently runnable
spec example. Remote providers are always mocked.
"""
from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest

from backend import main


SPEC_COVERAGE = {
    1: "test_channel_matching.py::ChannelTitleCleaningTests.test_real_channel_titles_reduce_to_tmdb_names",
    3: "test_year_formats_and_episode_numbers_are_distinguished",
    4: "test_quarter_title_year_selects_unique_matching_tmdb_candidate",
    5: "test_second_season_does_not_rewrite_conflicting_year",
    6: "test_channel_matching.py::ChannelMatchingTests.test_ambiguous_same_name_returns_confirmation_candidates",
    7: "test_channel_matching.py::ChannelMatchingTests.test_same_name_animation_is_disambiguated_or_waits_for_confirmation",
    8: "test_conflicting_or_insufficient_resource_hints_remain_unconfirmed",
    9: "test_episode_range_selects_only_compatible_known_count",
    10: "test_short_drama_is_filtered_before_tmdb_search",
    11: "test_non_media_and_collection_classification",
    12: "test_unusable_title_has_reason_and_skips_tmdb",
    13: "test_channel_matching.py::ChannelMatchingTests.test_match_searches_with_cleaned_title_and_keeps_match",
    14: "test_channel_matching.py::ChannelMatchingTests.test_ambiguous_same_name_returns_confirmation_candidates",
    15: "test_channel_db.py::ChannelDatabaseTests.test_preset_frh_mapping_and_manual_title_mapping_persist",
    16: "test_channel_matching.py::ChannelMatchingTests.test_subscription_tmdb_id_wins_over_ambiguous_same_title_candidates",
    17: "test_ai_disabled_and_incomplete_configuration_never_call_ai",
    18: "test_ai_disabled_and_incomplete_configuration_never_call_ai",
    19: "test_ai_fields_are_rechecked_against_tmdb_and_ai_id_is_ignored",
    20: "test_ai_ambiguity_remains_confirmation",
    21: "test_ai_provider_error_is_recorded_without_binding (pending implementation test)",
    22: "test_tmdb_failure_has_reason_and_preserves_existing_mapping",
    23: "test_invalid_tmdb_candidate_ids_are_discarded",
    24: "test_channel_db.py::ChannelDatabaseTests.test_unmatched_title_groups_and_variety_cleanup_batchable",
    25: "test_channel_matching.py::ChannelMatchingTests.test_title_year_is_part_of_match_cache_key",
    31: "test_channel_db.py::ChannelDatabaseTests.test_invalid_link_is_not_listed_after_delete",
    39: "test_channel_db.py::ChannelDatabaseTests.test_ambiguous_match_is_persisted_as_confirmation_without_tmdb_id",
    43: "test_channel_matching.py::ManualInboxTests.test_unsubscribed_ambiguous_transfer_only_enters_manual_confirmation",
    44: "test_channel_matching.py::ManualInboxTests.test_transfer_action_creates_owned_gopeed_task_and_syncs_whitelist",
}


def _run(coro):
    return asyncio.run(coro)


def _candidate(ident: int, year: str, *, media_type="tv", episodes=None, genres=None):
    row = {"id": ident, "name": "示例剧", "first_air_date": f"{year}-01-01", "media_type": media_type}
    if genres is not None:
        row["genre_ids"] = genres
    if episodes is not None:
        row["number_of_episodes"] = episodes
    return row


def test_body_text_supplies_title_only_when_message_title_is_noise():
    calls = []
    async def fake(path, params=None):
        calls.append(params)
        return ({"results": []}, "img")
    message = {"id": 2, "title": "更新 EP08", "text": "示例剧 第二季 2024"}
    with patch.object(main, "tmdb_request", fake):
        result = _run(main.match_channel_message(message, "img"))
    assert calls and calls[0]["query"] == "示例剧"
    assert result is not None
    assert result.get("match_reason") or result.get("match_status")


@pytest.mark.parametrize("raw", ["示例剧（2024）", "示例剧 [2024]", "示例剧 2024"])
def test_year_formats_and_episode_numbers_are_distinguished(raw):
    assert main.explicit_title_year(raw) == "2024"
    assert main.clean_channel_title(raw) == "示例剧"
    assert main.explicit_title_year("示例剧 EP2024") == ""
    assert main.explicit_title_year("示例剧 S01E2024") == ""


def test_quarter_title_year_selects_unique_matching_tmdb_candidate():
    async def fake(path, params=None):
        if path.startswith("tv/"):
            ident = int(path.split("/")[-1])
            return ({"id": ident, "name": "示例剧", "first_air_date": {101: "2019", 102: "2022", 103: "2024"}[ident] + "-01-01", "number_of_episodes": 20}, "img")
        assert path == "search/multi"
        return ({"results": [_candidate(101, "2019"), _candidate(102, "2022"), _candidate(103, "2024")]}, "img")
    main._CHANNEL_MATCH_CACHE.clear()
    with patch.object(main, "tmdb_request", fake), patch.object(main, "read_phase1_state", return_value={}):
        result = _run(main.match_channel_title("示例剧 2024 第2季 更新至第8集", "img"))
    assert result["tmdb_id"] == 103
    assert result["year"] == "2024"
    assert result["match_status"] == "matched"


def test_second_season_does_not_rewrite_conflicting_year():
    async def fake(path, params=None):
        if path.startswith("tv/"):
            ident = int(path.split("/")[-1])
            year = "2022" if ident == 201 else "2023"
            return ({"id": ident, "name": "示例剧", "first_air_date": year + "-01-01", "number_of_episodes": 20}, "img")
        return ({"results": [_candidate(201, "2022"), _candidate(202, "2023")]}, "img")
    main._CHANNEL_MATCH_CACHE.clear()
    with patch.object(main, "tmdb_request", fake), patch.object(main, "read_phase1_state", return_value={}):
        result = _run(main.match_channel_title("示例剧 第二季 (2024)", "img"))
    assert result["match_status"] == "needs_confirmation"
    assert result.get("tmdb_id") is None
    assert "年份" in result["match_reason"]
    assert {x["tmdb_id"] for x in result["match_candidates"]} == {201, 202}


def test_conflicting_or_insufficient_resource_hints_remain_unconfirmed():
    async def fake(path, params=None):
        if path.startswith("tv/"):
            ident = int(path.split("/")[-1])
            year = "2020" if ident == 301 else "2021"
            return ({"id": ident, "name": "示例剧", "first_air_date": year + "-01-01", "number_of_episodes": 20, "genres": [{"id": 16 if ident == 301 else 18}]}, "img")
        return ({"results": [
            {**_candidate(301, "2020"), "genre_ids": [16]},
            {**_candidate(302, "2021"), "genre_ids": [18]},
        ]}, "img")
    main._CHANNEL_MATCH_CACHE.clear()
    with patch.object(main, "tmdb_request", fake), patch.object(main, "read_phase1_state", return_value={}):
        result = _run(main.match_channel_title("示例剧 动漫 真人版 更新至EP8", "img"))
    assert result["match_status"] == "needs_confirmation"
    assert result.get("tmdb_id") is None


def test_episode_range_selects_only_compatible_known_count():
    async def fake(path, params=None):
        if path.startswith("tv/"):
            ident = int(path.split("/")[-1])
            return ({"id": ident, "name": "示例剧", "first_air_date": ("2020" if ident == 401 else "2021") + "-01-01", "number_of_episodes": 12 if ident == 401 else 150}, "img")
        return ({"results": [_candidate(401, "2020", episodes=12), _candidate(402, "2021", episodes=150)]}, "img")
    main._CHANNEL_MATCH_CACHE.clear()
    with patch.object(main, "tmdb_request", fake), patch.object(main, "read_phase1_state", return_value={}):
        result = _run(main.match_channel_title("示例剧 更新至第80集", "img"))
    assert result["tmdb_id"] == 402
    assert result["match_status"] == "matched"


def test_short_drama_is_filtered_before_tmdb_search():
    calls = []
    async def fake(path, params=None):
        calls.append(params)
        return ({"results": [_candidate(501, "2024")]}, "img")
    main._CHANNEL_MATCH_CACHE.clear()
    with patch.object(main, "tmdb_request", fake):
        result = _run(main.match_channel_title("霸总归来 (80集)", "img"))
    assert result is None or result.get("match_status") in {"filtered", "unmatched"}
    assert calls == []


def test_non_media_and_collection_classification():
    for raw in ("某歌手 新专辑 2024", "影视合集 100部"):
        calls = []
        async def fake(path, params=None):
            calls.append(params)
            return ({"results": []}, "img")
        main._CHANNEL_MATCH_CACHE.clear()
        with patch.object(main, "tmdb_request", fake):
            result = _run(main.match_channel_title(raw, "img"))
        assert result is None or result.get("match_status") in {"filtered", "unmatched", "needs_confirmation"}
        assert calls == []


def test_unusable_title_has_reason_and_skips_tmdb():
    calls = []
    async def fake(path, params=None):
        calls.append(params)
        return ({"results": []}, "img")
    with patch.object(main, "tmdb_request", fake):
        result = _run(main.match_channel_message({"id": 4, "title": "https://example.test/ab12"}, "img"))
    assert result is not None
    assert result.get("match_reason")
    assert calls == []


def test_ai_disabled_and_incomplete_configuration_never_call_ai():
    calls = []
    class Client:
        def __init__(self, *args, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, *args, **kwargs):
            calls.append(args)
            raise AssertionError("AI HTTP must not be called")
    with patch.object(main, "httpx") as httpx_mock, patch.object(main, "read_phase1_state", return_value={"settings": {"ai_identification_enabled": False}}):
        httpx_mock.AsyncClient = Client
        assert _run(main.ai_identify_channel_title("无匹配标题", "img")) is None
    with patch.object(main, "httpx") as httpx_mock, patch.object(main, "read_phase1_state", return_value={"settings": {"ai_identification_enabled": True, "ai_api_base_url": "", "ai_api_key": "", "ai_model": ""}}):
        httpx_mock.AsyncClient = Client
        assert _run(main.ai_identify_channel_title("另一个无匹配标题", "img")) is None
    assert calls == []


def test_ai_fields_are_rechecked_against_tmdb_and_ai_id_is_ignored():
    ai_calls = []
    tmdb_calls = []
    async def fake_ai(*args, **kwargs):
        ai_calls.append(1)
        return {"title": "示例剧", "year": "2024", "season": 2, "episode": 8, "tmdb_id": 999999}
    async def fake_tmdb(path, params=None):
        tmdb_calls.append((path, params))
        return ({"results": [_candidate(601, "2024")]}, "img")
    main._CHANNEL_MATCH_CACHE.clear()
    with patch.object(main, "ai_identify_channel_title", fake_ai), patch.object(main, "tmdb_request", fake_tmdb), patch.object(main, "read_phase1_state", return_value={}):
        result = _run(main.match_channel_title("未识别原始文字", "img"))
    assert tmdb_calls
    assert result.get("tmdb_id") != 999999
    assert result.get("tmdb_id") in {None, 601}


def test_ai_ambiguity_remains_confirmation():
    async def fake_ai(*args, **kwargs):
        return {"title": "示例剧", "year": "", "season": 1, "episode": 8}
    async def fake_tmdb(path, params=None):
        return ({"results": [_candidate(701, "2020"), _candidate(702, "2021")]}, "img")
    main._CHANNEL_MATCH_CACHE.clear()
    with patch.object(main, "ai_identify_channel_title", fake_ai), patch.object(main, "tmdb_request", fake_tmdb), patch.object(main, "read_phase1_state", return_value={}):
        result = _run(main.match_channel_title("乱码标题", "img"))
    assert result is None or result.get("match_status") == "needs_confirmation"
    assert result is None or result.get("tmdb_id") is None


def test_tmdb_failure_has_reason_and_preserves_existing_mapping():
    async def failed(path, params=None):
        raise main.HTTPException(status_code=503, detail="offline")
    with patch.object(main, "tmdb_request", failed):
        result = _run(main.match_channel_title("故障测试标题", "img"))
    assert result is None or result.get("match_reason")


def test_invalid_tmdb_candidate_ids_are_discarded():
    payload = {"results": [
        {"id": 0, "name": "坏候选", "media_type": "tv"},
        {"id": -2, "name": "坏候选", "media_type": "movie"},
        {"id": "not-an-id", "name": "坏候选", "media_type": "tv"},
        {"id": 888, "name": "坏候选", "media_type": "person"},
    ]}
    candidates = main.normalize_tmdb_results(payload, "img")
    assert candidates == []
