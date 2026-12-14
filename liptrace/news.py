"""Newsreader mode. CMLR visual CTC with a local, bounded character prior."""

import json
from functools import lru_cache

import numpy as np
import onnxruntime as ort
import torch

from .alignment import review_cues, visual_support
from .assets import asset
from .ctc import Prefix
from .network import Reading
from .prior import CharPrior


class NewsModel:
    def __init__(self):
        ort.disable_telemetry_events()
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 5
        opts.inter_op_num_threads = 1
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        asset("cmlr_encoder_ctc.onnx.data")
        self.session = ort.InferenceSession(
            str(asset("cmlr_encoder_ctc.onnx")), opts, providers=["CPUExecutionProvider"]
        )
        self.pieces = json.loads(asset("zh.json").read_text("utf-8"))

    def text(self, seq):
        return "".join(self.pieces[n] if n != 1 else "□" for n in seq if 0 < n < len(self.pieces) - 1)

    def scores(self, frames):
        x = (frames.astype(np.float32) / 255.0 - 0.421) / 0.165
        out = self.session.run(["output"], {"input": x[None, None]})[0]
        return out[0].astype(np.float64)

    @torch.inference_mode()
    def predict(self, frames, check=lambda: None, *, evidence=False):
        logp = self.scores(frames)
        ids = np.argmax(logp, axis=-1)
        greedy = self.text(ids[np.r_[True, ids[1:] != ids[:-1]]])
        if not np.isfinite(logp).all() or np.sum(-np.expm1(logp[:, 0])) < 0.65:
            return Reading("", [], greedy)
        ranked = self.search(logp, check)
        texts = list(dict.fromkeys(self.text(seq) for _, seq in ranked))
        if not texts or not texts[0]:
            return Reading("", [], greedy)
        alternatives = [s for s in texts[1:] if s][:2]
        cues = review_cues(logp, ranked[0][1], self.pieces, texts[0], alternatives)
        support = None
        if evidence:
            support = visual_support(logp, ranked[0][1], self.pieces, texts[0], ranked, self.text)
        return Reading(texts[0], alternatives, greedy, cues, evidence=support)

    def search(self, logp, check, weight=0.43, beam=10):
        state = Prefix.start(logp)
        sequences, done = [()], []
        prior = CharPrior(self.pieces)
        totals = np.zeros(1)
        # Only characters with visual support can advance a prefix. Discard
        # blank and eos in this shortlist; termination has its own CTC score.
        choices = np.unique(np.argpartition(-logp[:, 1:-1], 12, axis=1)[:, :12]) + 1
        ids = torch.tensor([0])
        for step in range(min(76, len(logp) // 2 + 4)):
            check()
            ends = state.complete() + totals
            done.extend(
                (float(score), seq)
                for score, seq in zip(ends, sequences, strict=True)
                if np.isfinite(score)
            )
            allowed = np.broadcast_to(choices, (len(sequences), len(choices)))
            visual = state.score(logp, allowed)
            char = prior.score(ids, step)[:, choices]
            bonus = totals[:, None] + weight * char
            combined = visual + bonus
            combined[visual < visual.max(axis=1, keepdims=True) - 6] = -np.inf
            best = np.argsort(-combined, axis=None, kind="stable")[:beam]
            best = best[np.isfinite(combined.ravel()[best])]
            if not best.size or (
                len(done) >= 3 and np.max(combined) < sorted(done, reverse=True)[2][0] - 3
            ):
                break
            parents, col = np.unravel_index(best, combined.shape)
            tokens = choices[col]
            sequences = [sequences[i] + (int(c),) for i, c in zip(parents, tokens, strict=True)]
            state = state.advance(logp, parents, tokens)
            totals = bonus[parents, col]
            prior.reorder(parents)
            ids = torch.as_tensor(tokens)
        return sorted(done, reverse=True)[:10]


@lru_cache(maxsize=1)
def news_model():
    torch.set_num_threads(5)
    return NewsModel()
