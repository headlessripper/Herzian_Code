/** Grid positions for cards past the ones the board places (canvases with more nodes than the board drew). */
export function gridAt(i: number, cols: number, x0: number, y0: number, dx: number, dy: number) {
  return { x: x0 + (i % cols) * dx, y: y0 + Math.floor(i / cols) * dy };
}
