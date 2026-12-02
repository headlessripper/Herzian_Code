/** Herzian's mark: an H whose crossbar is one period of a wave (branding/make_icons.py draws the same geometry). */
export function HerzianMark({ size = "62%" }: { size?: number | string }) {
  return (
    <svg viewBox="200 210 624 604" width={size} height={size} aria-hidden fill="currentColor" stroke="currentColor" style={{ display: "block" }}>
      <rect x="252" y="262" width="100" height="500" rx="50.0" /><rect x="672" y="262" width="100" height="500" rx="50.0" />
      <path d="M302 512 C372 432 442 432 512 512 C582 592 652 592 722 512" fill="none" strokeWidth={72} strokeLinecap="round" />
    </svg>
  );
}
