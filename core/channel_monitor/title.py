"""频道消息标题清洗、链接提取与资源分类，自 backend/main.py 原样迁入。"""
from __future__ import annotations

import re
import unicodedata
import urllib.parse
from datetime import datetime
from typing import Any


QUARK_SHARE_RE = re.compile(
    r"(?:https?://)?(?:pan\.)?quark\.cn/s/[A-Za-z0-9_-]+(?:\?[^\s<>，。；]*)?",
    re.IGNORECASE,
)


SHARE_CODE_RE = re.compile(
    r"(?:提取码|访问码|取件码|密码|pwd|pass(?:word)?)\s*[:：=]?\s*([A-Za-z0-9]{4,12})",
    re.IGNORECASE,
)


TITLE_LABEL_RE = re.compile(r"(?:名称|标题|资源名|剧名|片名)\s*[:：]\s*([^\r\n]+)")


def extract_channel_title_and_link(text: str, entity_urls: list[str] | None = None) -> tuple[str, str, str]:
    """Extract a display title and Quark share URL from common channel post formats."""
    raw = text or ""
    candidates = [raw, *(entity_urls or [])]
    links: list[str] = []
    for candidate in candidates:
        for match in QUARK_SHARE_RE.finditer(candidate):
            value = match.group(0).rstrip(".,;:!?，。；：！？、)]}>")
            if value and value not in links:
                links.append(value)
    link = links[0] if links else ""
    if link and not link.lower().startswith(("http://", "https://")):
        link = "https://" + link

    code_match = SHARE_CODE_RE.search(raw)
    code = code_match.group(1) if code_match else ""
    if not code and link:
        try:
            code = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query).get("pwd", [""])[0]
        except ValueError:
            code = ""
    title_match = TITLE_LABEL_RE.search(raw)
    if title_match:
        title_source = title_match.group(1)
    else:
        bracketed = re.search(r"《([^》]{1,120})》", raw)
        if bracketed:
            # Keep the bracketed name and adjacent episode/season text from that line.
            line = next((line for line in raw.splitlines() if bracketed.group(0) in line), bracketed.group(0))
            title_source = line
        else:
            title_source = ""
            for line in raw.splitlines():
                cleaned = line.strip()
                if (
                    cleaned
                    and not QUARK_SHARE_RE.search(cleaned)
                    and not re.match(r"^(?:链接|夸克链接|分享链接)\s*[:：]", cleaned)
                    and not re.match(r"^(?:名称|标题|资源名|剧名|片名)\s*[:：]\s*$", cleaned)
                ):
                    title_source = cleaned
                    break
    title_source = QUARK_SHARE_RE.sub("", title_source)
    title_source = SHARE_CODE_RE.sub("", title_source)
    title_source = re.sub(r"^\s*(?:名称|标题|资源名|剧名|片名)\s*[:：]\s*", "", title_source)
    title_source = re.sub(r"\s+", " ", title_source).strip(" \t-—|·:：")
    title = title_source[:160].rstrip() if title_source else "未命名资源"
    return title, link, code


def detect_message_link(text: str, quark_link: str = "") -> tuple[str, str]:
    if quark_link:
        return quark_link, "quark"
    magnet = re.search(r"magnet:\?[^\s<>]+", text, re.IGNORECASE)
    if magnet:
        return magnet.group(0).rstrip("，。；,.;"), "magnet"
    ed2k = re.search(r"ed2k://[^\s<>]+", text, re.IGNORECASE)
    if ed2k:
        return ed2k.group(0).rstrip("，。；,.;"), "ed2k"
    generic = re.search(r"https?://[^\s<>，。；]+", text, re.IGNORECASE)
    if generic:
        return generic.group(0).rstrip("，。；,.;"), "url"
    return "", "unknown"


def summarize_message(message: Any) -> dict[str, Any]:
    raw_text = getattr(message, "message", None) or ""
    entity_urls = [
        str(url)
        for entity in getattr(message, "entities", None) or []
        if (url := getattr(entity, "url", None))
    ]
    markup = getattr(message, "reply_markup", None)
    for row in getattr(markup, "rows", None) or []:
        entity_urls.extend(
            str(button.url)
            for button in getattr(row, "buttons", None) or []
            if getattr(button, "url", None)
        )
    title, quark_link, extract_code = extract_channel_title_and_link(raw_text, entity_urls)
    link, link_type = detect_message_link(raw_text, quark_link)
    text = re.sub(r"\s+", " ", raw_text).strip()
    date = getattr(message, "date", None)
    return {
        "id": getattr(message, "id", None),
        "date": date.isoformat() if isinstance(date, datetime) else None,
        "text": text,
        "title": title,
        "link": link,
        "link_type": link_type,
        "extract_code": extract_code,
        "has_quark": link_type == "quark",
    }


def parse_channel_list(raw: Any) -> list[str]:
    out: list[str] = []
    for line in str(raw or "").replace(",", "\n").splitlines():
        item = line.strip()
        if item and item not in out:
            out.append(item)
    return out


def normalize_subscription_title(value: str) -> str:
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.sub(r"[\W_]+", "", value, flags=re.UNICODE)


_SHORT_DRAMA_DIRECTORY_RE = re.compile(
    r"(?:短剧|短劇|短剧合集|短劇合集|短剧目录|短劇目錄)|[（(]\s*\d+\s*集\s*[）)]",
    re.IGNORECASE,
)


_EPISODE_TAIL_RE = re.compile(
    r"\s+(?:s\d{1,2}\s*(?:e(?:p)?\d{1,4}(?:\s*[-~至到]\s*(?:e(?:p)?)?\d{1,4})?|全\d{1,4}集)"
    r"|e(?:p)?\d{1,4}(?:\s*[-~至到]\s*(?:e(?:p)?)?\d{1,4})?"
    r"|全\d{1,4}集|\d{1,4}集全|年番\d*).*$",
    re.IGNORECASE,
)


_QUALITY_TAIL_RE = re.compile(
    r"\s+(?:(?:8k|4k|2k|2160p|1440p|1080p|720p)[a-z0-9]*|60fps|60帧).*$",
    re.IGNORECASE,
)


_ANIMATION_HINT_RE = re.compile(r"(?:动漫|动画|国漫|番剧|日本动画|动画版|动漫版|anime)", re.IGNORECASE)


_LIVE_ACTION_HINT_RE = re.compile(r"(?:真人版|电视剧版|真人剧)", re.IGNORECASE)


_EPISODE_MAX_RE = re.compile(r"(?i)(?:s\d{1,2}\s*)?e(?:p)?\s*(\d{1,4})(?:\s*[-~至到]\s*(?:e(?:p)?\s*)?(\d{1,4}))?")


def clean_channel_title(value: str) -> str:
    """Reduce a channel directory title to a TMDB-searchable series/movie name."""
    title = unicodedata.normalize("NFKC", str(value or "")).strip()
    title = re.sub(r"https?://\S+|www\.\S+", " ", title, flags=re.IGNORECASE)
    title = re.sub(r"(?:提取码|密码|访问码)\s*[:：]?\s*[A-Za-z0-9]{3,16}", " ", title)
    title = re.sub(r"(?i)\b(?:4K|8K|2K|HDR(?:10)?|SDR|1080P|720P|60FPS)\b", " ", title)
    # Drop invisible format marks (e.g. U+200E) some channels embed.
    title = "".join(char for char in title if unicodedata.category(char) != "Cf").strip()
    if not title or _SHORT_DRAMA_DIRECTORY_RE.search(title):
        return ""
    title = re.sub(r"^(?:片名|剧名|名称)\s*[:：]\s*", "", title)
    # Remove the outer 《…》 marker when it is the title wrapper.
    if title.startswith("《") and "》" in title:
        title = title[1:title.find("》")]
    # 【演员 / 演员】【4K SDR】tag groups are metadata, never the title.
    # Strip them before the slash split, or the slash inside a cast tag
    # truncates the title to "剧名 【演员" and the TMDB search misses.
    unbracketed = re.sub(r"【[^】]*】|\[[^\]]*\]", " ", title).strip()
    if unbracketed:
        title = unbracketed
    # Channel posts often put aliases in one slash-separated directory label.
    title = re.split(r"\s*/\s*", title, maxsplit=1)[0].strip()
    # "剧名 (2026)悬疑 奇幻 演员 4KHDR 更新04集": everything after the year
    # parenthesis is metadata, the name is the prefix before it.
    year_paren = re.search(r"\s*[（(]\s*(?:19|20)\d{2}\s*[）)]\s*(.+)$", title)
    if year_paren and title[:year_paren.start()].strip():
        title = title[:year_paren.start()].strip()
    # Remove year parentheses before stripping episode and quality suffixes.
    title = re.sub(r"\s*[（(]\s*(?:19|20)\d{2}\s*[）)]", " ", title)
    # 更至/更新至/更到 is a hard boundary. Everything after it is episode metadata.
    title = re.split(r"\s+(?:已?更至|更新至|更新到|更到|至)\s*", title, maxsplit=1, flags=re.IGNORECASE)[0]
    title = re.split(r"\s+(?:已更新|更新|更至|更到)\s*(?=EP?\s*\d|第?\s*\d)", title, maxsplit=1, flags=re.IGNORECASE)[0]
    title = re.sub(r"(?<=\S)第\s*\d{1,4}\s*集.*$", "", title)
    title = _EPISODE_TAIL_RE.sub("", title)
    title = _QUALITY_TAIL_RE.sub("", title)
    # Variety episode labels, air dates, and segment subtitles are not part of the TMDB title.
    title = re.sub(r"\s*第\s*[0-9一二三四五六七八九十百]+\s*(?:季|期)(?:\s*第\s*[0-9一二三四五六七八九十百]+\s*期)?\s*.*$", "", title, flags=re.IGNORECASE)
    title = re.sub(r"\s+(?:20\d{2}[-年/.])\d{1,2}(?:[-月/.])\d{1,2}日?.*$", "", title)
    title = re.sub(r"\s+20\d{6}(?:日|期)?(?:\s|$).*$", "", title)
    title = re.sub(r"\s+(?:EP?\s*\d{1,4}|第\s*\d{1,4}\s*集|更新片段|未播片段|加更|纯享版|会员版|未删减版|完整版).*$", "", title, flags=re.IGNORECASE)
    # Standalone release years are evidence, never part of the TMDB query.
    title = re.sub(r"(?<![A-Za-z0-9])(?:19|20)\d{2}(?!\d)", " ", title)
    # Tags such as [4K] and [志怪] can occur before or after the suffix.
    title = re.sub(r"\[[^\]]*\]", "", title)
    title = re.sub(r"\s+第\s*\d+\s*(?:季)?\s*集.*$", "", title, flags=re.IGNORECASE)
    title = re.sub(r"\s+EP?\s*\d+(?:\s*[-~至到]\s*EP?\s*\d+)?\s*$", "", title, flags=re.IGNORECASE)
    title = re.sub(r"(?:国漫|动漫|动画|番剧|动画版|动漫版|真人版|电视剧版|anime)", "", title, flags=re.IGNORECASE)
    return re.sub(r"[\s\-_|·:：]+$", "", title).strip()


def normalize_media_name(value: str) -> str:
    value = clean_channel_title(value).casefold()
    return re.sub(r"[\W_]+", "", value, flags=re.UNICODE)


def explicit_title_year(title: str) -> str:
    text = unicodedata.normalize("NFKC", str(title or ""))
    # Ignore years embedded in episode identifiers such as EP2024 and S01E2024.
    match = re.search(r"(?<![A-Za-z0-9])((?:19|20)\d{2})(?!\d)(?=$|[\s)）\]】,，])", text)
    if not match:
        return ""
    prefix = text[max(0, match.start() - 8):match.start()]
    return "" if re.search(r"(?i)(?:EP?|S\d{1,2}E)$", prefix) else match.group(1)


def title_evidence(title: str, text: str = "", source: str = "title") -> dict[str, Any]:
    raw = unicodedata.normalize("NFKC", str(title or ""))
    quality = sorted(set(re.findall(r"(?i)(?:4K|8K|2K|HDR(?:10)?|SDR|1080P|720P|中字|双语|简体|繁体)", raw)))
    season = None
    sm = re.search(r"(?i)(?:第\s*([0-9一二三四五六七八九十]+)\s*季|S(\d{1,2}))", raw)
    if sm:
        token = sm.group(1) or sm.group(2)
        try:
            season = int(token)
        except ValueError:
            season = {"一":1,"二":2,"三":3,"四":4,"五":5,"六":6,"七":7,"八":8,"九":9,"十":10}.get(token)
    episode = shared_episode_max(raw)
    return {"year": explicit_title_year(raw), "season": season, "episode": episode or None, "quality": quality, "source": source}


def classify_channel_resource(raw: str, text: str = "") -> tuple[str, str]:
    title = unicodedata.normalize("NFKC", str(raw or ""))
    body = unicodedata.normalize("NFKC", str(text or ""))
    value = f"{title} {body}"
    if _SHORT_DRAMA_DIRECTORY_RE.search(value):
        return "filtered", "短剧/集数过滤"
    if re.search(r"(?i)(?:音乐专辑|FLAC|MP3|演唱会|歌曲合集)", value):
        return "filtered", "疑似音乐非影视资源"
    if re.search(r"(?i)(?:电子书|EPUB|小说|漫画书)", title) or re.search(r"(?i)(?:电子书|EPUB|漫画书)", body):
        return "filtered", "疑似书籍非影视资源"
    if re.search(r"(?:影视合集|电影合集|剧集合集|\d{2,}部)", value):
        return "filtered", "合集资源待筛选"
    return "", ""


def shared_episode_max(title: str) -> int:
    text = unicodedata.normalize("NFKC", str(title or ""))
    highest = 0
    for match in _EPISODE_MAX_RE.finditer(text):
        first = int(match.group(1))
        last = int(match.group(2) or first)
        highest = max(highest, first, last)
    for match in re.finditer(r"(?i)(?:更新至|更至|更到|至|第)\s*(\d{1,4})(?!\d|\s*季)\s*(?:集|话|話|EP)?", text):
        highest = max(highest, int(match.group(1)))
    return highest
