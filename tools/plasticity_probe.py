"""Phase 7.2 plasticity validation harness.

  python tools/plasticity_probe.py eval   # headless proof (no language model)
  python tools/plasticity_probe.py chat    # live demo through the full mind

`eval` drives the predictive-coding organ (and the 7.1 FastWeight organ, for
comparison) exactly as the workspace does - maintaining a `last_cue`, feeding
`learn(prev, cur)` for a scripted turn sequence - and checks that surprise
falls as a pattern repeats and spikes on a novel turn. It also asserts the
predictive-coding organ's weights land on CUDA when available.
`chat` boots the whole mind and prints the internal surprise each turn while
you converse, so the learned signal is observable end to end.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def run_eval() -> int:
    import numpy as np
    from Memory_Drive.GraphMemory.embeddings import get_default_embedder
    from Memory_Drive.Plasticity.plasticity import FastWeightMemory
    from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory

    emb = get_default_embedder()
    pc = PredictiveCodingMemory()          # GPU when available
    fw = FastWeightMemory(eta=0.5)         # the 7.1 organ, for comparison

    print(f"\n  predictive-coding organ on: {pc.device}")
    try:
        import torch
    except Exception as e:
        torch = None
        cuda_ok = True
        print(f"  CUDA check note: {e}")

    if torch is not None:
        if torch.cuda.is_available():
            cuda_ok = bool(pc.W[1].is_cuda)
            if cuda_ok:
                print("  CUDA assertion: PASS (weights on GPU)")
            else:
                print("  CUDA assertion: FAIL (weights not on GPU despite CUDA available)")
        else:
            cuda_ok = True
            print("  CUDA not available - PC running on CPU (assertion skipped)")

    a, b = "hello there, good to see you", "how are you feeling today"
    novel = "quantum chromodynamics governs the confinement of quarks"
    turns = [a, b] * 6 + [novel] + [a, b]

    def drive(organ):
        last, trail = None, []
        for tx in turns:
            cue = np.asarray(emb.embed(tx), dtype=np.float32).ravel()
            if last is not None:
                trail.append((tx, organ.learn(last, cue)))
            last = cue
        return trail

    pc_trail = drive(pc)
    fw_trail = drive(fw)

    print("\n  surprise trajectory (PC vs FastWeight):")
    print(f"    {'#':>2}  {'PC':>6}  {'FW':>6}  turn")
    for i, ((tx, ps), (_, fs)) in enumerate(zip(pc_trail, fw_trail)):
        tag = "  <-- NOVEL" if tx == novel else ""
        print(f"    {i:2d}  {ps:6.3f}  {fs:6.3f}  {tx[:34]:34}{tag}")
    print("\n  static heuristic would have emitted a flat 1.0 / 0.3 here.\n")

    def verdict(trail, label):
        early = np.mean([s for _, s in trail[:2]])
        settled = np.mean([s for t, s in trail if t in (a, b)][-3:])
        spike = max(s for t, s in trail if t == novel)
        learned = settled < early - 0.15
        spiked = spike > settled + 0.2
        print(f"  [{label}] early~{early:.3f} settled~{settled:.3f} spike~{spike:.3f} "
              f"| learning {'PASS' if learned else 'FAIL'} | novelty {'PASS' if spiked else 'FAIL'}")
        return learned and spiked

    pc_ok = verdict(pc_trail, "PC")
    verdict(fw_trail, "FW")
    ok = pc_ok and cuda_ok
    print(f"\n  VERDICT: {'PASS - GPU predictive-coding organ adapts' if ok else 'FAIL'}\n")
    return 0 if ok else 1


def run_chat() -> int:
    from Core import Alpha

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
