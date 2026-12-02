"""First launch: the specialist models download once, pinned and checksummed, resuming where a dropped
connection or a restart left them; progress is reported; a failure never stops the boot."""
import hashlib
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from herzian.models import bundled as B

DATA = os.urandom(300_000)
SHA = hashlib.sha256(DATA).hexdigest()


class _Server:
    """Serves DATA with Range support; can cut the connection after some bytes, and records the ranges asked for."""

    def __init__(self):
        self.cut_after = None
        self.ranges = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                rng = self.headers.get("Range")
                outer.ranges.append(rng)
                start = int(rng.split("=")[1].split("-")[0]) if rng else 0
                body = DATA[start:]
                self.send_response(206 if rng else 200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if outer.cut_after is not None:
                    self.wfile.write(body[:outer.cut_after])
                    outer.cut_after = None
                    self.wfile.flush()
                    self.connection.shutdown(2)          # the network drops mid-file
                    return
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self):
        self.httpd.shutdown()


@pytest.fixture
def server(monkeypatch):
    s = _Server()
    monkeypatch.setattr(B, "MODEL_BASE_URL", s.url)
    monkeypatch.setattr(B, "DOWNLOAD_CHUNK_KB", 16)
    monkeypatch.setattr(B.time, "sleep", lambda s: None)
    yield s
    s.close()


def _pin(sha=SHA):
    return B.Pinned("org/repo", "abc123", "m.gguf", sha, len(DATA), "the test model")


def test_a_dropped_connection_resumes_from_where_it_stopped(server, tmp_path):
    server.cut_after = 100_000
    out = B.fetch(_pin(), str(tmp_path))
    assert open(out, "rb").read() == DATA
    assert server.ranges[0] is None and server.ranges[1].startswith("bytes=") and int(server.ranges[1][6:-1]) >= 90_000
    assert not os.path.exists(out + ".part")


def test_a_restart_picks_up_the_part_file(server, tmp_path):
    with open(tmp_path / "m.gguf.part", "wb") as f:       # what an earlier launch left behind
        f.write(DATA[:200_000])
    B.fetch(_pin(), str(tmp_path))
    assert server.ranges == ["bytes=200000-"]
    assert (tmp_path / "m.gguf").read_bytes() == DATA


def test_a_file_that_fails_its_checksum_is_discarded(server, tmp_path):
    with pytest.raises(RuntimeError, match="checksum"):
        B.fetch(_pin("0" * 64), str(tmp_path))
    assert not os.listdir(tmp_path)


def test_first_run_reports_progress_and_skips_what_is_there(server, tmp_path, monkeypatch):
    monkeypatch.setattr(B, "find", lambda name: "")
    seen = []
    got = B.ensure_first_run(seen.append, str(tmp_path), [_pin()])
    assert got == {"downloaded": ["m.gguf"], "failed": []}
    assert seen[-1]["done"] == seen[-1]["total"] == len(DATA) and "the test model" in seen[-1]["message"]
    server.ranges.clear()
    assert B.ensure_first_run(None, str(tmp_path), [_pin()]) == {"downloaded": [], "failed": []}
    assert server.ranges == []                            # downloaded once, reused after


def test_a_failed_download_is_reported_and_never_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "MODEL_BASE_URL", "http://127.0.0.1:9")    # nothing listens there
    monkeypatch.setattr(B, "DOWNLOAD_RETRIES", 0)
    monkeypatch.setattr(B, "find", lambda name: "")
    seen = []
    got = B.ensure_first_run(seen.append, str(tmp_path), [_pin()])
    assert got["downloaded"] == [] and len(got["failed"]) == 1 and seen[-1]["error"]


def test_only_the_installed_app_downloads_by_default(monkeypatch):
    monkeypatch.setattr(B, "FIRST_RUN_DOWNLOAD", "auto")
    monkeypatch.delattr(B.sys, "frozen", raising=False)
    assert not B.first_run_due()
    monkeypatch.setattr(B.sys, "frozen", True, raising=False)
    assert B.first_run_due()
