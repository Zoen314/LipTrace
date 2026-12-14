import base64
import json

import numpy as np
import pytest

from liptrace.assets import UserError
from liptrace.choices import compare, from_header, near_duplicate, prepare_choices


def test_choices_parse_validate_and_normalize():
    entries = ["你 好 ！", "再见。"]
    code = base64.b64encode(json.dumps(entries).encode()).decode()
    assert from_header(code) == ["你好", "再见"]
    assert from_header(None) is None
    with pytest.raises(UserError):
        from_header("this is not valid!")


@pytest.mark.parametrize(
    "bad",
    [
        [],
        ["你好"],
        ["是", "不是"],
        ["你好", "你 好！"],
        ["ABC", "中文"],
        ["测试", 1],
        ["长" * 41, "不是"],
    ],
)
def test_invalid_lists_rejected(bad):
    with pytest.raises(UserError):
        prepare_choices(bad)


def test_likelihood_ranking_rejects_missing_ties_and_unrelated_phrases():
    vocab = {"你": 1, "好": 2, "再": 3, "见": 4, "天": 5, "气": 6}
    logp = np.log(np.full((2, 7), 0.0001))
    logp[0, 1] = logp[1, 2] = np.log(0.9994)
    assert compare(logp, [1, 2], ["再见", "你好"], vocab)["choice"] == "你好"
    assert compare(logp, [1, 2], ["再见", "天气"], vocab)["choice"] is None
    assert compare(logp, [1, 2], ["你好", "陌生"], vocab)["choice"] is None
    ties = np.log(np.full((2, 7), 1 / 7))
    assert compare(ties, [1, 2], ["你好", "再见"], vocab)["choice"] is None
    assert compare(logp, [1, 2], ["你好", "你见"], vocab)["choice"] is None


@pytest.mark.parametrize(
    "left,right,near",
    [
        ("明天见", "今天见", True),
        ("不要去", "要去", True),
        ("上午好", "下午好", True),
        ("这是一句用来比对的话", "这是两句用来比对的画", True),
        ("你好", "再见", False),
        ("今天下午见", "明天上午见", False),
    ],
)
def test_similar_phrase_guard(left, right, near):
    assert near_duplicate(left, right) is near
