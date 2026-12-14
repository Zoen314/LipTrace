"""Independent exhaustive check of the prefix recursion on a small CTC lattice."""

import itertools

import numpy as np

from liptrace.ctc import Prefix


def test_prefix_and_completion_against_path_enumeration():
    probs = np.asarray(
        [[0.2, 0.5, 0.3], [0.6, 0.1, 0.3], [0.3, 0.55, 0.15], [0.5, 0.18, 0.32]], dtype=np.float64
    )
    frames, classes = probs.shape
    logp = np.log(probs)
    totals = {}
    for path in itertools.product(range(classes), repeat=frames):
        collapsed = tuple(sym for sym, _ in itertools.groupby(path) if sym)
        p = probs[np.arange(frames), path].prod()
        totals[collapsed] = totals.get(collapsed, 0.0) + p
    prefixes = [()]
    state = Prefix.start(logp)
    for length in range(frames + 1):
        np.testing.assert_allclose(
            np.exp(state.complete()), [totals.get(p, 0.0) for p in prefixes], atol=1e-12
        )
        if length == frames:
            break
        proposed = np.tile(np.arange(1, classes), (len(prefixes), 1))
        expanded = [p + (int(c),) for p, row in zip(prefixes, proposed, strict=True) for c in row]
        actual = np.exp(state.score(logp, proposed)).ravel()
        expected = [sum(v for t, v in totals.items() if t[: len(p)] == p) for p in expanded]
        np.testing.assert_allclose(actual, expected, atol=1e-12)
        parents = np.repeat(np.arange(len(prefixes)), classes - 1)
        state = state.advance(logp, parents, proposed.ravel())
        prefixes = expanded
