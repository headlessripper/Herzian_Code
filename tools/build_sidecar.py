"""Freeze the backend (Alpha's mind, organs, harness and sidecar server) into the zip each release carries.

    .venv/Scripts/python -m tools.build_sidecar            # build, then pack the release zip
    .venv/Scripts/python -m tools.build_sidecar --zip-only # pack the last build again

Output: desktop/src-tauri/sidecar/AlphaVectis/ (AlphaVectis.exe + _internal/), branded like Herzian Code (its icon, and
Windows version info naming it AlphaVectis, the mind and harness of Herzian Code), and
dist/herzian-backend-<version>-win-x64.zip (+ .sha256) holding AlphaVectis/ and models/ (Needle 3 for the router).
The app installer no longer carries the backend: the app downloads this zip on its first run and the backend updates
itself from later releases (herzian/server/selfupdate.py), so the two ship apart. llama-server is not packed either:
the backend installs the llama.cpp runtime this computer needs on its first run (herzian/server/engine_update.py);
--with-llama stages it into desktop/src-tauri/llama/ for an offline build.

Torch is left out: the MiniLM embedder runs in numpy (Memory_Drive.GraphMemory.embeddings.NumpyBertEmbedder), so the
folder stays small. The shared .env and System_MSG/ go in; .env.local (this machine's values and API key) never does.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import zipfile

from Core.config import ROOT, setting

MODEL = setting("ALPHA_SIDECAR_EMBED_MODEL", "all-MiniLM-L12-v2", "Model folder (under models/) packed into the installer for memory embeddings.")
MODELS_DIRS = setting("HERZIAN_SIDECAR_MODELS_DIRS", "models;../Alpha_Project/models",
                      "Folders (; separated, relative to the repo) searched for the embedding model the installer packs.")
LLAMA_DIR = setting("ALPHA_SIDECAR_LLAMA_DIR", os.path.join("tools", "llama.cpp"),
                    "llama.cpp build whose llama-server the installer ships as Alpha's model runner.")

OUT = os.path.join(ROOT, "desktop", "src-tauri", "sidecar")
LLAMA_OUT = os.path.join(ROOT, "desktop", "src-tauri", "llama")
MODELS_OUT = os.path.join(ROOT, "desktop", "src-tauri", "models")      # resources/models once installed
# What llama-server needs: itself, llama.cpp's libraries, every ggml backend (CPU variants, CUDA) and the CUDA runtime.
LLAMA_KEEP = ("llama-server.exe", "llama-server-impl.dll", "llama-common.dll", "llama.dll", "mtmd.dll", "libomp.dll",
              "cudart64_12.dll", "cublas64_12.dll", "cublasLt64_12.dll", "LICENSE-LLVM-OpenMP")
WORK = os.path.join(ROOT, "build", "sidecar")
NAME = "AlphaVectis"                      # the backend's name: Alpha's mind, organs and harness, behind Herzian Code
ICON = os.path.join(ROOT, "desktop", "src-tauri", "icons", "icon.ico")


def app_version() -> str:
    import json
    with open(os.path.join(ROOT, "desktop", "src-tauri", "tauri.conf.json"), encoding="utf-8") as f:
        return str(json.load(f).get("version") or "0.1.0")


def version_file() -> str:
    """Windows version info, so Task Manager and Explorer show AlphaVectis as part of Herzian Code."""
    v = app_version()
    nums = tuple((list(map(int, v.split(".")[:3])) + [0, 0, 0])[:3]) + (0,)
    text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={nums}, prodvers={nums}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'Alpha'),
    StringStruct('FileDescription', 'AlphaVectis - the mind of Herzian Code'),
    StringStruct('FileVersion', '{v}'),
    StringStruct('InternalName', 'AlphaVectis'),
    StringStruct('OriginalFilename', 'AlphaVectis.exe'),
    StringStruct('ProductName', 'Herzian Code'),
    StringStruct('ProductVersion', '{v}'),
    StringStruct('LegalCopyright', 'Herzian Code')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
"""
    os.makedirs(WORK, exist_ok=True)
    path = os.path.join(WORK, "AlphaVectis.version.txt")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return path
PACKAGES = ["herzian", "Core", "Memory_Drive", "websockets"]
EXCLUDE = ["torch", "torchvision", "torchaudio", "transformers", "sentence_transformers", "llama_cpp", "tensorflow",
           "matplotlib", "IPython", "jupyter", "notebook", "pytest", "scipy", "sklearn", "pandas", "PyQt5", "tkinter",
           # voice runs through OpenVox (Kokoro on onnxruntime, faster-whisper on ctranslate2); never the torch stack,
           # the old speech organs or local playback (the app plays the audio)
           "sounddevice", "soundfile", "pyttsx3", "kokoro", "torchgen",
           "PIL", "hf_xet",           # huggingface_hub stays: Cactus imports it before reading its bundled-file overrides
           # Cactus's training, MLX and CLI parts: the router only embeds and classifies
           "cactus.model", "cactus.mlx", "cactus.cli", "cactus.playground", "cactus.environments", "jax", "optax", "flax"]
VOICE = ["openvox", "kokoro_onnx", "espeakng_loader", "phonemizer", "faster_whisper", "ctranslate2", "onnxruntime",
         "tokenizers", "av", "pysilero_vad"]
VOICE_METADATA = ["openvox", "kokoro-onnx", "phonemizer", "faster-whisper", "ctranslate2", "onnxruntime"]
MODEL_FILES = ["config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json",
               "vocab.txt", "modules.json", "sentence_bert_config.json", "config_sentence_transformers.json",
               os.path.join("1_Pooling", "config.json")]
SKIP_SUB = ("tests", "proof", "gym")


def model_stage() -> str:
    """Only the files the numpy runner reads (the folder also holds onnx/, openvino/, a .bin and a .ot copy)."""
    src = next((os.path.join(d, MODEL) for d in (x if os.path.isabs(x) else os.path.normpath(os.path.join(ROOT, x))
                                                  for x in str(MODELS_DIRS).split(";") if x.strip())
                if os.path.isfile(os.path.join(d, MODEL, "config.json"))), os.path.join(ROOT, "models", MODEL))
    if not os.path.isfile(os.path.join(src, "config.json")):
        raise SystemExit(f"no {MODEL} in {MODELS_DIRS}: memory embeddings need it in the installer")
    dst = os.path.join(WORK, "models", MODEL)
    shutil.rmtree(dst, ignore_errors=True)
    for f in MODEL_FILES:
        if os.path.exists(os.path.join(src, f)):
            os.makedirs(os.path.dirname(os.path.join(dst, f)), exist_ok=True)
            shutil.copy2(os.path.join(src, f), os.path.join(dst, f))
    return dst


def llama_stage() -> int:
    """Copy llama-server and what it loads into the Tauri resources (resources/llama/ once installed)."""
    src = LLAMA_DIR if os.path.isabs(LLAMA_DIR) else os.path.join(ROOT, LLAMA_DIR)
    if not os.path.isfile(os.path.join(src, "llama-server.exe" if os.name == "nt" else "llama-server")):
        print(f"no llama-server in {src}; the installer will ship without a model runner")
        return 0
    shutil.rmtree(LLAMA_OUT, ignore_errors=True)
    os.makedirs(LLAMA_OUT)
    size = 0
    for f in sorted(os.listdir(src)):
        if f in LLAMA_KEEP or (f.startswith("ggml") and f.endswith(".dll")) or f in ("llama-server",) or f.endswith((".so", ".dylib")):
            shutil.copy2(os.path.join(src, f), os.path.join(LLAMA_OUT, f))
            size += os.path.getsize(os.path.join(src, f))
    print(f"staged llama-server in {LLAMA_OUT} ({size / 1e6:.0f} MB)")
    return size


def bundled_stage() -> int:
    """What ships in resources/models (see herzian/models/bundled.py): Needle 3's pinned engine and weights for the
    router. The specialist GGUFs are not packed: the app downloads them on its first launch (pinned, checksummed)."""
    from herzian.models.bundled import CACTUS_LIB, NEEDLE
    os.environ["CACTUS_TELEMETRY"] = "0"
    from cactus.agent import fetch                     # verified against Cactus's pinned checksums
    lib = fetch.fetch_library(dest_dir=fetch.engine_cache_dir())
    weights = fetch.fetch_weights(3)
    shutil.rmtree(MODELS_OUT, ignore_errors=True)
    os.makedirs(os.path.join(MODELS_OUT, "cactus"))
    shutil.copy2(lib, os.path.join(MODELS_OUT, "cactus", CACTUS_LIB))
    shutil.copy2(weights, os.path.join(MODELS_OUT, "cactus", NEEDLE))
    size = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(MODELS_OUT) for f in fs)
    print(f"staged bundled models in {MODELS_OUT} ({size / 1e6:.0f} MB)")
    return size


def release_zip() -> str:
    """dist/herzian-backend-<version>-win-x64.zip: AlphaVectis/ and models/, as backend_get.rs and selfupdate.py unpack
    it into <data>/backend/<version>/; plus its .sha256 (both are checked before it runs)."""
    from herzian import __version__
    src = os.path.join(OUT, NAME)
    if not os.path.isfile(os.path.join(src, NAME + ".exe" if os.name == "nt" else NAME)):
        raise SystemExit(f"no build in {src}: run without --zip-only first")
    dist = os.path.join(ROOT, "dist")
    os.makedirs(dist, exist_ok=True)
    out = os.path.join(dist, f"herzian-backend-{__version__}-win-x64.zip")
    with zipfile.ZipFile(out + ".part", "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for top, arc in ((src, NAME), (MODELS_OUT, "models")):
            for d, _, fs in os.walk(top):
                for f in fs:
                    full = os.path.join(d, f)
                    z.write(full, os.path.join(arc, os.path.relpath(full, top)).replace(os.sep, "/"))
    os.replace(out + ".part", out)
    h = hashlib.sha256()
    with open(out, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    with open(out + ".sha256", "w", encoding="utf-8", newline="\n") as f:
        f.write(f"{h.hexdigest()}  {os.path.basename(out)}\n")
    print(f"packed {out} ({os.path.getsize(out) / 1e6:.0f} MB)")
    return out


def main() -> int:
    if "--zip-only" in sys.argv:
        release_zip()
        return 0
    os.makedirs(WORK, exist_ok=True)
    if "--with-llama" in sys.argv or "--llama-only" in sys.argv:
        llama_stage()
    else:
        shutil.rmtree(LLAMA_OUT, ignore_errors=True)    # the backend installs the runtime itself on its first run
    bundled_stage()
    if "--llama-only" in sys.argv:
        return 0
    model = model_stage()
    sep = ";" if os.name == "nt" else ":"
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--console",
            "--name", NAME, "--icon", ICON, "--version-file", version_file(), "--distpath", OUT, "--workpath", os.path.join(WORK, "work"),
            "--specpath", WORK, "--paths", ROOT,
            "--add-data", f"{os.path.join(ROOT, 'System_MSG')}{sep}System_MSG",
            "--add-data", f"{os.path.join(ROOT, '.env')}{sep}.",
            "--add-data", f"{os.path.join(ROOT, 'herzian', 'plugins', 'bundled')}{sep}herzian/plugins/bundled",
            "--add-data", f"{os.path.join(ROOT, 'herzian', 'instruments', 'chat_templates')}{sep}herzian/instruments/chat_templates",
            "--add-data", f"{os.path.join(ROOT, 'herzian', 'core', 'router_data.jsonl')}{sep}herzian/core",
            "--add-data", f"{model}{sep}models/{MODEL}"]
    for p in PACKAGES:
        args += ["--collect-submodules", p]
    # the OS credential store (API keys, the Hugging Face token): keyring finds its Windows backend by entry point
    args += ["--collect-submodules", "keyring", "--copy-metadata", "keyring", "--hidden-import", "keyring.backends.Windows"]
    # Needle 3 (the router) runs in-process through Cactus; the specialist servers' command line comes from tools/
    args += ["--collect-submodules", "cactus.agent", "--hidden-import", "cactus", "--hidden-import", "cactus._telemetry",
             "--hidden-import", "tools.specialist_server", "--hidden-import", "pydantic", "--hidden-import", "pydantic_core",
             "--hidden-import", "huggingface_hub"]
    # voice (herzian/voice.py): OpenVox and its engines, with their data files and native libraries
    for p in VOICE:
        args += ["--collect-all", p]
    for d in VOICE_METADATA:
        args += ["--copy-metadata", d]
    for m in EXCLUDE:
        args += ["--exclude-module", m]
    for p in PACKAGES:
        for sub in SKIP_SUB:
            args += ["--exclude-module", f"{p}.{sub}"]
    args.append(os.path.join(ROOT, "tools", "alpha_sidecar_entry.py"))
    print(" ".join(args[:6]), "...")
    r = subprocess.run(args, cwd=ROOT)
    if r.returncode:
        return r.returncode
    exe = os.path.join(OUT, NAME, NAME + ".exe" if os.name == "nt" else NAME)
    size = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(os.path.dirname(exe)) for f in fs)
    print(f"built {exe} ({size / 1e6:.0f} MB)")
    release_zip()
    return 0


if __name__ == "__main__":
    sys.exit(main())
