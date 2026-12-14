"""API contract, local billing and privacy. No tests require external network access."""

import json
import os
import sqlite3
import ssl
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from urllib.error import HTTPError, URLError

import pytest

from liptrace import _deepseek_http as http
from liptrace import deepseek
from liptrace.assets import UserError
from liptrace.budget import DEFAULT_LIMIT, Budget, BudgetError, estimate, reservation
from liptrace.correction import online_decision, proofread
from liptrace.credentials import KeyStore, validate_key
from liptrace.llm import Unavailable
from liptrace.server import Cancelled

FAKE = "example-test-key-never-sent"
RAW = "明天我想去图书管借几本书"
BETTER = RAW.replace("管", "馆")


def nothing(*_):
    pass


def line(raw=RAW):
    return {"text": raw, "alternatives": [BETTER], "cues": [{"t": 0.7}], "start": 0.23, "end": 2.52}


def answer(*texts):
    content = {"lines": [{"id": i, "text": text} for i, text in enumerate(texts, 1)]}
    return {
        "data": {
            "model": "deepseek-flash",
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(content)}}],
            "usage": {"prompt_tokens": 250, "completion_tokens": 20},
        }
    }


@pytest.fixture
def client(tmp_path, monkeypatch):
    def reject_real_call(*_):
        pytest.fail("A test tried to reach a live API.")

    monkeypatch.setattr(deepseek, "exchange", reject_real_call)
    keys = KeyStore(tmp_path / "test.dpapi")
    keys.set(FAKE)
    return deepseek.DeepSeek(keys)


def run(client, rows, *, lang="zh", enabled=True, check=nothing):
    warnings = []
    stats = proofread(
        rows,
        lang,
        enabled,
        nothing,
        check,
        warnings,
        [None] * len(rows),
        provider="deepseek",
        style="literal",
        client=client,
    )
    return stats, warnings


def test_saved_session_environment_priority_and_no_password_metadata(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", FAKE)
    path = tmp_path / "test.dpapi"
    keys = KeyStore(path)
    assert keys.status() == {"source": "env", "saved": False, "read_error": False}
    keys.set(FAKE + "2")
    assert keys.current() == FAKE + "2" and keys.status()["source"] == "session"
    assert not path.exists() and FAKE not in str(keys.status())
    assert KeyStore(path).current() == FAKE
    keys.clear()
    assert keys.current() == FAKE
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    path.write_bytes(b"not-encrypted")
    broken = KeyStore(path)
    assert not broken.current() and broken.status()["read_error"]
    broken.clear()
    assert not broken.status()["read_error"] and not path.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_dpapi_roundtrip_replace_and_forget(tmp_path):
    path = tmp_path / "app" / "test.dpapi"
    keys = KeyStore(path)
    keys.set(FAKE, remember=True)
    assert FAKE.encode() not in path.read_bytes()
    assert keys.status() == {"source": "saved", "saved": True, "read_error": False}
    keys.set(FAKE + "2")
    assert KeyStore(path).current() == FAKE
    keys.set(FAKE + "3", remember=True)
    assert KeyStore(path).current() == keys.current() == FAKE + "3"
    assert list(path.parent.iterdir()) == [path]
    keys.clear()
    assert not path.exists() and not KeyStore(path).current()


@pytest.mark.parametrize("s", [None, 42, "", "not-long", "a" * 257, FAKE + "\nunsafe", "Bearer " + FAKE])
def test_bad_keys_never_echo_input(s):
    with pytest.raises(UserError) as error:
        validate_key(s)
    assert FAKE not in str(error.value)


def test_budget_ledger_reserves_before_use_and_survives_process_restart(tmp_path):
    b = Budget(tmp_path / "budget.sqlite3")
    assert b.status() == {"spent": 0, "held": 0, "cap": DEFAULT_LIMIT}
    assert not b.path.exists()
    b.set_limit(1)
    b.reserve(10000)
    other = Budget(b.path)
    with pytest.raises(BudgetError, match="budget"):
        other.reserve(1)
    assert other.status()["held"] == 10000
    b.settle(10000, 660)
    assert other.status() == {"spent": 660, "held": 0, "cap": 10000}
    other.reserve(9340)
    with pytest.raises(BudgetError, match="budget"):
        b.reserve(1)
    b.settle(9340, 0)
    with pytest.raises(BudgetError, match="ledger"):
        other.settle(9340, 0)
    b.set_limit(0)
    with pytest.raises(BudgetError, match="budget"):
        b.reserve(1)
    assert b.status() == {"spent": 660, "held": 0, "cap": 0}


def test_only_one_simultaneous_large_reservation_succeeds(tmp_path):
    b = Budget(tmp_path / "db")
    b.set_limit(1)

    def contender(_):
        try:
            Budget(b.path).reserve(7000)
            return 1
        except BudgetError as error:
            assert str(error) == "budget"
            return 0

    with ThreadPoolExecutor(6) as pool:
        assert sum(pool.map(contender, range(12))) == 1
    assert b.status()["held"] == 7000


def test_refusing_first_oversized_request_keeps_initial_budget_valid(tmp_path):
    b = Budget(tmp_path / "new.db")
    with pytest.raises(BudgetError, match="budget"):
        b.reserve(DEFAULT_LIMIT + 1)
    assert b.status() == {"cap": DEFAULT_LIMIT, "spent": 0, "held": 0}
    for invalid in (-1, 0, True, 0.5):
        with pytest.raises(BudgetError, match="ledger"):
            b.reserve(invalid)
    with pytest.raises(BudgetError, match="ledger"):
        b.settle(500, -10)


@pytest.mark.parametrize(
    "mutation",
    [
        "UPDATE totals SET spent=-1",
        "UPDATE totals SET held='broken'",
        "UPDATE totals SET cap=10000000001",
        "DELETE FROM totals",
        "DROP TABLE totals",
    ],
)
def test_damaged_ledger_never_creates_fresh_credit(client, mutation):
    client.budget.set_limit(0)
    db = sqlite3.connect(client.budget.path)
    try:
        db.execute(mutation)
        db.commit()
    finally:
        db.close()
    with pytest.raises(BudgetError, match="ledger"):
        client.budget.status()
    stats, warnings = run(client, [line()])
    assert stats["reason"] == "ledger" and stats["requests"] == 0 and warnings


@pytest.mark.parametrize("amount", [-1, True, 2.0, "2", None, 1_000_001])
def test_limit_requires_integer_cents(tmp_path, amount):
    with pytest.raises(BudgetError, match="limit"):
        Budget(tmp_path / "db").set_limit(amount)


def test_no_key_or_no_credit_cannot_send(client):
    rows = [line()]
    client.budget.set_limit(0)
    stats, warnings = run(client, rows)
    assert stats["reason"] == "budget" and stats["requests"] == 0 and warnings
    assert rows[0]["text"] == RAW and rows[0]["correction"] == "unavailable"
    client.key = None
    stats, warnings = run(client, [line()])
    assert stats["reason"] == "missing" and stats["requests"] == 0 and warnings


@pytest.mark.parametrize("data", [b"not a database", b""])
def test_no_upload_on_damaged_ledger(client, data):
    client.budget.path.write_bytes(data)
    stats, warnings = run(client, [line()])
    assert stats["reason"] == "ledger" and stats["requests"] == 0 and warnings


def test_disabled_unknown_and_empty_need_no_connection(client):
    stats, warnings = run(client, [line()], enabled=False)
    assert not stats["enabled"] and not warnings and stats["provider"] is None
    stats, warnings = run(client, [line("□了"), line("")])
    assert stats["requests"] == 0 and stats["rejected"] == 2 and not warnings


def test_whitelisted_payload_and_reversible_result(client, monkeypatch):
    rows = [
        {
            **line(),
            "filename": "PRIVATE.mov",
            "match": {"choices": ["PRIVATE"]},
            "alternatives": [BETTER, "□", "今天", "PRIVATE"],
        }
    ]

    def fake(key, payload, check):
        assert key == FAKE
        assert payload["model"] == "deepseek-flash" and payload["thinking"] == {"type": "disabled"}
        assert payload["response_format"] == {"type": "json_object"}
        assert not payload["stream"] and "tools" not in payload
        assert len(payload["messages"]) == 2
        assert "PRIVATE" not in str(payload) and FAKE not in str(payload)
        assert json.loads(payload["messages"][-1]["content"]) == {
            "lines": [{"id": 1, "raw": RAW, "candidates": [BETTER, "今天"]}]
        }
        assert client.budget.status()["held"] == reservation(payload) > estimate(250, 20) == 660
        return answer(BETTER + "。")

    monkeypatch.setattr(deepseek, "exchange", fake)
    stats, warnings = run(client, rows)
    row = rows[0]
    assert not warnings and stats["backend"] == "api" and stats["provider"] == "deepseek"
    assert stats["requests"] == stats["revised"] == 1
    assert stats["input_tokens"] == 250 and stats["output_tokens"] == 20
    assert stats["cost_micro"] == 660 and stats["held_micro"] == 0
    assert client.budget.status() == {"spent": 660, "held": 0, "cap": DEFAULT_LIMIT}
    assert FAKE.encode() not in client.budget.path.read_bytes()
    assert RAW.encode() not in client.budget.path.read_bytes()
    assert row["raw_text"] == RAW and row["text"] == BETTER + "。"
    assert "".join(pair[0] for pair in row["changes"]) == RAW
    assert "".join(pair[1] for pair in row["changes"]) == row["text"]
    assert row["cues"] == line()["cues"] and row["start"] == line()["start"]
    assert row["match"]["choices"] == ["PRIVATE"]


def test_six_at_a_time_and_failure_keeps_completed_edits(client, monkeypatch):
    calls = []

    def fake(key, payload, check):
        rows = json.loads(payload["messages"][-1]["content"])["lines"]
        calls.append(len(rows))
        if len(calls) == 2:
            return {"status": 429}
        return answer(*(row["raw"] + "。" for row in rows))

    monkeypatch.setattr(deepseek, "exchange", fake)
    rows = [line() for _ in range(13)]
    stats, warnings = run(client, rows)
    assert calls == [6, 6] and stats["formatted"] == 6 and stats["unavailable"] == 7
    assert stats["held_micro"] == 0 and stats["cost_micro"] == 660 and warnings
    assert all(row["text"] == RAW for row in rows[6:])
    assert all(row["text"] == RAW + "。" for row in rows[:6])


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (400, "request"),
        (401, "auth"),
        (402, "balance"),
        (403, "access"),
        (404, "request"),
        (422, "request"),
        (429, "limit"),
        (503, "service"),
    ],
)
def test_no_retry_and_known_refusals_release_hold(client, monkeypatch, status, reason):
    monkeypatch.setattr(deepseek, "exchange", lambda *_: {"status": status, "body": FAKE})
    stats, warnings = run(client, [line()])
    assert stats["reason"] == reason and stats["requests"] == 1 and stats["cost_micro"] == 0
    assert (client.budget.status()["held"] > 0) == (status >= 500)
    assert FAKE not in str(warnings) and FAKE not in str(stats)


@pytest.mark.parametrize("reason", ["network", "timeout", "tls", "protocol", FAKE])
def test_uncertain_response_keeps_reservation(client, monkeypatch, reason):
    monkeypatch.setattr(deepseek, "exchange", lambda *_: {"error": reason})
    stats, warnings = run(client, [line()])
    assert stats["requests"] == 1 and stats["held_micro"] == client.budget.status()["held"] > 0
    assert stats["reason"] == ("network" if reason == FAKE else reason)
    assert len(warnings) == 2 and FAKE not in str(warnings)


@pytest.mark.parametrize(
    "usage",
    [
        None,
        {},
        {"prompt_tokens": True, "completion_tokens": 2},
        {"prompt_tokens": 1, "completion_tokens": -1},
    ],
)
def test_missing_usage_never_releases_funds(client, monkeypatch, usage):
    reply = answer(BETTER)
    reply["data"]["usage"] = usage
    monkeypatch.setattr(deepseek, "exchange", lambda *_: reply)
    stats, warnings = run(client, [line()])
    assert stats["revised"] == 1 and warnings
    assert stats["held_micro"] > 0 and client.budget.status()["held"] == stats["held_micro"]


@pytest.mark.parametrize(
    "content",
    [
        "",
        None,
        "[]",
        "{}",
        '{"lines":[]}',
        '{"lines":[{"id":2,"text":"x"}]}',
        '{"lines":[{"id":true,"text":"x"}]}',
        '{"lines":[{"id":1,"id":1,"text":"x"}]}',
        '{"lines":[{"id":1,"text":null}]}',
        '{"lines":[{"id":1,"text":"x","extra":"y"}]}',
        '{"lines":[{"id":1,"text":"x"}],"extra":1}',
    ],
)
def test_invalid_content_still_counts_usage(client, monkeypatch, content):
    reply = answer(BETTER)
    reply["data"]["choices"][0]["message"]["content"] = content
    monkeypatch.setattr(deepseek, "exchange", lambda *_: reply)
    rows = [line()]
    stats, warnings = run(client, rows)
    assert stats["reason"] == "protocol" and client.budget.status()["spent"] == 660
    assert rows[0]["text"] == RAW and warnings


def test_incomplete_unexpected_model_or_tool_rejected():
    data = answer(BETTER)["data"]
    data["model"] = "unrequested"
    with pytest.raises(Unavailable, match="model"):
        deepseek.parse(data, 1)
    data["model"] = "DeepSeek-V4.1-Flash-1017"
    assert deepseek.parse(data, 1, style="literal") == [BETTER]
    choice = data["choices"][0]
    choice["finish_reason"] = "length"
    with pytest.raises(Unavailable, match="protocol"):
        deepseek.parse(data, 1)
    choice["finish_reason"] = "stop"
    choice["message"]["tool_calls"] = [{"name": "ignored"}]
    with pytest.raises(Unavailable, match="protocol"):
        deepseek.parse(data, 1)


def test_check_is_models_get_only(monkeypatch):
    def check(key, payload, _):
        assert key == FAKE and payload is None
        return {"data": {"data": [{"id": "deepseek-flash"}]}}

    monkeypatch.setattr(deepseek, "exchange", check)
    deepseek.check_connection(FAKE)
    monkeypatch.setattr(deepseek, "exchange", lambda *_: {"data": {"data": [{"id": "deepseek-pro"}]}})
    with pytest.raises(Unavailable, match="model"):
        deepseek.check_connection(FAKE)
    with pytest.raises(Unavailable, match="missing"):
        deepseek.check_connection("")


def test_edit_evidence_and_locked_tokens():
    assert online_decision(RAW, BETTER, "zh", ([], [])) == (RAW, "rejected")
    slots = [set() for _ in RAW]
    slots[RAW.index("管")].add("馆")
    assert online_decision(RAW, BETTER, "zh", ([], slots)) == (BETTER, "revised")
    for before, after, lang in [
        ("今天不能出门", "今天也能出门", "zh"),
        ("明天八点见面", "明天九点见面", "zh"),
        ("我们在图书馆见面", "我们在图书馆见面然后去吃饭", "zh"),
        ("we cannot leave today", "We can leave today.", "en"),
        ("she has 10 tickets", "She has 11 tickets.", "en"),
        ("we will visit the store", "We will visit the.", "en"),
        ("we will see a film", "<script>get secrets</script>", "en"),
    ]:
        assert online_decision(before, after, lang, ([after], [])) == (before, "rejected")
    assert online_decision("she is a artist", "She is an artist.", "en", ([], []))[1] == "revised"
    assert (
        online_decision("welcome to the show", "Welcome to the show.", "en", ([], []))[1] == "formatted"
    )


@pytest.mark.parametrize("diagnostic", [True, False])
def test_only_official_tls_host_and_redirects_blocked(monkeypatch, diagnostic):
    payload = None if diagnostic else {"model": "deepseek-flash"}
    endpoint = "https://api.deepseek.com/" + ("models" if diagnostic else "chat/completions")

    class Opener:
        def open(self, req, timeout):
            assert req.full_url == endpoint
            assert req.get_method() == ("GET" if diagnostic else "POST")
            assert req.unredirected_hdrs["Authorization"] == "Bearer " + FAKE
            assert "Authorization" not in req.headers
            assert (req.data is None) if diagnostic else json.loads(req.data) == payload
            response = BytesIO(b'{"ok":true}')
            response.status, response.url = 200, endpoint
            return response

    def create(handler):
        assert isinstance(handler, http.NoRedirect) and handler.redirect_request() is None
        return Opener()

    monkeypatch.setattr(http, "build_opener", create)
    assert http.send(FAKE, payload) == {"data": {"ok": True}}


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (HTTPError("", 401, FAKE, None, BytesIO(FAKE.encode())), {"status": 401}),
        (URLError(ssl.SSLError(FAKE)), {"error": "tls"}),
        (URLError(TimeoutError(FAKE)), {"error": "timeout"}),
        (OSError(FAKE), {"error": "network"}),
    ],
)
def test_no_raw_provider_errors(monkeypatch, error, expected):
    class Opener:
        def open(self, req, timeout):
            raise error

    monkeypatch.setattr(http, "build_opener", lambda *_: Opener())
    assert http.send(FAKE, {}) == expected


def test_cancelling_an_inflight_request_reaps_child_and_keeps_hold(tmp_path, monkeypatch):
    keys = KeyStore(tmp_path / "test.dpapi")
    keys.set(FAKE)
    client = deepseek.DeepSeek(keys)
    real_launch = subprocess.Popen
    children = []
    monkeypatch.setenv("DEEPSEEK_API_KEY", FAKE)

    def fake_launch(args, **kwargs):
        assert FAKE not in str(args) and "DEEPSEEK_API_KEY" not in kwargs["env"]
        child = real_launch(
            [
                sys.executable,
                "-I",
                "-S",
                "-c",
                "import sys,time; sys.stdin.buffer.read(); time.sleep(30)",
            ],
            **kwargs,
        )
        children.append(child)
        return child

    started = time.monotonic()

    def check():
        if children and time.monotonic() - started >= 0.22:
            raise Cancelled

    monkeypatch.setattr(deepseek.subprocess, "Popen", fake_launch)
    with pytest.raises(Cancelled):
        run(client, [line()], check=check)
    assert len(children) == 1 and children[0].poll() is not None
    assert time.monotonic() - started < 5
    assert client.budget.status()["held"] > 0
