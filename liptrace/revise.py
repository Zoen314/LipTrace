"""Short, reversible edits backed by the same clip's visual decoder.

An A/B logit gap is used only as a rejection rule. It does not estimate
the probability that a person said a word. All cutoffs are heuristics.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache

from .assets import asset

ZH_PUNCT = re.compile(r"[\s，。！？、；：…“”‘’《》,.!?;:（）()—-]")
ZH_LOCK = re.compile(r"[0-9零〇一二三四五六七八九十百千万亿两]+|[不没无非否别未勿莫]|[A-Za-z]+|□")
EN_TOKEN = re.compile(r"[a-z0-9]+(?:'[a-z]+)*|□")
EN_LOCK = set(
    "no not nor never neither none nothing nobody without cannot hardly zero one two three four five six "
    "seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen "
    "twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million billion trillion "
    "first second third last yesterday today tomorrow".split()
)
FUNCTIONS = set(
    "a an the in of on at by with for to from is are was were am be has have had do does did".split()
)
NUMERIC = re.compile(r"[+\-]?\d+(?:[.,:/-]\d+)*%?")
HAN = re.compile(r"[\u3400-\u9fff]+")


def chat(system, data):
    # Only the application can create a special ChatML token.
    data = data.replace("<", "＜").replace(">", "＞")
    return (
        f"<|im_start|>system\n{system}<|im_end|>\n"
        f"<|im_start|>user\n{data}<|im_end|>\n<|im_start|>assistant\n"
    )


def units(text, lang):
    if lang == "en":
        return EN_TOKEN.findall(text.lower().replace("’", "'"))
    return list(ZH_PUNCT.sub("", text))


def join(words, lang):
    return (" " if lang == "en" else "").join(words)


def protected(tokens, lang):
    if lang == "en":
        return [
            w for w in tokens if w in EN_LOCK or w.endswith("n't") or w == "□" or re.search(r"\d", w)
        ]
    return ZH_LOCK.findall("".join(tokens))


@dataclass(frozen=True)
class Edit:
    start: int
    end: int
    words: tuple[str, ...]

    def apply(self, tokens):
        return tokens[: self.start] + list(self.words) + tokens[self.end :]

    def cost(self):
        return max(self.end - self.start, len(self.words))


def edits(before, after):
    for op, a, b, c, d in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if op != "equal":
            yield Edit(a, b, tuple(after[c:d]))


def plausible(before, after, lang):
    if len(before) < 4 or not after or protected(before, lang) != protected(after, lang):
        return False
    changes = list(edits(before, after))
    if not changes or abs(len(after) - len(before)) > (1 if lang == "en" else 0):
        return False
    for change in changes:
        old = before[change.start : change.end]
        if lang != "en" and len(old) != len(change.words):
            return False
        if change.cost() > 2 or protected(old, lang) or protected(change.words, lang):
            return False
    limit = len(before) // 4 if lang == "en" else round(len(before) / 3)
    return sum(e.cost() for e in changes) <= min(5, max(1, limit))


@lru_cache(maxsize=1)
def lexicon():
    """Only word lengths and frequencies are needed to isolate a disputed term."""
    freq = {}
    names = set()
    with asset("word_freq.txt").open(encoding="utf8") as file:
        for line in file:
            word, count, tag = line.split()
            if len(word) <= 4:
                freq[word] = int(count)
                if tag.startswith(("nr", "ns", "nt", "nz")):
                    names.add(word)
    return freq, names


def word_spans(text):
    """Find likely Mandarin word boundaries by maximum unigram likelihood."""
    freq, _ = lexicon()
    route = {len(text): (0.0, len(text))}
    for start in reversed(range(len(text))):
        route[start] = max(
            (route[end][0] + math.log(freq.get(text[start:end], 1) / 60_000_000), end)
            for end in range(start + 1, min(start + 4, len(text)) + 1)
            if end == start + 1 or text[start:end] in freq
        )
    i = 0
    while i < len(text):
        j = route[i][1]
        yield i, j
        i = j


def cloze(engine, raw, options, slots):
    """Query at most two disputed words, keeping checks independent of one another."""
    if len(slots) != len(raw) or len(raw) < 5 or not HAN.fullmatch(raw):
        return
    points = {}
    for rank, alt in enumerate(options):
        for change in edits(list(raw), list(alt)):
            if change.cost() <= 3:
                for at in range(change.start, change.end):
                    points.setdefault(at, rank)
    if not points:
        return
    freq, names = lexicon()
    targets = []
    for start, end in word_spans(raw):
        word = raw[start:end]
        if len(word) != 2 or word in names or ZH_LOCK.search(word):
            continue
        rank = min((points.get(i, 100) for i in range(start, end)))
        if rank < 100:
            targets.append((rank, start, end))
    for _, a, b in sorted(targets)[:2]:
        prompt = chat(
            "你是完形填空专家。根据语境，给出填入方框中的最自然、最符合中文习惯的词语。"
            "不要解释，不要重复整个句子，只输出缺失的词。",
            raw[:a] + "□□" + raw[b:] + "\n空缺二个汉字，填入的词：",
        )
        word = engine.complete(prompt, 12)
        if not word or len(word) != 2 or word not in freq or word in names or word == raw[a:b]:
            continue
        if supported(list(raw), Edit(a, b, tuple(word)), slots, "zh"):
            yield Edit(a, b, tuple(word))


def supported(tokens, change, slots, lang):
    """For generated words, require local support beyond fluency alone."""
    if lang == "en":
        combined = set(tokens[change.start : change.end]) | set(change.words)
        return change.cost() == 1 and combined <= FUNCTIONS
    if len(tokens) != len(slots) or change.end - change.start != len(change.words):
        return False
    return all(c == tokens[i] or c in slots[i] for i, c in enumerate(change.words, change.start))


def preference(engine, original, candidate, lang):
    """Reject order bias by checking the same two readings with swapped labels."""
    if lang == "en":
        system = (
            "You are a subtitle editor. Below are two candidate transcriptions of the same spoken English "
            "phrase. Which one sounds more natural and coherent? Reply only with A or B."
        )
        label = "Answer:"
    else:
        system = (
            "你是中文校对专家。下面两段都是从同一段口型识别出的文字，可能只是半句话。"
            "请选择搭配更自然、意思更合理、最像真实原话的一项。只输出A或B。"
        )
        label = "答案："

    def compare(left, right):
        return engine.preference(chat(system, f"A. {left}\nB. {right}\n{label}"))

    first = compare(candidate, original)
    if first < 6:
        return 0
    second = -compare(original, candidate)
    if second < 6 or first + second < 18:
        return 0
    return min(first, second)


def revise(engine, raw, lang, evidence, proposal):
    """Use high-ranked alternatives and test only visually plausible local edits."""
    options, slots = evidence
    base = units(raw, lang)
    if len(base) < 4 or "□" in raw or join(base, lang) != raw:
        return base
    # Very different alternatives can have a fluent word at an unrelated
    # position. Do not transplant it into the primary sentence.
    options = [
        option
        for option in options
        if "□" not in option
        and sum(e.cost() for e in edits(base, units(option, lang))) <= max(1, round(len(base) / 3))
    ][:4]
    candidates = {}

    def propose(candidate):
        if plausible(base, candidate, lang):
            candidates.setdefault(join(candidate, lang), tuple(edits(base, candidate)))

    if lang != "en":
        for change in cloze(engine, raw, options, slots):
            propose(change.apply(base))
    for change in edits(base, proposal):
        if supported(base, change, slots, lang):
            propose(change.apply(base))
    for option in options:
        other = units(option, lang)
        propose(other)
    for option in options:
        other = units(option, lang)
        for change in edits(base, other):
            if lang != "en" and supported(base, change, slots, lang):
                propose(change.apply(base))

    ranked = []
    for candidate, changes in list(candidates.items())[:7]:
        score = preference(engine, raw, candidate, lang)
        if score:
            ranked.append((score, changes))
    selected = []
    for _, changes in sorted(ranked, key=lambda pair: -pair[0]):
        if selected and (len(changes) != 1 or len(selected) != 1):
            continue
        if any(changes[0].end + 1 >= e.start and changes[0].start - 1 <= e.end for e in selected):
            continue
        combined = base
        for edit in sorted([*selected, *changes], key=lambda e: -e.start):
            combined = edit.apply(combined)
        if plausible(base, combined, lang):
            selected.extend(changes)
        if len(selected) >= 2:
            break
    final = base
    for item in sorted(selected, key=lambda e: -e.start):
        final = item.apply(final)
    return final
