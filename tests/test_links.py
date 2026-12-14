"""Offline public-video import checks. All HTTP traffic uses in-process responses."""

import gzip
import io
import json
import socket
import struct
from contextlib import contextmanager
from itertools import pairwise
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import av
import pytest

from liptrace import bilibili, links, public_http
from liptrace.assets import UserError
from liptrace.video import opened, sampled

BV = "BV1td4y137pE"
PAGE = f"https://www.bilibili.com/video/{BV}"
CDN = "https://media.bilivideo.com/video.m4s"


class Reply(io.BytesIO):
    def __init__(self, data=b"", status=200, **headers):
        super().__init__(data)
        self.status = status
        self.headers = headers

    def getheader(self, key, default=None):
        return self.headers.get(key, default)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def offline(*args, **kwargs):
        pytest.fail("Unexpected DNS or network call")

    monkeypatch.setattr(socket, "getaddrinfo", offline)


@pytest.fixture
def http():
    return public_http.PublicHTTP(lambda: None, lambda *_: None)


@pytest.fixture
def connections(monkeypatch):
    sent, replies = [], []

    class Connection:
        def __init__(self, host, **kwargs):
            self.host = host
            assert kwargs["context"].check_hostname

        def request(self, method, path, headers):
            sent.append((self.host, method, path, headers))

        def getresponse(self):
            return replies.pop(0)

        def close(self):
            pass

    monkeypatch.setattr(public_http.http.client, "HTTPSConnection", Connection)
    return sent, replies


@pytest.mark.parametrize(
    "given,want",
    [
        (BV, (BV, 1, "")),
        ("av123", ("av123", 1, "")),
        (f"m.bilibili.com/video/{BV}/?p=2&t=74.2", (BV, 2, "74.2")),
        (f"http://www.bilibili.com/video/{BV}?start_progress=9520", (BV, 1, "9.52")),
        (f"【视频名】 {PAGE}/?p=12&share_tag=abc。", (BV, 12, "")),
        (f"https://player.bilibili.com/player.html?bvid={BV}&page=4", (BV, 4, "")),
        ("https://player.bilibili.com/player.html?aid=123", ("av123", 1, "")),
    ],
)
def test_share_address(http, given, want):
    assert bilibili.resolve(http, links.address(given)) == want


@pytest.mark.parametrize(
    "given",
    [
        "",
        "https://",
        "普通文字",
        "av0",
        "BV123",
        "file:///tmp/a.mp4",
        f"{PAGE} {PAGE}",
        "https://someone:secret@site.org/a",
        "http://example.com/video.mp4",
        "https://127.0.0.1/",
        "https://[::1]/movie",
        "https://localhost",
        "https://intra.local/",
        "https://10.0.0.4",
        "https://example.com:8443/v",
        "https://host.org\\test",
        "https://127.1/",
        "https://192.0.2.1",
        "https://host.internal/movie",
        "https://%6cocalhost.net/movie",
        "https://[::ffff:127.0.0.1]/",
        "https://[64:ff9b::7f00:1]/",
        "https://169.254.169.254/",
        "https://224.5.6.7/",
        "https://www.bilibili.com/video/BV1td4y137pE?p=-1",
        "https://live.bilibili.com/123",
        "https://www.bilibili.com/bangumi/play/ep5",
        "https://b23.tv/bad/movie",
        "x" * 8200,
    ],
)
def test_invalid_or_private_links_do_not_fetch(given):
    with pytest.raises(UserError):
        links.load(given)


@pytest.mark.parametrize(
    "value,want",
    [("00:05.23", 5.23), ("1：01：03", 3663), ("75 秒", 75), ("", None), (0, 0), ("100:02", 6002)],
)
def test_times(value, want):
    assert links.seconds(value) == want


@pytest.mark.parametrize(
    "value", ["1:68", "-1", "null", float("nan"), float("inf"), True, {}, "0:1:2:3", 99999]
)
def test_bad_time(value):
    with pytest.raises(UserError):
        links.seconds(value)


def test_short_link_only_goes_to_video_page(http, connections):
    sent, replies = connections
    replies.append(Reply(status=302, Location=PAGE + "?p=3&t=45&share_session_id=secret"))
    share = links.address("【测试】 https://b23.tv/abcd?t=51&something=private ，分享")
    assert bilibili.resolve(http, share) == (BV, 3, "51")
    assert len(sent) == 1 and sent[0][:3] == ("b23.tv", "GET", "/abcd")
    assert "Cookie" not in sent[0][3] and "Authorization" not in sent[0][3]
    for target in ("https://example.com/public.mp4", "http://127.0.0.1/movie", "file:///C:/clip.mp4"):
        replies.append(Reply(status=302, Location=target))
        with pytest.raises(UserError):
            bilibili.resolve(http, share)
    assert all(x[0] == "b23.tv" for x in sent)


def test_redirect_and_html_source_rechecked(connections):
    sent, replies = connections
    replies.append(Reply(status=307, Location="https://[::1]/internal"))
    with pytest.raises(UserError):
        links.load("https://example.org/movie")
    replies.append(
        Reply(b'<video src="https://192.168.2.1/movie.mp4">', **{"Content-Type": "text/html"})
    )
    with pytest.raises(UserError):
        links.load("https://example.org/movie")
    assert len(sent) == 2
    replies.extend(Reply(status=302, Location="/again") for _ in range(5))
    with pytest.raises(UserError, match="跳转"):
        links.load("https://example.org/movie")


def test_connect_pinned_to_public_ip(monkeypatch):
    records = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: records)
    peers = []
    monkeypatch.setattr(
        socket, "socket", lambda *a: SimpleNamespace(settimeout=lambda _: None, connect=peers.append)
    )
    public_http._connect("domain.test", lambda: None)
    assert peers == [("8.8.8.8", 443)]
    records.append((socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443)))
    with pytest.raises(UserError):
        public_http._connect("domain.test", lambda: None)
    assert len(peers) == 1


def test_sizes_encoding_and_ranges(http, connections):
    for res in (
        Reply(b"12345"),
        Reply(b"12", **{"Content-Length": "5"}),
        Reply(b"12", **{"Content-Length": "4"}),
        Reply(b""),
        Reply(b"xx", **{"Content-Encoding": "br"}),
    ):
        with pytest.raises(UserError):
            http.read(res, limit=4, media=True)
    small = Reply(gzip.compress(b"abc"), **{"Content-Encoding": "gzip"})
    assert http.read(small, limit=120) == b"abc"
    huge = Reply(gzip.compress(b"1" * 2048), **{"Content-Encoding": "gzip"})
    with pytest.raises(UserError):
        http.read(huge, limit=256)
    sent, replies = connections
    for value in (
        Reply(b"hello"),
        Reply(b"abc", 206, **{"Content-Range": "bytes 1-3/10"}),
        Reply(b"ab", 206, **{"Content-Range": "bytes 0-2/10"}),
    ):
        replies.append(value)
        with pytest.raises(UserError):
            http.bytes(CDN, "cdn", span=(0, 2))
    assert sent[0][3]["Range"] == "bytes=0-2"
    assert sent[0][3]["Referer"] == "https://www.bilibili.com/"
    with pytest.raises(UserError):
        http.bytes("https://notbilivideo.com/1", "cdn", span=(0, 2))
    with pytest.raises(UserError):
        http.bytes(CDN, "cdn", span=(0, public_http.MAX_BYTES))


@pytest.mark.parametrize("status", [401, 403, 404, 410, 412, 429, 451, 500])
def test_private_error_detail_not_exposed(connections, status):
    _, replies = connections
    replies.append(Reply(b"hidden_site_message", status))
    with pytest.raises(UserError) as caught:
        links.load("https://example.org/video.mp4?hidden_token=123")
    assert "hidden" not in str(caught.value)


@pytest.mark.models
def test_direct_html_and_signed_media(installed, connections):
    sent, replies = connections
    body = (installed / "zh.mp4").read_bytes()
    first = b'<script src="https://cdn.test/script"></script><video><source src="list.m3u8"><source src="../v.mp4?a=b&amp;s=hidden"></video>'
    replies.append(Reply(first, **{"Content-Type": "text/html; charset=utf-8"}))
    replies.append(Reply(body, **{"Content-Type": "video/mp4", "Content-Length": str(len(body))}))
    clip = links.load("https://example.org/page/v.html", "1.20", "3")
    assert clip.data == body and clip.offset == 0 and clip.segment().end == 3
    assert "hidden" not in str(clip.info())
    assert [r[2] for r in sent] == ["/page/v.html", "/v.mp4?a=b&s=hidden"]
    assert all("Cookie" not in r[3] and "Referer" not in r[3] for r in sent)
    replies.append(Reply(b"#EXTM3U\nhttps://private/path", **{"Content-Type": "video/mp4"}))
    with pytest.raises(UserError, match="直接读取"):
        links.load("https://example.org/fake.mp4")


def test_view_part_and_public_formats(http, connections):
    sent, replies = connections

    def api(d):
        return Reply(json.dumps({"code": 0, "data": d}).encode())

    replies.append(
        api(
            {
                "title": "主标题",
                "pages": [{"page": 1, "cid": 100}, {"page": 2, "cid": 234, "part": "分段"}],
            }
        )
    )
    title, ids = bilibili._part(http, "av345", 2)
    assert "P2" in title and ids == {"avid": "345", "cid": 234}
    assert parse_qs(urlsplit(sent[0][2]).query) == {"aid": ["345"]}
    choices = [
        {"baseUrl": CDN, "codecs": "avc1", "height": 480},
        {"baseUrl": "not selected", "codecs": "hev1", "height": 720},
        {"baseUrl": "drm", "codecs": "avc1", "drm": True, "height": 1080},
    ]
    replies.append(api({"dash": {"video": choices}}))
    assert bilibili._tracks(http, ids)["baseUrl"] == CDN
    params = parse_qs(urlsplit(sent[1][2]).query)
    assert params["cid"] == ["234"] and params["avid"] == ["345"]
    for data in (
        {"rights": {"pay": 1}},
        {"pages": [{"page": 1, "cid": 1}]},
        {"is_upower_exclusive": True},
    ):
        replies.append(api(data))
        with pytest.raises(UserError):
            bilibili._part(http, BV, 2)
    for data in ({"is_drm": True}, {"is_preview": 1}, {"dash": {"video": [choices[-1]]}}):
        replies.append(api(data))
        with pytest.raises(UserError):
            bilibili._tracks(http, ids)


def index_bytes(version, entries):
    body = struct.pack(">B3xII", version, 1, 1000)
    body += struct.pack(">QQ" if version else ">II", 123, 3)
    body += struct.pack(">HH", 0, len(entries))
    body += b"".join(struct.pack(">III", n, t, 0) for n, t in entries)
    return struct.pack(">I4s", 8 + len(body), b"sidx") + body


@pytest.mark.parametrize("version", [0, 1])
def test_segment_index(version):
    raw = index_bytes(version, [(90, 5000), (110, 5000), (130, 4000)])
    assert bilibili._span(raw, 100, 5, 10) == ((193, 302), 5)
    assert bilibili._span(raw, 100, 5.001, 10.01) == ((193, 432), 5)
    assert bilibili._span(raw, 100, 0, 300) == ((103, 432), 0)
    with pytest.raises(UserError, match="超出"):
        bilibili._span(raw, 100, 14, 42)
    for bad in (
        raw[:-1],
        raw[:11],
        b"0" * 44,
        index_bytes(0, [(2**31, 5000)]),
        index_bytes(1, [(0, 1)]),
    ):
        with pytest.raises(UserError):
            bilibili._span(bad, 100, 0, 3)


@pytest.mark.models
def test_legacy_mp4_remux_preserves_selection(installed, http, monkeypatch):
    original = (installed / "zh.mp4").read_bytes()
    spans = []

    @contextmanager
    def head(url, scope, span):
        assert span == (0, 0)
        yield url, Reply(b"x", 206, **{"Content-Range": f"bytes 0-0/{len(original)}"})

    def chunk(url, scope, span, previous):
        assert previous >= 0
        spans.append(span)
        return original[span[0] : span[1] + 1]

    monkeypatch.setattr(http, "request", head)
    monkeypatch.setattr(http, "bytes", chunk)
    data, offset = bilibili._fetch_track(http, CDN, {}, 2, 4)
    assert 0 <= offset <= 2 and spans
    clip = links._validated(http, "视频 / 测试", data, offset, 2, 4)
    with opened(io.BytesIO(clip.data)) as (ctr, track):
        assert not ctr.streams.audio and not track.start_time
        assert (
            sum(frame is not None for frame in sampled(ctr, track, clip.segment(), lambda: None)) == 50
        )


def test_fragmented_stream_and_omitted_tracking_fields(monkeypatch):
    # Make three independent two-second fragment groups, using only a synthetic test pattern.
    buf = io.BytesIO()
    with av.open(
        buf, "w", "mp4", options={"movflags": "frag_keyframe+empty_moov+default_base_moof"}
    ) as out:
        stream = out.add_stream(
            "libx264", rate=25, options={"preset": "ultrafast", "g": "50", "sc_threshold": "0"}
        )
        stream.width = 96
        stream.height = 64
        stream.pix_fmt = "yuv420p"
        for i in range(150):
            f = av.VideoFrame(96, 64, "yuv420p")
            for p in f.planes:
                p.update(bytes([40 + i // 50 * 60]) * p.buffer_size)
            f.pts = i
            out.mux(stream.encode(f))
        out.mux(stream.encode())
    raw = buf.getvalue()
    markers = [i - 4 for i in range(len(raw)) if raw[i : i + 4] in (b"moof", b"mfra")]
    assert len(markers) == 4
    idx = index_bytes(0, [(b - a, 2000) for a, b in pairwise(markers)])
    header = raw[: markers[0]] + idx
    remote = header + b"\x00" * 3 + raw[markers[0] :]
    seen = []

    def read(self, url, scope, *, span):
        assert scope == "cdn"
        seen.append(span)
        return remote[span[0] : span[1] + 1]

    monkeypatch.setattr(public_http.PublicHTTP, "bytes", read)
    monkeypatch.setattr(bilibili, "_part", lambda _, i, p: ("练习", {"bvid": i, "cid": p}))
    monkeypatch.setattr(
        bilibili,
        "_tracks",
        lambda *_: {"baseUrl": CDN, "SegmentBase": {"indexRange": f"{markers[0]}-{len(header) - 1}"}},
    )
    clip = links.load(PAGE + "?p=2&t=2.50&share_session_id=private", end="3.5")
    assert clip.start == 2.5 and clip.end == 3.5 and clip.offset == 2.0
    assert clip.bilibili_page == PAGE + "/?p=2" and "private" not in str(clip.info())
    assert len(seen) == 2 and seen[0] == (0, len(header) - 1)
    assert seen[1][1] - seen[1][0] + 1 == markers[2] - markers[1]
    with opened(io.BytesIO(clip.data)) as (ctr, track):
        frames = list(sampled(ctr, track, clip.segment(), lambda: None))
        assert len(frames) == 25
        assert 95 <= frames[0].to_ndarray(format="yuv420p")[0, 0] <= 105
    assert links.load(PAGE + "?t=2.5", 0, 1).start == 0
