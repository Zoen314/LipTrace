"""CTC prefix scores for attention beam search, computed in log space."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def _delay(x, initial=-np.inf):
    pad = np.full((*x.shape[:-1], 1), initial, np.float64)
    return np.concatenate((pad, x[..., :-1]), axis=-1)


@dataclass
class Prefix:
    # For each beam and frame, probability of matching the prefix *exactly*,
    # ending with a blank or the last symbol. The empty prefix starts in blank.
    blank: np.ndarray
    symbol: np.ndarray
    last: np.ndarray

    @classmethod
    def start(cls, logp: np.ndarray):
        b = np.cumsum(logp[:, 0], dtype=np.float64)[None, :]
        return cls(b, np.full_like(b, -np.inf), np.array([-1]))

    def complete(self):
        return np.logaddexp(self.blank[:, -1], self.symbol[:, -1])

    def _before(self, ids):
        # To append a repeated label, at least one intervening blank is required.
        base = np.logaddexp(self.blank, self.symbol)
        prev = np.where(
            (ids == self.last[:, None])[:, :, None],
            self.blank[:, None, :],
            base[:, None, :],
        )
        return _delay(prev, 0.0 if self.last[0] == -1 else -np.inf)

    def score(self, logp, candidates):
        # Sum over mutually exclusive first-arrival times of the new prefix.
        return np.logaddexp.reduce(self._before(candidates) + logp.T[candidates], axis=-1)

    def advance(self, logp, parents, ids):
        parent = Prefix(self.blank[parents], self.symbol[parents], self.last[parents])
        prior = parent._before(ids[:, None])[:, 0, :]
        # Unroll the usual forward recurrence via cumulative log-sums; this
        # avoids a Python loop over T for every token emitted by the decoder.
        cs = np.cumsum(logp.T[ids], axis=1, dtype=np.float64)
        symbol = cs + np.logaddexp.accumulate(prior - _delay(cs, 0.0), axis=1)
        cb = np.cumsum(logp[:, 0], dtype=np.float64)[None, :]
        blank = cb + np.logaddexp.accumulate(_delay(symbol) - _delay(cb, 0.0), axis=1)
        return Prefix(blank, symbol, ids)
