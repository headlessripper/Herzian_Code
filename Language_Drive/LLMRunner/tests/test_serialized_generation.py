"""One generation at a time: llama.cpp's CUDA pool asserts
(ggml-cuda.cu: GGML_ASSERT(ptr == pool_addr + pool_used)) when two threads
generate on the same model at once, e.g. the sleep thread naming categories
while a turn streams. LocalLLM must serialize every call itself."""
import threading
import time

from Language_Drive.LLMRunner.llm import LocalLLM


class OverlapDetector:
    def __init__(self):
        self.active = 0
        self.max_active = 0
        self._lock = threading.Lock()

    def _enter(self):
        with self._lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)

    def _exit(self):
        with self._lock:
            self.active -= 1

    def create_chat_completion(self, stream=False, **kw):
        if not stream:
            self._enter()
            time.sleep(0.05)
            self._exit()
            return {"choices": [{"message": {"content": "ok"}}]}

        def gen():
            self._enter()
            try:
                for _ in range(3):
                    time.sleep(0.02)
                    yield {"choices": [{"delta": {"content": "ok"}}]}
            finally:
                self._exit()
        return gen()


def _llm():
    llm = LocalLLM.__new__(LocalLLM)
    llm._llm = OverlapDetector()
    return llm


def test_concurrent_calls_never_overlap_on_the_model():
    llm = _llm()
    calls = [lambda: llm.chat([{"role": "user", "content": "a"}]),
             lambda: llm.chat_stream([{"role": "user", "content": "b"}]),
             lambda: llm.ask("c"),
             lambda: llm.json("d")]
    threads = [threading.Thread(target=f) for f in calls * 3]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert llm._llm.max_active == 1


def test_a_nested_call_on_the_same_thread_does_not_deadlock():
    llm = _llm()

    def on_token(delta):
        llm.chat([{"role": "user", "content": "inner"}])   # e.g. a callback that asks again

    done = []
    t = threading.Thread(target=lambda: done.append(
        llm.chat_stream([{"role": "user", "content": "x"}], on_token=on_token)))
    t.start()
    t.join(timeout=5)
    assert done, "nested generation deadlocked"
