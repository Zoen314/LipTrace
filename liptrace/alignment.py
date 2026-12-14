"""Estimate review cues from the best CTC path conditioned on the proposed text.

Peaks are approximate. They localise visual evidence without suggesting that
the decoded character, word or timestamp is verified by the model.
"""

from __future__ import annotations

from difflib import SequenceMatcher

import numpy as np


def best_path(logp: np.ndarray, ids: tuple[int, ...]) -> list[tuple[int, int]]:
    """Return inclusive/exclusive frame spans along the highest-scoring alignment."""
    frames = len(logp)
    if not ids or frames < len(ids):
        return []
    # Even states are blanks. Consecutive identical labels cannot skip a blank.
    states = 2 * len(ids) + 1
    labels = np.zeros(states, np.int64)
    labels[1::2] = ids
    skip = np.zeros(states, bool)
    skip[2:] = (labels[2:] != 0) & (labels[2:] != labels[:-2])
    scores = np.full(states, -np.inf)
    scores[0] = 0
    moves = np.full((3, states), -np.inf)
    history = np.empty((frames, states), dtype=np.uint8)
    positions = np.arange(states)
    for frame in range(frames):
        moves[0] = scores
        moves[1, 1:] = scores[:-1]
        moves[2, 2:] = scores[:-2]
        moves[2, ~skip] = -np.inf
        step = moves.argmax(axis=0)
        history[frame] = step
        scores = moves[step, positions] + logp[frame, labels]
    state = states - 2 + int(scores[-1] > scores[-2])
    if not np.isfinite(scores[state]):
        return []
    starts = np.full(len(ids), frames, np.int32)
    stops = np.zeros(len(ids), np.int32)
    for t in range(frames - 1, -1, -1):
        if state % 2:
            i = state // 2
            starts[i] = t
            stops[i] = max(stops[i], t + 1)
        state -= int(history[t, state])
    return list(zip(starts.tolist(), stops.tolist(), strict=True))


def visual_support(logp, ids, pieces, text, ranked, decode, english=False):
    """Compact visual evidence for the proofreader, never a language-model score."""
    options = []
    for score, seq in ranked[1:8]:
        if score < ranked[0][0] - 4.0:
            break
        option = decode(seq)
        if option and option != text and option not in options:
            options.append(option)
    if english or len(ids) != len(text):
        return options, []
    slots = []
    for token, (start, stop) in zip(ids, best_path(logp, ids), strict=False):
        # Judge replacements near this character's original Viterbi span.
        # Exclude blank, unknown and end tokens. Ignore the low-scoring tail.
        peak = np.max(logp[start:stop], axis=0)
        top = np.argsort(-peak[2:-1])[:24] + 2
        slots.append("".join(pieces[t] for t in top if peak[t] >= peak[token] - 7))
    return options, slots


def review_cues(logp, ids, pieces, text, alternatives, english=False):
    spans = best_path(logp, ids)
    if not spans:
        return []
    # Group English wordpieces, including standalone space symbols. Chinese
    # character tokens are already reviewable units.
    words = []
    start_new = True
    for token, (a, b) in zip(ids, spans, strict=True):
        piece = "□" if token == 1 else pieces[token]
        boundary = piece.startswith("▁")
        piece = piece.replace("▁", "").strip()
        if not piece:
            start_new = True
            continue
        if english:
            piece = piece.lower()
        if english and not start_new and not boundary:
            words[-1][0] += piece
            words[-1][2] = b
        else:
            words.append([piece, a, b])
        start_new = False
    labels = [w[0] for w in words]
    if (" " if english else "").join(labels) != text:
        return []
    different = set()
    for candidate in alternatives:
        other = candidate.split() if english else list(candidate)
        for tag, a, b, _, _ in SequenceMatcher(None, labels, other, autojunk=False).get_opcodes():
            if tag in ("delete", "replace"):
                different.update(range(a, b))
    return [(word, (a + b) / (2 * len(logp)), i in different) for i, (word, a, b) in enumerate(words)]
