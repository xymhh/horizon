"""Every identification TMDB request, including concurrent details, is throttled."""
import asyncio

from backend import main
from backend.test_channel_identification_spec import IMAGE, NAME, remote, tv


def test_parallel_candidate_details_obey_shared_tmdb_rate(remote):
    remote.configure(identification_tmdb_rps=20)
    remote.search[NAME] = [tv(ident, 2018 + ident - 101) for ident in range(101, 107)]

    result = asyncio.run(main.match_channel_message({"id": 1, "title": NAME, "text": NAME}, IMAGE))

    assert result and result["match_status"] == "needs_confirmation"
    calls = remote.requests
    assert [path for path, _, _ in calls].count("search/multi") == 1
    assert len(calls) == 7
    stamps = [stamp for _, _, stamp in calls]
    assert min(later - earlier for earlier, later in zip(stamps, stamps[1:])) >= 0.045
    assert {path for path, _, _ in calls if path != "search/multi"} == {f"tv/{ident}" for ident in range(101, 107)}
