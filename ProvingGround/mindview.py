"""A read-only view of a mind's state on disk (live `state/` or a fork), for
the Mind Console. Opens databases read-only and never creates files, so looking
at a mind can never change it. Every section is fail-soft on its own: a missing
or corrupt file yields an empty section, not an error page.
"""
from __future__ import annotations

import json
import os
import sqlite3

from Core.config import setting

HUBS = setting("ALPHA_CONSOLE_HUB_CONCEPTS", 40, "Most-connected concepts the console lists.")
TURNS = setting("ALPHA_CONSOLE_TURNS", 2000, "Latest turns the console charts.")


def _json(path: str):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _ro(path: str):
    if not os.path.exists(path):
        return None
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def graph_view(state_dir: str, top: int = HUBS) -> dict:
    conn = _ro(os.path.join(state_dir, "alpha_graph_memory.sqlite"))
    if conn is None:
        return {}
    try:
        by_type = dict(conn.execute("SELECT type, COUNT(*) FROM entities GROUP BY type"))
        rel_types = dict(conn.execute("SELECT type, COUNT(*) FROM relations GROUP BY type"))
        n_obs = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
        # most-connected concepts (degree over both directions)
        hubs = conn.execute(
            "SELECT e.name, COUNT(r.id) AS deg FROM entities e"
            " LEFT JOIN relations r ON r.src = e.id OR r.dst = e.id"
            " WHERE e.type = 'concept' GROUP BY e.id ORDER BY deg DESC, e.name LIMIT ?",
            (top,)).fetchall()
        cats = conn.execute(
            "SELECT p.name, COUNT(r.id) FROM entities p"
            " LEFT JOIN relations r ON r.dst = p.id AND r.type = 'is_a'"
            " WHERE p.type = 'category' GROUP BY p.id ORDER BY COUNT(r.id) DESC").fetchall()
        recent = [r[0] for r in conn.execute(
            "SELECT content FROM observations ORDER BY created DESC, id DESC LIMIT 8")]
        # hierarchy depth: longest is_a chain (bounded walk; the graph is small)
        parents: dict[int, list[int]] = {}
        for s, d in conn.execute("SELECT src, dst FROM relations WHERE type = 'is_a'"):
            parents.setdefault(s, []).append(d)
        depth = 0
        for start in list(parents):
            frontier, seen, level = [start], {start}, 0
            while frontier and level < 20:
                nxt = [p for n in frontier for p in parents.get(n, []) if p not in seen]
                seen.update(nxt)
                if nxt:
                    level += 1
                frontier = nxt
            depth = max(depth, level)
        return {
            "entities": by_type, "relations": rel_types, "observations": n_obs,
            "hubs": [{"name": n, "degree": d} for n, d in hubs],
            "categories": [{"name": n, "children": c} for n, c in cats],
            "hierarchy_depth": depth, "recent": recent,
        }
    except Exception as e:
        return {"error": str(e)}
    finally:
        conn.close()


def pc_view(state_dir: str) -> dict:
    path = os.path.join(state_dir, "alpha_pc_net.pt")
    if not os.path.exists(path):
        return {}
    out = {"file_mtime": os.path.getmtime(path), "file_bytes": os.path.getsize(path)}
    try:
        import torch
        data = torch.load(path, map_location="cpu", weights_only=False)
        out["sizes"] = list(data.get("sizes") or [])
        out["eta"] = data.get("eta")
        out["weight_norms"] = [None if w is None else float(w.norm()) for w in data.get("W", [])][1:]
        out["has_baseline"] = data.get("ema_target") is not None
        out["version"] = data.get("version", 1)
        out["n_seen"] = data.get("n_seen")
        num, den = data.get("anchor", (0.0, 0.0))
        if den and data.get("ema_target") is not None:
            out["anchor_weight"] = max(0.0, min(1.0, float(num) / float(den)))
        rb = data.get("replay_len")
        if rb is not None:
            out["replay_len"] = rb
    except Exception as e:
        out["error"] = str(e)
    out["archived_v1"] = os.path.exists(os.path.join(state_dir, "alpha_pc_net.v1.pt"))
    replay = os.path.join(state_dir, "alpha_pc_net_replay.npz")
    if os.path.exists(replay):
        try:
            import numpy as np
            with np.load(replay, allow_pickle=False) as z:
                out["replay_len"] = int(z["cue"].shape[0])
                out["replay_heldout"] = int(z["heldout"].sum()) if "heldout" in z else 0
        except Exception:
            pass
    return out


def telemetry_view(state_dir: str, limit: int = TURNS) -> dict:
    from Core import telemetry
    path = os.path.join(state_dir, "telemetry.sqlite")
    turns = telemetry.read("turn", path=path)[-limit:]
    cons = telemetry.read("consolidation", path=path)[-200:]

    def col(key, sub=None):
        vals = []
        for r in turns:
            v = r.get(key)
            if sub is not None:
                v = v.get(sub) if isinstance(v, dict) else None
            vals.append(v if isinstance(v, (int, float)) and not isinstance(v, bool) else None)
        return vals

    useful = [r.get("useful") for r in turns if r.get("useful") is not None]
    return {
        "turns": len(turns),
        "ts": [r["ts"] for r in turns],
        "series": {
            "surprise": col("surprise"),
            "skill_copy": col("pc", "skill_copy"),
            "skill_mean": col("pc", "skill_mean"),
            "valence": col("valence"),
            "arousal": col("arousal"),
            "thr_recall": col("thr_recall"),
            "thr_encode": col("thr_encode"),
            "thr_bridge": col("thr_bridge"),
            "recalled": col("recalled"),
        },
        "useful_rate": (sum(1 for u in useful if u) / len(useful)) if useful else None,
        "consolidations": [{k: v for k, v in c.items() if k != "kind"} for c in cons],
    }


def inspect_state(state_dir: str) -> dict:
    """Everything the console's Mind tab shows, for one state directory."""
    ident = _json(os.path.join(state_dir, "alpha_identity.json")) or {}
    um = _json(os.path.join(state_dir, "alpha_user_model.json")) or {}
    drives = _json(os.path.join(state_dir, "alpha_drives.json")) or {}
    auto = _json(os.path.join(state_dir, "alpha_autobiography.json"))
    facts = []
    for f in um.get("facts", []) if isinstance(um, dict) else []:
        facts.append(f.get("text") if isinstance(f, dict) else str(f))
    view = {
        "state_dir": state_dir,
        "identity": {k: ident.get(k) for k in ("name", "tagline", "self_narrative", "born_at")},
        "temperament": ident.get("temperament"),
        "user_facts": [f for f in facts if f],
        "drives": (drives.get("levels") if isinstance(drives, dict) else None) or {},
        "thresholds": {k: v.get("value") for k, v in
                       (_json(os.path.join(state_dir, "alpha_thresholds.json")) or {}).items()
                       if isinstance(v, dict)},
        "autobiography_chapters": (len(auto.get("chapters", []))
                                   if isinstance(auto, dict) else 0),
    }
    for name, fn in (("graph", graph_view), ("pc", pc_view), ("telemetry", telemetry_view)):
        try:
            view[name] = fn(state_dir)
        except Exception as e:
            view[name] = {"error": str(e)}
    return view


BRAIN_HOURS = setting("ALPHA_CONSOLE_BRAIN_HOURS", 48, "Hours of activity the Brain tab shows by default.")
LOOKUPS = setting("ALPHA_CONSOLE_LOOKUPS", 50, "Latest web searches the Brain tab lists.")


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _people(state_dir: str, ppl: dict, turns: list) -> dict:
    """Phase 15-C: who Alpha knows, how many lived memories each, and who is talking now."""
    rows, counts = [], {}
    conn = _ro(os.path.join(state_dir, "alpha_graph_memory.sqlite"))
    if conn is not None:
        try:
            counts = dict(conn.execute("SELECT person, COUNT(*) FROM observations WHERE source='lived' "
                                       "GROUP BY person"))
        except sqlite3.Error:
            counts = {}
        finally:
            conn.close()
    for p in (ppl.get("people") or []) if isinstance(ppl, dict) else []:
        rows.append({"id": p.get("id"), "name": p.get("name") or "someone new",
                     "relations": p.get("relations") or [], "memories": counts.get(p.get("id"), 0),
                     "last_seen": p.get("last_seen"), "style_n": (p.get("style") or {}).get("n", 0)})
    last = turns[-1] if turns else {}
    return {"known": rows, "now": last.get("person"), "sure": _num(last.get("person_p"))}


def brain_view(state_dir: str, hours: float = BRAIN_HOURS, now: float | None = None) -> dict:
    """Everything the console's Brain tab shows (Phase 12-B): what each organ
    did over the last `hours`, and where each stands now. Never raises."""
    import time
    from Core import telemetry
    now = time.time() if now is None else now
    since = now - float(hours) * 3600.0
    path = os.path.join(state_dir, "telemetry.sqlite")
    ev = {k: telemetry.read(k, since=since, path=path)
          for k in ("turn", "read", "lookup", "consolidation", "pc", "bench")}

    start = int(since // 3600) * 3600
    n_hours = max(1, int((now - start) // 3600) + 1)
    timeline = {"hour": [start + 3600 * i for i in range(n_hours)],
                **{k: [0] * n_hours for k in ("talk", "read", "search", "sleep", "dream", "bench")}}

    def bump(kind, ts):
        i = int((ts - start) // 3600)
        if 0 <= i < n_hours:
            timeline[kind][i] += 1
    for e in ev["turn"]:
        bump("talk", e["ts"])
    for e in ev["read"]:
        bump("read", e["ts"])
    for e in ev["lookup"]:
        bump("search", e["ts"])
    for e in ev["bench"]:
        bump("bench", e["ts"])
    for e in ev["consolidation"]:
        bump("sleep", e["ts"])
        if e.get("dreamed"):
            bump("dream", e["ts"])

    turns = ev["turn"]
    drive = lambda e, k: _num((e.get("drives") or {}).get(k)) if isinstance(e.get("drives"), dict) else None
    view = {
        "hours": hours,
        "timeline": timeline,
        "feeling": {"ts": [e["ts"] for e in turns],
                    **{k: [_num(e.get(k)) for e in turns] for k in ("valence", "arousal", "mood", "volatility")}},
        "drives": {"ts": [e["ts"] for e in turns],
                   **{k: [drive(e, k) for e in turns] for k in ("curiosity", "boredom", "social")},
                   "interest": [_num(e.get("interest")) for e in turns]},
        "memory": {"ts": [e["ts"] for e in ev["consolidation"]],
                   **{k: [_num((e.get("memory") or {}).get(k)) if isinstance(e.get("memory"), dict) else None
                          for e in ev["consolidation"]] for k in ("observations", "entities", "relations")},
                   **{f"src_{k}": [_num(((e.get("memory") or {}).get("by_source") or {}).get(k))
                                   if isinstance(e.get("memory"), dict) else None for e in ev["consolidation"]]
                      for k in ("lived", "read", "web", "dream", "general")}},
        "predictor": {"ts": [e["ts"] for e in ev["pc"]],
                      **{k: [_num(e.get(k)) for e in ev["pc"]]
                         for k in ("lessons_talk", "lessons_reading", "lessons_replay",
                                   "surprise_reading", "skill_copy")}},
        "lookups": [{k: e.get(k) for k in ("ts", "question", "origin", "subject", "status", "query", "title",
                                           "url", "facts")} for e in reversed(ev["lookup"][-int(LOOKUPS):])],
    }

    ppl = _json(os.path.join(state_dir, "people.json")) or {}
    cur = ppl.get("current") if isinstance(ppl, dict) else None
    view["people"] = _people(state_dir, ppl, turns)
    av_path = os.path.join(state_dir, "people", cur, "aversion.json") if cur else ""
    av = _json(av_path if av_path and os.path.exists(av_path)
               else os.path.join(state_dir, "alpha_aversion.json")) or {}
    marks = av.get("marks", av) if isinstance(av, dict) else {}
    ever = av.get("ever", list(marks)) if isinstance(av, dict) else []
    view["fear"] = sorted(({"concept": c, "fear": float(marks.get(c, 0.0))} for c in set(ever) | set(marks)),
                          key=lambda m: -m["fear"])
    try:
        from Motivation_Drive.Drives.progress import LearningProgress
        best = LearningProgress.load(os.path.join(state_dir, "alpha_progress.json")).best(
            exclude=lambda s: float(marks.get(s, 0.0)) >= 0.2)
        view["curious_about"] = {"subject": best[0], "interest": best[1]} if best else None
    except Exception:
        view["curious_about"] = None
    rows = []
    db = os.path.join(state_dir, "reading.sqlite")
    if os.path.exists(db):
        try:
            conn = _ro(db)
            try:
                for title, n, nxt, status in conn.execute(
                        "SELECT title, n_passages, next_passage, status FROM items ORDER BY title"):
                    rows.append({"book": title, "read": nxt or 0, "of": n, "status": status})
            finally:
                conn.close()
        except Exception:
            pass
    view["reading"] = rows
    return view
