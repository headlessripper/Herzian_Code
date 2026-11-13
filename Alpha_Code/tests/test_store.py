"""The model store: browse Hugging Face like a shop, pick the quant that fits the GPU, and bring a model home
with downloads that pause, resume after a dropped line, and are checked against Hugging Face's checksum."""
import hashlib
import os
import time

import pytest

from Alpha_Code.server import store as S

MB = 2**20


class Resp:
    def __init__(self, body=None, text="", code=200, chunks=()):
        self.body, self.text, self.status_code, self.chunks = body, text, code, chunks

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def json(self):
        return self.body

    def iter_bytes(self, n):
        yield from self.chunks

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Hub:
    """A pretend Hugging Face: one repo with a model, a split model and a projector."""
    def __init__(self, blob=b"x" * 3000, gated=False):
        self.blob, self.gated, self.asked, self.ranges = blob, gated, [], []

    def tree(self):
        sha = hashlib.sha256(self.blob).hexdigest()
        return [{"type": "file", "path": "M-Q4_K_M.gguf", "lfs": {"size": 4000 * MB, "oid": "a"}},
                {"type": "file", "path": "M-Q8_0.gguf", "lfs": {"size": 7000 * MB, "oid": "b"}},
                {"type": "file", "path": "M-Q2_K.gguf", "lfs": {"size": len(self.blob), "oid": sha}},
                {"type": "file", "path": "mmproj-F16.gguf", "size": 600 * MB}]

    def get(self, url, params=None, headers=None):
        self.asked.append((url, params, headers or {}))
        if self.gated and not (headers or {}).get("Authorization"):
            return Resp(code=401)
        if "/tree/" in url:
            return Resp(self.tree())
        if url.endswith("README.md"):
            return Resp(text="---\nlicense: apache-2.0\n---\n# M\nA small model.")
        if url.endswith("/api/models"):
            return Resp([{"id": "org/M-7B-GGUF", "downloads": 9, "likes": 2, "pipeline_tag": "image-text-to-text",
                          "tags": ["gguf"], "gated": False}])
        return Resp({"id": "org/M-7B-GGUF", "cardData": {"license": "apache-2.0", "base_model": "org/M-7B"},
                     "gguf": {"architecture": "qwen", "context_length": 32768, "total": 7_600_000_000},
                     "tags": ["gguf"], "downloads": 9, "likes": 2})

    def stream(self, method, url, headers=None):
        rng = (headers or {}).get("Range")
        self.ranges.append(rng)
        if rng:
            start = int(rng.split("=")[1].rstrip("-"))
            return Resp(code=206, chunks=[self.blob[start:]])
        return Resp(chunks=[self.blob[i:i + 1000] for i in range(0, len(self.blob), 1000)])


def wait(d, store, states=("done", "error", "cancelled", "paused")):
    t = time.time()
    while store.downloads[d["id"]]["state"] not in states:
        assert time.time() - t < 5
        time.sleep(0.01)
    return store.downloads[d["id"]]


def test_browse_sorts_filters_and_reads_the_card(tmp_path):
    hub = Hub()
    st = S.ModelStore(str(tmp_path), http=hub)
    m = st.search("", sort="trending", vision=True)[0]
    url, params, _ = hub.asked[-1]
    assert params["sort"] == "trendingScore" and params["pipeline_tag"] == "image-text-to-text" and "search" not in params
    assert m["repo"] == "org/M-7B-GGUF" and m["vision"] and m["params"] == "7B"
    c = st.card("org/M-7B-GGUF")
    assert c["license"] == "apache-2.0" and c["context"] == 32768 and c["paramsB"] == 7.6 and c["base"] == "org/M-7B"
    assert c["readme"].startswith("# M") and "license:" not in c["readme"]


def test_the_quant_that_fits_the_gpu_is_marked(tmp_path):
    st = S.ModelStore(str(tmp_path), http=Hub())
    best = {f["file"] for f in st.files("org/M-7B-GGUF", vram_mb=8188) if f["best"]}
    assert best == {"M-Q4_K_M.gguf"}          # Q8 (7000 MB) leaves no room for the cache on 8 GB
    assert {f["file"] for f in st.files("org/M-7B-GGUF", vram_mb=24000) if f["best"]} == {"M-Q8_0.gguf"}
    assert not any(f["best"] for f in st.files("org/M-7B-GGUF") if f["mmproj"])


def test_a_download_resumes_where_it_stopped_and_is_checked(tmp_path):
    hub = Hub()
    st = S.ModelStore(str(tmp_path), http=hub)
    target = st.target("org/M-7B-GGUF", "M-Q2_K.gguf")
    os.makedirs(os.path.dirname(target))
    open(target + ".part", "wb").write(hub.blob[:1200])          # a download the line dropped
    d = wait(st.download("org/M-7B-GGUF", "M-Q2_K.gguf"), st)
    assert d["state"] == "done", d["error"]
    assert hub.ranges == ["bytes=1200-"]
    assert open(target, "rb").read() == hub.blob


def test_a_corrupt_download_is_refused(tmp_path):
    hub = Hub()
    st = S.ModelStore(str(tmp_path), http=hub)
    hub.tree_blob = hub.blob
    good = hub.tree()
    hub.blob = b"y" * 3000                                     # the bytes no longer match the checksum
    hub.tree = lambda: good
    d = wait(st.download("org/M-7B-GGUF", "M-Q2_K.gguf"), st)
    assert d["state"] == "error" and "checksum" in d["error"]
    assert not os.path.exists(st.target("org/M-7B-GGUF", "M-Q2_K.gguf"))


def test_gated_models_ask_for_a_token_and_the_token_opens_them(tmp_path):
    hub = Hub(gated=True)
    with pytest.raises(S.GatedError, match="token"):
        S.ModelStore(str(tmp_path), http=hub).files("org/M-7B-GGUF")
    st = S.ModelStore(str(tmp_path), http=hub, token=lambda: "hf_test")
    assert st.files("org/M-7B-GGUF")
    assert hub.asked[-1][2]["Authorization"] == "Bearer hf_test"


def test_pause_keeps_the_partial_file_and_resume_finishes(tmp_path):
    hub = Hub(blob=b"z" * 3000)
    gate = {"open": False}
    real = hub.stream

    def slow(method, url, headers=None):
        r = real(method, url, headers)
        chunks = r.chunks

        def gen():
            for c in chunks:
                while not gate["open"] and not headers.get("Range"):
                    time.sleep(0.01)
                    if st.downloads and next(iter(st.downloads.values()))["state"] == "paused":
                        break
                yield c
        r.chunks = list(chunks)
        r.iter_bytes = lambda n: gen()
        return r
    hub.stream = slow
    st = S.ModelStore(str(tmp_path), http=hub)
    d = st.download("org/M-7B-GGUF", "M-Q2_K.gguf")
    st.pause(d["id"])
    assert wait(d, st)["state"] == "paused"
    gate["open"] = True
    st.resume(d["id"])
    assert wait(d, st, ("done", "error"))["state"] == "done"
    assert open(st.target("org/M-7B-GGUF", "M-Q2_K.gguf"), "rb").read() == hub.blob


def test_a_dropped_connection_picks_up_by_itself_from_the_byte_it_reached(tmp_path, monkeypatch):
    import httpx
    monkeypatch.setattr(S, "RETRY_MAX_WAIT_S", 0.01)
    hub = Hub(blob=b"q" * 3000)
    real, drops = hub.stream, {"n": 0}

    def flaky(method, url, headers=None):
        r = real(method, url, headers)
        if drops["n"] < 2:                           # the first two connections die part way
            drops["n"] += 1
            start = int(headers["Range"].split("=")[1].rstrip("-")) if headers and headers.get("Range") else 0

            def gen():
                yield hub.blob[start:start + 1000]
                raise httpx.RemoteProtocolError("peer closed connection without sending complete message body")
            r.iter_bytes = lambda n: gen()
        return r
    hub.stream = flaky
    st = S.ModelStore(str(tmp_path), http=hub)
    d = wait(st.download("org/M-7B-GGUF", "M-Q2_K.gguf"), st, ("done", "error"))
    assert d["state"] == "done", d["error"]
    assert hub.ranges == [None, "bytes=1000-", "bytes=2000-"]
    assert open(st.target("org/M-7B-GGUF", "M-Q2_K.gguf"), "rb").read() == hub.blob


def test_the_downloads_list_survives_a_restart_paused_with_its_bytes(tmp_path):
    st = S.ModelStore(str(tmp_path), http=Hub())
    d = st.download("org/M-7B-GGUF", "M-Q2_K.gguf")
    wait(d, st, ("done",))
    st.downloads[d["id"]]["state"] = "running"         # as if the app closed mid-download
    st._persist()
    again = S.ModelStore(str(tmp_path), http=Hub())
    assert again.downloads[d["id"]]["state"] == "paused"


def test_cancel_removes_the_partial_file(tmp_path):
    st = S.ModelStore(str(tmp_path), http=Hub())
    d = st.download("org/M-7B-GGUF", "M-Q2_K.gguf")
    wait(d, st, ("done",))
    with pytest.raises(ValueError):
        st.cancel("nope")
