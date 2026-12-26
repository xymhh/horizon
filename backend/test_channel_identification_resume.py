"""Progress counts individual messages across an interrupted backfill."""
import asyncio

import pytest

from backend import main
from backend.test_channel_identification_spec import (
    NAME, client, remote, reopen, row, scan, seed, status, tv,
)


@pytest.mark.parametrize("retry_succeeds", [False, True])
def test_resume_after_failure_counts_each_message_once(remote, client, retry_succeeds):
    remote.configure(identification_workers=1, identification_batch_size=1)
    seed("故障剧", mid=1)
    seed(NAME, mid=2)
    remote.search["故障剧"] = main.HTTPException(503, "offline")

    async def interrupt_second_search():
        started = asyncio.Event()

        async def pause(path, params):
            if path == "search/multi" and params["query"] == NAME:
                started.set()
                await asyncio.Event().wait()

        remote.hook = pause
        task = asyncio.create_task(main.backfill_unmatched_channel_messages())
        try:
            await asyncio.wait_for(started.wait(), 3)
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(interrupt_second_search())
    interrupted = status(client)
    assert interrupted["stage"] == "interrupted" and interrupted["total"] == 2
    assert interrupted["completed"] == interrupted["failed"] == 1
    assert row(1)["match_status"] == "failed" and not row(2)["tmdb_id"]

    reopen()
    if retry_succeeds:
        remote.search["故障剧"] = [tv(202, name="故障剧")]
    snapshots = []

    async def observe(path, params):
        if path == "search/multi":
            snapshots.append(main.identification_snapshot())

    remote.hook = observe
    scan()
    done = status(client)
    assert remote.queries == ["故障剧", "故障剧", NAME]
    assert [(s["completed"], s["total"]) for s in snapshots] == [(0, 2), (1, 2)]
    assert done["status"] == "completed" and done["total"] == done["completed"] == 2
    assert done["queued"] == done["running"] == done["needs_confirmation"] == 0
    assert (done["matched"], done["failed"]) == ((2, 0) if retry_succeeds else (1, 1))
    assert bool(done["last_error"]) == (not retry_succeeds)
    assert row(1)["match_status"] == ("matched" if retry_succeeds else "failed")
    assert row(2)["tmdb_id"] == 101


def test_resume_carries_filtered_and_confirmable_but_reprocesses_untitled(remote, client):
    remote.configure(identification_batch_size=1)
    seed("音乐专辑 FLAC", mid=1)
    seed("https://example.invalid/ab12", mid=2)
    seed("同名剧", mid=3)
    seed(NAME, mid=4)
    remote.search["同名剧"] = [tv(201, name="同名剧"), tv(202, year=2020, name="同名剧")]

    async def interrupt(path, params):
        if path == "search/multi" and params["query"] == NAME:
            raise asyncio.CancelledError

    remote.hook = interrupt
    with pytest.raises(asyncio.CancelledError):
        scan()
    assert status(client)["completed"] == 3
    assert [row(i)["match_status"] for i in (1, 2, 3)] == ["filtered", "unmatched", "needs_confirmation"]
    reopen()
    remote.hook = None
    scan()
    done = status(client)
    assert done["total"] == done["completed"] == 4
    assert done["matched"] == done["needs_confirmation"] == 1
    assert remote.queries == ["同名剧", NAME]


def test_resume_after_last_result_before_terminal_snapshot(remote, client):
    seed()
    scan()
    last = status(client)
    # A process can exit after the last result commits but before the final status write.
    main.CHANNEL_DB.save_identification_job({**last, "status": "running", "stage": "tmdb"})
    reopen()
    scan()
    done = status(client)
    assert done["status"] == "completed"
    assert done["total"] == done["completed"] == done["matched"] == 1
    assert remote.queries == [NAME]
