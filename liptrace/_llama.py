"""Minimal Windows x64 binding for the *pinned* llama.cpp b12977 C ABI.

Run only in the isolated correction child. The parent verifies the model and
runtime binaries before starting us. No listening socket, API or prompt files.
See upstream include/llama.h and examples/simple/simple.cpp, MIT license.
"""

from __future__ import annotations

import ctypes as c
import json
import os
import sys
from pathlib import Path

P, I32, U, F, B, S, Z = c.c_void_p, c.c_int32, c.c_uint32, c.c_float, c.c_bool, c.c_char_p, c.c_size_t
N_CTX, N_BATCH = 2048, 1536


def fields(kind, names):
    return [(name, kind) for name in names.split()]


# Keep the complete by-value layouts in sync with the verified release.
class ModelParams(c.Structure):
    _fields_ = [
        *fields(P, "devices tensor_buft_overrides"),
        *fields(I32, "n_gpu_layers split_mode load_mode lazy_mode main_gpu"),
        *fields(P, "tensor_split progress_callback progress_callback_user_data kv_overrides"),
        *fields(B, "vocab_only check_tensors use_extra_bufts no_host no_alloc load_mtp"),
    ]


class ContextParams(c.Structure):
    _fields_ = [
        *fields(U, "n_ctx n_batch n_ubatch n_seq_max n_rs_seq n_outputs_max n_outputs_max_per_seq"),
        *fields(I32, "n_threads n_threads_batch ctx_type rope_scaling_type pooling_type"),
        *fields(I32, "attention_type flash_attn_type"),
        *fields(F, "rope_freq_base rope_freq_scale yarn_ext_factor yarn_attn_factor"),
        *fields(F, "yarn_beta_fast yarn_beta_slow"),
        ("yarn_orig_ctx", U),
        *fields(P, "cb_eval cb_eval_user_data"),
        *fields(I32, "type_k type_v"),
        ("moe_cache_size", Z),
        ("moe_cache_cpu_share", F),
        *fields(P, "abort_callback abort_callback_data"),
        *fields(B, "embeddings offload_kqv no_perf op_offload swa_full kv_unified"),
        ("samplers", P),
        ("n_samplers", Z),
        ("ctx_other", P),
    ]


def bind(dll, name, restype, *args):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = restype, args
    return fn


def device(root, allow_gpu, size):
    ggml = c.CDLL(str(root / "ggml.dll"))
    bind(ggml, "ggml_backend_load_all_from_path", None, S)(bytes(root / "cpu"))
    by_type = bind(ggml, "ggml_backend_dev_by_type", P, I32)
    if not by_type(0):
        raise RuntimeError("No compatible CPU backend")
    if allow_gpu:
        bind(ggml, "ggml_backend_load", P, S)(bytes(root / "ggml-vulkan.dll"))
        gpu = by_type(1)  # Discrete GPU only. Stay on CPU with integrated graphics.
        if gpu:
            free, total = Z(), Z()
            base = c.CDLL(str(root / "ggml-base.dll"))
            bind(base, "ggml_backend_dev_memory", None, P, P, P)(gpu, c.byref(free), c.byref(total))
            if free.value >= size + 640 * 1024**2:
                return gpu
    return None


def required(ptr):
    if not ptr:
        raise RuntimeError("Native model initialization failed")
    return ptr


class Decoder:
    def __init__(self, root, model_path, allow_gpu):
        self.lib = dll = c.CDLL(str(root / "llama.dll"))
        gpu = device(root, allow_gpu, model_path.stat().st_size)
        self.mode = "vulkan" if gpu else "cpu"
        self.devices = (P * 2)(gpu, None)
        bind(dll, "llama_backend_init", None)()
        pm = bind(dll, "llama_model_default_params", ModelParams)()
        pm.devices = c.cast(self.devices, P)
        pm.n_gpu_layers = -1 if gpu else 0
        load = bind(dll, "llama_model_load_from_file", P, S, ModelParams)
        self.model = required(load(bytes(model_path), pm))
        self.vocab = required(bind(dll, "llama_model_get_vocab", P, P)(self.model))
        pc = bind(dll, "llama_context_default_params", ContextParams)()
        pc.n_ctx, pc.n_batch, pc.n_ubatch = N_CTX, N_BATCH, 256
        pc.n_threads = pc.n_threads_batch = min(6, max(1, (os.cpu_count() or 4) // 2))
        self.ctx = required(bind(dll, "llama_init_from_model", P, P, ContextParams)(self.model, pc))
        self.memory = required(bind(dll, "llama_get_memory", P, P)(self.ctx))
        self.batch = required(bind(dll, "llama_batch_ext_init", P, P)(self.ctx))
        self.sampler = required(bind(dll, "llama_sampler_init_greedy", P)())
        self.tokenize = bind(dll, "llama_tokenize", I32, P, S, I32, P, I32, B, B)
        self.piece = bind(dll, "llama_token_to_piece", I32, P, I32, P, I32, I32, B)
        self.clear = bind(dll, "llama_memory_clear", None, P, B)
        self.reset = bind(dll, "llama_batch_ext_clear", None, P)
        self.add = bind(dll, "llama_batch_ext_add_token", I32, P, I32, I32)
        self.pos = bind(dll, "llama_batch_ext_set_pos", B, P, I32, P)
        self.output = bind(dll, "llama_batch_ext_set_output_logits", B, P, I32, B)
        self.process = bind(dll, "llama_process", I32, P, I32, P)
        self.sample = bind(dll, "llama_sampler_sample", I32, P, P, I32)
        self.eog = bind(dll, "llama_vocab_is_eog", B, P, I32)
        self.logits = bind(dll, "llama_get_logits_ith", c.POINTER(F), P, I32)
        self.labels = []
        tokens = (I32 * 4)()
        for label in (b"A", b"B"):
            if self.tokenize(self.vocab, label, 1, tokens, 4, False, False) != 1:
                raise RuntimeError("Incompatible vocabulary")
            self.labels.append(tokens[0])

    def complete(self, prompt, max_tokens, compare=False):
        source = prompt.encode("utf8")
        tokens = (I32 * N_BATCH)()
        n = self.tokenize(self.vocab, source, len(source), tokens, N_BATCH, True, True)
        if not 0 < n <= N_BATCH or not 0 < max_tokens <= N_CTX - n:
            return None
        # Each segment has its own context. No implicit history from another line.
        self.clear(self.memory, True)
        buf = c.create_string_buffer(1024)
        result, offset = bytearray(), 0
        for _ in range(max_tokens):
            self.reset(self.batch)
            for idx in range(n):
                index = self.add(self.batch, 0, tokens[idx])
                if index < 0 or not self.pos(self.batch, index, c.byref(I32(offset + idx))):
                    raise RuntimeError("Invalid batch")
            if not self.output(self.batch, n - 1, True) or self.process(self.ctx, 1, self.batch):
                raise RuntimeError("Decode failed")
            if compare:
                scores = required(self.logits(self.ctx, -1))
                return scores[self.labels[0]] - scores[self.labels[1]]
            token = self.sample(self.sampler, self.ctx, -1)
            if self.eog(self.vocab, token):
                return result.decode("utf8", errors="replace").strip()
            size = self.piece(self.vocab, token, buf, len(buf), 0, False)
            if size <= 0:
                return None
            result.extend(buf.raw[:size])
            offset += n
            n, tokens[0] = 1, token
        return None  # Never apply an unfinished response.

    def close(self):
        bind(self.lib, "llama_sampler_free", None, P)(self.sampler)
        bind(self.lib, "llama_batch_ext_free", None, P)(self.batch)
        bind(self.lib, "llama_free", None, P)(self.ctx)
        bind(self.lib, "llama_model_free", None, P)(self.model)
        bind(self.lib, "llama_backend_free", None)()


def emit(value):
    sys.stdout.buffer.write(json.dumps(value, ensure_ascii=True).encode("ascii") + b"\n")
    sys.stdout.buffer.flush()


def main():
    root, model = map(Path, sys.argv[1:3])
    c.windll.kernel32.SetErrorMode(0x8003)
    with os.add_dll_directory(str(root)):
        engine = Decoder(root, model, sys.argv[3] == "auto")
        try:
            emit({"backend": engine.mode})
            for line in sys.stdin.buffer:
                req = json.loads(line)
                answer = engine.complete(req["prompt"], req["max_tokens"], req.get("compare", False))
                emit({"answer": answer})
        finally:
            engine.close()


if __name__ == "__main__":
    main()
