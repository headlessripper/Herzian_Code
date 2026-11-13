"""Alpha's model runner: finds GGUF models, runs one in llama-server with the person's settings, keeps it healthy,
and finds and downloads models from Hugging Face. A fake llama-server (a small Python HTTP server) stands in for
the real one, so the lifecycle is tested end to end without a GPU."""
import os
import socket
import struct
import sys
import time

import pytest

from Alpha_Code.instruments import gguf
from Alpha_Code.server import runner as R

FAKE = r'''
import http.server, sys, time
port = int(sys.argv[sys.argv.index("--port") + 1])
if "--crash" in sys.argv:
    print("llama_model_load: error loading model: out of memory", flush=True); sys.exit(1)
t0 = time.time()
print("load_tensors: loading model", flush=True)
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if time.time() - t0 > 0.4 else 503); self.end_headers(); self.wfile.write(b"{}")
    def log_message(self, *a): pass
print("server is listening", flush=True)
http.server.HTTPServer(("127.0.0.1", port), H).serve_forever()
'''


def _s(b: str) -> bytes:
    e = b.encode()
    return struct.pack("<Q", len(e)) + e


def write_gguf(path, arch="llama", name="Tiny", layers=4, embd=64, heads=4, kv_heads=2, ctx=4096):
    kvs = [("general.architecture", 8, _s(arch)), ("general.name", 8, _s(name)), ("general.size_label", 8, _s("1B")),
           ("tokenizer.ggml.tokens", 9, struct.pack("<IQ", 8, 3) + _s("a") + _s("bb") + _s("ccc")),
           (f"{arch}.block_count", 4, struct.pack("<I", layers)), (f"{arch}.embedding_length", 4, struct.pack("<I", embd)),
           (f"{arch}.attention.head_count", 4, struct.pack("<I", heads)),
           (f"{arch}.attention.head_count_kv", 4, struct.pack("<I", kv_heads)),
           (f"{arch}.context_length", 4, struct.pack("<I", ctx))]
    body = b"GGUF" + struct.pack("<IQQ", 3, 0, len(kvs))
    for k, t, v in kvs:
        body += _s(k) + struct.pack("<I", t) + v
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(body + b"\0" * 1024)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def run(tmp_path, monkeypatch):
    fake = tmp_path / "fake_server.py"
    fake.write_text(FAKE, encoding="utf-8")
    monkeypatch.setattr(R, "MODELS_DIR", str(tmp_path / "repo_models"))
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(tmp_path / "user") if p == "~" else p)
    up = []
    r = R.Runner(str(tmp_path / "home"), on_running=up.append, exe=[sys.executable, str(fake)])
    r.up = up
    yield r
    r.close()


def test_gguf_header_is_read_and_the_kv_cache_estimated(tmp_path):
    p = str(tmp_path / "m" / "Tiny-1B-Q4_K_M.gguf")
    write_gguf(p)
    m = gguf.read(p)
    assert m["general.name"] == "Tiny" and m["block_count"] == 4 and m["context_length"] == 4096
    assert gguf.quant(p, m) == "Q4_K_M"
    # 4 layers * 2 kv heads * (16 + 16 dims) * 2 bytes * 16384 tokens = 8 MiB
    assert gguf.kv_mb(m, 16384) == 8
    assert gguf.read(str(tmp_path / "nope.gguf")) == {}


def test_the_command_carries_the_persons_settings():
    cmd = R.command(["llama-server"], "/m/x.gguf", {"context": 16384, "gpuLayers": "all", "threads": 6,
                                                     "flashAttn": "on", "cacheK": "q8_0", "temperature": 0.6,
                                                     "extra": "--top-k 40"}, mmproj="/m/mmproj.gguf")
    j = " ".join(cmd)
    assert "-c 16384" in j and "-ngl all" in j and "-t 6" in j and "-fa on" in j and "-ctk q8_0" in j
    assert "--temp 0.6" in j and "--mmproj /m/mmproj.gguf" in j and cmd[-2:] == ["--top-k", "40"]
    assert "--host 127.0.0.1" in j and "--api-key" not in j
    plain = " ".join(R.command(["llama-server"], "/m/x.gguf", {"threads": 0, "temperature": None}))
    assert " -t " not in plain and "--temp" not in plain and "-ngl auto" in plain


def test_bad_settings_are_refused():
    for bad in ({"port": 0}, {"gpuLayers": "lots"}, {"flashAttn": "maybe"}, {"cacheK": "q3"}, {"context": -1}):
        with pytest.raises(ValueError):
            R.clean(bad)
    assert R.clean({"gpuLayers": 20, "nonsense": 1}) == {"gpuLayers": "20"}


def test_models_are_found_in_every_folder_once(run, tmp_path):
    write_gguf(os.path.join(run.models_dir, "a", "Alpha-7B-Q8_0.gguf"), name="Alpha 7B")
    write_gguf(os.path.join(run.models_dir, "a", "mmproj-Alpha-F16.gguf"))
    write_gguf(str(tmp_path / "repo_models" / "Big-00001-of-00002.gguf"), name="Big")
    write_gguf(str(tmp_path / "repo_models" / "Big-00002-of-00002.gguf"), name="Big")
    extra = tmp_path / "mine"
    write_gguf(str(extra / "deep" / "Mine-Q4_0.gguf"), name="Mine")
    run.folder(str(extra), True)
    ms = {m["name"]: m for m in run.models()}
    assert set(ms) == {"Alpha 7B", "Big", "Mine"}
    assert ms["Alpha 7B"]["vision"] and ms["Alpha 7B"]["quant"] == "Q8_0" and ms["Alpha 7B"]["own"]
    assert ms["Big"]["file"].endswith("00001-of-00002.gguf") and not ms["Big"]["own"]
    run.folder(str(extra), False)
    assert "Mine" not in {m["name"] for m in run.models()}


def test_settings_are_kept_per_model(run, tmp_path):
    p = os.path.join(run.models_dir, "X-Q4_K_M.gguf")
    write_gguf(p)
    assert run.save_settings(p, {"context": 32768})["context"] == 32768
    again = R.Runner(run.home, exe=run._exe)
    assert again.settings(p)["context"] == 32768 and again.settings(p)["batch"] == R.BATCH
    assert run.reset_settings(p)["context"] == R.CONTEXT


def test_a_model_loads_runs_logs_and_stops(run):
    p = os.path.join(run.models_dir, "X-Q4_K_M.gguf")
    write_gguf(p)
    port = free_port()
    st = run.start(p, {"port": port})
    assert st["state"] == "loading" and st["port"] == port
    end = time.time() + 15
    while run.status()["state"] != "running" and time.time() < end:
        time.sleep(0.1)
    assert run.status()["state"] == "running" and run.up == [port]
    logs = run.logs()
    assert logs["lines"][0].startswith("$ ") and any("server is listening" in l for l in logs["lines"])
    assert run.logs(logs["next"])["lines"] == []
    proc = run.proc
    assert run.stop()["state"] == "stopped" and proc.poll() is not None


def test_a_crash_is_reported_with_its_reason(run):
    p = os.path.join(run.models_dir, "X-Q4_K_M.gguf")
    write_gguf(p)
    run.start(p, {"port": free_port(), "extra": "--crash"})
    end = time.time() + 10
    while run.status()["state"] == "loading" and time.time() < end:
        time.sleep(0.1)
    st = run.status()
    assert st["state"] == "error" and "out of memory" in st["error"]


def test_a_busy_port_is_named_not_fought_over(run):
    p = os.path.join(run.models_dir, "X-Q4_K_M.gguf")
    write_gguf(p)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        with pytest.raises(ValueError, match="already in use"):
            run.start(p, {"port": s.getsockname()[1]})


def test_only_downloaded_models_can_be_deleted(run, tmp_path):
    own = os.path.join(run.models_dir, "o", "r", "X-Q4_K_M.gguf")
    write_gguf(own)
    outside = str(tmp_path / "repo_models" / "Keep.gguf")
    write_gguf(outside)
    with pytest.raises(ValueError):
        run.delete(outside)
    run.delete(own)
    assert not os.path.exists(own) and os.path.exists(outside)


class FakeHttp:
    def __init__(self, tree):
        self.tree, self.asked = tree, []

    def get(self, url, params=None):
        self.asked.append((url, params))
        body = self.tree if "/tree/" in url else [{"id": "org/Model-GGUF", "downloads": 9, "likes": 2}]

        class Resp:
            def raise_for_status(self):
                pass

            def json(self):
                return body
        return Resp()


def test_hugging_face_files_group_split_models_and_flag_projectors(run):
    mb = 2**20
    run._http = FakeHttp([
        {"type": "file", "path": "Model-Q4_K_M.gguf", "lfs": {"size": 500 * mb}},
        {"type": "file", "path": "Q8/Model-Q8_0-00002-of-00002.gguf", "lfs": {"size": 300 * mb}},
        {"type": "file", "path": "Q8/Model-Q8_0-00001-of-00002.gguf", "lfs": {"size": 400 * mb}},
        {"type": "file", "path": "mmproj-F16.gguf", "size": 50 * mb},
        {"type": "file", "path": "README.md", "size": 1}])
    assert run.search("model")[0]["repo"] == "org/Model-GGUF"
    fs = {f["file"]: f for f in run.files("org/Model-GGUF")}
    assert set(fs) == {"Model-Q4_K_M.gguf", "Q8/Model-Q8_0-00001-of-00002.gguf", "mmproj-F16.gguf"}
    q8 = fs["Q8/Model-Q8_0-00001-of-00002.gguf"]
    assert q8["sizeMb"] == 700 and len(q8["parts"]) == 2 and q8["quant"] == "Q8_0"
    assert fs["mmproj-F16.gguf"]["mmproj"]
    with pytest.raises(ValueError):
        run.files("not a repo")


def test_a_model_the_runner_starts_becomes_the_llama_server_cortex(tmp_path, monkeypatch):
    from Alpha_Code.server.backend import Backend
    from .conftest import emb
    fake = tmp_path / "fake_server.py"
    fake.write_text(FAKE, encoding="utf-8")
    monkeypatch.setattr(R, "MODELS_DIR", str(tmp_path / "repo_models"))
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(tmp_path / "user") if p == "~" else p)
    b = Backend(str(tmp_path / "home"), embedder=emb())
    b.runner._exe = [sys.executable, str(fake)]
    try:
        p = os.path.join(b.runner.models_dir, "X-Q4_K_M.gguf")
        write_gguf(p)
        listed = b.call("models.list", {})
        assert listed["engine"]["found"] and [m["file"] for m in listed["models"]] == ["X-Q4_K_M.gguf"]
        assert b.call("models.estimate", {"path": p, "settings": {"context": 16384}})["kvMb"] == 8
        port = free_port()
        b.call("models.start", {"path": p, "settings": {"port": port}})
        end = time.time() + 15
        while b.call("models.status", {})["state"] != "running" and time.time() < end:
            time.sleep(0.1)
        assert b.settings["url.llama-server"] == f"http://127.0.0.1:{port}"
        assert b.cortex_ref("llama-server")["available"]
        from Alpha_Code.server.backend import RpcError
        with pytest.raises(RpcError):
            b.call("models.settings", {"path": p, "patch": {"port": 0}})
    finally:
        b.shutdown()
    assert b.runner.status()["state"] == "stopped"


def test_a_relative_server_path_is_made_absolute(run, tmp_path, monkeypatch):
    # Windows' CreateProcess does not find "dir/llama-server.exe" written with forward slashes: run it by its full path.
    monkeypatch.chdir(tmp_path)
    run._exe = ["fake_server.py"]
    assert run.exe() == [str(tmp_path / "fake_server.py")]


def test_the_packaged_app_lists_no_repo_models_folder(run, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert str(tmp_path / "repo_models") not in run.builtin_folders()


def test_moe_offload_and_sampling_reach_llama_server():
    from Alpha_Code.server.runner import clean, command
    s = clean({"cpuMoe": 12, "topK": "40", "minP": 0.05, "kvOffload": False, "ropeScale": 2})
    cmd = command(["llama-server"], "gpt-oss-20b.gguf", s)
    assert cmd[cmd.index("--n-cpu-moe") + 1] == "12"
    assert cmd[cmd.index("--top-k") + 1] == "40" and "--min-p" in cmd and "--top-p" not in cmd
    assert "--no-kv-offload" in cmd and cmd[cmd.index("--rope-scale") + 1] == "2.0"
