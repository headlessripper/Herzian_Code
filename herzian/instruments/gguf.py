"""Read what a GGUF model file says about itself (architecture, size label, layers, trained context, attention
shape), so the model runner can show a model card and estimate the memory a run needs before loading it.

Only the header is read; the tokenizer arrays are skipped without being decoded."""
from __future__ import annotations

import os
import re
import struct

# value types (gguf spec)
_FIXED = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
_FMT = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
STRING, ARRAY = 8, 9
WANT = ("general.architecture", "general.name", "general.size_label", "general.file_type", "general.basename")
SUFFIX = ("context_length", "block_count", "embedding_length", "attention.head_count", "attention.head_count_kv",
          "attention.key_length", "attention.value_length", "expert_count")
QUANT = re.compile(r"(?i)(?:^|[-_.])((?:I?Q\d(?:_[A-Z0-9]+)*)|BF16|F16|F32|MXFP4)(?=[-_.]|$)")
FILE_TYPES = {0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 7: "Q8_0", 8: "Q5_0", 9: "Q5_1", 10: "Q2_K", 11: "Q3_K_S",
              12: "Q3_K_M", 13: "Q3_K_L", 14: "Q4_K_S", 15: "Q4_K_M", 16: "Q5_K_S", 17: "Q5_K_M", 18: "Q6_K",
              19: "IQ2_XXS", 20: "IQ2_XS", 21: "Q2_K_S", 22: "IQ3_XS", 23: "IQ3_XXS", 24: "IQ1_S", 25: "IQ4_NL",
              26: "IQ3_S", 27: "IQ3_M", 28: "IQ2_S", 29: "IQ2_M", 30: "IQ4_XS", 31: "IQ1_M", 32: "BF16"}
CACHE_BYTES = {"f32": 4.0, "f16": 2.0, "bf16": 2.0, "q8_0": 1.0625, "q5_0": 0.6875, "q5_1": 0.75,
               "q4_0": 0.5625, "q4_1": 0.625, "iq4_nl": 0.5625}


class _R:
    def __init__(self, f):
        self.f = f

    def take(self, n: int) -> bytes:
        b = self.f.read(n)
        if len(b) != n:
            raise EOFError
        return b

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def u64(self) -> int:
        return struct.unpack("<Q", self.take(8))[0]

    def string(self) -> str:
        return self.take(self.u64()).decode("utf-8", "replace")

    def value(self, t: int, keep: bool):
        if t in _FIXED:
            return struct.unpack(_FMT[t], self.take(_FIXED[t]))[0]
        if t == STRING:
            if keep:
                return self.string()
            self.f.seek(self.u64(), os.SEEK_CUR)
            return None
        if t == ARRAY:
            et, n = self.u32(), self.u64()
            if et in _FIXED:
                self.f.seek(_FIXED[et] * n, os.SEEK_CUR)
            else:
                for _ in range(n):
                    self.value(et, False)
            return None
        raise ValueError(f"unknown gguf value type {t}")


MAX_EXTRA_CHARS = 200_000          # longest extra string kept (an embedded chat template)


def read(path: str, keep: tuple[str, ...] = ()) -> dict:
    """The header keys the runner uses ({} when the file is not GGUF). `keep` adds string keys to read in full,
    such as "tokenizer.chat_template"."""
    out: dict = {}
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"GGUF":
                return {}
            r = _R(f)
            r.u32()                      # version
            r.u64()                      # tensor count
            arch = None
            for _ in range(r.u64()):
                key, t = r.string(), r.u32()
                extra = key in keep
                want = key in WANT or extra or (arch is not None and key.startswith(arch + ".")) or t != STRING
                v = r.value(t, want)
                if extra and isinstance(v, str):
                    out[key] = v[:MAX_EXTRA_CHARS]
                    continue
                if key == "general.architecture":
                    arch = v
                if v is not None and (key in WANT or (arch and key[len(arch) + 1:] in SUFFIX and key.startswith(arch + "."))):
                    out[key if key in WANT else key[len(arch) + 1:]] = v
    except (OSError, EOFError, ValueError, struct.error):
        pass
    return out


def quant(name: str, meta: dict) -> str:
    m = QUANT.search(os.path.basename(name).rsplit(".", 1)[0])
    return m.group(1).upper() if m else FILE_TYPES.get(meta.get("general.file_type", -1), "")


def kv_mb(meta: dict, context: int, cache_k: str = "f16", cache_v: str = "f16") -> int:
    """Memory the KV cache takes at `context` tokens (an upper bound for hybrid models)."""
    layers, embd = meta.get("block_count"), meta.get("embedding_length")
    heads = meta.get("attention.head_count") or 0
    if not layers or not embd or not heads:
        return 0
    kv_heads = meta.get("attention.head_count_kv") or heads
    k_len = meta.get("attention.key_length") or embd // heads
    v_len = meta.get("attention.value_length") or embd // heads
    per_tok = kv_heads * (k_len * CACHE_BYTES.get(cache_k, 2.0) + v_len * CACHE_BYTES.get(cache_v, 2.0))
    return int(layers * per_tok * context / 2**20)
