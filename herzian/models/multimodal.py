"""The multimodal compatibility manager: a vision model gets the image encoder (mmproj) that belongs to it.

llama-server needs a vision model's projector passed with --mmproj; without it, every image request fails with
"image input is not supported ... you may need to provide the mmproj". Picking "the first mmproj in the folder" pairs
the wrong encoder as soon as a folder holds two models. Here a projector is:

- paired by evidence: the projector's output width (clip.vision.projection_dim) must equal the model's embedding
  width, and its name must share the model's base name (quantization tags and "mmproj" aside);
- found: beside the model, then in its parent folder;
- acquired: a model downloaded from Hugging Face whose repo ships an mmproj gets it downloaded (the smallest good
  precision: f16, then bf16, then q8_0);
- validated: once the server is up, a tiny generated image is sent and must be answered (smoke_test).
"""
from __future__ import annotations

import base64
import os
import re
import struct
import zlib

from Core.config import setting

MMPROJ_AUTOFETCH = setting("HERZIAN_MMPROJ_AUTOFETCH", True,
                           "Download a vision model's missing image encoder (mmproj) from its Hugging Face repo when it is loaded.")
MMPROJ_PREFER = setting("HERZIAN_MMPROJ_PREFER", "f16,bf16,q8_0,f32", "Projector precisions to download, best first.")
MMPROJ_MIN_SCORE = setting("HERZIAN_MMPROJ_MIN_SCORE", 0.34, "Least name match for a projector to be paired with a model when widths are unknown.")
SMOKE_TIMEOUT_S = setting("HERZIAN_MMPROJ_SMOKE_TIMEOUT_S", 120.0, "Seconds the vision smoke test may take (a CPU model is slow).")

_VISION_NAMES = re.compile(r"(?i)(?:^|[-_.\s])(?:vl|vision|llava|bakllava|moondream|minicpm-?v|pixtral|gemma-?3(?!n)|"
                           r"gemma-?4|qwen2(?:\.5)?-?vl|qwen3-?vl|qwen2-?audio|internvl|smolvlm|idefics|lfm2-?vl|mistral-small-3\.[12]|"
                           r"granite-vision|kimi-vl|glm-4\.\dv|phi-?4-?multimodal|ui-tars)(?:$|[-_.\s\d])")
_QUANT_TOKENS = re.compile(r"(?i)^(?:i?q\d(?:_[a-z0-9]+)*|bf16|f16|f32|fp16|mxfp4|gguf|mmproj|model|instruct|it|chat|"
                           r"ud|imatrix|k|m|s|l|xl|xs|xxs)$")


def _tokens(name: str) -> set[str]:
    stem = os.path.basename(name).rsplit(".", 1)[0].lower()
    return {t for t in re.split(r"[-_.\s]+", stem) if t and not _QUANT_TOKENS.match(t)}


def read_keys(path: str, prefixes: tuple[str, ...]) -> dict:
    """Header keys of a GGUF file that start with any of `prefixes` (strings, numbers, bools; arrays skipped)."""
    from ..instruments.gguf import ARRAY, STRING, _R
    out: dict = {}
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"GGUF":
                return {}
            r = _R(f)
            r.u32()
            r.u64()
            for _ in range(r.u64()):
                key, t = r.string(), r.u32()
                want = key.startswith(prefixes) and t != ARRAY
                v = r.value(t, want or t != STRING)
                if want and v is not None:
                    out[key] = v
    except (OSError, EOFError, ValueError, struct.error):
        pass
    return out


def model_width(path: str) -> int | None:
    meta = read_keys(path, ("general.architecture",))
    arch = meta.get("general.architecture")
    if not arch:
        return None
    w = read_keys(path, (f"{arch}.embedding_length",)).get(f"{arch}.embedding_length")
    return int(w) if isinstance(w, (int, float)) else None


def projector_width(path: str) -> int | None:
    meta = read_keys(path, ("clip.",))
    for k in ("clip.vision.projection_dim", "clip.audio.projection_dim"):
        if isinstance(meta.get(k), (int, float)):
            return int(meta[k])
    return None


def is_projector(path: str) -> bool:
    n = os.path.basename(path).lower()
    return n.endswith(".gguf") and ("mmproj" in n or read_keys(path, ("general.architecture",)).get("general.architecture") == "clip")


def score_pair(model: str, proj: str) -> tuple[float, list[str]]:
    """How sure we are that `proj` is `model`'s encoder (0 = never, 1 = certain), and why."""
    why = []
    mw, pw = model_width(model), projector_width(proj)
    if mw and pw:
        if mw != pw:
            return 0.0, [f"widths differ: model {mw}, projector {pw}"]
        why.append(f"widths match ({mw})")
    a, b = _tokens(model), _tokens(proj)
    name = len(a & b) / max(1, len(a | b))
    why.append(f"name match {name:.2f}")
    return (0.6 + 0.4 * name if (mw and pw) else name), why


def pair(model: str) -> str | None:
    """The projector that belongs to `model`: beside it, then in its parent folder; None when none fits."""
    if not model or not os.path.isfile(model):
        return None
    folders = [os.path.dirname(model), os.path.dirname(os.path.dirname(model))]
    best, best_s = None, 0.0
    for d in folders:
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for x in names:
            p = os.path.join(d, x)
            if p == model or not x.lower().endswith(".gguf") or "mmproj" not in x.lower() or not os.path.isfile(p):
                continue
            s, _ = score_pair(model, p)
            if s > best_s:
                best, best_s = p, s
        if best is not None and best_s >= float(MMPROJ_MIN_SCORE):
            return best
    # one projector beside one model is theirs, whatever its name, unless the widths say otherwise
    d = folders[0]
    try:
        projs = [os.path.join(d, x) for x in os.listdir(d) if "mmproj" in x.lower() and x.lower().endswith(".gguf")]
        models = [x for x in os.listdir(d) if x.lower().endswith(".gguf") and "mmproj" not in x.lower()]
    except OSError:
        return None
    if len(projs) == 1 and len({re.sub(r"-\d{5}-of-\d{5}", "", m) for m in models}) == 1:
        mw, pw = model_width(model), projector_width(projs[0])
        if not (mw and pw and mw != pw):
            return projs[0]
    return None


def looks_vision(model: str) -> bool:
    """A model whose name says it sees (Qwen2.5-VL, Gemma 3, LLaVA ...)."""
    return bool(_VISION_NAMES.search(os.path.basename(model)) or _VISION_NAMES.search(os.path.basename(os.path.dirname(model))))


def repo_of(model: str, models_dir: str) -> str | None:
    """owner/repo for a model the store downloaded (models/<owner>/<repo>/<file>)."""
    try:
        rel = os.path.relpath(os.path.abspath(model), os.path.abspath(models_dir))
    except ValueError:
        return None
    parts = rel.replace("\\", "/").split("/")
    if len(parts) >= 3 and not rel.startswith(".."):
        return f"{parts[0]}/{parts[1]}"
    return None


def choose_remote(files: list[dict], model: str = "") -> dict | None:
    """The projector to download from a repo's file list (store.files): matching the model's name, best precision."""
    projs = [f for f in files if f.get("mmproj") or "mmproj" in str(f.get("file", "")).lower()]
    if not projs:
        return None
    prefer = [p.strip().lower() for p in str(MMPROJ_PREFER).split(",") if p.strip()]
    toks = _tokens(model) if model else set()

    def rank(f):
        name = str(f.get("file", "")).lower()
        prec = next((i for i, p in enumerate(prefer) if re.search(rf"(?:^|[-_.]){re.escape(p)}(?:[-_.]|$)", name)), len(prefer))
        match = len(toks & _tokens(name)) if toks else 0
        return (-match, prec, f.get("sizeMb", 0))
    return sorted(projs, key=rank)[0]


def _png(w: int = 32, h: int = 32, rgb=(220, 30, 30)) -> bytes:
    """A small solid-colour PNG, written without Pillow."""
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def smoke_test(url: str, api_key: str = "", timeout: float | None = None) -> tuple[bool, str]:
    """Send a tiny red square to an OpenAI-compatible server: (True, its answer) when it took the image."""
    import httpx
    img = "data:image/png;base64," + base64.b64encode(_png()).decode()
    body = {"messages": [{"role": "user", "content": [{"type": "text", "text": "What colour is this square? One word."},
                                                      {"type": "image_url", "image_url": {"url": img}}]}],
            "max_tokens": 16, "temperature": 0.0, "stream": False}
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        r = httpx.post(url.rstrip("/") + "/v1/chat/completions", json=body, headers=headers,
                       timeout=float(SMOKE_TIMEOUT_S if timeout is None else timeout))
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"
    if r.status_code != 200:
        from .registry import error_text

        class _E(Exception):
            response = r
        return False, error_text(_E())
    try:
        said = (r.json()["choices"][0]["message"].get("content") or "").strip()
    except Exception:
        said = ""
    return bool(said), said or "empty answer"


def needs_projector(error: str) -> bool:
    """A server error that means: this model was started without its image encoder."""
    e = (error or "").lower()
    return "mmproj" in e or "image input is not supported" in e or "multimodal" in e and "not" in e


__all__ = ["pair", "score_pair", "looks_vision", "repo_of", "choose_remote", "smoke_test", "needs_projector",
           "is_projector", "model_width", "projector_width"]
