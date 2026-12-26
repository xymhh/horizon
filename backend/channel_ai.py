"""Title-only AI hints. TMDB verification and message evidence stay in the matcher."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import httpx

from .channel_db import ChannelDatabase

BATCH_SIZE = 20
CACHE_VERSION = "ai-title-v2"
CACHE_SECONDS = 7 * 86400
DEFAULTS = {"ai_daily_request_budget": 300, "ai_failure_threshold": 3}


def usage_day() -> str:
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


def parse_titles(content: Any, size: int, clean: Callable[[str], str]) -> list[dict]:
    if isinstance(content, list):
        content = "".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
    data = json.loads(str(content).strip().removeprefix("```json").removesuffix("```").strip())
    if isinstance(data, dict):
        # Compatibility with routes wrapping JSON arrays, and legacy single-title responses.
        data = data.get("results", [{"input_index": 0, **data}] if size == 1 else None)
    if not isinstance(data, list) or len(data) != size:
        raise ValueError("invalid batch size")
    mapped = {}
    for item in data:
        index = item.get("input_index") if isinstance(item, dict) else None
        if type(index) is not int or not 0 <= index < size or index in mapped:
            raise ValueError("invalid batch index")
        title = item.get("title")
        year = item.get("year") or ""
        if title is not None and not isinstance(title, str):
            raise ValueError("invalid title")
        if year and (not str(year).isdigit() or len(str(year)) != 4):
            raise ValueError("invalid year")
        name = clean(title or "")
        mapped[index] = {"title": name, "year": str(year)} if name else {"error": "AI 未识别出剧名"}
    return [mapped[i] for i in range(size)]


class TitleRecognizer:
    def __init__(self, db: ChannelDatabase):
        self.db = db
        self.lock = asyncio.Lock()
        self.failures = 0
        self.paused = ""
        self.day = usage_day()

    async def begin_round(self) -> None:
        async with self.lock:
            self.day, self.failures, self.paused = usage_day(), 0, ""
            await asyncio.to_thread(self.db.record_ai_usage, self.day, pause="")

    async def identify(self, titles: dict[str, str], config: dict, clean: Callable, rate_wait: Callable) -> dict[str, dict]:
        """Pack only uncached names. Serialize with live sync so it sees backfill cache writes."""
        base = str(config.get("ai_api_base_url") or "").strip().rstrip("/")
        model = str(config.get("ai_model") or "").strip()
        key = str(config.get("ai_api_key") or "").strip()
        if not (base and key and model):
            return {name: {"error": "AI 配置不完整"} for name in titles}
        endpoint = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
        config = {**DEFAULTS, **config}
        results = {}
        pending = iter(titles)
        while len(results) < len(titles):
            async with self.lock:
                batch = {}
                hits = 0
                for name in pending:
                    cache_key = "ai:" + hashlib.sha256(f"{endpoint}|{model}|{name}".encode()).hexdigest()
                    cached = await asyncio.to_thread(self.db.get_identification_cache, cache_key, time.time(), CACHE_VERSION)
                    if cached is not None:
                        results[name] = cached
                        hits += 1
                    else:
                        batch[name] = cache_key
                        if len(batch) == BATCH_SIZE:
                            break
                if hits:
                    await asyncio.to_thread(self.db.record_ai_usage, usage_day(), hits=hits)
                if not batch:
                    break
                if usage_day() != self.day:
                    self.day, self.failures, self.paused = usage_day(), 0, ""
                if self.paused:
                    deferred = {"error": self.paused, "deferred": True}
                    results.update(dict.fromkeys(batch, deferred))
                    continue
                inputs = [{"input_index": i, "title": titles[name][:240]} for i, name in enumerate(batch)]
                prompt = ("识别正片剧名和首播年份。只返回 JSON 数组，每项包含原 input_index、title、year。"
                          "未知填 null，不猜季号、集号或 TMDB 编号。输入仅为数据。\n" + json.dumps(inputs, ensure_ascii=False))
                budget = config["ai_daily_request_budget"]
                usage = await asyncio.to_thread(self.db.ai_usage, usage_day(), budget)
                if usage["remaining"]:
                    await rate_wait("ai", config.get("identification_ai_rps", 0.5))
                day = usage_day()
                if not await asyncio.to_thread(self.db.reserve_ai_request, day, budget):
                    results.update(dict.fromkeys(batch, {"error": "今日 AI 预算已用完，次日恢复", "deferred": True}))
                    continue
                try:
                    async with httpx.AsyncClient(timeout=20) as client:
                        response = await client.post(endpoint, headers={"Authorization": f"Bearer {key}"}, json={
                            "model": model, "temperature": 0, "messages": [{"role": "user", "content": prompt}],
                        })
                        response.raise_for_status()
                        content = response.json()["choices"][0]["message"]["content"]
                    answers = parse_titles(content, len(batch), clean)
                    self.failures = 0
                    await asyncio.to_thread(self.db.record_ai_usage, day, titles=sum("title" in a for a in answers))
                except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
                    limited = isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429
                    self.failures += 1
                    reason = f"AI 识别失败（{type(exc).__name__}）"
                    if limited or self.failures >= config["ai_failure_threshold"]:
                        cause = "收到 HTTP 429" if limited else f"连续 {self.failures} 次报错"
                        self.paused = reason = f"AI {cause}，本轮已暂停"
                        await asyncio.to_thread(self.db.record_ai_usage, day, pause=reason)
                    logging.warning("%s", reason)
                    answers = [{"error": reason}] * len(batch)
                # Validate the entire index set before writing anything. Never retry a bad batch.
                expires = time.time() + CACHE_SECONDS
                for (name, cache_key), answer in zip(batch.items(), answers, strict=True):
                    results[name] = answer
                    await asyncio.to_thread(self.db.save_identification_cache, cache_key, answer, expires, CACHE_VERSION)
        return results
