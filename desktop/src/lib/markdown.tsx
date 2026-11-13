import hljs from "highlight.js/lib/common";
import { Fragment, useMemo, type ReactNode } from "react";

/**
 * Markdown, rendered as React elements (never as HTML, so nothing in a model card can run script): headings,
 * paragraphs, lists (nested, numbered, task boxes), block quotes, tables, rules, fenced code with highlighting,
 * inline code, bold, italics, strike, links and images. The little HTML that model cards use (<img>, <a>, <br>,
 * <h1>, <b>, <details>) is turned into its Markdown first; other tags are dropped. Relative links and images
 * resolve against `base` (and `imgBase` for images).
 */
export function Markdown({ text, base = "", imgBase, onLink, className = "md" }: {
  text: string; base?: string; imgBase?: string; onLink?: (url: string) => void; className?: string;
}) {
  const blocks = useMemo(() => parse(fromHtml(text)), [text]);
  const ctx: Ctx = { base, imgBase: imgBase ?? base, onLink };
  return <div className={className}>{blocks.map((b, i) => <Block key={i} b={b} ctx={ctx} />)}</div>;
}

type Ctx = { base: string; imgBase: string; onLink?: (url: string) => void };
type ListItem = { text: string; children: B[]; check?: boolean };
type B =
  | { t: "h"; level: number; text: string }
  | { t: "p"; text: string }
  | { t: "code"; lang: string; text: string }
  | { t: "quote"; children: B[] }
  | { t: "list"; ordered: boolean; start: number; items: ListItem[] }
  | { t: "table"; head: string[]; align: ("left" | "right" | "center" | undefined)[]; rows: string[][] }
  | { t: "hr" };

/** The HTML model cards use, as Markdown. Code fences are left alone. */
export function fromHtml(src: string): string {
  return src.split(/(```[\s\S]*?```|~~~[\s\S]*?~~~)/g).map((seg, i) => (i % 2 ? seg : seg
    .replace(/<!--[\s\S]*?-->/g, "")
    .replace(/<img\b([^>]*)\/?>/gi, (_, a: string) => {
      const src = attr(a, "src"), alt = attr(a, "alt") ?? "", w = attr(a, "width");
      return src ? `![${alt}](${src}${w ? ` "w=${w}"` : ""})` : "";
    })
    .replace(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi, (_, a: string, inner: string) => {
      const href = attr(a, "href");
      return href ? `[${inner.trim()}](${href})` : inner;
    })
    .replace(/<br\s*\/?>/gi, "  \n")
    .replace(/<h([1-6])\b[^>]*>([\s\S]*?)<\/h\1>/gi, (_, n: string, inner: string) => `\n${"#".repeat(Number(n))} ${inner.trim()}\n`)
    .replace(/<\/?(b|strong)>/gi, "**").replace(/<\/?(i|em)>/gi, "*").replace(/<\/?code>/gi, "`")
    .replace(/<summary\b[^>]*>([\s\S]*?)<\/summary>/gi, "\n**$1**\n")
    .replace(/<\/?(p|div|center|details|span|sup|sub|font|table|thead|tbody|tr|td|th|picture|source|video|section|figure|figcaption)\b[^>]*>/gi, "\n")
    .replace(/<\/?[a-z][^>]*>/gi, "")
    .replace(/&nbsp;/g, " ").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, "\"").replace(/&#39;/g, "'")
  )).join("");
}

function attr(attrs: string, name: string): string | undefined {
  const m = new RegExp(`\\b${name}\\s*=\\s*("([^"]*)"|'([^']*)'|([^\\s>]+))`, "i").exec(attrs);
  return m ? (m[2] ?? m[3] ?? m[4]) : undefined;
}

const FENCE = /^(\s{0,3})(```+|~~~+)\s*([\w+#.-]*)/;
const LIST = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/;

/** Markdown text into blocks. */
export function parse(src: string): B[] {
  const lines = src.replace(/\r\n?/g, "\n").replace(/\t/g, "    ").split("\n");
  const out: B[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    const f = FENCE.exec(line);
    if (f) {
      const fence = f[2], body: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trimStart().startsWith(fence)) body.push(lines[i++]);
      i++;
      out.push({ t: "code", lang: f[3].toLowerCase(), text: body.join("\n") });
      continue;
    }
    const h = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line);
    if (h) { out.push({ t: "h", level: h[1].length, text: h[2] }); i++; continue; }
    if (/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(line)) { out.push({ t: "hr" }); i++; continue; }
    if (/^\s{0,3}>/.test(line)) {
      const body: string[] = [];
      while (i < lines.length && lines[i].trim() && /^\s{0,3}>/.test(lines[i])) body.push(lines[i++].replace(/^\s{0,3}>\s?/, ""));
      out.push({ t: "quote", children: parse(body.join("\n")) });
      continue;
    }
    if (line.includes("|") && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(lines[i + 1])) {
      const cells = (l: string) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split(/(?<!\\)\|/).map(c => c.trim().replace(/\\\|/g, "|"));
      const head = cells(line);
      const align = cells(lines[i + 1]).map(c => (c.startsWith(":") && c.endsWith(":") ? "center" : c.endsWith(":") ? "right" : c.startsWith(":") ? "left" : undefined));
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) rows.push(cells(lines[i++]));
      out.push({ t: "table", head, align, rows });
      continue;
    }
    if (LIST.test(line)) {
      const [list, next] = parseList(lines, i);
      out.push(list);
      i = next;
      continue;
    }
    const setext = i + 1 < lines.length ? /^\s{0,3}(=+|-+)\s*$/.exec(lines[i + 1]) : null;
    if (setext && !LIST.test(line)) { out.push({ t: "h", level: setext[1][0] === "=" ? 1 : 2, text: line.trim() }); i += 2; continue; }
    const para: string[] = [];
    while (i < lines.length && lines[i].trim() && !FENCE.test(lines[i]) && !/^\s{0,3}(#{1,6}\s|>)/.test(lines[i])
      && !LIST.test(lines[i]) && !/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(lines[i])) {
      if (para.length && i + 1 < lines.length && lines[i].includes("|") && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) break;
      para.push(lines[i++]);
    }
    if (!para.length) { out.push({ t: "p", text: lines[i++] }); continue; }
    out.push({ t: "p", text: para.join("\n") });
  }
  return out;
}

function parseList(lines: string[], start: number): [B, number] {
  const first = LIST.exec(lines[start])!;
  const indent = first[1].length, ordered = /\d/.test(first[2]);
  const items: ListItem[] = [];
  let i = start;
  while (i < lines.length) {
    const m = LIST.exec(lines[i]);
    if (m && m[1].length === indent && /\d/.test(m[2]) !== ordered) break;     // a list of the other kind starts
    if (!m || m[1].length !== indent) {
      if (m && m[1].length < indent) break;
      if (!m && lines[i].trim() === "" && i + 1 < lines.length && LIST.test(lines[i + 1]) && LIST.exec(lines[i + 1])![1].length >= indent) { i++; continue; }
      if (!m || m[1].length < indent) break;
    }
    if (m && m[1].length === indent) {
      let text = m[3];
      let check: boolean | undefined;
      const box = /^\[([ xX])\]\s+(.*)$/.exec(text);
      if (box) { check = box[1] !== " "; text = box[2]; }
      i++;
      const sub: string[] = [];
      while (i < lines.length && lines[i].trim() && !(LIST.test(lines[i]) && LIST.exec(lines[i])![1].length <= indent)) {
        const ind = lines[i].length - lines[i].trimStart().length;
        if (ind > indent) sub.push(lines[i].slice(Math.min(ind, indent + 2)));
        else text += " " + lines[i].trim();
        i++;
      }
      items.push({ text, children: sub.length ? parse(sub.join("\n")) : [], check });
      continue;
    }
    // a deeper item right after this one's text belongs to the previous item
    const [nested, next] = parseList(lines, i);
    if (items.length) items[items.length - 1].children.push(nested);
    i = next;
  }
  return [{ t: "list", ordered, start: ordered ? parseInt(first[2], 10) || 1 : 1, items }, i];
}

function resolve(url: string, base: string): string {
  const u = url.trim();
  if (/^(https?:|mailto:|data:image\/)/i.test(u)) return u;
  if (/^[a-z]+:/i.test(u)) return "";                       // javascript:, file: and friends are not followed
  if (u.startsWith("#") || !base) return u.startsWith("#") ? u : "";
  try { return new URL(u.replace(/^\.\//, ""), base.endsWith("/") ? base : base + "/").href; } catch { return ""; }
}

function Block({ b, ctx }: { b: B; ctx: Ctx }): ReactNode {
  switch (b.t) {
    case "h": {
      const H = `h${Math.min(6, b.level)}` as "h1";
      return <H>{inline(b.text, ctx)}</H>;
    }
    case "p": return <p>{inline(b.text, ctx)}</p>;
    case "hr": return <hr />;
    case "quote": return <blockquote>{b.children.map((c, i) => <Block key={i} b={c} ctx={ctx} />)}</blockquote>;
    case "code": return <CodeBlock lang={b.lang} text={b.text} />;
    case "list": {
      const L = b.ordered ? "ol" : "ul";
      return (
        <L start={b.ordered && b.start !== 1 ? b.start : undefined}>
          {b.items.map((it, i) => (
            <li key={i} className={it.check != null ? "task" : undefined}>
              {it.check != null && <input type="checkbox" checked={it.check} readOnly aria-label={it.check ? "done" : "not done"} />}
              {inline(it.text, ctx)}
              {it.children.map((c, j) => <Block key={j} b={c} ctx={ctx} />)}
            </li>
          ))}
        </L>
      );
    }
    case "table": return (
      <div className="md-table">
        <table>
          <thead><tr>{b.head.map((h, i) => <th key={i} style={{ textAlign: b.align[i] }}>{inline(h, ctx)}</th>)}</tr></thead>
          <tbody>{b.rows.map((r, i) => <tr key={i}>{b.head.map((_, j) => <td key={j} style={{ textAlign: b.align[j] }}>{inline(r[j] ?? "", ctx)}</td>)}</tr>)}</tbody>
        </table>
      </div>
    );
  }
}

function CodeBlock({ lang, text }: { lang: string; text: string }) {
  const html = useMemo(() => {
    try {
      return lang && hljs.getLanguage(lang) ? hljs.highlight(text, { language: lang }).value : hljs.highlightAuto(text).value;
    } catch { return null; }
  }, [lang, text]);
  return (
    <div className="md-code">
      {lang && <span className="md-lang">{lang}</span>}
      {/* highlight.js escapes the code it is given; nothing else is set as HTML */}
      {html != null ? <pre><code className="hljs" dangerouslySetInnerHTML={{ __html: html }} /></pre> : <pre><code>{text}</code></pre>}
    </div>
  );
}

// ---- inline ------------------------------------------------------------------------------------------------
const INLINE = /(`+)([\s\S]*?[^`])\1(?!`)|!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?(?:\s+"([^"]*)")?\s*\)|\[((?:[^[\]]|\[[^\]]*\])*)\]\(\s*<?([^)\s>]+)>?(?:\s+"[^"]*")?\s*\)|<(https?:\/\/[^>\s]+)>|(\*\*|__)(?=\S)([\s\S]*?\S)\9|(\*|_)(?=\S)([\s\S]*?\S)\11(?![\w*])|~~(?=\S)([\s\S]*?\S)~~|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])|( {2,}\n|\\\n)/g;

export function inline(text: string, ctx: Ctx): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0, k = 0;
  INLINE.lastIndex = 0;
  const src = text;
  for (let m = INLINE.exec(src); m; m = INLINE.exec(src)) {
    if (m.index > last) out.push(<Fragment key={k++}>{src.slice(last, m.index).replace(/\\([\\`*_{}[\]()#+\-.!|~])/g, "$1")}</Fragment>);
    last = m.index + m[0].length;
    if (m[1]) out.push(<code key={k++}>{m[2].trim()}</code>);
    else if (m[4] !== undefined) {
      const url = resolve(m[4], ctx.imgBase);
      const w = /^w=(\d+)/.exec(m[5] ?? "")?.[1];
      if (url) out.push(<img key={k++} src={url} alt={m[3]} loading="lazy" referrerPolicy="no-referrer" style={w ? { width: Math.min(Number(w), 720) } : undefined} />);
    } else if (m[7] !== undefined) {
      const url = resolve(m[7], ctx.base);
      out.push(<Link key={k++} url={url} ctx={ctx}>{inlineNested(m[6], ctx)}</Link>);
    } else if (m[8]) out.push(<Link key={k++} url={m[8]} ctx={ctx}>{m[8]}</Link>);
    else if (m[9]) out.push(<strong key={k++}>{inlineNested(m[10], ctx)}</strong>);
    else if (m[11]) out.push(<em key={k++}>{inlineNested(m[12], ctx)}</em>);
    else if (m[13] !== undefined) out.push(<del key={k++}>{inlineNested(m[13], ctx)}</del>);
    else if (m[14]) out.push(<Link key={k++} url={m[14]} ctx={ctx}>{m[14]}</Link>);
    else if (m[15]) out.push(<br key={k++} />);
  }
  if (last < src.length) out.push(<Fragment key={k++}>{src.slice(last).replace(/\\([\\`*_{}[\]()#+\-.!|~])/g, "$1")}</Fragment>);
  return out;
}

/** Inline parse of a span inside another (the regex is global, so its position is saved and restored). */
function inlineNested(text: string, ctx: Ctx): ReactNode[] {
  const at = INLINE.lastIndex;
  const r = inline(text, ctx);
  INLINE.lastIndex = at;
  return r;
}

function Link({ url, ctx, children }: { url: string; ctx: Ctx; children: ReactNode }) {
  if (!url) return <>{children}</>;
  if (url.startsWith("#")) return <a href={url}>{children}</a>;
  return (
    <a href={url} target="_blank" rel="noreferrer noopener" title={url}
      onClick={ctx.onLink ? e => { e.preventDefault(); ctx.onLink!(url); } : undefined}>{children}</a>
  );
}
