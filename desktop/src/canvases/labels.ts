// Map-style label placement for the 3D memory graph: when labels collide on screen, the more important one wins.

export interface Box { left: number; top: number; right: number; bottom: number }
export interface Candidate { id: string; p: number; r: Box }

/** Breathing room between labels (px). */
const GAP_X = 6, GAP_Y = 3;

/** The ids that may show: highest priority first, each kept only if it touches none already kept. */
export function cull(items: Candidate[]): Set<string> {
  const kept: Box[] = [];
  const out = new Set<string>();
  for (const it of [...items].sort((a, b) => b.p - a.p)) {
    const r = it.r;
    if (r.right - r.left <= 0 || r.bottom - r.top <= 0) continue;
    const hit = kept.some(k => r.left < k.right + GAP_X && r.right > k.left - GAP_X && r.top < k.bottom + GAP_Y && r.bottom > k.top - GAP_Y);
    if (!hit) { kept.push(r); out.add(it.id); }
  }
  return out;
}
