"""Anonymous, bounded HTTPS reads. Never hand a remote URL to a media decoder."""

from __future__ import annotations

import gzip
import http.client
import io
import ipaddress
import re
import socket
import ssl
import time
from contextlib import contextmanager
from urllib.parse import quote, urljoin, urlsplit

from .assets import UserError
from .video import MAX_BYTES

META_LIMIT = 2 * 1024 * 1024
BAD_ADDRESS = "仅支持公开的 HTTPS 视频地址，不支持内网、本机、登录信息或特殊端口。"
NETWORK = "无法连接视频源，请检查网络或稍后再试。也可导入本机视频。"
TOO_BIG = "视频超过 512 MB，请缩短片段或导入已裁剪的本机视频。"
INCOMPLETE = "视频传输不完整，请重新载入或改用本机文件。"
BLOCKED = "网站限制了访问。请确认链接可公开播放，或导入已获授权的本机视频。"
NOT_FOUND = "视频不存在或链接已过期，请重新复制视频页地址。"
BILI_HOME = "https://www.bilibili.com/"
BILI_PAGES = {"www.bilibili.com", "bilibili.com", "m.bilibili.com", "player.bilibili.com"}
SHORT = {"b23.tv", "www.b23.tv"}
# An ordinary desktop client. No accounts, access tokens, or browser cookies.
AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36"
)


def public_url(url):
    """Validate each destination, including redirects, before resolving its name."""
    try:
        if not isinstance(url, str) or len(url) > 8192 or re.search(r"[\x00-\x20\x7f\\]", url):
            raise ValueError
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or parts.port not in (None, 443)
            or parts.username is not None
            or not parts.hostname
            or parts.hostname.endswith(".")
            or "%" in parts.netloc
        ):
            raise ValueError
        host = parts.hostname.encode("idna").decode().lower()
        if ":" in host:
            _public_ip(host)
        elif (
            "." not in host
            or len(host) > 253
            or host.endswith((".local", ".localhost", ".internal", ".lan", ".home.arpa"))
            or not all(re.fullmatch(r"(?!-)[a-z0-9-]{1,63}(?<!-)", x) for x in host.split("."))
        ):
            raise ValueError
        elif re.fullmatch(r"[0-9.]+", host):
            _public_ip(host)
    except (TypeError, ValueError, UnicodeError) as exc:
        raise UserError(BAD_ADDRESS) from exc
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    return host, quote(path, safe="/?:&=+%$@;,-_.!~*'()[]")


def _public_ip(addr):
    ip = ipaddress.ip_address(addr)
    if (
        not ip.is_global
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_unspecified
        or (
            ip.version == 6
            and (
                ip.ipv4_mapped
                or ip.sixtofour
                or ip.teredo
                or ip.is_site_local
                or ip in ipaddress.ip_network("64:ff9b::/96")
                or ip in ipaddress.ip_network("64:ff9b:1::/48")
            )
        )
    ):
        raise UserError(BAD_ADDRESS)


def _connect(host, check):
    # Pin the actual peer. HTTPS still verifies the original hostname via SNI.
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses:
        raise UserError(NETWORK)
    for entry in addresses:
        _public_ip(entry[4][0])
    for family, kind, proto, _, address in addresses[:3]:
        check()
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(7)
            sock.connect(address)
            return sock
        except OSError:
            sock.close()
    raise UserError(NETWORK)


def _check_scope(host, scope):
    if scope == "api" and host != "api.bilibili.com":
        raise UserError(BLOCKED)
    if scope == "cdn" and not host.endswith((".bilivideo.com", ".bilivideo.cn")):
        raise UserError("B 站返回了无法验证的视频源，请改用本机文件。")
    if scope == "short" and host not in SHORT:
        raise UserError(BAD_ADDRESS)


class PublicHTTP:
    def __init__(self, check, progress):
        self.cancel = check
        self.progress = progress
        self.deadline = time.monotonic() + 150
        self.context = ssl.create_default_context()

    def check(self):
        self.cancel()
        if time.monotonic() > self.deadline:
            raise UserError("载入视频超时，请缩短片段，或稍后重试。")

    @contextmanager
    def request(self, url, scope="public", span=None):
        headers = {"User-Agent": AGENT, "Accept": "*/*", "Accept-Encoding": "identity"}
        if scope in ("api", "cdn"):
            headers["Referer"] = BILI_HOME
        if span is not None:
            headers["Range"] = f"bytes={span[0]}-{span[1]}"
        for _ in range(5):
            self.check()
            host, path = public_url(url)
            _check_scope(host, scope)
            conn = http.client.HTTPSConnection(host, timeout=7, context=self.context)
            conn._create_connection = lambda *_, peer=host, **kw: _connect(peer, self.check)
            try:
                conn.request("GET", path, headers=headers)
                with conn.getresponse() as res:
                    if res.status in (301, 302, 303, 307, 308):
                        location = res.getheader("Location")
                        if not location:
                            raise UserError(NOT_FOUND)
                        url = urljoin(url, location)
                        if scope == "short":
                            # Return the destination to the Bilibili parser without visiting it.
                            yield url, res
                            return
                        continue
                    if res.status in (401, 403, 412, 429, 451):
                        raise UserError(BLOCKED)
                    if res.status in (404, 410):
                        raise UserError(NOT_FOUND)
                    if res.status != (206 if span else 200):
                        raise UserError(INCOMPLETE if span else NETWORK)
                    if span:
                        match = re.fullmatch(
                            r"bytes (\d+)-(\d+)/(\d+)", res.getheader("Content-Range", "")
                        )
                        if (
                            not match
                            or tuple(map(int, match.groups()[:2])) != span
                            or int(match[3]) <= span[1]
                        ):
                            raise UserError(INCOMPLETE)
                    yield url, res
                    return
            finally:
                conn.close()
        raise UserError("链接跳转次数过多，请直接粘贴视频页地址。")

    def read(self, response, *, limit=MAX_BYTES, media=False, expected=None, previous=None):
        raw_length = response.getheader("Content-Length")
        if raw_length is not None:
            if not raw_length.isdecimal() or len(raw_length) > 15:
                raise UserError(INCOMPLETE)
            length = int(raw_length)
            if expected is not None and length != expected:
                raise UserError(INCOMPLETE)
            expected = length
        too_big = TOO_BIG if media else "网页数据过大，请直接粘贴视频地址。"
        if expected is not None and expected > limit:
            raise UserError(too_big)
        data = io.BytesIO()
        while True:
            self.check()
            block = response.read1(min(128 * 1024, limit + 1 - data.tell()))
            if not block:
                break
            data.write(block)
            if data.tell() > limit:
                raise UserError(too_big)
            if previous is not None:
                self.progress("正在按位置读取视频", previous + data.tell(), None)
            elif media:
                self.progress("正在载入视频画面", data.tell(), expected)
        if not data.tell() or (expected is not None and expected != data.tell()):
            raise UserError(INCOMPLETE)
        encoding = response.getheader("Content-Encoding", "identity").lower()
        if encoding == "gzip" and not media:
            data.seek(0)
            with gzip.GzipFile(fileobj=data) as stream:
                body = stream.read(limit + 1)
                if len(body) > limit:
                    raise UserError(too_big)
                return body
        if encoding != "identity":
            raise UserError("视频源返回了不支持的编码。请改用本机视频。")
        return data.getvalue()

    def bytes(self, url, scope, *, span=None, previous=None):
        expected = span[1] - span[0] + 1 if span else None
        if span and (span[0] < 0 or not 0 < expected <= MAX_BYTES):
            raise UserError(TOO_BIG)
        with self.request(url, scope, span) as (_, res):
            if scope == "api":
                return self.read(res, limit=META_LIMIT)
            return self.read(
                res, media=True, expected=expected, limit=expected or MAX_BYTES, previous=previous
            )
