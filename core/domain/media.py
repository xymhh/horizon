"""季集解析与正式命名（{tmdb-id} 文件夹、SxxExx 文件名），自 backend/main.py 原样迁入。"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path
from typing import Any


_CN_NUMERALS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


_SEASON_TOKEN = r"(?:\d{1,2}|[一二两三四五六七八九十]{1,3})"


_EPISODE_PATTERNS = (
    re.compile(r"(?i)s(?P<season>\d{1,2})\s*e(?:p)?(?P<episode>\d{1,4})"),
    re.compile(rf"(?i)(?:第\s*(?P<season>{_SEASON_TOKEN})\s*季\s*)?第\s*(?P<episode>\d{{1,4}})\s*[集话]"),
    re.compile(r"(?i)(?:^|\s)ep?\s*(?P<episode>\d{1,4})(?:$|\s)") ,
)


def _season_number(token: Any) -> int:
    """Convert an Arabic or Chinese season token (2 / 二 / 十二) to int, 0 if invalid."""
    text = str(token or "").strip()
    if text.isdigit():
        return int(text)
    if not text or any(ch not in _CN_NUMERALS and ch != "十" for ch in text):
        return 0
    if "十" in text:
        tens, _, ones = text.partition("十")
        return (_CN_NUMERALS.get(tens, 1) if tens else 1) * 10 + (_CN_NUMERALS.get(ones, 0) if ones else 0)
    return _CN_NUMERALS.get(text, 0) if len(text) == 1 else 0


def parse_title_season(title: str) -> int:
    """Season declared by a channel/message title, e.g. 第二季 / 第2季 / Season 2 / S02. 0 if none."""
    text = unicodedata.normalize("NFKC", str(title or ""))
    match = re.search(rf"第\s*({_SEASON_TOKEN})\s*季", text)
    if match:
        return _season_number(match.group(1))
    match = re.search(r"(?i)(?:season|s)\s*(\d{1,2})(?!\d)", text)
    if match:
        return int(match.group(1))
    return 0


def parse_media_episode(title: str) -> tuple[int, int]:
    text = unicodedata.normalize("NFKC", str(title or ""))
    for pattern in _EPISODE_PATTERNS:
        match = pattern.search(text)
        if match:
            try:
                # Season 0 means "not stated"; callers apply title/folder hints
                # instead of silently assuming season 1.
                season = _season_number(match.groupdict().get("season"))
                episode = int(match.groupdict().get("episode") or 0)
            except (TypeError, ValueError):
                continue
            if episode > 999:
                year_context = text[:match.start()] + " " + text[match.end():]
                year_match = re.search(r"(?<!\d)(?:19|20)\d{2}(?!\d)", year_context)
                episode_text = str(match.groupdict().get("episode") or "")
                if year_match and len(episode_text) == 4 and episode_text.endswith(year_match.group(0)[-2:]):
                    episode = int(episode_text[:2])
            if 0 < episode <= 999:
                return season, episode
    return 0, 0


def parse_title_episode_max(title: str) -> tuple[int, int]:
    """Highest (season, episode) a channel title claims to contain.

    Range packs (S02E01-E08 / 全08集 / 更至8集) must report the last
    episode: judging coverage by the first episode marks a pack that
    carries a brand-new final episode as already covered.
    """
    text = unicodedata.normalize("NFKC", str(title or ""))
    season, episode = parse_media_episode(text)
    season = season or parse_title_season(text)
    best = episode
    for match in re.finditer(r"(?i)e(?:p)?\s*\d{1,4}\s*[-~至到]\s*(?:e(?:p)?\s*)?(\d{1,4})", text):
        best = max(best, int(match.group(1)))
    for pattern in (r"全\s*(\d{1,4})\s*集", r"(\d{1,4})\s*集全",
                    r"(?:更新至|更至|更)\s*(?:第\s*)?(\d{1,4})\s*集"):
        match = re.search(pattern, text)
        if match:
            best = max(best, int(match.group(1)))
    return season, best


def parse_resolved_episode_file(file: dict[str, Any], title_season_hint: int = 0) -> tuple[int, int]:
    """Parse a season and episode from a resolved share file's name or path.

    Season precedence: explicit season in the file name, then a season folder
    in the path, then the season declared by the channel message title
    (e.g. 第二季), and only then season 1. Share files often carry no season
    at all (01-第1话.mp4), so defaulting straight to 1 misfiles season 2+.
    """
    values = [unicodedata.normalize("NFKC", str(file.get(key) or "")).replace("\\", "/") for key in ("name", "path")]
    combined = "/".join(values)
    season_hint_match = re.search(rf"(?i)(?:^|[/\s])(?:s|season)\s*(\d{{1,2}})(?:[/\s]|$)|第\s*({_SEASON_TOKEN})\s*季", combined)
    folder_season = _season_number(season_hint_match.group(1) or season_hint_match.group(2)) if season_hint_match else 0
    season_hint = folder_season or int(title_season_hint or 0) or 1
    numeric_episode: int | None = None
    for text in values:
        for component in reversed([part for part in text.split("/") if part]):
            season, episode = parse_media_episode(Path(component).stem)
            if episode:
                return season or season_hint, episode
            numeric = re.match(r"^(\d{1,4})(?:[-_.\s].*)?$", Path(component).stem)
            if numeric and text == values[0]:
                numeric_episode = int(numeric.group(1))
    if numeric_episode is not None:
        return season_hint, numeric_episode
    episode_match = re.search(r"(?i)s(?P<season>\d{1,2})\s*e(?:p)?(?P<episode>\d{1,4})", unicodedata.normalize("NFKC", values[0]))
    if episode_match:
        episode_text = episode_match.group("episode")
        year_context = " ".join(values[1:] + [values[0][:episode_match.start()], values[0][episode_match.end():]])
        year_match = re.search(r"(?<!\d)(?:19|20)\d{2}(?!\d)", year_context)
        if len(episode_text) == 4 and year_match and episode_text.endswith(year_match.group(0)[-2:]):
            episode = int(episode_text[:2])
            if episode > 0:
                return int(episode_match.group("season") or 1), episode
    return 0, 0


def _media_info_parts(metadata: dict[str, Any] | None) -> list[str]:
    if not metadata:
        return []
    streams = metadata.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    parts: list[str] = []
    width = int(video.get("width") or 0)
    if width >= 3800:
        parts.append("2160p")
    elif width >= 2500:
        parts.append("1440p")
    elif width >= 1900:
        parts.append("1080p")
    elif width >= 1200:
        parts.append("720p")
    elif width > 0:
        parts.append("480p")
    transfer = str(video.get("color_transfer") or "")
    if transfer in {"smpte2084", "arib-std-b67"}:
        parts.append("HDR")
    codec = str(video.get("codec_name") or "").lower()
    codec_map = {"hevc": "H.265", "h264": "H.264", "av1": "AV1", "vp9": "VP9", "mpeg4": "MPEG4"}
    if codec in codec_map:
        parts.append(codec_map[codec])
    pix = str(video.get("pix_fmt") or "")
    if "10" in pix:
        parts.append("10-bit")
    rate = str(video.get("avg_frame_rate") or video.get("r_frame_rate") or "")
    try:
        num, den = rate.split("/")
        fps = round(int(num) / int(den)) if int(den) else 0
    except (ValueError, ZeroDivisionError):
        fps = 0
    if fps >= 50:
        parts.append(f"{fps}fps")
    acodec = str(audio.get("codec_name") or "").lower()
    channels = int(audio.get("channels") or 0)
    layout = {8: "7.1", 6: "5.1", 2: "2.0", 1: "1.0"}.get(channels, "")
    audio_map = {"eac3": "DDP", "ac3": "DD", "dts": "DTS", "truehd": "TrueHD", "aac": "AAC", "flac": "FLAC", "opus": "Opus"}
    if acodec in audio_map:
        parts.append(f"{audio_map[acodec]} {layout}".strip())
    return parts


def format_media_filename(title: str, year: Any, tmdb_id: Any, season: int, episode: int, extension: str, metadata: dict[str, Any] | None = None) -> str:
    safe_title = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(title or "未命名影视"))
    safe_title = re.sub(r"\s+", " ", safe_title).strip(" .") or "未命名影视"
    year_text = str(year or "").strip()
    try:
        tmdb_text = str(int(tmdb_id))
    except (TypeError, ValueError):
        tmdb_text = "0"
    ext = str(extension or "").strip()
    if ext and not ext.startswith("."):
        ext = "." + ext
    if not re.fullmatch(r"\.[A-Za-z0-9]{1,10}", ext):
        ext = ".mkv"
    info = _media_info_parts(metadata)
    if info:
        parts = [safe_title]
        if year_text:
            parts.append(year_text)
        parts.append(f"{{tmdb-{tmdb_text}}}")
        if season > 0 and episode > 0:
            parts.append(f"S{season:02d}E{episode:02d}")
            parts.append(f"第{episode}集")
        elif episode > 0:
            parts.append(f"E{episode:02d}")
        parts.extend(info)
        return ".".join(parts) + ext
    parts = [f"{safe_title} ({year_text})" if year_text else safe_title, f"{{tmdb-{tmdb_text}}}"]
    if season > 0 and episode > 0:
        parts.append(f"S{season:02d}E{episode:02d}")
    elif episode > 0:
        parts.append(f"E{episode:02d}")
    return " ".join(parts) + ext


def task_dedupe_key(tmdb_id: int, media_type: str, season: int, episode: int, source_url: str) -> str:
    if tmdb_id > 0 and media_type == "tv" and episode > 0:
        return f"tmdb:{tmdb_id}:s{season or 1}:e{episode}"
    if tmdb_id > 0:
        return f"tmdb:{tmdb_id}:feature"
    return "url:" + hashlib.sha256(source_url.encode("utf-8")).hexdigest()


def gopeed_task_id(payload: Any) -> str:
    if isinstance(payload, str):
        return payload.strip()
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, str):
            return data.strip()
        if isinstance(data, dict):
            return str(data.get("id") or data.get("task_id") or data.get("taskId") or "").strip()
        return str(payload.get("id") or payload.get("task_id") or payload.get("taskId") or "").strip()
    return ""


def media_extension(metadata: dict[str, Any], suffix: str) -> str:
    formats = str((metadata.get("format") or {}).get("format_name") or "").split(",")
    if "matroska" in formats:
        return ".mkv"
    if "webm" in formats:
        return ".webm"
    if "mp4" in formats or "mov" in formats:
        return suffix if suffix.lower() in {".mp4", ".mov", ".m4v"} else ".mp4"
    if "mpegts" in formats:
        return ".ts"
    if "avi" in formats:
        return ".avi"
    return suffix
