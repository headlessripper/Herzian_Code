import json
import os

from Memory_Drive.GraphMemory.embeddings import HashingEmbedder

from Alpha_Code.gym.theme import correct_solution, make_task, naive_solution
from Alpha_Code.instruments.cortex import Cortex, CortexReply, ToolCall, Usage
from Alpha_Code.instruments.tools import Workspace

VALID = json.dumps({"situation": "adding a variant palette built with an existing helper",
                    "mistake": "the helper changed the shared base palette in place",
                    "rule": "copy shared module-level data before passing it to a helper that may modify it",
                    "check": "the original palette is unchanged after building the new one"})


def emb():
    return HashingEmbedder(dim=256)


def write(root, files):
    for rel, text in files.items():
        p = os.path.join(str(root), rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    return Workspace(str(root))


def reply(content="", calls=(), tokens=10):
    return CortexReply(content, [ToolCall(f"c{i}", n, a) for i, (n, a) in enumerate(calls)], Usage(tokens, tokens, 1))


class FakeCortex(Cortex):
    """Replies from a script in order; then 'done'. Records every message list."""

    def __init__(self, script):
        super().__init__()
        self.script, self.seen = list(script), []

    @property
    def model_id(self):
        return "fake"

    def chat(self, messages, tools=None, max_tokens=None, temperature=None):
        self.seen.append([dict(m) for m in messages])
        return self.script.pop(0) if self.script else reply("done")


class FakeInternal:
    model_id = "internal:fake"

    def __init__(self, text=VALID):
        self.text = text

    def complete(self, messages, max_tokens):
        return self.text, Usage(5, 5, 1)


class ScriptedCortex(Cortex):
    """Writes the naive solution unless the system message carries lessons."""

    def __init__(self):
        super().__init__()
        self.calls = 0

    @property
    def model_id(self):
        return "scripted"

    def chat(self, messages, tools=None, max_tokens=None, temperature=None):
        self.calls += 1
        if any(m["role"] == "tool" for m in messages) or messages[-1]["role"] == "user" and len(messages) > 2:
            return reply("done")
        phase = "B" if self.seed % 2 else "A"
        t = make_task(self.seed, phase)
        sol = correct_solution(t) if "Lessons from your own past experience" in messages[0]["content"] else naive_solution(t)
        (path, content), = sol.items()
        return reply("", [("write_file", {"path": path, "content": content})])
