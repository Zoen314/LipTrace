"""Optional Mandarin shortlisting, kept separate from open-vocabulary decoding."""

from __future__ import annotations

import base64
import binascii
import json
import re
from functools import lru_cache

import numpy as np

from .assets import UserError, vocabulary
from .ctc import Prefix


@lru_cache(maxsize=1)
def char_ids():
    return {piece: i for i, piece in enumerate(vocabulary("zh")) if len(piece) == 1}


def prepare_choices(items):
    if not isinstance(items, list) or not 2 <= len(items) <= 12:
        raise UserError("短句比对需要 2 至 12 个不同的普通话句子。")
    result = []
    for raw in items:
        if not isinstance(raw, str) or len(raw) > 150:
            raise UserError("请检查比对短句的格式和长度。")
        value = re.sub(r"[\s，。！？、：；…,.!?:;“”‘’《》]", "", raw)
        if not re.fullmatch(r"[\u3400-\u9fff]{2,40}", value):
            raise UserError("每行请输入 2 至 40 个汉字，数字请写成汉字。")
        if value in result:
            raise UserError("短句内容重复，请删除重复行。")
        result.append(value)
    return result


def from_header(value):
    if value is None:
        return None
    if len(value) > 8192:
        raise UserError("比对短句过长，请缩短后重试。")
    try:
        return prepare_choices(json.loads(base64.b64decode(value, validate=True).decode("utf-8")))
    except (binascii.Error, ValueError, RecursionError) as exc:
        raise UserError("无法读取比对短句。请重新输入。") from exc


def forced_score(logp, ids):
    """Total log probability of the complete sentence, summing all CTC paths."""
    if len(ids) > len(logp):
        return -np.inf
    prefix = Prefix.start(logp)
    for token in ids:
        prefix = prefix.advance(logp, [0], np.array([token]))
    return float(prefix.complete()[0])


def near_duplicate(left, right):
    """One character, or at most a fifth of a longer phrase, differs."""
    limit = max(1, max(len(left), len(right)) // 5)
    if abs(len(left) - len(right)) > limit:
        return False
    row = list(range(len(right) + 1))
    for a in left:
        nxt = [row[0] + 1]
        for i, b in enumerate(right):
            nxt.append(min(row[i] + (a != b), row[i + 1] + 1, nxt[-1] + 1))
        row = nxt
    return row[-1] <= limit


def compare(logp, open_ids, choices, vocab=None):
    """Rank only the supplied sentences, without changing the free transcript.

    Abstain on near ties, poor average fit, or when even the closest listed
    phrase is much worse than the open prediction on the same visual CTC head.
    All thresholds below are heuristic rejection criteria, never confidence.
    """
    table = vocab if vocab is not None else char_ids()
    missing = sorted(set("".join(choices)) - table.keys())
    if missing:
        message = "字表缺少“" + "、".join(missing[:5]) + "”，请换用常见简体字。"
        return {"choice": None, "message": message}
    scored = sorted(
        [(forced_score(logp, [table[x] for x in item]), item) for item in choices], reverse=True
    )
    score, text = scored[0]
    error = {"choice": None, "message": "所有短句与口型的匹配都较弱，可能都不符合。"}
    if not np.isfinite(score) or -score / len(text) > 5.8:
        return error
    free = forced_score(logp, open_ids)
    if (free - score) / len(text) > 3.5:
        return error
    if any(near_duplicate(text, other) for _, other in scored[1:]):
        return {"choice": None, "message": "候选文字差异太小，难以只凭口型区分。请逐字回放核对。"}
    if score - scored[1][0] < 3.0:
        return {"choice": None, "message": "有多句口型相近，无法区分。"}
    return {
        "choice": text,
        "message": "仅表示清单中整体口型较接近。即使只差一个字也可能选错，原话可能不在清单里。",
    }
