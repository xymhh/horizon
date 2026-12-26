"""Regression tests for the approved AI batching, retry, and cache behavior.

All provider traffic is intercepted by the scripted fixture in
``test_channel_identification_spec`` and all SQLite state is pytest-isolated.
"""
from __future__ import annotations

import asyncio
import json
import time

import httpx
import pytest

from backend import main
from backend.test_channel_identification_spec import IMAGE, ai_inputs, remote


def identify(names: list[str]):
    return asyncio.run(main.ai_identify_channel_titles(names, IMAGE))


def test_default_ai_batches_are_ten_with_a_small_tail(remote):
    remote.enable_fake_ai()
    names = [f"批次剧{i}" for i in range(23)]

    async def answer(request, **kwargs):
        payload = json.loads(request.content)
        remote.ai_requests.append((payload, time.monotonic()))
        prompt = payload["messages"][0]["content"]
        inputs = json.loads(prompt.splitlines()[-1])
        content = [{"input_index": item["input_index"], "title": item["title"]} for item in inputs]
        return httpx.Response(200, request=request,
                              json={"choices": [{"message": {"content": json.dumps(content)}}]})

    remote.ai_requests.clear()
    remote.send = answer
    identify(names)
    sizes = [len(ai_inputs(remote, i)) for i in range(len(remote.ai_requests))]
    assert sizes == [10, 10, 3]


def test_transient_ai_failure_is_not_written_as_identification_cache(remote):
    remote.enable_fake_ai()
    remote.ai_answer = 503
    name = "暂时故障剧"
    first = identify([name])[0]
    remote.elapsed += 300
    second = identify([name])[0]
    assert first.get("error") and second.get("error")
    assert len(remote.ai_requests) == 6


def test_ai_timeout_retries_at_most_twice_and_counts_each_request(remote):
    remote.enable_fake_ai()
    remote.ai_answer = httpx.ReadTimeout("fixture timeout")
    result = identify(["超时重试剧"])[0]
    assert result.get("error")
    assert len(remote.ai_requests) == 3
    assert main.ai_usage_snapshot()["requests"] == 3


def test_successful_ai_cache_lasts_thirty_days(remote, monkeypatch):
    remote.enable_fake_ai()
    remote.ai_answer = {"title": "缓存成功剧", "year": 2024}
    remote.duration = 0
    now = 1_800_000_000.0
    monkeypatch.setattr(time, "time", lambda: now)
    identify(["缓存成功剧"])
    now += 30 * 86400 - 1
    identify(["缓存成功剧"])
    assert len(remote.ai_requests) == 1
    now += 2
    identify(["缓存成功剧"])
    assert len(remote.ai_requests) == 2


def test_partial_json_result_keeps_valid_items_for_retry(remote):
    """Valid indexed answers survive while the malformed item remains retryable."""
    remote.enable_fake_ai()
    remote.ai_answer = '[{"input_index":0,"title":"已识别剧"},{"input_index":1,"title":7}]'
    results = identify(["第一标题", "第二标题"])
    assert results[0].get("title") == "已识别剧"
    assert results[1].get("retryable") is True
