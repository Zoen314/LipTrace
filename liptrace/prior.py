"""Optional character scores, restricted to the visual model's own candidates."""

from functools import lru_cache

import torch
import torch.nn.functional as F

from .assets import asset


@lru_cache(maxsize=1)
def weights():
    values = torch.load(asset("prior.bin"), weights_only=True, map_location="cpu", mmap=True)
    # BERT's vocabulary contains Unicode line separators as individual tokens.
    # Split only on physical LF, keeping the token numbers of those entries.
    lines = asset("prior_vocab.txt").read_text("utf-8").rstrip("\n").split("\n")
    if len(lines) != len(values["transformer.wte.weight"]):
        raise ValueError("字表与模型大小不一致")
    return values, {piece: i for i, piece in enumerate(lines)}


class CharPrior:
    """Incremental UER GPT-2 scoring only. No free-form text generation."""

    def __init__(self, pieces):
        self.w, vocab = weights()
        self.mapping = torch.tensor([vocab.get(token, 100) for token in pieces])
        self.cache = [None] * 12

    def reorder(self, parents):
        index = torch.as_tensor(parents, dtype=torch.long)
        self.cache = [tuple(v.index_select(0, index) for v in pair) for pair in self.cache]

    def score(self, ids, step):
        def norm(x, p):
            return F.layer_norm(x, (768,), self.w[p + ".weight"], self.w[p + ".bias"])

        def dense(x, p):
            return x @ self.w[p + ".weight"] + self.w[p + ".bias"]

        tokens = self.mapping[ids] if step else torch.full_like(ids, 101)
        x = self.w["transformer.wte.weight"][tokens, None] + self.w["transformer.wpe.weight"][step]
        for i in range(12):
            p = f"transformer.h.{i}."
            qkv = dense(norm(x, p + "ln_1"), p + "attn.c_attn")
            q, k, v = [t.unflatten(-1, (12, 64)).transpose(1, 2) for t in qkv.chunk(3, dim=-1)]
            if self.cache[i] is not None:
                k, v = (
                    torch.cat([before, after], dim=2)
                    for before, after in zip(self.cache[i], (k, v), strict=True)
                )
            self.cache[i] = (k, v)
            a = F.scaled_dot_product_attention(q, k, v).transpose(1, 2).flatten(2)
            x = x + dense(a, p + "attn.c_proj")
            y = F.gelu(dense(norm(x, p + "ln_2"), p + "mlp.c_fc"), approximate="tanh")
            x = x + dense(y, p + "mlp.c_proj")
        x = norm(x[:, 0], "transformer.ln_f")
        dist = F.linear(x, self.w["lm_head.weight"]).log_softmax(-1)
        scores = dist.index_select(1, self.mapping)
        scores[:, self.mapping == 100] = -12
        # A bounded bonus avoids letting a common phrase dominate lip evidence.
        return (scores + 4.8).clamp(-5.0, 4.0).numpy()
