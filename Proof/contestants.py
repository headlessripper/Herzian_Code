"""The three contestants. All think with the same cortex; they differ only in
what surrounds it.

Each one: turn(text) -> (reply, recalled), new_session(), sleep(), restart(),
close(). `recalled` is what the contestant brought to mind for that turn (None
when it has no memory), kept as evidence."""
from __future__ import annotations

import logging
import os

import numpy as np

from Core.config import setting

log = logging.getLogger(__name__)

PERSONA = "You are Alpha, a synthetic mind having a direct conversation."
REPLY_MAX_TOKENS = setting("ALPHA_WS_REPLY_MAX_TOKENS", 200, "Token budget for Alpha's reply.")
REPLY_TEMPERATURE = setting("ALPHA_WS_REPLY_TEMPERATURE", 0.7, "Sampling temperature for Alpha's reply.")
WINDOW = setting("ALPHA_DIALOGUE_WINDOW", 8, "Recent exchanges (user + Alpha) kept in the conversation window.")
RAG_K = setting("ALPHA_PROOF_RAG_K", 4, "Memories the rag baseline retrieves per turn (top-k by cosine).")
RAG_CHUNK_CHARS = setting("ALPHA_PROOF_RAG_CHUNK_CHARS", 600, "Size of the library chunks the rag baseline indexes.")


class AlphaContestant:
    """The full mind in a sandbox (ALPHA_STATE_DIR already points at it), no
    background threads, narration muted."""
    name = "alpha"

    def __init__(self, state_dir: str):
        self.state_dir = state_dir
        self.brain = None
        self._build()

    def _build(self):
        from Core import Alpha
        Alpha.set_event_sink(None)
        self.brain = Alpha.Brain(background=False)

    def turn(self, text: str):
        ws = self.brain.workspace
        if ws is not None:
            ws._last_recalled = []
        reply = self.brain.think_and_reply(text) or ""
        ws = self.brain.workspace
        recalled = [str(r)[:200] for r in (getattr(ws, "_last_recalled", []) or [])[:5]] if ws else []
        return reply, recalled

    def new_session(self):
        ws = self.brain.workspace
        if ws is not None:
            ws.working.clear()
            ws._last_cue = None
            begin = getattr(ws, "begin_session", None)
            if begin is not None:
                begin()

    def sleep(self):
        self.brain.consolidate_once()

    def restart(self):
        self.close()
        self._build()

    def close(self):
        b, self.brain = self.brain, None
        if b is None:
            return
        for step in (b._shutdown_memory, lambda: __import__("atexit").unregister(b._shutdown_memory),
                     b.memory_conn.close, b.log_file.close):
            try:
                step()
            except Exception as e:
                log.debug("sandbox close step failed: %s", e)
        try:
            from Core import telemetry
            telemetry.configure(None)
        except Exception:
            pass


class BareContestant:
    """The model alone: a persona and this conversation's transcript."""
    name = "bare"

    def __init__(self, state_dir: str, llm=None):
        if llm is None:
            from Core import Alpha
            llm = Alpha.get_local_llm()
        self.llm = llm
        self.history: list[dict] = []

    def _system(self, text: str) -> str:
        return PERSONA

    def turn(self, text: str):
        msgs = [{"role": "system", "content": self._system(text)}]
        msgs += self.history[-2 * WINDOW:]
        msgs.append({"role": "user", "content": text})
        try:
            reply = self.llm.chat(msgs, max_tokens=REPLY_MAX_TOKENS, temperature=REPLY_TEMPERATURE) or ""
        except Exception as e:
            log.error("%s cortex failed: %s", self.name, e)
            reply = ""
        self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": reply}]
        self._after(text)
        return reply, self._recalled

    _recalled = None

    def _after(self, text: str):
        pass

    def new_session(self):
        self.history = []

    def sleep(self):
        pass

    def restart(self):
        self.history = []

    def close(self):
        self.history = []


class RagContestant(BareContestant):
    """The model plus a vector store: every message it was told (tagged with
    the conversation it came from) and every chunk of its library, the top-k
    most similar put in front of each turn. Survives restarts, like a database."""
    name = "rag"

    def __init__(self, state_dir: str, llm=None, embedder=None):
        super().__init__(state_dir, llm)
        if embedder is None:
            from Memory_Drive.GraphMemory.embeddings import get_default_embedder
            embedder = get_default_embedder()
        self.embedder = embedder
        self.store: list[tuple[str, np.ndarray]] = []
        self.session = 1
        self._recalled = []
        lib = os.environ.get("ALPHA_LIBRARY_DIR")
        if lib and os.path.isdir(lib):
            for name in sorted(os.listdir(lib)):
                with open(os.path.join(lib, name), encoding="utf-8") as f:
                    text = f.read()
                for i in range(0, len(text), RAG_CHUNK_CHARS):
                    self._add(f"[from your library, {name}] {text[i:i + RAG_CHUNK_CHARS].strip()}")

    def _add(self, text: str):
        v = np.asarray(self.embedder.embed(text), dtype=np.float32)
        self.store.append((text, v))

    def _system(self, text: str) -> str:
        q = np.asarray(self.embedder.embed(text), dtype=np.float32)
        qn = float(np.linalg.norm(q)) or 1.0
        scored = sorted(((float(np.dot(q, v)) / (qn * (float(np.linalg.norm(v)) or 1.0)), t)
                         for t, v in self.store if v.size == q.size), reverse=True)
        self._recalled = [t for _, t in scored[:RAG_K]]
        if not self._recalled:
            return PERSONA
        notes = "\n".join(f"- {t}" for t in self._recalled)
        return (f"{PERSONA}\n\nThings you remember (from earlier conversations, numbered in the order "
                f"they happened, and from your reading). Use them if they help:\n{notes}")

    def _after(self, text: str):
        self._add(f"[conversation {self.session}] the user said: {text}")

    def new_session(self):
        super().new_session()
        self.session += 1


CONTESTANTS = {"alpha": AlphaContestant, "bare": BareContestant, "rag": RagContestant}
