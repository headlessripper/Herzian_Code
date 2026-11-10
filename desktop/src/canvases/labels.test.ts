// @vitest-environment node
import { cull } from "./labels";

const box = (left: number, top: number, w = 80, h = 14) => ({ left, top, right: left + w, bottom: top + h });

test("overlapping labels: only the more important one shows", () => {
  const shown = cull([
    { id: "weak", p: 0.2, r: box(10, 10) },
    { id: "strong", p: 0.9, r: box(30, 12) },
    { id: "apart", p: 0.1, r: box(300, 300) },
  ]);
  expect([...shown].sort()).toEqual(["apart", "strong"]);
});

test("labels with no size (behind the camera) are skipped", () => {
  expect([...cull([{ id: "gone", p: 1, r: box(0, 0, 0, 0) }])]).toEqual([]);
});
