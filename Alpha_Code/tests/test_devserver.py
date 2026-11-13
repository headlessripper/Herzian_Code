"""The developer server: Alpha over an OpenAI-compatible API and a web chat, for other apps and devices.
Keys gate it, the web chat can carry a passcode, a loaded model is passed straight through, and every
request is logged."""
import http.server
import json
import socket
import threading

import httpx
import pytest

from Alpha_Code.server import devserver as D


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Reply:
    def __init__(self, text):
        self.content, self.usage = text, type("U", (), {"prompt_tokens": 5, "completion_tokens": 3})()


class FakeBackend:
    def __init__(self):
        self.told, self.asked, self.settings, self.events = [], [], {}, []
        self.run = {"state": "stopped"}
        b = self
        self.runner = type("R", (), {"status": lambda _: dict(b.run)})()

        class Engine:
            def recall(self, text):
                return {"concepts": ["parsers"], "memories": ["Nate likes small functions"]}

            def told(self, text, project, who, session):
                b.told.append((text, who))
        self.engine = Engine()

    def emit(self, ev, sid=None):
        self.events.append(ev)

    def default_cortex(self):
        return "llama-server"

    def cortex(self, cid):
        b = self

        class C:
            def chat(self, messages, **kw):
                b.asked.append(messages)
                return Reply("Hello from Alpha.")
        return C()


@pytest.fixture
def dev(tmp_path):
    d = D.DevServer(FakeBackend(), str(tmp_path))
    d.configure({"port": free_port()})
    d.start()
    yield d
    d.close()


def url(d, path):
    return f"http://127.0.0.1:{d.config['port']}{path}"


def auth(k):
    return {"Authorization": f"Bearer {k}"}


def test_an_api_key_is_needed_and_shown_only_once(dev):
    r = httpx.get(url(dev, "/v1/models"))
    assert r.status_code == 401 and "API key" in r.json()["error"]["message"]
    k = dev.key_create("my phone")
    assert k["key"].startswith("sk-alpha-") and k["key"] not in json.dumps(dev.status())
    assert k["key"] not in open(dev.path).read()                      # only the hash is kept
    r = httpx.get(url(dev, "/v1/models"), headers=auth(k["key"]))
    assert r.status_code == 200 and r.json()["data"][0]["id"] == "alpha"
    dev.key_revoke(k["id"])
    assert httpx.get(url(dev, "/v1/models"), headers=auth(k["key"])).status_code == 401


def test_chat_with_alpha_recalls_memory_remembers_and_counts_usage(dev):
    k = dev.key_create("chat app")["key"]
    r = httpx.post(url(dev, "/v1/chat/completions"), headers=auth(k),
                   json={"model": "alpha", "messages": [{"role": "user", "content": "How should I write a parser?"}]})
    body = r.json()
    assert r.status_code == 200 and body["choices"][0]["message"]["content"] == "Hello from Alpha."
    assert body["usage"]["total_tokens"] == 8
    sysmsg = dev.b.asked[-1][0]["content"]
    assert "Nate likes small functions" in sysmsg and "Alpha" in sysmsg
    assert dev.b.told == [("How should I write a parser?", "key:chat app")]
    assert dev.status()["keys"][0]["requests"] == 1 and dev.status()["keys"][0]["tokens"] == 8
    log = dev.logs()["items"][-1]
    assert log["path"] == "/v1/chat/completions" and log["status"] == 200 and log["who"] == "key:chat app"


def test_streaming_speaks_server_sent_events(dev):
    k = dev.key_create("sdk")["key"]
    with httpx.stream("POST", url(dev, "/v1/chat/completions"), headers=auth(k),
                      json={"model": "alpha", "stream": True, "messages": [{"role": "user", "content": "hi"}]}) as r:
        lines = [x for x in r.iter_lines() if x.startswith("data: ")]
    assert lines[-1] == "data: [DONE]"
    text = "".join(json.loads(x[6:])["choices"][0]["delta"].get("content", "") for x in lines[:-1])
    assert text == "Hello from Alpha."


def test_another_model_goes_to_the_loaded_model(dev):
    seen = []

    class Llama(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            data = json.dumps({"choices": [{"message": {"content": "from llama"}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
    srv = http.server.HTTPServer(("127.0.0.1", 0), Llama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    k = dev.key_create("x")["key"]
    payload = {"model": "Qwen3.5-9B-Q4_K_M", "messages": [{"role": "user", "content": "hi"}]}
    assert httpx.post(url(dev, "/v1/chat/completions"), headers=auth(k), json=payload).status_code == 503
    dev.b.run = {"state": "running", "port": srv.server_address[1], "model": r"C:\m\Qwen3.5-9B-Q4_K_M.gguf"}
    assert [m["id"] for m in dev.models()] == ["alpha", "Qwen3.5-9B-Q4_K_M"]
    r = httpx.post(url(dev, "/v1/chat/completions"), headers=auth(k), json=payload)
    assert r.json()["choices"][0]["message"]["content"] == "from llama" and seen[0]["model"] == "Qwen3.5-9B-Q4_K_M"
    srv.shutdown()


def test_the_web_chat_is_off_until_exposed_and_honours_its_passcode(dev):
    assert "<title>Alpha</title>" not in httpx.get(url(dev, "/")).text
    msg = {"messages": [{"role": "user", "content": "hi"}]}
    assert httpx.post(url(dev, "/ui/chat"), json=msg).status_code == 404
    dev.configure({"webui": True})
    assert "<title>Alpha</title>" in httpx.get(url(dev, "/")).text
    assert httpx.post(url(dev, "/ui/chat"), json=msg).json()["choices"][0]["message"]["content"] == "Hello from Alpha."
    dev.set_passcode("open sesame")
    assert httpx.post(url(dev, "/ui/chat"), json=msg).status_code == 401
    assert httpx.post(url(dev, "/ui/chat"), json=msg, headers={"X-Alpha-Passcode": "open sesame"}).status_code == 200


def test_rate_limit_and_cors(dev):
    dev.configure({"rate": 2, "cors": "https://app.example"})
    k = dev.key_create("busy")["key"]
    h = {**auth(k), "Origin": "https://app.example"}
    assert [httpx.get(url(dev, "/v1/models"), headers=h).status_code for _ in range(3)] == [200, 200, 429]
    r = httpx.options(url(dev, "/v1/models"), headers={"Origin": "https://app.example"})
    assert r.headers["access-control-allow-origin"] == "https://app.example"
    r = httpx.options(url(dev, "/v1/models"), headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_settings_are_checked_kept_and_the_server_moves_ports(dev, tmp_path):
    with pytest.raises(ValueError):
        dev.configure({"port": 7841})
    with pytest.raises(ValueError):
        dev.configure({"nonsense": 1})
    p = free_port()
    dev.configure({"port": p})
    assert dev.status()["running"] and httpx.get(f"http://127.0.0.1:{p}/health").json()["ok"]
    again = D.DevServer(FakeBackend(), str(tmp_path))
    assert again.config["port"] == p and again.config["enabled"]
    dev.stop()
    assert not dev.status()["running"] and not D.DevServer(FakeBackend(), str(tmp_path)).config["enabled"]


def test_local_requests_can_skip_the_key_only_when_the_person_says_so(dev):
    dev.configure({"requireKey": False})
    assert httpx.get(url(dev, "/v1/models")).status_code == 200


def test_the_router_given_address_comes_first(monkeypatch):
    from Alpha_Code.server import devserver as D
    monkeypatch.setattr(D, "primary_ip", lambda: "192.168.0.168")
    monkeypatch.setattr(D.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("172.20.0.1", 0)), (0, 0, 0, "", ("192.168.0.168", 0))])
    assert D.lan_addresses() == ["192.168.0.168", "172.20.0.1"]
    assert D.DEFAULTS["lan"] is True
