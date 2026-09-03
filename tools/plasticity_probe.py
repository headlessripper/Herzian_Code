"""Phase 7.1 plasticity validation harness.

  python tools/plasticity_probe.py eval   # headless proof (no language model)
  python tools/plasticity_probe.py chat    # live demo through the full mind

`eval` drives the organ exactly as the workspace does - maintaining a
`last_cue`, feeding `learn(prev, cur)` for a scripted turn sequence - and
checks that surprise falls as a pattern repeats and spikes on a novel turn.
`chat` boots the whole mind and prints the internal surprise each turn while
you converse, so the learned signal is observable end to end.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def run_eval() -> int:
    import numpy as np
    from GraphMemory.embeddings import get_default_embedder
    from Cognition.plasticity import FastWeightMemory

    emb = get_default_embedder()
    organ = FastWeightMemory(eta=0.5)

    # A predictable A/B conversation, then a novel turn, then back to the pattern.
    a, b = "hello there, good to see you", "how are you feeling today"
    novel = "quantum chromodynamics governs the confinement of quarks"
    turns = [a, b] * 5 + [novel] + [a, b]

    last = None
    trail = []          # (turn_text, surprise)
    for t in turns:
        cue = np.asarray(emb.embed(t), dtype=np.float32).ravel()
        if last is not None:
            trail.append((t, organ.learn(last, cue)))
        last = cue

    print("\n  surprise trajectory (learned, adapting):")
    for i, (t, s) in enumerate(trail):
        tag = "  <-- NOVEL" if t == novel else ""
        print(f"    {i:2d}  {s:5.3f}  {t[:40]:40}{tag}")
    print("\n  static heuristic would have emitted a flat 1.0 / 0.3 here.\n")

    # Criteria: learning (settled < early) and novelty (spike > settled).
    early = np.mean([s for _, s in trail[:2]])
    settled = np.mean([s for t, s in trail if t in (a, b)][-3:])
    spike = max(s for t, s in trail if t == novel)

    learned = settled < early - 0.15
    spiked = spike > settled + 0.2
    print(f"  early~{early:.3f}  settled~{settled:.3f}  novel-spike~{spike:.3f}")
    print(f"  learning (settled < early): {'PASS' if learned else 'FAIL'}")
    print(f"  novelty  (spike > settled): {'PASS' if spiked else 'FAIL'}")
    ok = learned and spiked
    print(f"\n  VERDICT: {'PASS - plasticity signal adapts' if ok else 'FAIL'}\n")
    return 0 if ok else 1


def run_chat() -> int:
    import Alpha

    captured = {"thoughts": [], "reply": None, "feeling": None}

    def sink(name, value=""):
        if name == "thought":
            captured["thoughts"].append(str(value))
        elif name in ("reply_done", "said"):
            captured["reply"] = str(value)
        elif name == "feeling":
            captured["feeling"] = str(value)

    Alpha.set_event_sink(sink)
    print("booting the mind (loads the language cortex)...")
    brain = Alpha.Brain()
    print("ready. type a line, or /quit.\n")

    while True:
        try:
            line = input("you> ").strip()
        except EOFError:
            break
        if not line or line == "/quit":
            break
        captured["thoughts"].clear()
        captured["reply"] = None
        brain.think(line)
        surprises = [t for t in captured["thoughts"] if t.startswith("surprise ")]
        print(f"alpha> {captured['reply']}")
        meta = []
        if surprises:
            meta.append(", ".join(surprises))
        if captured["feeling"]:
            meta.append(f"feeling={captured['feeling']}")
        if meta:
            print(f"   [{' | '.join(meta)}]")
        print()
    return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    mode = sys.argv[1] if len(sys.argv) > 1 else "eval"
    if mode == "eval":
        return run_eval()
    if mode == "chat":
        return run_chat()
    print(f"unknown mode {mode!r}; use 'eval' or 'chat'")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
