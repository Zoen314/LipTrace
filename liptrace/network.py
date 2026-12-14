"""Inference-only visual Conformer for CNVSRC 2025 / Auto-AVSR.

Both checkpoints have a 3-D stem, a framewise ResNet-18, 12 relative
Conformer blocks, 6 Transformer decoder blocks and a CTC projection.
No trainer, language service, audio input or model-hub client is needed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
import torch
import torch.nn.functional as F

from .alignment import review_cues, visual_support
from .assets import UserError, asset, vocabulary
from .choices import compare
from .ctc import Prefix
from .prior import CharPrior

WIDTH, HEADS = 768, 12
DIM = WIDTH // HEADS


def positions(indices):
    scale = torch.exp(torch.arange(0, WIDTH, 2, dtype=torch.float32) * (-math.log(10000.0) / WIDTH))
    phase = indices.float()[:, None] * scale
    return torch.stack([phase.sin(), phase.cos()], dim=-1).flatten(1).unsqueeze(0)


def _heads(x):
    return x.unflatten(-1, (HEADS, DIM)).transpose(1, 2)


def _combine(x):
    return x.transpose(1, 2).flatten(2)


@dataclass
class Reading:
    text: str
    alternatives: list[str]
    ctc_text: str
    cues: list[tuple[str, float, bool]] = field(default_factory=list, repr=False)
    comparison: dict | None = None
    evidence: tuple[list[str], list[str]] | None = field(default=None, repr=False)


class Weights:
    def __init__(self, values):
        self.w = values

    def linear(self, x, key):
        return F.linear(x, self.w[key + ".weight"], self.w.get(key + ".bias"))

    def norm(self, x, key):
        return F.layer_norm(x, (WIDTH,), self.w[key + ".weight"], self.w[key + ".bias"], eps=1e-12)

    def bn(self, x, key):
        return F.batch_norm(
            x,
            self.w[key + ".running_mean"],
            self.w[key + ".running_var"],
            self.w[key + ".weight"],
            self.w[key + ".bias"],
            training=False,
        )

    def feed_forward(self, x, key):
        return self.linear(F.relu(self.linear(x, key + ".w_1")), key + ".w_2")

    def project(self, x, key):
        return _heads(self.linear(x, key))


class Encoder(Weights):
    def features(self, video):
        # video [T,88,88]. The spatial trunk treats each time step separately.
        p = "encoder.frontend."
        x = F.conv3d(
            video[None, None], self.w[p + "frontend3D.0.weight"], stride=(1, 2, 2), padding=(2, 3, 3)
        )
        x = F.silu(self.bn(x, p + "frontend3D.1"))
        x = F.max_pool3d(x, (1, 3, 3), (1, 2, 2), (0, 1, 1))
        x = x[0].transpose(0, 1).contiguous(memory_format=torch.channels_last)
        for stage in range(1, 5):
            for block in range(2):
                k = f"{p}trunk.layer{stage}.{block}."
                down = stage > 1 and block == 0
                residual = x
                if down:
                    residual = F.conv2d(x, self.w[k + "downsample.0.weight"], stride=2)
                    residual = self.bn(residual, k + "downsample.1")
                x = F.conv2d(x, self.w[k + "conv1.weight"], stride=2 if down else 1, padding=1)
                x = F.silu(self.bn(x, k + "bn1"))
                x = F.conv2d(x, self.w[k + "conv2.weight"], padding=1)
                x = F.silu(self.bn(x, k + "bn2") + residual)
        return x.mean((2, 3))[None]

    def attention(self, x, rel, key):
        q, k, v = [self.project(x, key + ".linear_" + c) for c in "qkv"]
        position = self.project(rel, key + ".linear_pos")
        u = self.w[key + ".pos_bias_u"][None, :, None]
        b = self.w[key + ".pos_bias_v"][None, :, None]
        content = (q + u) @ k.transpose(-1, -2)
        offset = (q + b) @ position.transpose(-1, -2)
        # Relative position i-j corresponds to column T-1+j-i.
        t = x.shape[1]
        shifted = F.pad(offset, (1, 0)).flatten(-2)[..., t:].reshape_as(offset)[..., :t]
        prob = ((content + shifted) / math.sqrt(DIM)).softmax(-1)
        return self.linear(_combine(prob @ v), key + ".linear_out")

    def temporal(self, x, key):
        def conv(x, name, **kwargs):
            k = key + "." + name
            return F.conv1d(x, self.w[k + ".weight"], self.w[k + ".bias"], **kwargs)

        x = F.glu(conv(x.transpose(1, 2), "pointwise_cov1"), dim=1)
        x = conv(x, "depthwise_conv", groups=WIDTH, padding=15)
        return conv(F.silu(self.bn(x, key + ".norm")), "pointwise_cov2").transpose(1, 2)

    def __call__(self, video):
        t = video.shape[0]
        x = self.linear(self.features(video), "encoder.embed.0") * math.sqrt(WIDTH)
        rel = positions(torch.arange(t - 1, -t, -1))
        for i in range(12):
            p = f"encoder.encoders.{i}."
            x = x + 0.5 * self.feed_forward(
                self.norm(x, p + "norm_ff_macaron"), p + "feed_forward_macaron"
            )
            x = x + self.attention(self.norm(x, p + "norm_mha"), rel, p + "self_attn")
            x = x + self.temporal(self.norm(x, p + "norm_conv"), p + "conv_module")
            x = x + 0.5 * self.feed_forward(self.norm(x, p + "norm_ff"), p + "feed_forward")
            x = self.norm(x, p + "norm_final")
        return self.norm(x, "encoder.after_norm")


class Decoder(Weights):
    """Incremental self-attention. Cross-attention keys are shared by all beams."""

    def __init__(self, values, memory):
        super().__init__(values)
        self.cache = [None] * 6
        self.memory = []
        self.pos = positions(torch.arange(256))
        for i in range(6):
            prefix = f"decoder.decoders.{i}.src_attn.linear_"
            self.memory.append(tuple(self.project(memory, prefix + c) for c in "kv"))

    def reorder(self, parents):
        indices = torch.as_tensor(parents, dtype=torch.long)
        self.cache = [tuple(v.index_select(0, indices) for v in pair) for pair in self.cache]

    def step(self, ids, step):
        x = self.w["decoder.embed.0.weight"].index_select(0, ids)[:, None] * math.sqrt(WIDTH)
        x = x + self.pos[:, step : step + 1]
        for i in range(6):
            layer = f"decoder.decoders.{i}."
            for name, norm in (("self_attn", "norm1"), ("src_attn", "norm2")):
                key = layer + name + ".linear_"
                y = self.norm(x, layer + norm)
                q = self.project(y, key + "q")
                if name == "self_attn":
                    pair = tuple(self.project(y, key + c) for c in "kv")
                    if self.cache[i] is not None:
                        pair = tuple(
                            torch.cat((old, new), dim=2)
                            for old, new in zip(self.cache[i], pair, strict=True)
                        )
                    self.cache[i] = pair
                else:
                    pair = self.memory[i]
                att = F.scaled_dot_product_attention(q, *pair)
                x = x + self.linear(_combine(att), key + "out")
            x = x + self.feed_forward(self.norm(x, layer + "norm3"), layer + "feed_forward")
        y = self.linear(self.norm(x[:, -1], "decoder.after_norm"), "decoder.output_layer")
        return y.log_softmax(-1)


def reverse_scores(values, memory, sequences, eos):
    """Score existing candidates right-to-left with the Mandarin reverse head."""
    w = Weights(values)
    size = max(map(len, sequences)) + 1
    batch = torch.full((len(sequences), size + 1), eos, dtype=torch.long)
    lengths = torch.tensor([len(s) + 1 for s in sequences])
    for i, seq in enumerate(sequences):
        if seq:
            batch[i, 1 : len(seq) + 1] = torch.tensor(seq[::-1])
    x = values["r_decoder.embed.0.weight"][batch[:, :-1]] * math.sqrt(WIDTH)
    x = x + positions(torch.arange(size))
    for layer in range(3):
        p = f"r_decoder.decoders.{layer}."
        for name, num in (("self_attn", "1"), ("src_attn", "2")):
            key = p + name + ".linear_"
            y = w.norm(x, p + "norm" + num)
            context = y if num == "1" else memory
            q = w.project(y, key + "q")
            k, v = [w.project(context, key + c) for c in "kv"]
            att = F.scaled_dot_product_attention(q, k, v, is_causal=num == "1")
            x = x + w.linear(_combine(att), key + "out")
        x = x + w.feed_forward(w.norm(x, p + "norm3"), p + "feed_forward")
    pred = w.linear(w.norm(x, "r_decoder.after_norm"), "r_decoder.output_layer")
    token_scores = pred.log_softmax(-1).gather(2, batch[:, 1:, None]).squeeze(2)
    return (token_scores * (torch.arange(size)[None] < lengths[:, None])).sum(-1).numpy()


class VisualModel(Weights):
    def __init__(self, lang):
        self.lang = lang
        self.pieces = vocabulary(lang)
        path = asset("cnv25.pth" if lang == "zh" else "en.pth")
        # Only the hash-pinned local state dictionary is accepted.
        state = torch.load(path, map_location="cpu", weights_only=True, mmap=True)
        if len(self.pieces) != state["ctc.ctc_lo.weight"].shape[0]:
            raise UserError("模型和字表不匹配，请运行安装或修复。")
        super().__init__(state)
        self.encoder = Encoder(state)

    def text(self, ids):
        raw = "".join(self.pieces[i] if i != 1 else "□" for i in ids if 0 < i < len(self.pieces) - 1)
        raw = " ".join(raw.replace("▁", " ").split())
        return raw if self.lang == "zh" else raw.lower()

    @torch.inference_mode()
    def predict(self, frames, beam=None, check=lambda: None, choices=None, *, evidence=False):
        if beam is None:
            beam = 15 if self.lang == "zh" else 10
        video = torch.from_numpy(np.ascontiguousarray(frames)).float().div_(255).sub_(0.421).div_(0.165)
        memory = self.encoder(video)
        logits = self.linear(memory[0], "ctc.ctc_lo").log_softmax(-1)
        raw = torch.unique_consecutive(logits.argmax(-1)).tolist()
        ctc_text = self.text(raw)
        if not torch.isfinite(logits).all():
            raise UserError("模型输出异常，请换一个片段重试。")
        ctc = logits.numpy().astype(np.float64)
        # Very little visual speech evidence. A decoder alone can invent a
        # plausible utterance for a silent or out-of-domain source.
        if np.sum(-np.expm1(ctc[:, 0])) < 0.55:
            return Reading("", [], ctc_text)
        check()
        hypotheses = self.search(memory, ctc, beam, check)
        texts = list(dict.fromkeys(self.text(tokens) for _, tokens in hypotheses))
        if not texts or not texts[0]:
            return Reading("", [], ctc_text)
        alternatives = [v for v in texts[1:] if v][:2]
        cues = review_cues(ctc, hypotheses[0][1], self.pieces, texts[0], alternatives, self.lang == "en")
        comparison = None
        if choices and self.lang == "zh":
            comparison = compare(ctc, hypotheses[0][1], choices)
        support = None
        if evidence:
            support = visual_support(
                ctc, hypotheses[0][1], self.pieces, texts[0], hypotheses, self.text, self.lang == "en"
            )
        return Reading(texts[0], alternatives, ctc_text, cues, comparison, support)

    def search(self, memory, ctc, beam, check, lm_weight=0.27, reverse_weight=0.0):
        eos = len(self.pieces) - 1
        decoder = Decoder(self.w, memory)
        prior = CharPrior(self.pieces) if self.lang == "zh" and lm_weight else None
        priors = np.zeros(1, dtype=np.float64)
        state = Prefix.start(ctc)
        current, scores, done = [()], np.zeros(1, np.float64), []
        ids = torch.tensor([eos])
        limit = min(len(ctc), 150, int(len(ctc) * 0.48) + 7)
        for step in range(limit + 1):
            check()
            logp = decoder.step(ids, step)
            forward = scores + logp[:, eos].numpy()
            ends = 0.7 * forward + 0.3 * state.complete() + priors
            done.extend(
                (float(s), seq, float(f))
                for s, seq, f in zip(ends, current, forward, strict=True)
                if np.isfinite(s)
            )
            if step == limit:
                break
            logp[:, 0] = logp[:, eos] = -torch.inf
            values, candidates = logp.topk(max(beam * 2, 12), dim=-1)
            candidates = candidates.numpy()
            att = scores[:, None] + values.numpy()
            extra = np.zeros_like(att)
            if prior:
                extra = priors[:, None] + lm_weight * np.take_along_axis(
                    prior.score(ids, step), candidates, axis=1
                )
            combined = 0.7 * att + 0.3 * state.score(ctc, candidates) + extra
            top = np.argsort(-combined, axis=None, kind="stable")[:beam]
            top = top[np.isfinite(combined.ravel()[top])]
            if not top.size:
                break
            # Keep extra headroom when the bounded prior can raise a score.
            if len(done) >= 4 and sorted(done, reverse=True)[3][0] >= combined.ravel()[top[0]] + (
                3 if prior else 0
            ):
                break
            parents, pos = np.unravel_index(top, combined.shape)
            tokens = candidates[parents, pos]
            current = [current[j] + (int(c),) for j, c in zip(parents, tokens, strict=True)]
            scores = att[parents, pos]
            priors = extra[parents, pos]
            state = state.advance(ctc, parents, tokens)
            decoder.reorder(parents)
            if prior:
                prior.reorder(parents)
            ids = torch.as_tensor(tokens)
        done = sorted(done, reverse=True)[:16]
        if self.lang == "zh" and done and reverse_weight:
            check()
            rev = reverse_scores(self.w, memory, [row[1] for row in done], eos)
            return sorted(
                (
                    (s + 0.7 * reverse_weight * (r - f), seq)
                    for (s, seq, f), r in zip(done, rev, strict=True)
                ),
                reverse=True,
            )
        return [(s, seq) for s, seq, _ in done]


@lru_cache(maxsize=2)
def model(lang: str):
    torch.set_num_threads(5)
    return VisualModel(lang)
