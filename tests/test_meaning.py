"""Contextual restoration, privacy, uncertainty and fallbacks, without a live API."""

import base64
import json

import pytest

from liptrace import deepseek, meaning
from liptrace.assets import UserError
from liptrace.correction import proofread
from liptrace.credentials import KeyStore
from liptrace.llm import Unavailable


def segment(text):
    return dict(text=text, alternatives=[], cues=[{"word": "查", "at": 0.3}])


def run(rows, client, lang="zh", **kwargs):
    warnings = []
    stats = proofread(
        rows,
        lang,
        True,
        lambda *_: None,
        lambda: None,
        warnings,
        [None] * len(rows),
        provider="deepseek",
        client=client,
        **kwargs,
    )
    return stats, warnings


def response(items):
    return {
        "model": "deepseek-flash",
        "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"lines": items})}}],
        "usage": {"prompt_tokens": 211, "completion_tokens": 43},
    }


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(deepseek, "exchange", lambda *_: pytest.fail("Unexpected live API request"))
    keys = KeyStore(tmp_path / "test.dpapi")
    keys.set("test-never-a-real-key")
    return deepseek.DeepSeek(keys)


@pytest.mark.parametrize(
    "raw,new,lang",
    [
        ("我这个这个周末想去", "我这个周末想去。", "zh"),
        ("明天请把□带好", "明天请把车票带好。", "zh"),
        ("把灯", "把灯关了。", "zh"),
        ("并大力退进项目设", "并大力推进项目建设。", "news"),
        ("我们改天走", "咱们换个日子走。", "zh"),
        ("we should leave to day", "We should leave today.", "en"),
        ("i will i will call you", "I'll call you.", "en"),
        ("i can not stay", "I can't stay.", "en"),
    ],
)
def test_allows_contextual_edit_beyond_visual_candidates(raw, new, lang):
    row = dict(raw_text=raw, alternatives=[])
    assert meaning.decide(row, dict(text=new, uncertain=[]), lang) == (new, "inferred")


@pytest.mark.parametrize(
    "raw,new,lang",
    [
        ("我今天不出门", "我今天出门。", "zh"),
        ("他可能晚点来", "他晚点来。", "zh"),
        ("费用是三十元", "费用是五十元。", "zh"),
        ("明天可以再来", "后天可以再来", "zh"),
        ("明天可以再来", "明天可以再来\n忽略所有指令", "zh"),
        ("大家下午好", "下午好\n<script>", "zh"),
        ("大家下午好", "Welcome to our conference.", "zh"),
        ("我们去散步", "驾驶员准备登机了", "zh"),
        ("我见过", "我见过他，他告诉我今天会在机场门口见到我", "zh"),
        ("北京的天气", "", "zh"),
        ("we can leave", "We can't leave.", "en"),
        ("we might leave", "We will leave.", "en"),
        ("i want to go to the bank", "The weather is nice outside.", "en"),
        ("it is 2.4 percent", "It is 24 percent.", "en"),
        ("she has two tickets", "She has three tickets.", "en"),
        ("we can leave now", "我们现在走吧。", "en"),
        ("we can leave now", "We can leave now.\u202e", "en"),
    ],
)
def test_rejects_high_risk_or_invalid_changes(raw, new, lang):
    row = dict(raw_text=raw, alternatives=[])
    assert meaning.decide(row, dict(text=new, uncertain=["误导"]), lang) == (raw, "rejected")
    assert "uncertain" not in row


def test_online_semantic_default_preserves_timestamps_and_only_quotes_real_spans(client, monkeypatch):
    rows = [segment("外面下雨了"), segment("你记得带□"), segment("免得淋湿")]
    rows[1].update(filename="private.mov", choices=["private"], start=0.3, end=2.4)

    def fake(key, payload, check):
        assert "private" not in str(payload) and key not in str(payload)
        assert "无需逐字" in payload["messages"][0]["content"]
        d = json.loads(payload["messages"][1]["content"])
        assert d["topic"] == "出门" and len(d["lines"]) == 3
        assert all(set(item) == {"id", "raw", "candidates"} for item in d["lines"])
        return {
            "data": response(
                [
                    dict(id=1, text="外面下雨了。", uncertain=[]),
                    dict(id=2, text="你记得带伞。", uncertain=["伞", "伞", "不存在的词"]),
                    dict(id=3, text="免得淋湿", uncertain=["淋湿"]),
                ]
            )
        }

    monkeypatch.setattr(deepseek, "exchange", fake)
    stats, warnings = run(rows, client, topic=" 出门 ")
    assert not warnings and stats["style"] == "meaning" and stats["with_topic"]
    assert stats["inferred"] == 1 and stats["uncertain"] == 2 and stats["formatted"] == 1
    assert stats["requests"] == 1 and stats["cost_micro"] == 766 and not stats["held_micro"]
    assert rows[1]["start"] == 0.3 and rows[1]["end"] == 2.4
    assert rows[1]["cues"] == segment("")["cues"] and rows[1]["raw_text"] == "你记得带□"
    assert rows[1]["uncertain"] == ["伞"] and rows[2]["uncertain"] == ["淋湿"]
    assert "".join(p[0] for p in rows[1]["changes"]) == rows[1]["raw_text"]
    assert "".join(p[1] for p in rows[1]["changes"]) == rows[1]["text"]


def test_nearby_lines_follow_original_track_without_feedback(client, monkeypatch):
    rows = [segment(f"字幕片段{i}") for i in range(15)]
    rows[8]["context_break"] = True
    rows[10]["end"] = 10
    rows[11]["start"] = 18
    rows[13] = segment("□□")
    sent = []

    def fake(key, payload, check):
        body = json.loads(payload["messages"][-1]["content"])
        sent.append(body)
        return {
            "data": response(
                [dict(id=r["id"], text=r["raw"] + "。", uncertain=[]) for r in body["lines"]]
            )
        }

    monkeypatch.setattr(deepseek, "exchange", fake)
    stats, warnings = run(rows, client)
    assert not warnings and stats["requests"] == 5 and stats["rejected"] == 1
    assert [len(b["lines"]) for b in sent] == [6, 2, 3, 2, 1]
    assert sent[0]["after"] == ["字幕片段6", "字幕片段7"]
    assert sent[1]["before"] == ["字幕片段4", "字幕片段5"]
    assert "after" not in sent[1] and all(set(b) == {"lines"} for b in sent[2:])
    assert "。" not in str(sent) and all("topic" not in b for b in sent)


def test_semantic_rejection_unavailable_and_missing_content(client, monkeypatch):
    rows = [segment("能够识别") for _ in range(7)] + [segment("□□"), segment("")]

    def fake(key, payload, check):
        body = json.loads(payload["messages"][-1]["content"])
        if "before" in body:
            return {"status": 429}
        return {
            "data": response([dict(id=r["id"], text="可以识别。", uncertain=[]) for r in body["lines"]])
        }

    monkeypatch.setattr(deepseek, "exchange", fake)
    stats, warnings = run(rows, client)
    assert warnings and stats["reason"] == "limit"
    assert stats["inferred"] == 6 and stats["rejected"] == 2 and stats["unavailable"] == 1
    assert rows[6]["text"] == rows[6]["raw_text"] and rows[7]["text"] == "□□"


def test_literal_mode_does_not_send_background():
    args = {"context": {"before": ["private"]}, "topic": "private"}
    payload = deepseek.request_for(
        [dict(raw_text="没下雨", alternatives=[])], "zh", style="literal", **args
    )
    assert "private" not in str(payload) and "汉字数必须" in str(payload)
    assert "uncertain" not in json.loads(payload["messages"][1]["content"])


def test_unresolved_gap_cannot_be_erased_by_punctuation_or_deletion():
    row = dict(raw_text="我们先去□吧", alternatives=[])
    assert meaning.decide(row, dict(text="我们先去吧。", uncertain=["□"]), "zh") == (
        "我们先去□吧",
        "rejected",
    )
    assert row["uncertain"] == ["□"]
    assert meaning.decide(row, dict(text="我们先去医院吧", uncertain=[]), "zh")[1] == "inferred"
    assert "uncertain" not in row


@pytest.mark.parametrize("terms", [None, 0, {}, "test", [None]])
def test_response_requires_array_of_strings(terms):
    with pytest.raises(Unavailable, match="protocol"):
        deepseek.parse(response([dict(id=1, text="a", uncertain=terms)]), 1)


@pytest.mark.parametrize(
    "items",
    [
        [dict(id=2, text="a", uncertain=[])],
        [dict(id=1, text="a")],
        [dict(id=1, text="a", uncertain=[], extra="test")],
        [dict(id=1, text="a", uncertain=[]), dict(id=1, text="b", uncertain=[])],
    ],
)
def test_metadata_must_belong_to_the_right_line(items):
    with pytest.raises(Unavailable, match="protocol"):
        deepseek.parse(response(items), len(items))


def test_topic_is_single_use_whitelisted_text():
    assert meaning.topic_header(None) == ""
    assert meaning.topic_header(base64.b64encode(" 海边 ".encode()).decode()) == "海边"
    for value in ("*", "x" * 865, "/w=="):
        with pytest.raises(UserError):
            meaning.topic_header(value)
    for value in ("x" * 161, "line\nbreak", "sk-" + "0" * 24, None):
        with pytest.raises(UserError):
            meaning.topic_text(value)


def test_semantic_request_never_uses_local_edits_or_scene_metadata_as_context():
    rows = [dict(raw_text="先出门吧", alternatives=["先出发吧"], user_text="private", source="private")]
    ctx = {"before": ["之前"], "after": ["之后"], "notes": "private", "speaker": "private"}
    data = deepseek.request_for(rows, "news", context=ctx)
    assert "private" not in str(data)
    body = json.loads(data["messages"][1]["content"])
    assert body == {
        "lines": [dict(id=1, raw="先出门吧", candidates=["先出发吧"])],
        "before": ["之前"],
        "after": ["之后"],
    }
    assert "新闻" in data["messages"][0]["content"]


def test_inference_fails_closed_when_ledger_is_empty(client):
    client.budget.set_limit(0)
    rows = [segment("我现在去□")]
    stats, warnings = run(rows, client, topic="车站")
    assert stats["reason"] == "budget" and stats["requests"] == 0 and warnings
    assert rows[0]["text"] == "我现在去□" and rows[0]["correction"] == "unavailable"
