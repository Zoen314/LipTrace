import json
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

import pytest


def http(url, data=None, headers=None):
    req = Request(url, data=data, headers=headers or {})
    try:
        return build_opener(ProxyHandler({})).open(req, timeout=75)
    except HTTPError as exc:
        return exc


def events(response):
    assert response.status == 200
    assert response.headers.get_content_type() == "application/x-ndjson"
    for line in response:
        if line.strip():
            yield json.loads(line)


LINK_HEADERS = {"X-LipTrace-Link": "1", "Content-Type": "application/json"}


@pytest.mark.models
def test_link_local_only_and_sanitized(installed, fixture_service):
    url = fixture_service + "link?id=share"
    body = json.dumps({"url": "https://b23.tv/demo?share_tag=private", "end": "1:35"}).encode()
    for headers in (
        {},
        {**LINK_HEADERS, "Origin": "https://other.invalid"},
        {**LINK_HEADERS, "Content-Type": "text/plain"},
    ):
        with http(url, body, headers) as res:
            assert res.status == 403
    for invalid, code in [
        (b"", 413),
        (b"x" * 16385, 413),
        (b"[]", 400),
        (b"{", 400),
        (b'{"url":4}', 400),
        (b'{"url":"https://127.0.0.1/"}', 400),
    ]:
        with http(url, invalid, LINK_HEADERS) as res:
            assert res.status == code
    with http(url, b'{"url":"av444"}', LINK_HEADERS) as res:
        assert res.status == 422 and b"hidden" not in res.read()
    with http(url, body, LINK_HEADERS) as res:
        assert res.status == 200 and res.headers["Cache-Control"] == "no-store"
        assert res.headers.get_content_type() == "video/mp4"
        meta = json.loads(res.headers["X-LipTrace-Clip"])
        assert meta["offset"] == 90 and meta["start"] == 90 and meta["end"] == 95
        assert "private" not in str(meta) and "hidden" not in str(meta)
        assert "/" not in meta["name"] and "P3" in meta["name"]
        assert res.read()[4:8] == b"ftyp"
    with http(url, headers=LINK_HEADERS) as res:
        assert res.status == 204
    with http(fixture_service + "status") as res:
        budget = json.load(res)["budget"]
        assert budget["spent"] == 0 and budget["held"] == 0


def test_link_cancellation_and_single_job(fixture_service):
    import time
    from concurrent.futures import ThreadPoolExecutor

    url = fixture_service + "link?id=slow"
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(http, url, b'{"url":"av222"}', LINK_HEADERS)
        for _ in range(80):
            with http(url, headers=LINK_HEADERS) as res:
                if res.status == 200:
                    assert json.load(res)["loaded"] == 1024
                    break
            time.sleep(0.03)
        else:
            pytest.fail("missing link progress")
        with http(fixture_service + "link?id=other", headers=LINK_HEADERS) as res:
            assert res.status == 204
        with http(fixture_service + "preview?id=race", b"1") as res:
            assert res.status == 409
        with http(fixture_service + "cancel?id=other", b"") as res:
            assert res.status == 204 and not pending.done()
        with http(fixture_service + "cancel?id=slow", b"") as res:
            assert res.status == 204
        with pending.result(timeout=2) as res:
            assert res.status == 409
    with http(url, b'{"url":"av333"}', LINK_HEADERS) as res:
        assert res.status == 400 and "过期" in json.load(res)["error"]


def test_loopback_only(service):
    with http(service) as res:
        assert res.status == 200
        assert res.headers["Cache-Control"] == "no-store"
        assert "connect-src 'self'" in res.headers["Content-Security-Policy"]
        assert "microphone=()" in res.headers["Permissions-Policy"]
        assert "唇迹" in res.read().decode()
    for headers in (
        {"Host": "example.org"},
        {"Origin": "https://example.org"},
        {"Sec-Fetch-Site": "cross-site"},
    ):
        with http(service + "status", headers=headers) as res:
            assert res.status == 403
    host = urlsplit(service).netloc
    with http("http://" + host + "/status") as res:
        assert res.status == 403
    with http(service + "assets.json") as res:
        assert res.status == 404


@pytest.mark.parametrize(
    "query,data",
    [
        ("id=ok", b""),
        ("id=", b"x"),
        ("id=bad.ids", b"x"),
        ("id=a&start=nan", b"x"),
        ("id=b&start=2&end=1", b"x"),
        ("id=c&focus=0,0,2,1", b"x"),
        ("id=d&correct=maybe", b"x"),
        ("id=e&provider=other", b"x"),
        ("id=f&style=other", b"x"),
    ],
)
def test_bad_input_and_recovery(service, query, data):
    with http(service + "analyse?" + query, data) as res:
        assert res.status == 400
        assert json.load(res).get("error")
    with http(service + "status") as res:
        assert res.status == 200


def test_bad_scene_header_never_starts_an_online_job(fixture_service):
    with http(
        fixture_service + "analyse?id=hint&provider=deepseek&style=meaning",
        b"invalid-video",
        {"X-LipTrace-Topic": "invalid-encoded-text!"},
    ) as res:
        assert res.status == 400 and "场景提示" in json.load(res)["error"]
    with http(fixture_service + "status") as res:
        assert json.load(res)["budget"]["spent"] == 0


def test_unsupported_clip_has_user_facing_error(service):
    with http(service + "analyse?id=badfile", b"#EXTM3U") as res:
        last = list(events(res))[-1]
        assert last["type"] == "error" and "文件格式" in last["error"]
    with http(service + "preview?id=badfile", b"#EXTM3U") as res:
        assert res.status == 400 and "文件格式" in json.load(res)["error"]


def test_secret_settings_require_local_json_and_never_reflect_secret(fixture_service):
    url = fixture_service + "settings"
    key = "fixture-only-do-not-use-as-a-key"
    headers = {"Content-Type": "application/json", "X-LipTrace-Settings": "1"}
    payload = json.dumps({"action": "use", "key": key, "remember": False}).encode()
    for bad in [
        {},
        {"Content-Type": "application/json"},
        {**headers, "Origin": "https://example.com"},
        {**headers, "Sec-Fetch-Site": "cross-site"},
        {**headers, "Content-Type": "text/plain"},
    ]:
        with http(url, payload, bad) as res:
            assert res.status == 403
    for bad, code in [
        (b"", 413),
        (payload + b" " * 2048, 413),
        (b"[", 400),
        (b"[]", 400),
        (b"{}", 400),
        (b'{"action":"use","remember":1}', 400),
        (b'{"action":"budget","cents":false}', 400),
    ]:
        with http(url, bad, headers) as res:
            assert res.status == code
    with http(fixture_service + "status") as res:
        assert json.load(res)["deepseek"]["source"] is None
    with http(url, payload, headers) as res:
        assert res.status == 200 and res.headers["Cache-Control"] == "no-store"
        raw = res.read()
        assert key.encode() not in raw and json.loads(raw)["deepseek"]["source"] == "session"
    with http(url, b'{"action":"verify"}', headers) as res:
        assert res.status == 200 and key.encode() not in res.read()
    with http(fixture_service + "status") as res:
        raw = res.read()
        assert key.encode() not in raw and json.loads(raw)["budget"] == {
            "spent": 0,
            "held": 0,
            "cap": 2000000,
        }
    with http(url, b'{"action":"forget"}', headers) as res:
        assert res.status == 200 and json.load(res)["deepseek"]["source"] is None


@pytest.mark.models
def test_cancel_followed_by_immediate_job(service, installed):
    data = (installed / "zh.mp4").read_bytes()
    with http(service + "analyse?id=cancelme", data) as res:
        stream = events(res)
        assert next(stream)["type"] == "progress"
        with http(service + "cancel?id=other", b"") as wrong:
            assert wrong.status == 204
        with http(service + "analyse?id=concurrent", data) as busy:
            assert busy.status == 409
        with http(
            service + "settings",
            b'{"action":"forget"}',
            {"Content-Type": "application/json", "X-LipTrace-Settings": "1"},
        ) as busy:
            assert busy.status == 409
        with http(service + "cancel?id=cancelme", b"") as cancel:
            assert cancel.status == 204
        with http(service + "analyse?id=retry", b"bad") as retry:
            assert list(events(retry))[-1]["type"] == "error"
        assert list(stream)[-1]["type"] == "cancelled"


@pytest.mark.models
@pytest.mark.parametrize(
    "lang,fragments",
    [("zh", ("祝愿", "新的一年", "身体健康")), ("en", ("technology", "expression", "the wild"))],
)
def test_silent_sample_pipeline(service, offline_model, lang, fragments):
    with http(service + lang + ".mp4", headers={"Range": "bytes=0-127"}) as clip:
        assert clip.status == 206 and len(clip.read()) == 128
    with http(
        service + "analyse?id=sample" + lang + "&lang=" + lang,
        (offline_model / (lang + ".mp4")).read_bytes(),
    ) as res:
        messages = list(events(res))
    progress = [m["progress"] for m in messages if m["type"] == "progress"]
    assert progress == sorted(progress)
    assert messages[-1]["type"] == "result" and progress[-1] == 1
    data = messages[-1]["result"]
    assert any("大模型" in x.get("message", "") for x in messages)
    assert not any("result" in x for x in messages[:-1])
    assert data["correction"]["enabled"] and not data["correction"]["unavailable"]
    assert data["correction"]["backend"] in ("cpu", "vulkan")
    text = " ".join(r["text"] for r in data["segments"])
    assert all(s in text for s in fragments)
    assert data["lang"] == lang and 0.85 < data["coverage"] <= 1
    assert len(data["trace"]) > 100
    assert all(0 <= r["start"] < r["end"] <= data["end"] for r in data["segments"])
    for row in data["segments"]:
        assert (" " if lang == "en" else "").join(c["word"] for c in row["cues"]) == row["raw_text"]
        assert "evidence" not in row
        if row["text"] != row["raw_text"]:
            assert "".join(piece[0] for piece in row["changes"]) == row["raw_text"]
            assert "".join(piece[1] for piece in row["changes"]) == row["text"]
        offsets = [c["at"] for c in row["cues"]]
        assert offsets == sorted(offsets)
        assert row["start"] <= offsets[0] <= offsets[-1] <= row["end"]
