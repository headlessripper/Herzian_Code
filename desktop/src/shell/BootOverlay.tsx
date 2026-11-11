/** The booting screen: shown while the sidecar is starting or Alpha's mind is still loading.
 *  A small motion graphic (a rocket climbing through streaking stars) with what is booting now. */
export function BootOverlay({ title, detail, failed = false }: { title: string; detail: string; failed?: boolean }) {
  return (
    <div className={failed ? "boot failed" : "boot"} role="status" aria-live="polite" aria-label={title}>
      <div className="boot-stage" aria-hidden="true">
        <div className="boot-stars">
          {Array.from({ length: 18 }, (_, i) => (
            <span key={i} style={{ left: `${(i * 37) % 100}%`, animationDelay: `${-(i * 0.23) % 1.6}s`, height: `${10 + (i * 7) % 26}px` }} />
          ))}
        </div>
        <div className="boot-orbit" />
        <svg className="boot-rocket" viewBox="0 0 120 220" width="120" height="220">
          <defs>
            <linearGradient id="boot-body" x1="0" x2="1">
              <stop offset="0" stopColor="var(--text-2, #d4d4d8)" />
              <stop offset="0.55" stopColor="var(--text, #fafafa)" />
              <stop offset="1" stopColor="var(--text-3, #a1a1aa)" />
            </linearGradient>
            <linearGradient id="boot-flame" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="#fff7d6" />
              <stop offset="0.35" stopColor="var(--acc, #F5B544)" />
              <stop offset="1" stopColor="var(--acc, #F5B544)" stopOpacity="0" />
            </linearGradient>
          </defs>
          <g className="boot-flame">
            <path d="M44 150 Q60 215 76 150 Z" fill="url(#boot-flame)" />
            <path d="M51 150 Q60 190 69 150 Z" fill="#fffbe8" opacity="0.9" />
          </g>
          <path d="M60 10 C86 34 92 82 88 132 L32 132 C28 82 34 34 60 10 Z" fill="url(#boot-body)" />
          <path d="M60 10 C72 21 79 35 83 50 L37 50 C41 35 48 21 60 10 Z" fill="var(--acc, #F5B544)" />
          <circle cx="60" cy="78" r="13" fill="var(--bg, #09090B)" stroke="var(--acc, #F5B544)" strokeWidth="4" />
          <text x="60" y="84" textAnchor="middle" fontSize="16" fontFamily="var(--serif, serif)" fill="var(--acc, #F5B544)">α</text>
          <path d="M32 104 L14 146 L32 138 Z" fill="var(--acc, #F5B544)" />
          <path d="M88 104 L106 146 L88 138 Z" fill="var(--acc, #F5B544)" />
          <rect x="44" y="130" width="32" height="12" rx="3" fill="var(--text-3, #a1a1aa)" />
        </svg>
        <div className="boot-smoke">
          {Array.from({ length: 6 }, (_, i) => <span key={i} style={{ animationDelay: `${-i * 0.35}s`, left: `${42 + (i % 3) * 8}%` }} />)}
        </div>
      </div>
      <h1 className="boot-title">{title}{!failed && <span className="boot-dots"><i>.</i><i>.</i><i>.</i></span>}</h1>
      <p className="boot-detail">{detail}</p>
      {!failed && <div className="boot-bar"><span /></div>}
    </div>
  );
}
