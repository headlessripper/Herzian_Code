"""What the person attaches to a message, made readable for the model.

Images go to the model as images (a vision model sees them; others are told the file is there). PDFs, Word,
PowerPoint, Excel and OpenDocument files are read to text; code, text, CSV, JSON and other text files are quoted;
a folder is listed; anything else is named with its size and path so Alpha can open it with its tools. Files the
person pastes or drops without a path on disk (a screenshot from the clipboard) are saved first (save_upload)."""
from __future__ import annotations

import base64
import io
import mimetypes
import os
import re
import time
import uuid
import zipfile
from dataclasses import dataclass, field

from Core.config import setting

FILE_CHARS = setting("HERZIAN_ATTACH_FILE_CHARS", 40000, "Characters of one attached file the model reads.")
TOTAL_CHARS = setting("HERZIAN_ATTACH_TOTAL_CHARS", 120000, "Characters of all of a message's attachments the model reads.")
IMAGE_MAX_PX = setting("HERZIAN_ATTACH_IMAGE_MAX_PX", 1568, "Longest side an attached image is scaled to before the model sees it.")
IMAGES_MAX = setting("HERZIAN_ATTACH_IMAGES_MAX", 8, "Images of one message the model sees.")
UPLOAD_MAX_MB = setting("HERZIAN_ATTACH_UPLOAD_MAX_MB", 200, "Largest file the app accepts by paste or drop, in MB.")
ARTIFACT_MAX_CHARS = setting("HERZIAN_ATTACH_ARTIFACT_MAX_CHARS", 5_000_000,
                             "Most characters of one attached document kept as an artifact (read in parts).")
ARCHIVE_LIST_MAX = setting("HERZIAN_ATTACH_ARCHIVE_LIST_MAX", 400, "Entries of an attached zip archive listed in its index.")
LIST_MAX = setting("HERZIAN_ATTACH_LIST_MAX", 200, "Entries of an attached folder that are listed.")

IMAGE = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".ico", ".heic"}
OFFICE = {".docx", ".pptx", ".xlsx", ".odt", ".odp", ".ods"}


@dataclass
class Digest:
    text: str = ""
    images: list[dict] = field(default_factory=list)       # OpenAI image_url parts
    items: list[dict] = field(default_factory=list)        # what each attachment was, for the transcript


def kind(path: str) -> str:
    if os.path.isdir(path):
        return "folder"
    ext = os.path.splitext(path)[1].lower()
    if ext in IMAGE:
        return "image"
    if ext in (".zip", ".jar", ".whl") and zipfile.is_zipfile(path):
        return "archive"
    if ext == ".pdf":
        return "pdf"
    if ext in OFFICE:
        return "document"
    return "text" if _is_text(path) else "file"


def _is_text(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            head = f.read(8192)
    except OSError:
        return False
    if b"\0" in head:
        return False
    try:
        head.decode("utf-8")
        return True
    except UnicodeDecodeError as e:
        return e.start > len(head) - 4          # a character cut at the end of the sample


def _size(n: int) -> str:
    return f"{n / 2**20:.1f} MB" if n >= 2**20 else f"{n / 1024:.0f} KB" if n >= 1024 else f"{n} B"


def image_part(path: str) -> dict:
    """The image as a data URL, scaled so its longest side is IMAGE_MAX_PX (Pillow when present)."""
    mime = mimetypes.guess_type(path)[0] or "image/png"
    data = open(path, "rb").read()
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        if max(im.size) > IMAGE_MAX_PX or mime not in ("image/png", "image/jpeg", "image/webp", "image/gif"):
            im.thumbnail((IMAGE_MAX_PX, IMAGE_MAX_PX))
            out = io.BytesIO()
            if im.mode in ("RGBA", "LA", "P"):
                im.convert("RGBA").save(out, "PNG")
                mime = "image/png"
            else:
                im.convert("RGB").save(out, "JPEG", quality=88)
                mime = "image/jpeg"
            data = out.getvalue()
    except Exception:
        pass
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode()}"}}


def preview(path: str, px: int = 96) -> str:
    """A small data URL thumbnail of an image, for the composer's chips ("" when it cannot be read)."""
    try:
        from PIL import Image
        im = Image.open(path)
        im.thumbnail((px, px))
        out = io.BytesIO()
        im.convert("RGBA").save(out, "PNG")
        return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()
    except Exception:
        return ""


def _pages_fallback(path: str):
    """PDF text without pypdf: PyMuPDF when it is there; else the text operators of uncompressed or
    Flate-compressed content streams (most text PDFs), so a missing library never means an unread PDF."""
    try:
        import fitz                                     # PyMuPDF
        with fitz.open(path) as doc:
            return [pg.get_text() for pg in doc]
    except ImportError:
        pass
    import zlib
    raw = open(path, "rb").read()
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
        data = m.group(1)
        try:
            data = zlib.decompress(data)
        except zlib.error:
            pass
        bits = re.findall(rb"\((.*?)(?<!\\)\)\s*Tj|\[(.*?)\]\s*TJ", data, re.S)
        txt = []
        for tj, arr in bits:
            if tj:
                txt.append(tj)
            else:
                txt.extend(re.findall(rb"\((.*?)(?<!\\)\)", arr, re.S))
        if txt:
            out.append(b" ".join(txt).replace(b"\\(", b"(").replace(b"\\)", b")").decode("latin-1", "replace"))
    return out


def pdf_text(path: str, limit: int | None = None) -> str:
    try:
        from pypdf import PdfReader
        texts = (p.extract_text() or "" for p in PdfReader(path).pages)
    except ImportError:
        texts = iter(_pages_fallback(path))
    pages, total = [], 0
    for i, t in enumerate(texts, 1):
        t = (t or "").strip()
        pages.append(f"[page {i}]\n{t}")
        total += len(t)
        if total > (FILE_CHARS if limit is None else limit):
            break
    text = "\n\n".join(pages)
    return text if text.replace("[page", "").strip() else "(no text layer: the PDF may be scanned images)"


def office_text(path: str, limit: int | None = None) -> str:
    """Text of a Word, PowerPoint, Excel or OpenDocument file, read from its XML (no Office needed)."""
    ext = os.path.splitext(path)[1].lower()
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if ext == ".docx":
            parts = ["word/document.xml"] + sorted(n for n in names if re.match(r"word/(header|footer|footnotes)\d*\.xml", n))
        elif ext == ".pptx":
            parts = sorted((n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)), key=lambda n: int(re.findall(r"\d+", n)[-1]))
        elif ext == ".xlsx":
            return _xlsx(z, names, limit)
        else:
            parts = ["content.xml"]
        out = []
        for i, n in enumerate(parts, 1):
            if n not in names:
                continue
            xml = z.read(n).decode("utf-8", "replace")
            xml = re.sub(r"</(w:p|a:p|text:p|text:h)>", "\n", xml)
            xml = re.sub(r"<(w:tab|w:br|text:tab|text:line-break)[^>]*/>", " ", xml)
            t = _unescape(re.sub(r"<[^>]+>", "", xml))
            t = re.sub(r"\n{3,}", "\n\n", t).strip()
            out.append(f"[slide {i}]\n{t}" if ext == ".pptx" else t)
        return "\n\n".join(x for x in out if x)


def _xlsx(z: zipfile.ZipFile, names: list[str], limit: int | None = None) -> str:
    shared = []
    if "xl/sharedStrings.xml" in names:
        for si in re.findall(r"<si>(.*?)</si>", z.read("xl/sharedStrings.xml").decode("utf-8", "replace"), re.S):
            shared.append(_unescape("".join(re.findall(r"<t[^>]*>(.*?)</t>", si, re.S))))
    out = []
    for n in sorted(x for x in names if re.match(r"xl/worksheets/sheet\d+\.xml$", x)):
        rows = []
        for row in re.findall(r"<row[^>]*>(.*?)</row>", z.read(n).decode("utf-8", "replace"), re.S):
            cells = []
            for attrs, body in re.findall(r"<c([^>]*)>(.*?)</c>", row, re.S):
                v = re.search(r"<v>(.*?)</v>", body, re.S)
                inline = re.search(r"<t[^>]*>(.*?)</t>", body, re.S)
                val = v.group(1) if v else inline.group(1) if inline else ""
                if 't="s"' in attrs and val.isdigit() and int(val) < len(shared):
                    val = shared[int(val)]
                cells.append(_unescape(val))
            rows.append("\t".join(cells))
            if sum(len(r) for r in rows) > (FILE_CHARS if limit is None else limit):
                break
        out.append(f"[{os.path.basename(n)[:-4]}]\n" + "\n".join(rows))
    return "\n\n".join(out)


def _unescape(s: str) -> str:
    return (s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&"))


def archive_index(path: str) -> str:
    """A zip's structure instead of its bytes: folders, files with sizes, and the manifests that say what it is."""
    with zipfile.ZipFile(path) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        rows = [f"{i.filename}  ({_size(i.file_size)})" for i in infos[:int(ARCHIVE_LIST_MAX)]]
        more = f"\n… {len(infos) - int(ARCHIVE_LIST_MAX)} more files" if len(infos) > int(ARCHIVE_LIST_MAX) else ""
        manifests = [i for i in infos if os.path.basename(i.filename).lower() in
                     ("readme.md", "readme.txt", "readme", "package.json", "pyproject.toml", "cargo.toml", "go.mod",
                      "requirements.txt", "setup.py", "pom.xml", "build.gradle")][:4]
        heads = []
        for i in manifests:
            try:
                heads.append(f"[{i.filename}]\n" + z.read(i).decode("utf-8", "replace")[:3000])
            except Exception:
                continue
    exts: dict[str, int] = {}
    for i in infos:
        e = os.path.splitext(i.filename)[1].lower() or "(none)"
        exts[e] = exts.get(e, 0) + 1
    kinds = ", ".join(f"{k} x{v}" for k, v in sorted(exts.items(), key=lambda kv: -kv[1])[:12])
    return (f"{len(infos)} files ({kinds}).\n" + "\n".join(rows) + more
            + ("\n\n" + "\n\n".join(heads) if heads else "")
            + "\n(Unpack it with run_command or extract_archive into a folder to work on its files.)")


def digest(paths: list[str], vision: bool = True, store=None, budget_chars: int | None = None, see=None) -> Digest:
    """Everything attached, as text the model reads and images it sees.

    `budget_chars`: how much text the message may carry inline (sized to the model's window, artifacts.py);
    a document bigger than its share becomes an artifact in `store`, read back in parts. `see`: the vision
    specialist, for a model without vision (an image then arrives as its description, never as nothing)."""
    total = int(TOTAL_CHARS if budget_chars is None else budget_chars)
    d, budget = Digest(), total
    texty = sum(1 for p in paths if os.path.isfile(p) and kind(p) in ("pdf", "document", "text")) or 1
    share = max(4000, total // texty)
    blocks = []
    for p in paths:
        p = os.path.abspath(os.path.expanduser(p))
        name = os.path.basename(p.rstrip("\\/")) or p
        if not os.path.exists(p):
            blocks.append(f"### {name}\n(not found at {p})")
            d.items.append({"path": p, "name": name, "kind": "missing"})
            continue
        k = kind(p)
        size = os.path.getsize(p) if k != "folder" else 0
        d.items.append({"path": p, "name": name, "kind": k, "size": size})
        head = f"### {name}  ({k}{', ' + _size(size) if size else ''}; at {p})"
        try:
            if k == "folder":
                entries = []
                for root, dirs, files in os.walk(p):
                    dirs[:] = [x for x in dirs if not x.startswith(".") and x not in ("node_modules", "__pycache__", ".git")]
                    for f in files:
                        entries.append(os.path.join(root, f))
                        if len(entries) >= LIST_MAX:
                            break
                    if len(entries) >= LIST_MAX:
                        break
                body = "\n".join(entries) + ("\n…" if len(entries) >= LIST_MAX else "")
                blocks.append(f"{head}\nFiles in this folder (open them with your tools by these full paths):\n{body}")
                continue
            if k == "image":
                if vision and len(d.images) < IMAGES_MAX:
                    d.images.append(image_part(p))
                    blocks.append(f"{head}\n(the image is attached below; look at it)")
                elif see is not None:                  # a model without vision: the vision specialist looks for it
                    o = see(image_part(p)["image_url"]["url"])
                    ok = getattr(o, "ok", bool(o))
                    said = (getattr(o, "value", o) if ok else "") or ""
                    blocks.append(f"{head}\n" + (f"[described by the vision specialist, because this model cannot see "
                                                  f"images: {said}]" if said else
                                                  f"[this image could not be seen: {getattr(o, 'error', '') or 'no vision model answered'}. "
                                                  f"Do not guess what it shows; say so.]"))
                else:
                    blocks.append(f"{head}\n(an image; this model cannot see images here and no vision specialist is set up)")
                continue
            if k == "archive":
                blocks.append(f"{head}\nIndex of the archive:\n{archive_index(p)}")
                continue
            big = store is not None
            cap = int(ARTIFACT_MAX_CHARS) if big else FILE_CHARS
            if k == "pdf":
                text = pdf_text(p, cap)
            elif k == "document":
                text = office_text(p, cap)
            elif k == "text":
                with open(p, "r", encoding="utf-8", errors="replace") as f:
                    text = f.read(cap + 1)
            else:
                blocks.append(f"{head}\n(a binary file; use your tools if you need to inspect it)")
                continue
            if big and len(text) > min(share, max(0, budget)):        # too big to carry: an artifact read in parts
                a = store.add(name, text, k)
                h = store.handle(a, min(2500, max(500, budget // 4)))
                budget -= len(h)
                d.items[-1]["artifact"] = a.id
                blocks.append(f"{head}\n{h}")
                continue
            cut = min(FILE_CHARS, max(0, budget))
            more = len(text) > cut
            text = text[:cut]
            budget -= len(text)
            fence = "```"
            lang = os.path.splitext(p)[1].lstrip(".") if k == "text" else ""
            blocks.append(f"{head}\n{fence}{lang}\n{text}\n{fence}" + ("\n(cut here; read the rest with your tools)" if more else ""))
        except Exception as e:
            blocks.append(f"{head}\n(could not be read here: {type(e).__name__}: {e}. The file exists at the path above; "
                          f"try your read tools on that exact path, and tell the person plainly if it still cannot be read.)")
    if blocks:
        d.text = "The person attached:\n\n" + "\n\n".join(blocks)
    return d


def save_upload(home: str, name: str, data_b64: str) -> str:
    """Save a pasted or dropped file (no path on disk) under the app's attachments folder; return its path."""
    raw = base64.b64decode(data_b64.split(",", 1)[-1] if data_b64.startswith("data:") else data_b64)
    if len(raw) > UPLOAD_MAX_MB * 2**20:
        raise ValueError(f"attachments are at most {UPLOAD_MAX_MB} MB")
    safe = re.sub(r"[^\w.\- ()]+", "_", os.path.basename(name or "")).strip() or f"pasted-{time.strftime('%H%M%S')}.png"
    folder = os.path.join(home, "attachments", time.strftime("%Y-%m-%d"), uuid.uuid4().hex[:8])
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, safe)
    with open(path, "wb") as f:
        f.write(raw)
    return path


def has_images(messages: list[dict]) -> bool:
    return any(isinstance(m.get("content"), list) and any(p.get("type") == "image_url" for p in m["content"]) for m in messages)


def strip_images(messages: list[dict]) -> list[dict]:
    """The conversation with images replaced by a note, for a model that refused them."""
    out = []
    for m in messages:
        c = m.get("content")
        if isinstance(c, list):
            text = "\n".join(p.get("text", "") for p in c if p.get("type") == "text")
            n = sum(1 for p in c if p.get("type") == "image_url")
            m = {**m, "content": text + (f"\n\n({n} attached image{'s' if n > 1 else ''} could not be shown: this model cannot see images)" if n else "")}
        out.append(m)
    return out


_SEEN: dict[str, str] = {}          # image digest -> its description, so an image is described once per run


def describe_images(messages: list[dict], see=None) -> list[dict]:
    """The conversation with each image replaced by the vision specialist's description of it (`see`: a data URL to
    words, or to a specialist Outcome), for a cortex that cannot see. An image nothing could describe becomes an
    explicit note with the reason, so the model says it could not see it instead of guessing."""
    import hashlib
    out = []
    for m in messages:
        c = m.get("content")
        if not (isinstance(c, list) and any(p.get("type") == "image_url" for p in c)):
            out.append(m)
            continue
        parts, missed = [], []
        for p in c:
            if p.get("type") != "image_url":
                parts.append(p.get("text", "") if p.get("type") == "text" else "")
                continue
            url = str((p.get("image_url") or {}).get("url") or "")
            key = hashlib.sha1(url.encode()).hexdigest()
            said, why = _SEEN.get(key), ""
            if said is None and see is not None and url:
                try:
                    got = see(url)
                except Exception as e:
                    got, why = None, f"{type(e).__name__}: {e}"
                if hasattr(got, "state"):                      # a specialist Outcome: its words, or why there are none
                    said, why = (got.value if got.ok else None), (got.error or got.state)
                else:
                    said = got or None
                if said:
                    _SEEN[key] = said
            elif see is None:
                why = "no vision specialist is set up"
            if said:
                parts.append(f"[Image, described by the vision specialist because this model cannot see images: {said}]")
            else:
                missed.append(why or "the vision specialist gave no description")
        text = "\n".join(x for x in parts if x)
        if missed:
            n = len(missed)
            text += (f"\n\n[{n} attached image{'s' if n > 1 else ''} could not be shown or seen: this model has no vision and the "
                     f"vision specialist failed ({'; '.join(dict.fromkeys(missed))[:400]}). Do not guess what "
                     f"{'they show' if n > 1 else 'it shows'}: tell the person you could not see "
                     f"{'them' if n > 1 else 'it'} and why.]")
        out.append({**m, "content": text})
    return out


def text_of(content) -> str:
    if isinstance(content, list):
        return "\n".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return content or ""
