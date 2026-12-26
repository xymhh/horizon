"""Regression for retrying failures after a mixed-result identification run."""
from __future__ import annotations

import asyncio

from backend import main
from backend.test_channel_identification_spec import (
    JOB, NAME, client, local_api, matched, remote, row, seed, status, tv, wait_for_job, wait_until,
)


def test_completed_job_with_failures_can_retry_only_failed_messages(client, remote):
    seed(NAME, mid=1)
    seed("故障剧", mid=2)
    remote.search["故障剧"] = main.HTTPException(503, "offline")

    asyncio.run(main.backfill_unmatched_channel_messages())
    first_report = status(client)
    assert first_report["status"] == "completed"
    assert first_report["matched"] == 1 and first_report["failed"] == 1
    matched(row(1), 101)
    assert row(2)["match_status"] == "failed"

    remote.search["故障剧"] = [tv(202, name="故障剧")]

    async def retry_failed():
        async with local_api(client) as api:
            response = await api.post(JOB, json={"retry_failed": True})
            assert response.status_code == 200, response.text
            await wait_until(lambda: row(2).get("tmdb_id") == 202)
            report = await wait_for_job(api)
            assert report["status"] == "completed"
            assert report["total"] == report["completed"] == 1
            assert report["matched"] == 1 and report["failed"] == 0

    asyncio.run(retry_failed())
    assert remote.queries.count(NAME) == 1
    assert remote.queries.count("故障剧") == 2
    matched(row(1), 101)
    matched(row(2), 202, title="故障剧")
