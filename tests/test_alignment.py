import itertools

import numpy as np
import pytest

from liptrace.alignment import best_path, review_cues


@pytest.mark.parametrize("ids", [(1,), (2,), (1, 2), (1, 1), (2, 2, 1), (2, 1, 2), (1, 1, 1)])
def test_viterbi_path_matches_exhaustive_search(ids):
    matrix = np.random.default_rng(36).random((5, 3))
    matrix = np.log(matrix / matrix.sum(axis=1, keepdims=True))
    possible = []
    for path in itertools.product(range(3), repeat=5):
        if tuple(k for k, _ in itertools.groupby(path) if k) == ids:
            possible.append(sum(matrix[t, k] for t, k in enumerate(path)))
    spans = best_path(matrix, ids)
    recovered = np.zeros(5, dtype=int)
    for token, (a, b) in zip(ids, spans, strict=True):
        assert a < b
        recovered[a:b] = token
    assert tuple(k for k, _ in itertools.groupby(recovered) if k) == ids
    assert matrix[np.arange(5), recovered].sum() == pytest.approx(max(possible))


def test_infeasible_path_has_no_cues():
    assert best_path(np.zeros((2, 3)), (1, 1)) == []
    assert best_path(np.zeros((2, 3)), ()) == []


def test_chinese_alternatives_mark_differences():
    chars = ["", "□", "新", "春"]
    cues = review_cues(np.zeros((2, 4)), (2, 3), chars, "新春", ["青春", "新春天"])
    assert cues == [("新", 0.25, True), ("春", 0.75, False)]


def test_english_group_subwords_by_starts():
    vocab = ["", "□", "▁APP", "LE", "▁", "PIE"]
    cues = review_cues(np.zeros((4, 6)), (2, 3, 4, 5), vocab, "apple pie", ["apple jam"], True)
    assert cues == [("apple", 0.25, False), ("pie", 0.875, True)]
