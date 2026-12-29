"""search_transfer 路由（独立版适配器，只做翻译，业务在 core/app）。"""
from __future__ import annotations

import asyncio
import json
import logging
import glob
import hashlib
import hmac
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import threading
import unicodedata
import urllib.parse
import zipfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from backend.deps import get_services

router = APIRouter()


@router.get("/api/channels/credentials")
async def get_channel_credentials(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    return await asyncio.to_thread(svc.site_channels.masked_credentials, svc.CREDENTIALS_FILE)


@router.put("/api/channels/credentials")
async def put_channel_credentials(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="凭据格式不正确")
    await asyncio.to_thread(svc.site_channels.save_credentials, svc.CREDENTIALS_FILE, body)
    return await asyncio.to_thread(svc.site_channels.masked_credentials, svc.CREDENTIALS_FILE)


@router.post("/api/channels/{site}/login")
async def channel_login(site: str, request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    if site not in svc.site_channels.CHANNEL_KEYS:
        raise HTTPException(status_code=404, detail="未知渠道")
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="登录内容格式不正确")
    updates = {k: body[k] for k in svc.site_channels.CHANNEL_KEYS[site] if k in body}
    await asyncio.to_thread(svc.site_channels.save_credentials, svc.CREDENTIALS_FILE, updates)
    params = await asyncio.to_thread(svc.site_channels.load_credentials, svc.CREDENTIALS_FILE)
    if site == "hdhaven" and (
        not str(params.get("hdhaven_cookie") or "").strip()
        or any(str(body.get(key) or "").strip() for key in (
            "hdhaven_username", "hdhaven_password", "hdhaven_turnstile_solver_url", "hdhaven_turnstile_solver_key"
        ))
    ):
        params = await svc.channel_params("hdhaven", force_hdhaven=bool(str(params.get("hdhaven_cookie") or "").strip()))
        if not str(params.get("hdhaven_cookie") or "").strip():
            raise HTTPException(status_code=422, detail="hdhaven 没有可用会话")
        await asyncio.to_thread(svc.site_channels.save_credentials, svc.CREDENTIALS_FILE, {"hdhaven_cookie": params["hdhaven_cookie"]})
    if site == "gying" and str(body.get("gying_password") or "").strip():
        from core.infra.channels import gying as gying_mod
        try:
            cookie = await asyncio.to_thread(
                gying_mod.login,
                str(params.get("gying_username") or "").strip(),
                str(params.get("gying_password") or ""),
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        await asyncio.to_thread(svc.site_channels.save_credentials, svc.CREDENTIALS_FILE, {"gying_cookie": cookie})
        params = await asyncio.to_thread(svc.site_channels.load_credentials, svc.CREDENTIALS_FILE)
    re0_info = None
    if site == "re0" and (str(body.get("re0_password") or "").strip() or not svc.site_channels.re0_configured(params)):
        username = str(params.get("re0_username") or "").strip()
        password = str(params.get("re0_password") or "")
        if username and password:
            try:
                cookie, re0_info = await asyncio.to_thread(svc.re0_login.login_and_verify, username, password)
            except RuntimeError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            await asyncio.to_thread(svc.site_channels.save_credentials, svc.CREDENTIALS_FILE, {"re0_cookie": cookie})
            params = await asyncio.to_thread(svc.site_channels.load_credentials, svc.CREDENTIALS_FILE)
    if re0_info is not None:
        await asyncio.to_thread(svc.site_channels.save_credentials, svc.CREDENTIALS_FILE, {f"{site}_enabled": True})
        return {"ok": True, "site": site, **re0_info}
    try:
        info = await asyncio.to_thread(svc.site_channels.verify_channel, site, params)
    except RuntimeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await asyncio.to_thread(svc.site_channels.save_credentials, svc.CREDENTIALS_FILE, {f"{site}_enabled": True})
    return {"ok": True, "site": site, **info}


@router.delete("/api/channels/{site}/login")
async def channel_logout(site: str, request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    if site not in svc.site_channels.CHANNEL_KEYS:
        raise HTTPException(status_code=404, detail="未知渠道")
    await asyncio.to_thread(svc.site_channels.save_credentials, svc.CREDENTIALS_FILE, {k: None for k in svc.site_channels.CHANNEL_KEYS[site]})
    return {"ok": True, "site": site}


@router.put("/api/channels/{site}/enabled")
async def channel_set_enabled(site: str, request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    if site not in svc.site_channels.CHANNEL_KEYS:
        raise HTTPException(status_code=404, detail="未知渠道")
    body = await request.json()
    if not isinstance(body, dict) or not isinstance(body.get("enabled"), bool):
        raise HTTPException(status_code=400, detail="enabled 必须是布尔值")
    await asyncio.to_thread(svc.site_channels.save_credentials, svc.CREDENTIALS_FILE, {f"{site}_enabled": body["enabled"]})
    return {"ok": True, "site": site, "enabled": body["enabled"]}


@router.get("/api/channels/status")
async def channels_status(request: Request, svc=Depends(get_services)):
    """三渠道个人信息与积分；单渠道失败只报该行，不连带其它渠道，
    也不在打开设置时触发 hdhaven 浏览器登录。"""
    svc.require_auth(request)
    params = await asyncio.to_thread(svc.site_channels.load_credentials, svc.CREDENTIALS_FILE)

    async def one(site: str) -> dict[str, Any]:
        configured = {
            "re0": svc.site_channels.re0_configured(params),
            "dian115": bool(str(params.get("dian115_email") or "").strip()
                            or str(params.get("dian115_cookie") or "").strip()),
            "hdhaven": bool(str(params.get("hdhaven_cookie") or "").strip()
                            or str(params.get("hdhaven_username") or "").strip()),
            "gying": bool(str(params.get("gying_cookie") or "").strip() or str(params.get("gying_username") or "").strip()),
        }[site]
        if not svc.site_channels.channel_enabled(params, site):
            return {"logged": False, "enabled": False, "configured": configured}
        if not configured:
            return {"logged": False, "enabled": True}
        try:
            site_params = params
            if site == "gying":
                site_params = await svc.channel_params("gying")
            profile = await asyncio.to_thread(svc.site_channels.channel_profile, site, site_params)
            return {"logged": True, "enabled": True, **profile}
        except Exception as exc:  # 单渠道失败不拖垮整页
            return {"logged": False, "enabled": True, "configured": True, "error": str(exc)[:160]}

    re0, dian, haven, gying = await asyncio.gather(one("re0"), one("dian115"), one("hdhaven"), one("gying"))
    return {"re0": re0, "dian115": dian, "hdhaven": haven, "gying": gying}


@router.get("/api/re0/status")
async def re0_status(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    params = await asyncio.to_thread(svc.site_channels.load_credentials, svc.CREDENTIALS_FILE)
    if not svc.site_channels.re0_configured(params):
        return {"connected": False, "error": "Re0 未配置，请在视界设置里填凭据"}
    try:
        me = await asyncio.to_thread(svc.site_channels.re0_me, params)
        return {"connected": True, "status": me}
    except RuntimeError as exc:
        return {"connected": False, "error": str(exc)}


@router.post("/api/re0/resources/search")
async def re0_resource_search(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="搜索条件格式不正确")
    try:
        tmdb_id = int(body.get("tmdb_id") or 0)
    except (TypeError, ValueError):
        tmdb_id = 0
    media_type = str(body.get("media_type") or "")
    if tmdb_id <= 0 or media_type not in {"movie", "tv"}:
        raise HTTPException(status_code=400, detail="资源检索需要 TMDB ID 和媒体类型")
    params = await asyncio.to_thread(svc.site_channels.load_credentials, svc.CREDENTIALS_FILE)
    if not svc.site_channels.channel_enabled(params, "re0") or not svc.site_channels.re0_configured(params):
        return {"items": [], "error": None, "upstream_unavailable": False, "disabled": True}
    try:
        rows = await asyncio.to_thread(svc.site_channels.re0_search, params, media_type, tmdb_id)
    except RuntimeError as exc:
        return {"items": [], "error": str(exc), "upstream_unavailable": True}
    items = [svc.normalize_re0_resource(row) for row in rows]
    items = [item for item in items if str(item.get("pan_type") or "115") in {"115", "115网盘", "quark", "夸克", "夸克网盘", ""}]
    quark_items = [item for item in items if "pan.quark.cn/s/" in str(item.get("share_url") or "")]
    if quark_items:
        items = [item for item in items if svc.peek_quark_link(str(item.get("share_url") or "")) is not False]
        uncached = [(str(i.get("share_url") or ""), str(i.get("password") or "")) for i in quark_items
                    if svc.peek_quark_link(str(i.get("share_url") or "")) is None]
        if uncached:
            asyncio.create_task(svc.validate_quark_links_background(uncached))
    return {"items": items, "error": None, "upstream_unavailable": False}


@router.post("/api/re0/resources/transfer")
async def re0_resource_transfer(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="转存内容格式不正确")
    item = body.get("resource") if isinstance(body.get("resource"), dict) else body
    resource = svc.normalize_re0_resource(item)
    points = max(0, int(resource.get("points") or 0))
    paid_required = points > 0 and not bool(resource.get("unlocked"))
    if paid_required and body.get("confirm_paid") is not True:
        raise HTTPException(status_code=400, detail="该资源需要积分，确认后才能转存")
    share_url = str(resource.get("share_url") or "")
    password = str(resource.get("password") or resource.get("access_code") or "")
    if not ("115.com/s/" in share_url or "115cdn.com/s/" in share_url):
        slug = str(resource.get("slug") or "")
        if not slug:
            raise HTTPException(status_code=400, detail="资源缺少 Re0 slug，无法解锁")
        params = await asyncio.to_thread(svc.site_channels.load_credentials, svc.CREDENTIALS_FILE)
        if not svc.site_channels.channel_enabled(params, "re0"):
            raise HTTPException(status_code=409, detail="Re0 渠道已停用，请在设置里打开开关")
        # 手动确认即授权花费该条积分，单条上限只拦未确认/自动解锁
        try:
            unlocked = await asyncio.to_thread(svc.site_channels.re0_unlock, params, slug)
        except RuntimeError as exc:
            print(f"Re0 转存失败：{exc}", flush=True)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        share_url = unlocked["share_url"]
        password = unlocked["password"] or password
    if "pan.quark.cn/s/" in share_url:
        if await asyncio.to_thread(svc.check_quark_link, share_url, password) is False:
            raise HTTPException(status_code=422, detail="夸克分享已失效，换一条资源试试")
        task = await svc.create_media_transfer_task(
            source_url=share_url,
            title=str(body.get("title") or resource.get("title") or ""),
            tmdb_id=int(body.get("tmdb_id") or 0),
            media_type=str(body.get("media_type") or ""),
            year=str(body.get("year") or ""),
            source="manual", share_pw=password,
        )
        return {"ok": True, "result": {"message": "夸克资源已加入下载队列", "task": task}}
    try:
        result = await svc.receive_to_115(
            share_url, password,
            title=str(body.get("title") or resource.get("title") or ""),
            tmdb_id=int(body.get("tmdb_id") or 0),
            media_type=str(body.get("media_type") or ""),
            year=str(body.get("year") or ""),
        )
    except RuntimeError as exc:
        print(f"115 转存失败：{exc}", flush=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True, "result": result}


@router.post("/api/sites/resources/search")
async def site_resource_search(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="搜索条件格式不正确")
    site = str(body.get("site") or "")
    if site not in svc.SITE_NAMES:
        raise HTTPException(status_code=400, detail="未知资源站点")
    try:
        tmdb_id = int(body.get("tmdb_id") or 0)
    except (TypeError, ValueError):
        tmdb_id = 0
    media_type = str(body.get("media_type") or "")
    if tmdb_id <= 0 or media_type not in {"movie", "tv"}:
        raise HTTPException(status_code=400, detail="资源检索需要 TMDB ID 和媒体类型")
    creds = await asyncio.to_thread(svc.site_channels.load_credentials, svc.CREDENTIALS_FILE)
    configured = {
        "dian115": bool(str(creds.get("dian115_email") or "").strip() or str(creds.get("dian115_cookie") or "").strip()),
        "hdhaven": bool(str(creds.get("hdhaven_cookie") or "").strip()
                        or (str(creds.get("hdhaven_username") or "").strip() and str(creds.get("hdhaven_password") or ""))),
        "gying": bool(str(creds.get("gying_cookie") or "").strip() or str(creds.get("gying_username") or "").strip()),
    }[site]
    if not svc.site_channels.channel_enabled(creds, site) or not configured:
        return {"items": [], "error": None, "upstream_unavailable": False, "disabled": True}
    try:
        params = await svc.channel_params(site)
        try:
            rows = await asyncio.to_thread(svc.site_channels.search_site, site, media_type, tmdb_id, params, str(body.get("title") or ""), str(body.get("year") or ""))
        except svc.site_channels.HdhavenAuthError:
            params = await svc.channel_params(site, force_hdhaven=True)
            rows = await asyncio.to_thread(svc.site_channels.search_site, site, media_type, tmdb_id, params, str(body.get("title") or ""), str(body.get("year") or ""))
    except (RuntimeError, HTTPException) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return {"items": [], "error": detail, "upstream_unavailable": True}
    items = [svc.normalize_site_resource(row, site) for row in rows]
    # 只保留夸克/115；未解锁的积分资源没有链接，解锁后是 115，保留
    items = [item for item in items if svc.supported_share_url(item.get("share_url") or "") or item.get("ref")]
    quark_items = [item for item in items if "pan.quark.cn/s/" in str(item.get("share_url") or "")]
    if quark_items:
        items = [item for item in items if svc.peek_quark_link(str(item.get("share_url") or "")) is not False]
        uncached = [(str(i.get("share_url") or ""), str(i.get("password") or "")) for i in quark_items
                    if svc.peek_quark_link(str(i.get("share_url") or "")) is None]
        if uncached:
            asyncio.create_task(svc.validate_quark_links_background(uncached))
    return {
        "items": items,
        "error": None,
        "upstream_unavailable": False,
    }


@router.post("/api/sites/resources/transfer")
async def site_resource_transfer(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="转存内容格式不正确")
    site = str(body.get("site") or "")
    if site not in svc.SITE_NAMES:
        raise HTTPException(status_code=400, detail="未知资源站点")
    item = body.get("resource") if isinstance(body.get("resource"), dict) else {}
    resource = svc.normalize_site_resource(item, site) if item.get("remark") else item
    points = max(0, int(resource.get("points") or 0))
    share_url = str(resource.get("share_url") or "")
    password = str(resource.get("password") or resource.get("access_code") or "")
    if "pan.quark.cn/s/" in share_url:
        if await asyncio.to_thread(svc.check_quark_link, share_url, password) is False:
            raise HTTPException(status_code=422, detail="夸克分享已失效，换一条资源试试")
        task = await svc.create_media_transfer_task(
            source_url=share_url,
            title=str(body.get("title") or resource.get("title") or ""),
            tmdb_id=int(body.get("tmdb_id") or 0),
            media_type=str(body.get("media_type") or ""),
            year=str(body.get("year") or ""),
            source="manual", share_pw=password,
        )
        return {"ok": True, "result": {"message": "夸克资源已加入下载队列", "task": task}}
    if not ("115.com/s/" in share_url or "115cdn.com/s/" in share_url):
        if points > 0 and body.get("confirm_paid") is not True:
            raise HTTPException(status_code=400, detail="该资源需要积分，确认后才能转存")
        ref = str(resource.get("ref") or "")
        if not ref:
            raise HTTPException(status_code=400, detail="资源缺少站点引用，无法解锁")
        try:
            tmdb_id = int(body.get("tmdb_id") or item.get("tmdb_id") or 0)
        except (TypeError, ValueError):
            tmdb_id = 0
        media_type = str(body.get("media_type") or item.get("media_type") or "tv")
        creds = await asyncio.to_thread(svc.site_channels.load_credentials, svc.CREDENTIALS_FILE)
        if not svc.site_channels.channel_enabled(creds, site):
            raise HTTPException(status_code=409, detail=f"{site} 渠道已停用，请在设置里打开开关")
        params = await svc.channel_params(site)
        if body.get("confirm_paid") is True:
            # 手动确认即授权花费该条积分；实际积分高于确认数仍在渠道层拦截
            params = {**params, "max_unlock_points": max(int(params.get("max_unlock_points") or 0), points)}
        try:
            try:
                row = await asyncio.to_thread(
                    svc.site_channels.unlock_site, site, ref, points,
                    media_type if media_type in {"movie", "tv"} else "tv", tmdb_id, params,
                )
            except svc.site_channels.HdhavenAuthError:
                params = await svc.channel_params(site, force_hdhaven=True)
                if body.get("confirm_paid") is True:
                    params = {**params, "max_unlock_points": max(int(params.get("max_unlock_points") or 0), points)}
                row = await asyncio.to_thread(
                    svc.site_channels.unlock_site, site, ref, points,
                    media_type if media_type in {"movie", "tv"} else "tv", tmdb_id, params,
                )
        except RuntimeError as exc:
            print(f"{site} 转存解锁失败：{exc}", flush=True)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        target = svc.normalize_site_resource(row, site)
        share_url = target["share_url"]
        password = str(target.get("password") or password)
        if not share_url:
            raise HTTPException(status_code=422, detail="解锁失败，未拿到分享链接")
    if "pan.quark.cn/s/" in share_url:
        if await asyncio.to_thread(svc.check_quark_link, share_url, password) is False:
            raise HTTPException(status_code=422, detail="夸克分享已失效，换一条资源试试")
        task = await svc.create_media_transfer_task(
            source_url=share_url,
            title=str(body.get("title") or resource.get("title") or ""),
            tmdb_id=int(body.get("tmdb_id") or 0),
            media_type=str(body.get("media_type") or ""),
            year=str(body.get("year") or ""),
            source="manual", share_pw=password,
        )
        return {"ok": True, "result": {"message": "夸克资源已加入下载队列", "task": task}}
    try:
        result = await svc.receive_to_115(
            share_url, password,
            title=str(body.get("title") or resource.get("title") or ""),
            tmdb_id=int(body.get("tmdb_id") or 0),
            media_type=str(body.get("media_type") or ""),
            year=str(body.get("year") or ""),
        )
    except RuntimeError as exc:
        print(f"115 转存失败：{exc}", flush=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True, "result": result}


@router.get("/api/integrations")
async def integrations(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    try:
        env = await svc.read_horizon_env()
    except HTTPException:
        env = {}
    params = await asyncio.to_thread(svc.site_channels.load_credentials, svc.CREDENTIALS_FILE)
    channel_enabled = {site: svc.site_channels.channel_enabled(params, site) for site in ("re0", "dian115", "hdhaven", "gying")}
    re0_connected = channel_enabled["re0"] and svc.site_channels.re0_configured(params)
    site_available = {
        "dian115": channel_enabled["dian115"] and bool(str(params.get("dian115_email") or "").strip()
                                                       or str(params.get("dian115_cookie") or "").strip()),
        "gying": channel_enabled["gying"] and bool(str(params.get("gying_cookie") or "").strip() or str(params.get("gying_username") or "").strip()),
        "hdhaven": channel_enabled["hdhaven"] and bool(str(params.get("hdhaven_cookie") or "").strip()
                                                       or (str(params.get("hdhaven_username") or "").strip()
                                                           and str(params.get("hdhaven_password") or ""))),
    }
    return {
        "tmdb_configured": bool(str(env.get("ENV_TMDB_API_KEY") or "").strip()),
        "telegram_configured": bool(str(env.get("ENV_TG_API_ID") or "").strip() and str(env.get("ENV_TG_API_HASH") or "").strip()),
        "tg_logged": (svc.CONFIG_DIR / "tg_session.session").exists() and (svc.CONFIG_DIR / "tg_session.session").stat().st_size > 0,
        "emby_configured": all(svc.emby_settings_from_env(env)[:2]),
        "gopeed_configured": bool(svc.GOPEED_BASE_URL and svc.GOPEED_TOKEN),
        "transfer_115_configured": bool(str(env.get("ENV_115_COOKIES") or "").strip()),
        "cloud_logins": {"Re0": re0_connected, **site_available},
        "channel_enabled": channel_enabled,
        "re0_configured": re0_connected,
    }


