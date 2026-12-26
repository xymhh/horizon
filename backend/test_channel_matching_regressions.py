"""Channel matching and manual binding, with offline TMDB and transfer providers."""
import asyncio

import pytest

from backend import main
from backend.test_channel_identification_spec import (
    ACTION, BIND, IMAGE, NAME, REF, client, confirm, filtered, match, matched,
    ok, pending, remote, row, scan, seed, tv, version,
)


@pytest.mark.parametrize("path", ["sync", "backfill"])
def test_novel_adaptation_in_synopsis_is_still_tv(remote, path):
    item = seed("示例剧 (2024) 更新至 EP08", text="剧情简介：本剧改编自小说《远山》，讲述了主人公的成长经历。")
    if path == "sync":
        result = asyncio.run(main.match_synced_channel_message(item, None, IMAGE))
    else:
        scan()
        result = row()
    matched(result, 101)
    assert remote.queries == [NAME]


@pytest.mark.parametrize("title,text", [("【小说】示例剧", "全本完结"), (NAME, "资源格式：EPUB 电子书")])
def test_actual_book_is_filtered_before_lookup(remote, title, text):
    seed(title, text=text)
    filtered(remote, "书|非影视")


@pytest.mark.parametrize("search_ids,year,expected", [
    ((102, 101), 2024, 101),
    ((102, 101), 2021, 102),
    ((102,), 2024, 101),
    ((), 2024, 101),
], ids=["newer", "older", "partial", "empty"])
def test_explicit_year_picks_unique_subscribed_version(remote, search_ids, year, expected):
    main.write_phase1_state({"subscriptions": [version(102, 2021), version()]})
    remote.details = {"tv/102": tv(102, 2021), "tv/101": tv()}
    remote.search[NAME] = [remote.details[f"tv/{ident}"] for ident in search_ids]

    result = match(f"示例剧 ({year}) 更新至 EP08")
    matched(result, expected, year)
    assert f"tv/{expected}" in [path for path, *_ in remote.requests]


@pytest.mark.parametrize("title,other_year", [
    ("示例剧 更新至 EP08", 2021),
    ("示例剧 (2023) 更新至 EP08", 2021),
    ("示例剧 (2024) 更新至 EP08", 2024),
], ids=["no-year", "conflict", "same-year"])
def test_multiple_subscriptions_without_unique_year_stay_pending(remote, title, other_year):
    main.write_phase1_state({"subscriptions": [version(), version(102, other_year)]})
    # Only 101 appears in search. The second subscription may make the year ambiguous.
    remote.details["tv/102"] = tv(102, other_year)
    confirm(match(title), 101, 102)


def test_verified_manual_binding_auto_transfers_missing_episode_once(client, remote):
    entries = [version()]
    main.write_phase1_state({"subscriptions": entries, "preferences": {"auto_transfer_enabled": True}})
    item = seed("频道别名 S01E08", date=main.CHANNEL_DB.now())
    main.get_emby_missing_data.return_value = {"configured": True, "missing": [{"season": 1, "episode": 8}]}

    response = ok(client.post(ACTION, json=BIND))
    assert "tv/101" in [path for path, *_ in remote.requests]
    matched(row(), 101)
    assert main.read_phase1_state()["subscriptions"] == entries
    remote.transfer.assert_awaited_once_with(
        **REF, source="auto", source_url=item["link"], title=NAME, tmdb_id=101,
        media_type="tv", year="2024", season=1, episode=8,
    )
    assert response.get("queued") is True
    assert row()["auto_processed_at"]


@pytest.mark.parametrize("case", ["other-version", "disabled", "already-present", "invalid-link"])
def test_verified_manual_binding_respects_auto_transfer_policy(client, remote, case):
    entries = [version(102, 2021)] if case == "other-version" else [version()]
    main.write_phase1_state({"subscriptions": entries, "preferences": {"auto_transfer_enabled": case != "disabled"}})
    seed("示例剧 S01E08", date=main.CHANNEL_DB.now(), link_status="invalid" if case == "invalid-link" else "ok")
    episode = {"season": 1, "episode": 8}
    main.get_emby_missing_data.return_value = {
        "configured": True,
        "missing": [] if case == "already-present" else [episode],
        "present": [episode] if case == "already-present" else [],
    }

    response = ok(client.post(ACTION, json=BIND))
    matched(row(), 101)
    assert main.read_phase1_state()["subscriptions"] == entries
    assert not response.get("queued")
    remote.transfer.assert_not_called()


def test_persisted_candidate_without_tmdb_detail_does_not_auto_transfer(client, remote):
    main.write_phase1_state({"subscriptions": [version()]})
    pending()
    remote.search.clear()
    response = ok(client.post(ACTION, json=BIND))
    assert "tv/101" in [path for path, *_ in remote.requests]
    assert not response.get("queued")
    remote.transfer.assert_not_called()
