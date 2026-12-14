"""Run the application with a deterministic in-process API fixture for Edge tests."""

import asyncio
import json
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

TEST_KEY = "fixture-only-do-not-use-as-a-key"


@contextmanager
def offline_request(self, url, scope="public", span=None):
    """Fixture server never contacts a video site, even for unexpected inputs."""
    from liptrace.assets import UserError

    if url != "https://b23.tv/demo" or scope != "short":
        raise UserError("链接已失效，请改用本机文件。")
    yield (
        "https://www.bilibili.com/video/BV1000000001?p=3&t=90&share_session_id=hidden",
        SimpleNamespace(status=302),
    )


def fixture_video(http, ident, page, start, end):
    from liptrace.assets import DEMOS, UserError

    http.progress("正在载入视频画面", 1024, 2048)
    if ident == "av222":
        for _ in range(500):
            http.check()
            time.sleep(0.02)
    if ident == "av333":
        raise UserError("视频不存在或链接已过期。")
    if ident == "av444":
        raise RuntimeError("hidden CDN query")
    if not (ident == "BV1000000001" and page == 3 and 90 <= start < 97):
        raise UserError("请检查分 P 或开始时间。")
    return "P3 · 普通话<样片> / 测试", (DEMOS / "zh.mp4").read_bytes(), 90


def fixture_exchange(key, payload, check):
    check()
    if key == "slow-test-for-cancellation":
        for _ in range(500):
            check()
            time.sleep(0.02)
        return {"error": "timeout"}
    if key != TEST_KEY:
        return {"status": 401}
    if payload is None:
        return {"data": {"data": [{"id": "deepseek-flash"}]}}
    assert payload["model"] == "deepseek-flash"
    for private in (
        "b23.tv",
        "bilibili.com",
        "share_session_id",
        "BV1000000001",
        "P3 ·",
        "private_test_tag",
    ):
        assert private not in json.dumps(payload, ensure_ascii=False)
    body = json.loads(payload["messages"][1]["content"])
    items = body["lines"]
    semantic = '"uncertain"' in payload["messages"][0]["content"]
    if not semantic:
        assert set(body) == {"lines"}
    assert 1 <= len(items) <= 6
    answers = []
    for item in items:
        assert set(item) == {"raw", "id", "candidates"}
        assert len(item["candidates"]) <= 2
        assert "记得带上雨伞" not in json.dumps(item, ensure_ascii=False)
        raw = item["raw"]
        text = raw.capitalize() + "." if raw.isascii() else raw + "。"
        result = {"id": item["id"], "text": text}
        if semantic:
            result["uncertain"] = []
            if body.get("topic") == "春节致辞" and "青春" in raw:
                result.update(text=text.replace("青春", "新春"), uncertain=["新春"])
        answers.append(result)
    # Leave enough time to observe the real, pre-display proofreading stage.
    for _ in range(25):
        check()
        time.sleep(0.02)
    return {
        "data": {
            "model": "deepseek-flash",
            "choices": [
                {"finish_reason": "stop", "message": {"content": json.dumps({"lines": answers})}}
            ],
            "usage": {"prompt_tokens": 225, "completion_tokens": 25},
        }
    }


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import app
    from liptrace import bilibili, deepseek, public_http

    deepseek.exchange = fixture_exchange
    public_http.PublicHTTP.request = offline_request
    bilibili.load = fixture_video
    asyncio.run(app.serve(quiet=True))
