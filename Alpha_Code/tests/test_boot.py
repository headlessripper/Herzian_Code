"""Booting: the sidecar answers at once and says it is booting; the mind loads its embedder once."""
import asyncio
import json
import threading

from Alpha_Code.core import process
from Alpha_Code.server.app import serve_async
from Alpha_Code.server.backend import Backend

from .conftest import emb


def test_a_mind_loads_one_embedder_for_all_its_stores(tmp_path, monkeypatch):
    import Alpha_Code.organs.store as store
    loads = []
    monkeypatch.setattr(store, "default_embedder", lambda: loads.append(1) or emb())
    process.Mind.at(str(tmp_path / "mind"))
    assert len(loads) == 1


def test_the_sidecar_listens_before_the_mind_has_loaded(tmp_path):
    import websockets
    release = threading.Event()

    def slow_backend():
        release.wait(20)
        return Backend(str(tmp_path / "home"), embedder=emb())

    ready, loop = threading.Event(), asyncio.new_event_loop()
    port = 7990 + (abs(hash(str(tmp_path))) % 9)
    threading.Thread(target=lambda: loop.run_until_complete(serve_async("127.0.0.1", port, slow_backend, ready)),
                     daemon=True).start()

    async def go():
        async with websockets.connect(f"ws://127.0.0.1:{port}") as ws:
            n = 0

            async def call(method):
                nonlocal n
                n += 1
                await ws.send(json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": {}}))
                while True:
                    m = json.loads(await asyncio.wait_for(ws.recv(), 20))
                    if m.get("id") == n:
                        return m
                    events.append(m.get("params"))

            events = []
            await call("events.subscribe")
            booting = await call("app.status")
            busy = await call("session.list")
            release.set()
            while {"type": "app.ready"} not in events:
                events.append(json.loads(await asyncio.wait_for(ws.recv(), 20)).get("params"))
            return booting, busy, await call("app.status"), await call("session.list")

    try:
        assert ready.wait(10)                                   # listening while the backend is still loading
        booting, busy, done, listed = asyncio.run(go())
        assert booting["result"]["ready"] is False and booting["result"]["stage"]
        assert busy["error"]["code"] == -32001
        assert done["result"]["ready"] is True
        assert listed["result"]["sessions"] == []
    finally:
        release.set()
        loop.call_soon_threadsafe(loop.stop)


def test_the_embedding_model_loads_on_first_use_or_warm_up(monkeypatch):
    import Memory_Drive.GraphMemory.embeddings as E
    from Alpha_Code.organs import store
    loads = []
    monkeypatch.setattr(E, "get_default_embedder", lambda: loads.append(1) or emb())
    e = store.default_embedder()
    assert loads == []                                          # booting does not wait for the model
    e.warm()
    e.embed("a")
    e.embed("b")
    assert loads == [1]
