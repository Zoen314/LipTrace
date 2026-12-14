"""Import an explicitly supplied public video as a validated, in-memory clip."""

from __future__ import annotations

import io
import math
import re
import ssl
import zlib
from dataclasses import dataclass
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.parse import urljoin, urlsplit

from . import bilibili
from .assets import UserError
from .public_http import (
    BILI_PAGES,
    META_LIMIT,
    NETWORK,
    SHORT,
    PublicHTTP,
    public_url,
)
from .video import MAX_BYTES, MAX_SECONDS, Segment, container_type, duration, opened

UNSUPPORTED = "这个页面没有可直接读取的视频。请粘贴 B 站视频页、公开的视频文件直链，或导入本机文件。"
INPUT_ERROR = "请粘贴一个完整的视频链接，或输入 B 站 BV 号、av 号。"
TIME_ERROR = "时间请用秒数、分:秒或时:分:秒，例如 75 或 01:15。"
TYPES = {
    "mov": ("mp4", "video/mp4"),
    "matroska": ("webm", "video/webm"),
    "avi": ("avi", "video/x-msvideo"),
}


@dataclass
class Clip:
    data: bytes
    name: str
    mime: str
    # Original video time of the first local frame, and desired absolute bounds.
    offset: float
    start: float
    end: float
    bilibili_page: str = ""

    def info(self):
        return {
            "name": self.name,
            "offset": self.offset,
            "start": self.start,
            "end": self.end,
            "bilibili": self.bilibili_page,
        }

    def segment(self, focus=None):
        return Segment(round(self.start - self.offset, 3), round(self.end - self.offset, 3), focus)

    def restore_times(self, result):
        if not self.offset:
            return
        for item in (result, *result["segments"]):
            for key in ("start", "end"):
                item[key] = round(item[key] + self.offset, 3)
            for cue in item.get("cues", ()):
                cue["at"] = round(cue["at"] + self.offset, 3)


def address(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 8192:
        raise UserError(INPUT_ERROR)
    value = value.strip()
    if re.fullmatch(bilibili.ID, value):
        return "https://www.bilibili.com/video/" + value
    if re.match(r"(?i)(?:(?:www|m|player)\.)?(?:bilibili\.com|b23\.tv)/", value):
        value = "https://" + value
    matches = re.findall(r"""(?i)https?://[^\s<>"'【】「」。，！？、）]+""", value)
    if len(matches) != 1:
        raise UserError(INPUT_ERROR)
    url = matches[0].rstrip(".,;!）)")
    host = urlsplit(url).hostname
    if host in SHORT | BILI_PAGES and url.lower().startswith("http://"):
        url = "https://" + url[7:]
    public_url(url)
    return url


def seconds(value):
    if value is None or value == "":
        return None
    if isinstance(value, str):
        value = value.strip().replace("：", ":").removesuffix("秒").strip()
        if not re.fullmatch(r"(?:[0-9]{1,4}:){0,2}[0-9]{1,6}(?:\.[0-9]{1,6})?", value):
            raise UserError(TIME_ERROR)
        pieces = [float(x) for x in value.split(":")]
        if any(v >= 60 for v in pieces[1:]):
            raise UserError(TIME_ERROR)
        value = sum(n * 60**i for i, n in enumerate(reversed(pieces)))
    if type(value) not in (int, float) or not 0 <= value <= 86400 + MAX_SECONDS:
        raise UserError(TIME_ERROR)
    return round(value, 3)


class _VideoHTML(HTMLParser):
    """Read only explicit video sources. Never evaluate scripts, embeds or playlists."""

    def __init__(self):
        super().__init__()
        self.inside = False
        self.sources = []
        self.meta = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "video":
            self.inside = True
        if self.inside and tag in ("video", "source") and attrs.get("src"):
            self.sources.append(attrs["src"])
        if tag == "meta" and attrs.get("property") in (
            "og:video",
            "og:video:url",
            "og:video:secure_url",
        ):
            src = attrs.get("content") or ""
            if re.search(r"(?i)\.(mp4|webm|mov|mkv|avi|m4v)(?:[?#]|$)", src):
                self.meta.append(src)

    def handle_endtag(self, tag):
        if tag == "video":
            self.inside = False

    def source(self):
        for src in self.sources + self.meta:
            if not re.search(r"(?i)\.(?:m3u8|mpd)(?:[?#]|$)", src):
                return src
        raise UserError(UNSUPPORTED)


def _direct(http, url):
    title = urlsplit(url).hostname + " · 在线视频"
    for attempt in range(2):
        with http.request(url) as (final, response):
            mime = response.getheader("Content-Type", "").partition(";")[0].strip().lower()
            if mime in ("text/html", "application/xhtml+xml") and not attempt:
                parser = _VideoHTML()
                parser.feed(http.read(response, limit=META_LIMIT).decode("utf-8", "replace"))
                url = urljoin(final, parser.source())
                continue
            if mime.startswith(("text/", "audio/", "image/")) or "mpegurl" in mime or "dash+xml" in mime:
                raise UserError(UNSUPPORTED)
            return title, http.read(response, media=True), 0.0
    raise UserError(UNSUPPORTED)


def _validated(http, title, data, offset, start, end):
    http.check()
    if len(data) > MAX_BYTES:
        raise UserError("视频过大，请选择 512 MB 以内的视频。")
    try:
        ext, mime = TYPES[container_type(data[:32])]
    except UserError as exc:
        raise UserError(UNSUPPORTED) from exc
    with opened(io.BytesIO(data)) as (container, track):
        length = duration(track, container)
        if length is not None and math.isfinite(length) and length > 0:
            end = min(end, round(offset + length, 3))
        if start < offset or end - start < 0.48:
            raise UserError("此处可用画面不足半秒，请检查起止时间或分 P 编号。")
        if next(container.decode(track), None) is None:
            raise UserError("没有可读画面，请换一个视频链接。")
    title = re.sub(r'[\x00-\x1f\x7f\\/:*?"<>|\u202a-\u202e\u2066-\u2069]', " ", title)
    name = " ".join(title.split())[:90].strip(". ") or "在线视频"
    return Clip(data, name + "." + ext, mime, offset, start, end)


def load(value, start=None, end=None, *, check=lambda: None, progress=lambda *_: None):
    try:
        url = address(value)
        start, end = seconds(start), seconds(end)
        http = PublicHTTP(check, progress)
        progress("正在解析视频链接", 0, None)
        host, _ = public_url(url)
        canonical = ""
        if host in SHORT | BILI_PAGES:
            ident, page, shared = bilibili.resolve(http, url)
            canonical = f"https://www.bilibili.com/video/{ident}/?p={page}"
            if start is None and shared:
                start = seconds(shared)
        elif host.endswith(".bilibili.com"):
            raise UserError(bilibili.NO_VIDEO)
        start = start or 0
        if end is None:
            end = round(start + MAX_SECONDS, 3)
        if end <= start:
            raise UserError("结束时间需晚于开始时间。请检查链接中的播放时间，或手动填写开始时间。")
        Segment(start, end)
        if host in SHORT | BILI_PAGES:
            media = bilibili.load(http, ident, page, start, end)
        else:
            media = _direct(http, url)
        clip = _validated(http, *media, start, end)
        clip.bilibili_page = canonical
        return clip
    except TimeoutError as exc:
        raise UserError("连接视频源超时，请稍后重试。") from exc
    except ssl.SSLError as exc:
        raise UserError("无法建立安全的视频连接，请检查网络或改用本机文件。") from exc
    except (OSError, HTTPException, EOFError, zlib.error) as exc:
        raise UserError(NETWORK) from exc
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        OverflowError,
        RecursionError,
    ) as exc:
        raise UserError("链接或视频源返回的内容无法解析，请检查地址，或导入本机视频。") from exc
