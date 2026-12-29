"""identification（core/app 用例服务，P0.5 从 backend/main.py 下沉，行为零变化）。"""
from __future__ import annotations

import asyncio
import glob
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import threading
import time
import unicodedata
import urllib.parse
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


class IdentificationMixin:
    async def identification_rate_wait(self, kind: str, rps: Any) -> None:
        try:
            rate = max(0.1, float(rps or (20 if kind == "tmdb" else 10)))
        except (TypeError, ValueError):
            rate = 10.0
        # A delayed wakeup must not let multiple waiting workers send at once.
        while True:
            with self._IDENTIFICATION_RATE_LOCK:
                now = self.time.monotonic()
                wait = self._IDENTIFICATION_RATE_NEXT.get(kind, now) - now
                if wait <= 0:
                    self._IDENTIFICATION_RATE_NEXT[kind] = now + 1.05 / rate
                    return
            await asyncio.sleep(wait)

    async def identification_tmdb_request(self, 
        path: str, params: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], str]:
        """Rate-limit every TMDB request issued by channel identification."""
        settings = await self.get_settings_data()
        await self.identification_rate_wait("tmdb", settings.get("identification_tmdb_rps"))
        return await self.tmdb_request(path, params)

    def _candidate_media_label(self, candidate: dict[str, Any]) -> str:
        if candidate.get("media_type") == "movie":
            return "电影"
        genre_ids = candidate.get("genre_ids") or []
        return "动画剧集" if 16 in genre_ids else "电视剧"

    async def enrich_tmdb_candidate(self, candidate: dict[str, Any], image_base: str) -> dict[str, Any]:
        result = dict(candidate)
        if result.get("media_type") != "tv":
            result["episode_count"] = 0
            result["media_label"] = self._candidate_media_label(result)
            return result
        try:
            detail, resolved_image_base = await self.identification_tmdb_request(f"tv/{int(result['tmdb_id'])}", {"language": "zh-CN"})
            result["episode_count"] = int(detail.get("number_of_episodes") or sum(int(season.get("episode_count") or 0) for season in detail.get("seasons", []) if isinstance(season, dict)))
            result["genre_ids"] = [int(genre.get("id")) for genre in detail.get("genres", []) if isinstance(genre, dict) and str(genre.get("id") or "").isdigit()] or result.get("genre_ids", [])
            result["poster_url"] = self.tmdb_image_url(detail.get("poster_path"), resolved_image_base) or result.get("poster_url", "")
            result["year"] = str(detail.get("first_air_date") or result.get("year") or "")[:4]
        except (self.HTTPException, TypeError, ValueError):
            result["episode_count"] = 0
        result["media_label"] = self._candidate_media_label(result)
        return result

    def subscribed_entries_for_title(self, title: str) -> list[dict[str, Any]]:
        state = self.read_phase1_state()
        wanted = self.normalize_subscription_title(self.clean_channel_title(title))
        if not wanted:
            return []
        entries = []
        for entry in self.canonical_subscription_entries(state):
            if self.normalize_subscription_title(entry.get("title") or "") == wanted and int(entry.get("tmdb_id") or 0) > 0:
                entries.append(entry)
        return entries

    def subscribed_tmdb_ids_for_title(self, title: str) -> set[int]:
        return {int(entry["tmdb_id"]) for entry in self.subscribed_entries_for_title(title)}

    def subscribed_tmdb_ids(self) -> set[int]:
        state = self.read_phase1_state()
        return {int(entry["tmdb_id"]) for entry in self.canonical_subscription_entries(state) if int(entry.get("tmdb_id") or 0) > 0}

    async def candidate_from_tmdb_id(self, tmdb_id: int, media_type: str, image_base: str) -> dict[str, Any] | None:
        if tmdb_id <= 0 or media_type not in {"movie", "tv"}:
            return None
        try:
            detail, resolved_image_base = await self.identification_tmdb_request(f"{media_type}/{tmdb_id}", {"language": "zh-CN"})
        except self.HTTPException:
            return None
        title = str((detail.get("title") if media_type == "movie" else detail.get("name")) or "").strip()
        if not title:
            return None
        year = str((detail.get("release_date") if media_type == "movie" else detail.get("first_air_date")) or "")[:4]
        genres = detail.get("genres") if isinstance(detail.get("genres"), list) else []
        genre_ids = [int(item["id"]) for item in genres if isinstance(item, dict) and str(item.get("id") or "").isdigit()]
        return {
            "tmdb_id": tmdb_id, "media_type": media_type, "title": title, "year": year,
            "poster_url": self.tmdb_image_url(detail.get("poster_path"), resolved_image_base or image_base),
            "rating": detail.get("vote_average"), "genre_ids": genre_ids,
            "episode_count": int(detail.get("number_of_episodes") or 0), "media_label": self._candidate_media_label({"media_type": media_type, "genre_ids": genre_ids}),
        }

    async def resolve_channel_candidates(self, raw_title: str, candidates: list[dict[str, Any]], image_base: str) -> dict[str, Any] | None:
        subscribed_entries = self.subscribed_entries_for_title(raw_title)
        if len(subscribed_entries) == 1:
            entry = subscribed_entries[0]
            candidate = next((item for item in candidates if int(item.get("tmdb_id") or 0) == int(entry["tmdb_id"])), None)
            if candidate is None:
                candidate = await self.candidate_from_tmdb_id(int(entry["tmdb_id"]), str(entry.get("media_type") or ""), image_base)
            else:
                candidate = await self.enrich_tmdb_candidate(candidate, image_base)
            if candidate:
                return {**candidate, "match_status": "matched", "match_reason": "按视界订阅 TMDB ID 精确选择"}
            fallback_candidates = await asyncio.gather(*(self.enrich_tmdb_candidate(item, image_base) for item in candidates[:10])) if candidates else []
            if not any(int(item.get("tmdb_id") or 0) == int(entry["tmdb_id"]) for item in fallback_candidates):
                fallback_candidates.append({"tmdb_id": int(entry["tmdb_id"]), "media_type": entry.get("media_type"), "title": entry.get("title") or raw_title, "year": entry.get("year") or "", "poster_url": entry.get("poster_url") or "", "rating": entry.get("rating"), "episode_count": 0, "media_label": "剧集" if entry.get("media_type") == "tv" else "电影"})
            return {"match_status": "needs_confirmation", "match_reason": "已订阅版本详情暂不可用，确认后再使用 TMDB ID", "match_candidates": [{key: item.get(key) for key in ("tmdb_id", "media_type", "title", "year", "poster_url", "rating", "episode_count", "media_label")} for item in fallback_candidates]}
        if not candidates:
            if len(subscribed_entries) > 1:
                subscribed_candidates = []
                for entry in subscribed_entries:
                    candidate = await self.candidate_from_tmdb_id(int(entry["tmdb_id"]), str(entry.get("media_type") or ""), image_base)
                    if candidate:
                        subscribed_candidates.append(candidate)
                requested_year = self.explicit_title_year(raw_title)
                year_matches = [item for item in subscribed_candidates if requested_year and str(item.get("year") or "") == requested_year]
                if len(year_matches) == 1:
                    return {**year_matches[0], "match_status": "matched", "match_reason": f"标题年份 {requested_year} 唯一命中已订阅版本"}
                return {"match_status": "needs_confirmation", "match_reason": "该剧名订阅了多个 TMDB 版本，请确认频道对应版本", "match_candidates": [{key: item.get(key) for key in ("tmdb_id", "media_type", "title", "year", "poster_url", "rating", "episode_count", "media_label")} for item in subscribed_candidates]}
            return None
        enriched = await asyncio.gather(*(self.enrich_tmdb_candidate(candidate, image_base) for candidate in candidates[:10]))
        query_key = self.normalize_media_name(raw_title)
        exact = [item for item in enriched if self.normalize_media_name(item.get("title") or "") == query_key]
        pool = exact or enriched
        if len(subscribed_entries) > 1:
            explicit = list(pool)
            known = {int(item.get("tmdb_id") or 0) for item in explicit}
            for entry in subscribed_entries:
                ident = int(entry.get("tmdb_id") or 0)
                if ident not in known:
                    candidate = await self.candidate_from_tmdb_id(ident, str(entry.get("media_type") or ""), image_base)
                    if candidate:
                        explicit.append(candidate)
            requested_year = self.explicit_title_year(raw_title)
            year_matches = [item for item in explicit if requested_year and str(item.get("year") or "") == requested_year]
            if len(year_matches) == 1:
                return {**year_matches[0], "match_status": "matched", "match_reason": f"标题年份 {requested_year} 唯一命中已订阅版本"}
            return {"match_status":"needs_confirmation","match_reason":"该剧名订阅了多个 TMDB 版本，请确认频道对应版本", "match_candidates":[{key:item.get(key) for key in ("tmdb_id","media_type","title","year","poster_url","rating","episode_count","media_label")} for item in explicit]}
        requested_year = self.explicit_title_year(raw_title)
        year_pool = [item for item in pool if str(item.get("year") or "") == requested_year] if requested_year else []
        if len(year_pool) == 1:
            return {**year_pool[0], "match_status": "matched", "match_reason": f"标题年份 {requested_year} 唯一命中"}
        if len(year_pool) > 1:
            pool = year_pool
        elif requested_year and any(str(item.get("year") or "").strip() for item in pool):
            return {
                "match_status": "needs_confirmation",
                "match_reason": f"标题年份 {requested_year} 未命中 TMDB 候选，请人工确认",
                "match_candidates": [{key: item.get(key) for key in ("tmdb_id", "media_type", "title", "year", "poster_url", "rating", "episode_count", "media_label")} for item in pool],
            }
        if len(pool) == 1:
            return {**pool[0], "match_status": "matched", "match_reason": "单一 TMDB 候选"}
        subscribed_ids = {int(entry["tmdb_id"]) for entry in subscribed_entries}
        subscribed_candidates = [item for item in pool if int(item.get("tmdb_id") or 0) in subscribed_ids]
        if len(subscribed_candidates) == 1:
            return {**subscribed_candidates[0], "match_status": "matched", "match_reason": "按视界订阅 TMDB ID 精确选择"}
        has_anime_hint = bool(self._ANIMATION_HINT_RE.search(unicodedata.normalize("NFKC", raw_title)))
        has_live_hint = bool(self._LIVE_ACTION_HINT_RE.search(unicodedata.normalize("NFKC", raw_title)))
        if has_anime_hint and has_live_hint:
            return {"match_status":"needs_confirmation","match_reason":"标题资源类型提示相互冲突，请人工确认", "match_candidates":[{key:item.get(key) for key in ("tmdb_id","media_type","title","year","poster_url","rating","episode_count","media_label")} for item in pool]}
        if has_anime_hint:
            animation = [item for item in pool if item.get("media_type") == "tv" and 16 in (item.get("genre_ids") or [])]
            if len(animation) == 1:
                return {**animation[0], "match_status": "matched", "match_reason": "标题明确标注动画类型"}
            if animation:
                pool = animation
        elif has_live_hint:
            live = [item for item in pool if item.get("media_type") == "tv" and 16 not in (item.get("genre_ids") or [])]
            if len(live) == 1:
                return {**live[0], "match_status": "matched", "match_reason": "标题明确标注真人剧类型"}
            if live:
                pool = live
        return {
            "match_status": "needs_confirmation",
            "match_reason": "同名 TMDB 版本无法可靠区分，请人工确认",
            "check_episode": True,
            "match_candidates": [{key: item.get(key) for key in ("tmdb_id", "media_type", "title", "year", "poster_url", "rating", "episode_count", "media_label")} for item in pool],
        }

    def apply_episode_evidence(self, result: dict, episode: int | None) -> dict:
        """Shared candidate sets must never carry one message's episode into another."""
        if not result.get("check_episode") or not episode:
            return result
        pool = result["match_candidates"]
        if any(c["media_type"] == "tv" and not c.get("episode_count") for c in pool):
            return result
        viable = [c for c in pool if c["media_type"] != "tv" or episode <= c["episode_count"]]
        if len(viable) == 1:
            return {**viable[0], "match_status": "matched", "match_reason": f"分享集数第{episode}集超过其它候选总集数"}
        return {**result, "match_candidates": viable or pool}

    def ai_recognizer(self) -> self.channel_ai.TitleRecognizer:
        if self._recognizer is None or self._recognizer.db is not self.CHANNEL_DB:
            self._recognizer = self.channel_ai.TitleRecognizer(self.CHANNEL_DB, self.ai_config)
        return self._recognizer

    def ai_config(self):
        return {**self.channel_ai.DEFAULTS, **(self.read_phase1_state().get('settings') or {})}

    def ai_usage_snapshot(self, settings: dict | None = None) -> dict:
        cfg = self.ai_config() if settings is None else {**self.channel_ai.DEFAULTS, **settings}
        usage = self.CHANNEL_DB.ai_usage(self.channel_ai.usage_day(), cfg['ai_daily_request_budget'])
        state = self.CHANNEL_DB.ai_schedule()
        summary = self.CHANNEL_DB.ai_summary()
        reason, delay = self.channel_ai.gate(cfg, state, usage)
        size = self.channel_ai.target(cfg, state)
        active = self._recognizer.active if self._recognizer and self._recognizer.db is self.CHANNEL_DB else 0
        if not reason and summary['waiting'] and not active:
            if summary['pending_titles'] < size:
                delay = max(0, summary['oldest'] + cfg['ai_batch_wait_seconds'] - self.channel_ai.now())
            reason = '等待实时聚合' if delay else '等待发送'
        return {**usage, **summary, 'batch_size': size, 'last_batch': state.get('last_size', 0), 'active': active,
                'paused_reason': reason, 'retry_seconds': max(0, int(delay + 0.99))}

    def ai_ticket(self, raw, original, priority):
        title = self.clean_channel_title(raw).partition('\n')[0][:240]
        year = self.explicit_title_year(raw)
        evidence = {**original, 'ai_source_title': title, 'ai_source_year': year}
        return (self.normalize_media_name(title), title, year, evidence, priority, self.channel_ai.now())

    async def apply_ai_answer(self, name, hint, image_base):
        # Do not keep all episodes of a long-running show resident. Reuse verification per year.
        verified = {}
        while members := await asyncio.to_thread(self.CHANNEL_DB.ai_members, name):
            groups = {}
            for ref in members:
                key = (ref['title'], ref['year'], ref['original'])
                original = json.loads(ref['original'])
                if ref['tmdb_id'] or ref['link_status'] in (None, 'invalid'):
                    outcome = 'matched' if ref['tmdb_id'] else 'filtered'
                    await asyncio.to_thread(self.CHANNEL_DB.update_identification_result, [ref], None, '', outcome, ai_done=True)
                    continue
                if key not in verified:
                    mapping = await asyncio.to_thread(self.CHANNEL_DB.get_title_tmdb_mapping, ref['title'])
                    if mapping:
                        verified[key] = {**mapping, 'match_status': 'matched', 'match_reason': '已记住的人工版本映射'}
                    else:
                        raw = f"{ref['title']} {ref['year']}".strip()
                        verified[key] = await self.verify_ai_hint(hint, original, raw, image_base)
                result = self.apply_episode_evidence(verified[key], ref['episode'])
                outcome = result['match_status']
                if hint.get('exhausted') and outcome in {'unmatched', 'failed'}:
                    result = {**result, 'match_status': 'failed',
                              'match_reason': hint.get('error') or 'AI 重试次数已用完，当前标题仍无可用 TMDB 匹配'}
                    outcome = 'failed'
                if outcome == 'failed' and ref['match_status'] == 'needs_confirmation':
                    # Keep the previously verified candidates, even if rules now find nothing.
                    await asyncio.to_thread(self.CHANNEL_DB.update_identification_result, [ref], None, '', 'needs_confirmation',
                                            ai_done=True, blocked=bool(hint.get('exhausted')), preserve=True)
                    continue
                groups.setdefault((key, ref['episode'] if verified[key].get('check_episode') else None), (result, []))[1].append(ref)
            for result, refs in groups.values():
                outcome = result['match_status']
                try:
                    if outcome == 'matched':
                        await asyncio.to_thread(self.CHANNEL_DB.save_tmdb_name_cache, result['media_type'], result['tmdb_id'],
                                                result['title'], result.get('year') or '')
                    await asyncio.to_thread(self.CHANNEL_DB.update_identification_result, refs, result, result.get('match_reason', ''),
                                            outcome, ai_done=True, blocked=bool(hint.get('exhausted')))
                except sqlite3.Error:
                    await asyncio.to_thread(self.CHANNEL_DB.update_identification_result, refs, None, 'AI 结果写入 SQLite 失败',
                                            'failed', ai_done=True, blocked=True)

    async def drain_ai_queue(self, *, flush=False):
        """Drain available work, returning the next wake-up delay. No sleeping under locks."""
        recognizer = self.ai_recognizer()
        async with recognizer.drain_lock:
            try:
                env = await self.read_horizon_env()
            except self.HTTPException:
                env = {}
            image_base = env.get('ENV_TMDB_IMAGE_BASE_URL') or 'https://image.tmdb.org/t/p'
            while True:
                cfg = await recognizer.config()
                state = await asyncio.to_thread(self.CHANNEL_DB.ai_schedule)
                size = self.channel_ai.target(cfg, state)
                window = await asyncio.to_thread(self.CHANNEL_DB.ai_window, size * 2)
                if not window:
                    return None
                if not cfg.get('ai_identification_enabled') or not cfg.get('tmdb_auto_match_enabled', True):
                    return 60
                remaining = min(w['oldest'] for w in window) + cfg['ai_batch_wait_seconds'] - self.channel_ai.now()
                immediate = flush or remaining <= 0 or any(w['attempts'] or w['rank'] < 0 for w in window)
                answers, delay = await recognizer.dispatch({w['name']: w['title'] for w in window},
                    {w['name']: w['attempts'] for w in window}, self.clean_channel_title, durable=True,
                    slots={w['name']: w['slot'] for w in window}, flush=immediate)
                if not answers:
                    return max(0.1, remaining)
                progressed = False
                for name, answer in answers.items():
                    if answer.get('deferred') or (answer.get('retryable') and not answer.get('exhausted')):
                        continue
                    await self.apply_ai_answer(name, answer, image_base)
                    progressed = True
                if delay and not progressed:
                    return delay

    async def ai_queue_worker(self, recognizer):
        while recognizer.db is self.CHANNEL_DB:
            recognizer.wake.clear()
            try:
                delay = await self.drain_ai_queue(flush=not self._IDENTIFICATION_ACTIVE and bool(
                    (await asyncio.to_thread(self.CHANNEL_DB.get_identification_job) or {}).get('ai_waiting')))
            except Exception as exc:
                logging.warning('AI 队列处理失败 (%s)', type(exc).__name__)
                delay = 60
            if recognizer.wake.is_set():
                continue
            if delay is None:
                return
            try:
                await asyncio.wait_for(recognizer.wake.wait(), timeout=min(3600, delay))
            except asyncio.TimeoutError:
                pass

    def wake_ai_queue(self):
        recognizer = self.ai_recognizer()
        recognizer.wake.set()
        if not recognizer.worker or recognizer.worker.done():
            recognizer.worker = asyncio.create_task(self.ai_queue_worker(recognizer))

    async def ai_identify_channel_titles(self, titles: list[str], image_base: str) -> list[dict | None]:
        state = await asyncio.to_thread(self.read_phase1_state)
        config = state.get("settings") or {}
        if not config.get("ai_identification_enabled"):
            return [None] * len(titles)
        keys = [self.normalize_media_name(t) if not self.classify_channel_resource(t)[0] else "" for t in titles]
        names = {key: self.clean_channel_title(title) for key, title in zip(keys, titles) if key}
        results = await self.ai_recognizer().identify(names, self.clean_channel_title)
        return [results.get(key) for key in keys]

    async def ai_identify_channel_title(self, title: str, image_base: str) -> dict | None:
        return (await self.ai_identify_channel_titles([title], image_base))[0]

    async def match_ai_identified_title(self, identified: dict[str, Any], image_base: str) -> dict[str, Any] | None:
        title = str(identified.get("title") or "").strip()
        if not title:
            return None
        try:
            payload, _ = await self.identification_tmdb_request("search/multi", {"query": title, "language": "zh-CN", "include_adult": "false", "page": 1})
        except self.HTTPException:
            return None
        candidates = self.normalize_tmdb_results(payload, image_base)
        exact_key = self.normalize_media_name(title)
        candidates = [item for item in candidates if self.normalize_media_name(item.get("title") or "") == exact_key]
        year = str(identified.get("year") or "")
        if year:
            year_matches = [item for item in candidates if str(item.get("year") or "") == year]
            if year_matches:
                candidates = year_matches
        if not candidates:
            return None
        evidence_title = title + (f" {year}" if year else "")
        resolved = await self.resolve_channel_candidates(evidence_title, candidates, image_base)
        if not resolved:
            return None
        reason = f"AI 辅助识别为 {title}" + (f"（{year}）" if year else "")
        if resolved.get("match_status") != "matched":
            reason = f"{resolved.get('match_reason') or '需要确认'}；AI 提供结构化标题证据"
        return {**resolved, "match_reason": reason}

    async def verify_ai_hint(self, hint: dict | None, original: dict, title: str, image_base: str) -> dict:
        if not hint:
            return original
        reason = hint.get("error")
        if not reason:
            try:
                # Explicit release evidence belongs to this group, never to the name-only cache.
                year = self.explicit_title_year(title) or hint.get("year")
                verified = await self.match_ai_identified_title({"title": hint["title"], "year": year}, image_base)
                if verified:
                    return verified
                reason = "AI 结构化信息未能在 TMDB 验证"
            except (self.HTTPException, self.httpx.HTTPError, TypeError, ValueError, KeyError) as exc:
                reason = f"AI 候选 TMDB 验证失败（{type(exc).__name__}）"
        if original.get("match_status") == "needs_confirmation":
            reason = f"{original['match_reason']}；{reason}"
        return {**original, "match_reason": reason}

    async def match_channel_title(self, title: str, image_base: str) -> dict[str, Any] | None:
        result = await self.match_channel_rules(title, image_base)
        if not result:
            return None
        evidence = self.title_evidence(title)
        result = self.apply_episode_evidence(result, evidence["episode"])
        if result.get("ai_eligible") or result.get("match_status") == "needs_confirmation":
            hint = await self.ai_identify_channel_title(title, image_base)
            result = await self.verify_ai_hint(hint, result, title, image_base)
        return {**self.apply_episode_evidence(result, evidence["episode"]), "evidence": evidence}

    async def match_channel_rules(self, title: str, image_base: str) -> dict[str, Any] | None:
        """Cache only rules/TMDB outcomes. AI limits, pauses and per-message evidence are separate."""
        search_title = self.clean_channel_title(title)
        query_key = self.normalize_media_name(search_title)
        if not query_key:
            return None
        mapping = await asyncio.to_thread(self.CHANNEL_DB.get_title_tmdb_mapping, search_title)
        if mapping:
            return {"tmdb_id": mapping["tmdb_id"], "media_type": mapping["media_type"], "title": mapping["title"], "year": mapping.get("year") or "", "poster_url": mapping.get("poster_url") or "", "rating": mapping.get("rating"), "match_status": "matched", "match_reason": "已记住的人工版本映射"}
        now = self.time.monotonic()
        state = await asyncio.to_thread(self.read_phase1_state)
        settings = state.get("settings") if isinstance(state.get("settings"), dict) else {}
        rules_version = str(settings.get("identification_rules_version") or "1")
        subscription_ids = ",".join(str(int(entry["tmdb_id"])) for entry in self.subscribed_entries_for_title(title))
        hints = (bool(self._ANIMATION_HINT_RE.search(title)), bool(self._LIVE_ACTION_HINT_RE.search(title)))
        cache_key = f"series-v2:{query_key}:y{self.explicit_title_year(title)}:{hints}:sub{subscription_ids}:r{rules_version}"
        cached = self._CHANNEL_MATCH_CACHE.get(cache_key)
        if cached and now - cached[0] < 3600:
            return cached[1]
        persistent = await asyncio.to_thread(self.CHANNEL_DB.get_identification_cache, cache_key, self.time.time(), rules_version)
        if persistent is not None:
            self._CHANNEL_MATCH_CACHE[cache_key] = (now, persistent)
            return persistent
        existing_future = self._CHANNEL_MATCH_INFLIGHT.get(cache_key)
        if existing_future is not None and existing_future.done():
            self._CHANNEL_MATCH_INFLIGHT.pop(cache_key, None)
            existing_future = None
        if existing_future is not None:
            shared = await existing_future
            return shared
        future = asyncio.get_running_loop().create_future()
        self._CHANNEL_MATCH_INFLIGHT[cache_key] = future
        cacheable = True
        try:
            variants = [search_title]
            compact = re.sub(r"[「」『』【】\[\]（）()·・:：,，。!！?？]+", " ", search_title).strip()
            if compact and compact not in variants:
                variants.append(compact)
            # Double-name titles ("明日乐园 末日乐园(2026)"): retry with the first
            # name only. Gated on an explicit year so a same-word music/book post
            # without a year cannot fall into a TV match.
            first_name = search_title.split()[0] if search_title.split() else ""
            if self.explicit_title_year(title) and first_name and first_name not in variants:
                variants.append(first_name)
            result_map: dict[tuple[str, int], dict[str, Any]] = {}
            candidates: list[dict[str, Any]] = []
            for query in variants:
                payload, _ = await self.identification_tmdb_request("search/multi", {"query": query, "language": "zh-CN", "include_adult": "false", "page": 1})
                for candidate in self.normalize_tmdb_results(payload, image_base):
                    result_map[(str(candidate.get("media_type") or ""), int(candidate.get("tmdb_id") or 0))] = candidate
                results = list(result_map.values())
                candidates = [candidate for candidate in results if self.normalize_media_name(candidate["title"]) == query_key]
                if not candidates:
                    candidates = [candidate for candidate in results if self.normalize_media_name(candidate["title"]) in query_key or query_key in self.normalize_media_name(candidate["title"])]
                if candidates:
                    break
            match = await self.resolve_channel_candidates(title, candidates, image_base)
        except asyncio.CancelledError:
            pending = self._CHANNEL_MATCH_INFLIGHT.pop(cache_key, None)
            if pending is not None and not pending.done():
                pending.cancel()
            raise
        except self.HTTPException as exc:
            cacheable = False
            match = {"match_status":"failed", "match_reason":f"TMDB 请求失败（HTTP {exc.status_code}）"}
        except Exception as exc:
            cacheable = False
            match = {"match_status":"failed", "match_reason":f"TMDB 解析失败（{type(exc).__name__}）"}
        if match is None:
            match = {"match_status": "failed", "match_reason": "TMDB 无结果或未找到候选", "ai_eligible": True}
        if cacheable or match.get("match_status") != "failed":
            self._CHANNEL_MATCH_CACHE[cache_key] = (now, match)
        ttl = max(1, int(settings.get("identification_cache_ttl") or 3600))
        if cacheable:
            await asyncio.to_thread(self.CHANNEL_DB.save_identification_cache, cache_key, match, self.time.time() + ttl, rules_version)
        shared_future = self._CHANNEL_MATCH_INFLIGHT.pop(cache_key, None)
        if shared_future is not None and not shared_future.done():
            shared_future.set_result(match)
        return match

    def channel_message_input(self, item: dict) -> tuple[str, dict]:
        title = str(item.get("title") or "").strip()
        body = str(item.get("text") or "").strip()
        evidence = self.title_evidence(title)
        query = self.clean_channel_title(title)
        source = "title"
        if len(self.normalize_media_name(query)) < 2 or re.search(r"(?i)(?:更新|更至|更到|资源|分享|合集)", query):
            query = self.clean_channel_title(body)
            source = "text"
            evidence = self.title_evidence(body, source=source)
            title_meta = self.title_evidence(title)
            evidence["episode"] = evidence.get("episode") or title_meta.get("episode")
            evidence["season"] = evidence.get("season") or title_meta.get("season")
            evidence["quality"] = title_meta.get("quality") or evidence.get("quality", [])
        raw_for_match = title if source == "title" else query + ((" " + evidence["year"]) if evidence.get("year") else "")
        return raw_for_match if query else "", evidence

    async def match_channel_message(self, item: dict[str, Any], image_base: str, *, priority: int | None = None) -> dict[str, Any] | None:
        if item.get("tmdb_id") or item.get("match_status") == "filtered":
            return item
        state = await asyncio.to_thread(self.read_phase1_state)
        if not (state.get("settings") or {}).get("tmdb_auto_match_enabled", True):
            return None
        raw_for_match, evidence = self.channel_message_input(item)
        classification, reason = self.classify_channel_resource(item.get("title"), item.get("text"))
        if classification or not raw_for_match:
            return {**item, "match_status": classification or "unmatched", "match_reason": reason or "没有可用标题",
                    "match_candidates": [], "evidence": evidence}
        if priority is not None and (state.get('settings') or {}).get('ai_identification_enabled'):
            result = await self.match_channel_rules(raw_for_match, image_base)
            if result:
                result = self.apply_episode_evidence(result, evidence['episode'])
                if result.get('ai_eligible') or result.get('match_status') == 'needs_confirmation':
                    return {**item, **result, 'title': item.get('title'), 'evidence': evidence,
                            'match_status': 'needs_confirmation' if result.get('match_candidates') else 'unmatched',
                            '_ai_ticket': self.ai_ticket(raw_for_match, result, priority)}
        else:
            result = await self.match_channel_title(raw_for_match, image_base)
        if result is None:
            result = {"match_status": "failed", "match_reason": "TMDB 无结果或未找到候选"}
        if result.get("match_status") == "failed":
            return {**item, "tmdb_id": None, "match_status":"failed", "match_reason":result.get("match_reason") or "TMDB 识别失败", "match_candidates":[], "evidence":evidence}
        if result.get("match_status") == "needs_confirmation":
            return {**item, "tmdb_id": None, "media_type": "", "matched_title": "", "matched_year": "", "poster_url": "", "match_status": "needs_confirmation", "match_reason": result.get("match_reason") or "版本待确认", "match_candidates": result.get("match_candidates") or [], "evidence": evidence}
        await asyncio.to_thread(self.CHANNEL_DB.save_tmdb_name_cache, result["media_type"], int(result["tmdb_id"]), result["title"], result.get("year") or "")
        return {**item, "tmdb_id": result["tmdb_id"], "media_type": result["media_type"], "poster_url": result.get("poster_url") or "", "rating": result.get("rating"), "matched_title": result["title"], "matched_year": result.get("year") or "", "match_status": "matched", "match_reason": result.get("match_reason") or "", "match_candidates": [], "evidence": evidence}

    def identification_snapshot(self) -> dict[str, Any]:
        job = self.CHANNEL_DB.get_identification_job() or {}
        if not job:
            job = {"status":"idle","total":0,"completed":0,"queued":0,"running":0,"matched":0,"needs_confirmation":0,"failed":0,"peak_queued":0,"peak_workers":0,"peak_batch":0,"stage":"","last_error":""}
        usage = self.ai_usage_snapshot()
        return {**job, 'ai_waiting': usage['waiting'], 'ai_usage': usage}

    def identification_priority(self, row: dict, subscribed: bool, cutoff: float) -> int:
        if subscribed:
            return 0
        try:
            sent = datetime.fromisoformat(str(row.get("date") or "").replace("Z", "+00:00"))
            if (sent if sent.tzinfo else sent.replace(tzinfo=timezone.utc)).timestamp() >= cutoff:
                return 1
        except (ValueError, OverflowError):
            pass
        return 3 if row.get("match_status") == "failed" else 2

    async def backfill_unmatched_channel_messages(self, retry_failed: bool = False) -> None:
        async with self._IDENTIFICATION_JOB_LOCK:
            prior = await asyncio.to_thread(self.identification_snapshot)
            if self._IDENTIFICATION_ACTIVE:
                return
            if prior.get('status') == 'waiting' and not retry_failed:
                self.wake_ai_queue()
                return
            if prior.get("status") in {"queued", "running"}:
                prior.pop("ai_count", None)
                prior = {**prior, "status":"failed", "stage":"interrupted", "last_error":"识别进程中断，可从未完成消息继续"}
                await asyncio.to_thread(self.CHANNEL_DB.save_identification_job, prior)
            self._IDENTIFICATION_ACTIVE = True
            settings = await self.get_settings_data()
            if not settings.get("tmdb_auto_match_enabled", True):
                paused = {"job_id": prior.get("job_id") or "", "status":"paused","total":0,"completed":0,"queued":0,"running":0,"matched":0,"needs_confirmation":0,"failed":0,"peak_queued":0,"peak_workers":0,"peak_batch":0,"stage":"paused","last_error":"TMDB 自动匹配已暂停"}
                await asyncio.to_thread(self.CHANNEL_DB.save_identification_job, paused)
                self._IDENTIFICATION_ACTIVE = False
                return
            batch_size = max(1, min(int(settings.get("identification_batch_size") or 100), 1000))
            workers = max(1, min(int(settings.get("identification_workers") or 2), 8))
            queue_cap = max(1, min(int(settings.get("identification_queue_size") or 100), batch_size))
            try:
                env = await self.read_horizon_env()
                image_base = (env.get("ENV_TMDB_IMAGE_BASE_URL") or "https://image.tmdb.org/t/p").strip()
            except self.HTTPException:
                image_base = "https://image.tmdb.org/t/p"
            ai_enabled = bool(settings.get("ai_identification_enabled"))
            pending = await asyncio.to_thread(self.CHANNEL_DB.count_unmatched_identification, retry_failed, ai_enabled)
            # Only carry outcomes excluded from this scan (AI also rechecks confirmations).
            resumed = not retry_failed and prior.get("status") == "failed" and prior.get("stage") == "interrupted"
            carried = {
                key: int(prior.get(key) or 0) if resumed and not (ai_enabled and key == "needs_confirmation") else 0
                for key in ("matched", "needs_confirmation", "filtered")
            }
            completed = sum(carried.values())
            job = {
                "job_id": prior.get("job_id") or "", "status": "completed", **carried,
                "total": pending + completed, "completed": completed, "queued": min(pending, queue_cap),
                "running": 0, "failed": 0, "peak_queued": min(pending, queue_cap), "peak_workers": 0,
                "peak_batch": 0, "stage": "complete", "last_error": "",
            }
            if not pending and not (resumed and prior.get('ai_waiting')):
                if prior.get('ai_waiting'):
                    self.wake_ai_queue()
                    self._IDENTIFICATION_ACTIVE = False
                    return
                await asyncio.to_thread(self.CHANNEL_DB.save_identification_job, job)
                self._IDENTIFICATION_ACTIVE = False
                return
            self._IDENTIFICATION_JOB_ID += 1
            job.update(job_id=f"ident-{time.time_ns()}-{self._IDENTIFICATION_JOB_ID}", retry_failed=retry_failed, status="running", stage="tmdb")
            if resumed:
                job['ai_count'] = await asyncio.to_thread(self.CHANNEL_DB.resume_ai, prior.get('job_id'), job['job_id'])
                job['total'] += job['ai_count']
            await asyncio.to_thread(self.CHANNEL_DB.save_identification_job, job)
            semaphore = asyncio.Semaphore(workers)
            active = 0

            async def finish(refs: list[dict], result: dict) -> None:
                outcome = result.get('match_status') or 'unmatched'
                reason = result.get('match_reason') or ''
                if outcome == 'matched':
                    await asyncio.to_thread(self.CHANNEL_DB.save_tmdb_name_cache, result['media_type'], result['tmdb_id'],
                                            result['title'], result.get('year') or '')
                if outcome == 'failed':
                    # A retry must not erase previously verified suggestions on provider failure.
                    retained = [ref for ref in refs if ref['match_status'] == 'needs_confirmation']
                    refs = [ref for ref in refs if ref['match_status'] != 'needs_confirmation']
                    job['needs_confirmation'] += len(retained)
                    job['completed'] += len(retained)
                    job['stage'] = 'AI' if 'AI' in reason else 'TMDB'
                    job['last_error'] = reason
                try:
                    await asyncio.to_thread(self.CHANNEL_DB.update_identification_result, refs, result, reason, outcome)
                except sqlite3.Error as exc:
                    outcome = 'failed'
                    job['stage'] = '数据库/SQLite 写入'
                    job['last_error'] = f'数据库写入失败（{type(exc).__name__}）'
                    await asyncio.to_thread(self.CHANNEL_DB.update_identification_result, refs, None, job['last_error'], outcome)
                job['completed'] += len(refs)
                if outcome in {'matched', 'needs_confirmation', 'filtered', 'failed'}:
                    job[outcome] += len(refs)
                job['queued'] = min(queue_cap, max(0, job['total'] - job['completed'] - job['running']))
                await asyncio.to_thread(self.CHANNEL_DB.save_identification_job, job.copy())

            async def apply_group(refs: list[dict], result: dict, allow_ai: bool) -> list[dict]:
                # Episode bounds may resolve just some of the episodes of an ambiguous show.
                by_episode = {}
                for ref in refs:
                    episode = ref['episode'] if result.get('check_episode') else None
                    by_episode.setdefault(episode, []).append(ref)
                remaining = []
                for episode, members in by_episode.items():
                    resolved = self.apply_episode_evidence(result, episode)
                    if allow_ai and (resolved.get('ai_eligible') or resolved.get('match_status') == 'needs_confirmation'):
                        remaining.extend(members)
                    else:
                        await finish(members, resolved)
                return remaining

            async def inspect(group: dict):
                nonlocal active
                async with semaphore:
                    active += 1
                    job.update(running=active, peak_workers=max(job['peak_workers'], active))
                    try:
                        await asyncio.to_thread(self.CHANNEL_DB.save_identification_job, job.copy())
                        raw = group['raw']
                        if group['reason']:
                            result = {'match_status': 'filtered', 'match_reason': group['reason']}
                        else:
                            result = await self.match_channel_rules(raw, image_base) if raw else None
                            if not result:
                                result = {'match_status': 'unmatched', 'match_reason': '没有可用标题'}
                        unresolved = await apply_group(group['refs'], result, ai_enabled)
                        if unresolved:
                            rank = group['priority']
                            return unresolved, self.ai_ticket(raw, result, 0 if rank == 0 else rank + 1)
                    finally:
                        active -= 1
                        job['running'] = active

            try:
                cursor = None
                state = await asyncio.to_thread(self.read_phase1_state)
                subscriptions = {self.normalize_media_name(x['title']) for x in self.canonical_subscription_entries(state)
                                 if x.get('tmdb_id')}
                cutoff = self.time.time() - 7 * 86400
                await asyncio.to_thread(self.CHANNEL_DB.stage_scan, [], True)
                while True:
                    page = await asyncio.to_thread(self.CHANNEL_DB.unmatched_identification_page, batch_size, cursor,
                                                   retry_failed, include_confirmation=ai_enabled)
                    if not page:
                        break
                    last = page[-1]
                    cursor = (str(last.get('date') or ''), last['channel_id'], last['message_id'])
                    job['peak_batch'] = max(job['peak_batch'], len(page))
                    ranks = []
                    for row in page:
                        rank = 0
                        if ai_enabled:
                            name = self.normalize_media_name(self.channel_message_input(row)[0])
                            rank = self.identification_priority(row, name in subscriptions, cutoff)
                        ranks.append((row['channel_id'], row['message_id'], rank))
                    await asyncio.to_thread(self.CHANNEL_DB.stage_scan, ranks)

                after = (-1, 0)
                while page := await asyncio.to_thread(self.CHANNEL_DB.scan_page, batch_size, after):
                    after = (page[-1]['priority'], page[-1]['seq'])
                    grouped = {}
                    for row in page:
                        raw, evidence = self.channel_message_input(row)
                        _, reason = self.classify_channel_resource(row['title'], row['text'])
                        key = (self.normalize_media_name(raw), evidence['year'], bool(self._ANIMATION_HINT_RE.search(raw)),
                               bool(self._LIVE_ACTION_HINT_RE.search(raw)), reason)
                        group = grouped.setdefault(key, {'raw': raw, 'reason': reason, 'refs': [], 'priority': row['priority']})
                        group['refs'].append({k: row[k] for k in ('channel_id', 'message_id', 'match_status')} |
                                             {'episode': evidence['episode'], 'season': evidence['season']})
                    groups = list(grouped.values())
                    for offset in range(0, len(groups), queue_cap):
                        chunk = groups[offset:offset + queue_cap]
                        results = await asyncio.gather(*(inspect(group) for group in chunk))
                        entries = [r for r in results if r]
                        if entries:
                            job['ai_count'] = job.get('ai_count', 0) + sum(len(refs) for refs, _ in entries)
                            await asyncio.to_thread(self.CHANNEL_DB.enqueue_ai, entries, job.copy())
                            self.wake_ai_queue()
                await asyncio.to_thread(self.CHANNEL_DB.stage_scan, [], True)
                if job.get('ai_count'):
                    job['stage'] = 'AI'
                    await asyncio.to_thread(self.CHANNEL_DB.save_identification_job, job.copy())
                    await self.drain_ai_queue(flush=True)
                job["queued"] = 0
                job["running"] = 0
                job["status"] = "failed" if job["failed"] and not job["matched"] and not job["needs_confirmation"] else "completed"
                job["stage"] = job.get("stage") if job["status"] == "failed" else "complete"
                if job.get('ai_count'):
                    job.update(status='waiting', stage='AI')
                    self.wake_ai_queue()
                await asyncio.to_thread(self.CHANNEL_DB.save_identification_job, job)
                self._IDENTIFICATION_ACTIVE = False
            except asyncio.CancelledError:
                self._IDENTIFICATION_ACTIVE = False
                job["status"] = "failed"
                job["queued"] = 0
                job["running"] = 0
                job["stage"] = "interrupted"
                job["last_error"] = "识别任务中断，可再次触发继续处理"
                await asyncio.to_thread(self.CHANNEL_DB.save_identification_job, job)
                raise
            except Exception as exc:
                self._IDENTIFICATION_ACTIVE = False
                job["status"] = "failed"
                job["queued"] = 0
                job["running"] = 0
                job["stage"] = "数据库/队列"
                job["last_error"] = f"识别队列处理失败（{type(exc).__name__}）"
                await asyncio.to_thread(self.CHANNEL_DB.save_identification_job, job)

    def ensure_unmatched_tmdb_backfill(self) -> None:
        now = self.time.monotonic()
        if (self._unmatched_tmdb_task is None or self._unmatched_tmdb_task.done()) and now - self._unmatched_tmdb_last_started >= 3600:
            self._unmatched_tmdb_last_started = now
            self._unmatched_tmdb_task = asyncio.create_task(self.backfill_unmatched_channel_messages())

    async def _channel_immediate_check(self) -> None:
        settings = await self.get_settings_data()
        channel_ids = self.parse_channel_list(settings.get("monitor_channels"))
        if not channel_ids:
            return
        cursors = {cid: int(self.CHANNEL_DB.get_sync(cid).get("newest_message_id") or 0) for cid in channel_ids}
        await self.sync_channel_database(channel_ids)
        state = await asyncio.to_thread(self.read_phase1_state)
        if self.auto_transfer_enabled(state):
            rows: list[dict[str, Any]] = []
            for cid, cursor in cursors.items():
                rows.extend(await asyncio.to_thread(self.CHANNEL_DB.list_messages_after, cid, cursor, 200))
            await self.auto_transfer_channel_rows(rows)

    def read_phase1_state(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.PHASE1_STATE_FILE.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            return {"ignored": [], "matches": {}}

