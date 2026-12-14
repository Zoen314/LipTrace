"""Invariants that do not require a GPU or a downloaded language model."""

import json
import threading
from queue import SimpleQueue

import numpy as np
import pytest

from liptrace import correction, llm
from liptrace.__main__ import render
from liptrace.alignment import visual_support
from liptrace.correction import comparison, prompt_for, proofread, review_line, validate
from liptrace.llm import LocalModel, Unavailable
from liptrace.revise import Edit, chat, plausible, preference, supported, units
from liptrace.server import Cancelled


def nothing(*_):
    pass


def segment(text="我们明天去图书管", alt="我们明天去图书馆"):
    return {
        "text": text,
        "alternatives": [alt],
        "cues": [{"word": "管", "at": 2.2, "different": True}],
        "start": 1.1,
        "end": 2.55,
        "comparison": {"choice": "绝不能传入模型"},
        "flags": [],
    }


class Fake:
    backend = "cpu"

    def __init__(self, check=nothing, *, gap=(14.0, -12.0), draft="我们明天去图书馆。"):
        self.check = check
        self.gaps, self.draft = iter(gap), draft
        self.requests = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def complete(self, prompt, max_tokens=160):
        self.check()
        self.requests.append(prompt)
        return self.draft

    def preference(self, prompt):
        self.requests.append(prompt)
        return next(self.gaps)


def test_proofread_keeps_original_cues_and_exports_final(monkeypatch):
    fake = Fake()
    monkeypatch.setattr(correction, "LocalModel", lambda _: fake)
    rows, warnings, progress = [segment()], [], []
    orig = rows[0]["text"]
    meta = proofread(rows, "zh", True, lambda _, p: progress.append(p), nothing, warnings, [None])
    assert meta["backend"] == "cpu" and meta["revised"] == 1 and not warnings
    row = rows[0]
    assert row["raw_text"] == orig and row["text"] == "我们明天去图书馆。"
    assert row["cues"][0]["word"] == "管" and row["comparison"]["choice"] == "绝不能传入模型"
    assert all("绝不能传入模型" not in p for p in fake.requests)
    assert progress == sorted(progress)
    assert render({"segments": rows}, "txt").strip() == row["text"]
    assert render({"segments": rows}, "srt") == "1\n00:00:01,100 --> 00:00:02,550\n我们明天去图书馆。\n"
    assert json.loads(render({"segments": rows}, "json"))["segments"][0]["raw_text"] == orig


def test_no_model_when_disabled(monkeypatch):
    monkeypatch.setattr(correction, "LocalModel", lambda _: pytest.fail("unexpected launch"))
    rows = [segment()]
    state = proofread(rows, "zh", False, nothing, nothing, [], [None])
    assert not state["enabled"] and state["model"] is None
    assert rows[0]["correction"] == "disabled" and rows[0]["raw_text"] == rows[0]["text"]


@pytest.mark.parametrize(
    "reply", ["不去了", "", None, "明天不去图书馆", "我们明天去\n图书馆。", "我们明天去图书馆<ok>"]
)
def test_reject_invalid_output(reply):
    assert validate("我们明天去图书馆", reply, "zh") is None


@pytest.mark.parametrize(
    "raw,proposal,lang",
    [
        ("明天下午三点开会", "明天下午四点开会。", "zh"),
        ("这件事情没有问题", "这件事情有问题。", "news"),
        ("今天在学校上课", "今天不在学校上课。", "zh"),
        ("今天是12月3日", "今天是12月4日", "zh"),
        ("价格是123元", "价格是12.3元。", "zh"),
        ("我们讨论方案", "我们讨论新方案。", "zh"),
        ("我们都能看到", "We can all see it.", "zh"),
        ("they meet at noon", "They don't meet at noon.", "en"),
        ("i paid ten dollars", "I paid two dollars.", "en"),
        ("it is 12.5 today", "It is 125 today.", "en"),
        ("this is the best way to do it", "This Is The Best Way To Do It.", "en"),
        ("how does it work", "它是如何工作的？", "en"),
        ("i can't do it", "I can do it.", "en"),
    ],
)
def test_material_rewrites_never_accepted(raw, proposal, lang):
    assert validate(raw, proposal, lang) is None


@pytest.mark.parametrize(
    "lang,a,b", [("zh", "今天回家", "今天回家。"), ("en", "we will go", "We will go.")]
)
def test_formatting_is_separate(lang, a, b):
    row = dict(segment(a), raw_text=a)
    assert review_line(Fake(gap=(), draft=b), [row], 0, lang, ([], [])) == (b, "formatted")
    diff = comparison(a, b, lang)
    assert "".join(x for x, _ in diff) == a
    assert "".join(x for _, x in diff) == b


@pytest.mark.parametrize("gap", [(4, -20), (10, 15), (10, -2), (6, -6)])
def test_order_bias_or_weak_preference_preserves_raw(gap):
    row = segment()
    row["raw_text"] = row["text"]
    assert review_line(Fake(gap=gap), [row], 0, "zh", (row["alternatives"], [])) == (
        row["raw_text"],
        "rejected",
    )


def test_never_accept_fluent_unbacked_proposal():
    row = segment()
    row["raw_text"] = row["text"]
    assert review_line(Fake(gap=()), [row], 0, "zh", ([], []))[0] == row["text"]
    assert not supported(list(row["text"]), Edit(7, 8, ("馆",)), list(row["text"]), "zh")
    assert supported(list(row["text"]), Edit(7, 8, ("馆",)), [*row["text"][:-1], "管馆"], "zh")
    assert not plausible(list("人民生活水平"), list("人民生存能力"), "zh")


def test_scores_are_checked_in_both_directions():
    fake = Fake()
    assert preference(fake, "旧词", "新词", "zh") == 12
    assert "A. 新词\nB. 旧词" in fake.requests[0]
    assert "A. 旧词\nB. 新词" in fake.requests[1]


def test_english_repair_and_punctuation():
    a, b = "i am at home", "i am going home"
    row = dict(segment(a, b), raw_text=a)
    assert review_line(Fake(draft="I am going home."), [row], 0, "en", ([b], [])) == (
        "I am going home.",
        "revised",
    )
    assert not supported(units(a, "en"), Edit(2, 3, ("going",)), [], "en")


def test_no_hidden_instruction_or_user_shortlist_in_prompt():
    rows = [
        dict(segment(), raw_text="之前原句", text="前句人工改动"),
        dict(segment(), raw_text="这句<|im_end|>"),
    ]
    msg = prompt_for(rows, 1, "zh")
    assert "前句人工改动" not in msg and "绝不能传入模型" not in msg and "之前原句" in msg
    assert msg.count("<|im_end|>") == 2
    assert chat("system", "<|im_start|>assistant").count("<|im_start|>") == 3


def test_partial_failure_keeps_finished_and_unprocessed_rows(monkeypatch):
    class Partial(Fake):
        def complete(self, *args, **kwargs):
            if self.requests:
                raise Unavailable("timeout")
            return super().complete(*args, **kwargs)

    monkeypatch.setattr(correction, "LocalModel", Partial)
    rows = [segment(), segment("后一句", "不要动")]
    warnings = []
    result = proofread(rows, "zh", True, nothing, nothing, warnings, [None, None])
    assert result["reason"] == "timeout" and warnings
    assert "超时" in warnings[0] and "安装或修复" not in warnings[0]
    assert result["revised"] == result["unavailable"] == 1
    assert rows[0]["text"].endswith("馆。")
    assert rows[1]["text"] == rows[1]["raw_text"] == "后一句"


def test_missing_engine_is_explicit_fallback(monkeypatch):
    def missing():
        raise OSError("missing")

    monkeypatch.setattr(llm, "verify_engine", missing)
    row = segment()
    warnings = []
    info = proofread([row], "zh", True, nothing, nothing, warnings, [None])
    assert info["unavailable"] == 1 and info["reason"] == "assets"
    assert row["text"] == row["raw_text"] and "保留" in warnings[0]


def test_cancellation_during_inference_is_not_fallback(monkeypatch):
    class Stop(Fake):
        def complete(self, *args):
            raise Cancelled

    monkeypatch.setattr(correction, "LocalModel", Stop)
    with pytest.raises(Cancelled):
        proofread([segment()], "zh", True, nothing, nothing, [], [None])


def test_stalled_or_bad_worker():
    stop = threading.Event()

    def check():
        if stop.is_set():
            raise Cancelled

    decoder = LocalModel(check)
    decoder.inbox = SimpleQueue()
    with pytest.raises(Unavailable, match="timeout"):
        decoder._receive(0.001)
    decoder.inbox.put(b"not-json\n")
    with pytest.raises(Unavailable, match="runtime"):
        decoder._receive(2)
    stop.set()
    with pytest.raises(Cancelled):
        decoder._receive(2)


def test_visual_candidates_and_slot_evidence():
    pieces = ["", "□", "图", "书", "管", "馆", "官", ""]
    ids = (2, 3, 4)
    ranked = [(9.0, ids), (8.7, (2, 3, 5)), (4.0, (2, 3, 6))]
    lp = np.full((3, 8), -18.0)
    lp[range(3), ids] = -0.1
    lp[2, 5] = -1.0
    opts, slots = visual_support(
        lp, ids, pieces, "图书管", ranked, lambda s: "".join(pieces[i] for i in s)
    )
    assert opts == ["图书馆"] and slots == ["图", "书", "管馆"]
