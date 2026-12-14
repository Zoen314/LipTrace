"""Public Bilibili video pages and short links, one selected part at a time."""

from __future__ import annotations

import io
import json
import re
import struct
from urllib.parse import parse_qs, urlencode, urlsplit

import av

from .assets import UserError
from .public_http import BILI_PAGES, BLOCKED, INCOMPLETE, NOT_FOUND, SHORT, public_url
from .video import MAX_BYTES, opened

ID = r"(?:[Bb][Vv][0-9A-Za-z]{10}|[Aa][Vv][1-9][0-9]{0,18})"
NO_VIDEO = "请粘贴 B 站普通视频页或 b23.tv 视频短链。暂不支持直播、番剧和合集列表。"
NO_STREAM = "没有找到可公开读取的视频轨。请确认无需登录即可播放，或改用本机视频。"
BAD_INDEX = "这个视频的分段索引无法读取，请导入已截取的本机视频。"
SHORT_ERROR = "B 站短链已失效或未指向视频，请打开视频后复制完整地址。"


def resolve(http, url):
    """Expand b23 redirects only to ordinary Bilibili video pages. Drop tracking data."""
    overrides = {}
    for _ in range(3):
        if url.lower().startswith("http://"):
            url = "https://" + url[7:]
        host, _ = public_url(url)
        parts = urlsplit(url)
        params = parse_qs(parts.query, max_num_fields=160)
        if host not in SHORT:
            break
        if not re.fullmatch(r"/[0-9A-Za-z_-]{2,64}/?", parts.path):
            raise UserError(SHORT_ERROR)
        for key in ("p", "t", "start_progress"):
            if key in params:
                overrides.setdefault(key, params[key])
        with http.request("https://b23.tv" + parts.path, "short") as (target, response):
            if response.status == 200:
                raise UserError(SHORT_ERROR)
            url = target
    else:
        raise UserError(SHORT_ERROR)
    if host not in BILI_PAGES:
        raise UserError(SHORT_ERROR)
    params.update(overrides)
    match = re.fullmatch(rf"/video/({ID})/?", parts.path)
    if host == "player.bilibili.com" and parts.path == "/player.html":
        ident = params.get("bvid", [""])[0] or "av" + params.get("aid", [""])[0]
        if not re.fullmatch(ID, ident):
            raise UserError(NO_VIDEO)
    elif match:
        ident = match[1]
    else:
        raise UserError(NO_VIDEO)
    page = params.get("p", params.get("page", ["1"]))[0]
    if not re.fullmatch(r"[0-9]{1,5}", page) or int(page) < 1:
        raise UserError("分 P 编号无效，请检查链接中的 p 参数。")
    ident = ("BV" if ident[:2].lower() == "bv" else "av") + ident[2:]
    start = params.get("t", [""])[0]
    if not start and "start_progress" in params:
        ms = params["start_progress"][0]
        if re.fullmatch(r"\d{1,9}", ms):
            start = str(int(ms) / 1000)
    return ident, int(page), start


def _metadata(http, path, **query):
    resource = "https://api.bilibili.com/x/" + path + "?" + urlencode(query)
    reply = json.loads(http.bytes(resource, "api"))
    if not isinstance(reply, dict):
        raise UserError(NO_STREAM)
    if reply.get("code") in (-404, 62002, 62004):
        raise UserError(NOT_FOUND)
    if reply.get("code") != 0 or not isinstance(reply.get("data"), dict):
        raise UserError(BLOCKED)
    return reply["data"]


def _part(http, ident, page):
    ids = {"bvid": ident} if ident.startswith("BV") else {"aid": ident[2:]}
    video = _metadata(http, "web-interface/view", **ids)
    rights = video.get("rights") or {}
    if (
        video.get("redirect_url")
        or video.get("is_upower_exclusive")
        or any(rights.get(flag) for flag in ("pay", "ugc_pay", "arc_pay", "is_stein_gate"))
    ):
        raise UserError(NO_STREAM)
    parts = video.get("pages") or []
    part = next((item for item in parts if item["page"] == page), None)
    if not part:
        raise UserError(f"这个视频没有第 {page} P，请检查链接中的分 P 编号。")
    title = str(video.get("title") or ident)
    if len(parts) > 1:
        title = f"P{page} · {part.get('part') or title}"
    # The public metadata endpoint calls this field aid, the player uses avid.
    if "aid" in ids:
        ids = {"avid": ids["aid"]}
    return title, {**ids, "cid": int(part["cid"])}


def _tracks(http, ids):
    data = _metadata(http, "player/playurl", **ids, qn=64, fnval=16, fourk=0)
    if data.get("is_preview") or data.get("is_drm") or data.get("has_paid"):
        raise UserError(NO_STREAM)
    tracks = (data.get("dash") or {}).get("video") or []
    playable = [
        v
        for v in tracks
        if not v.get("drm")
        and not v.get("drm_type")
        and str(v.get("codecs")).startswith(("avc1", "avc3", "hev1", "hvc1", "av01"))
    ]
    if playable:
        return max(
            playable,
            key=lambda t: (
                t["codecs"].startswith("avc"),
                min(int(t.get("height", 0)), 1080),
            ),
        )
    single = data.get("durl") or []
    if len(single) == 1 and single[0].get("url") and not single[0].get("drm"):
        return {"baseUrl": single[0]["url"]}
    raise UserError(NO_STREAM)


def _span(index, after, start, end):
    """Map [start, end) to complete ISO BMFF sidx references without fetching earlier frames."""
    if len(index) < 32:
        raise UserError(BAD_INDEX)
    size, tag, version, scale = struct.unpack_from(">I4sB7xI", index)
    if tag != b"sidx" or size != len(index) or version not in (0, 1) or scale == 0:
        raise UserError(BAD_INDEX)
    width = 8 if version else 4
    records = 24 + 2 * width
    if len(index) < records:
        raise UserError(BAD_INDEX)
    first_offset = int.from_bytes(index[20 + width : records - 4], "big")
    count = int.from_bytes(index[records - 2 : records], "big")
    if not count or len(index) != records + 12 * count:
        raise UserError(BAD_INDEX)
    pos, ticks = after + first_offset, 0
    first, last, offset = None, None, 0
    for length, duration, _ in struct.iter_unpack(">III", index[records:]):
        if length & 0x80000000 or not length or not duration:
            raise UserError(BAD_INDEX)
        if ticks / scale >= end:
            break
        if (ticks + duration) / scale > start:
            if first is None:
                first, offset = pos, ticks / scale
            last = pos + length - 1
        ticks += duration
        pos += length
    if first is None:
        raise UserError("开始时间已超出这一段视频，请调整时间。")
    return (first, last), offset


class _RemoteFile:
    """Bounded file-like access to legacy MP4s with an ordinary sample table."""

    def __init__(self, http, url, size):
        self.http, self.url, self.size = http, url, size
        self.pos = self.begin = self.loaded = self.requests = 0
        self.block = b""

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        pos = (0, self.pos, self.size)[whence] + offset
        if pos < 0:
            raise UserError(BAD_INDEX)
        self.pos = pos
        return pos

    def read(self, count):
        self.http.check()
        if self.pos >= self.size or count <= 0:
            return b""
        if not self.begin <= self.pos < self.begin + len(self.block):
            length = min(1024 * 1024, self.size - self.pos)
            self.requests += 1
            self.loaded += length
            if self.loaded > MAX_BYTES or self.requests > 96:
                raise UserError("片段需要读取过多数据，请缩短所选时间。")
            self.begin = self.pos
            self.block = self.http.bytes(
                self.url, "cdn", span=(self.pos, self.pos + length - 1), previous=self.loaded - length
            )
        start = self.pos - self.begin
        data = self.block[start : start + count]
        self.pos += len(data)
        return data


def _remux(source, check, *, start=None, end=None):
    """Rebase a subset of fragmented MP4 packets to a standalone, silent MP4 without re-encoding."""
    dest, offset = io.BytesIO(), 0.0
    with opened(source) as (container, track), av.open(dest, mode="w", format="mp4") as out:
        first = track.start_time or 0
        if start:
            container.seek(first + int(start / track.time_base), stream=track, backward=True)
        stream = out.add_stream_from_template(track)
        base = None
        for packet in container.demux(track):
            check()
            if packet.dts is None or packet.pts is None:
                continue
            at = float((packet.pts - first) * track.time_base)
            if end is not None and at >= end and (packet.is_keyframe or at > end + 10):
                break
            if base is None:
                if not packet.is_keyframe:
                    raise UserError(BAD_INDEX)
                base = packet.pts
                if start is not None:
                    offset = max(0, round(at, 3))
                    if offset > start + 0.05 or offset < start - 60:
                        raise UserError(BAD_INDEX)
                    offset = min(offset, start)
            packet.pts -= base
            packet.dts -= base
            packet.stream = stream
            out.mux(packet)
            if dest.tell() > MAX_BYTES:
                raise UserError("片段过大，请缩短载入时间。")
        if base is None:
            raise UserError(INCOMPLETE)
    return dest.getvalue(), offset


def _fetch_track(http, url, track, start, end):
    if url.startswith("http://"):
        url = "https://" + url[7:]
    elif url.startswith("//"):
        url = "https:" + url
    base = track.get("SegmentBase") or track.get("segment_base") or {}
    bounds = base.get("indexRange") or base.get("index_range")
    if not bounds:
        with http.request(url, "cdn", (0, 0)) as (_, response):
            size = int(response.getheader("Content-Range").split("/")[-1])
        return _remux(_RemoteFile(http, url, size), http.check, start=start, end=end)
    if not re.fullmatch(r"\d{1,8}-\d{1,8}", bounds):
        raise UserError(BAD_INDEX)
    a, b = map(int, bounds.split("-"))
    if not 16 <= a < b < 2 * 1024 * 1024:
        raise UserError(BAD_INDEX)
    header = http.bytes(url, "cdn", span=(0, b))
    span, offset = _span(header[a:], b + 1, start, end)
    if span[1] - span[0] + 1 + a > MAX_BYTES:
        raise UserError("片段过大，请缩短载入时间。")
    video = http.bytes(url, "cdn", span=span)
    http.progress("正在整理静音画面", 0, None)
    source = io.BytesIO()
    source.write(header[:a])
    source.write(video)
    del video
    data, _ = _remux(source, http.check)
    return data, round(offset, 3)


def load(http, ident, page, start, end):
    http.progress(f"正在读取 B 站第 {page} P", 0, None)
    title, ids = _part(http, ident, page)
    track = _tracks(http, ids)
    primary = track.get("baseUrl") or track.get("base_url")
    backup = track.get("backupUrl") or track.get("backup_url") or []
    if not primary:
        raise UserError(NO_STREAM)
    try:
        data, offset = _fetch_track(http, primary, track, start, end)
    except (OSError, UserError) as exc:
        # A single provider-supplied mirror may help when a CDN node is unreachable.
        if not backup or (isinstance(exc, UserError) and str(exc) != INCOMPLETE):
            raise
        data, offset = _fetch_track(http, backup[0], track, start, end)
    return title, data, offset
