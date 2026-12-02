"""Herzian's icon pack, drawn from one geometry: an H whose crossbar is one period of a wave (hertz).

    python branding/make_icons.py      -> branding/out/* (SVG + PNG variants, tray, favicon, installer art)
    npx tauri icon branding/out/herzian-1024.png -o src-tauri/icons   (every platform size from the master)
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
TOP, BOTTOM = (247, 181, 74), (240, 96, 88)          # the ember gradient Alpha's icon had: the brand carries over
INK = (27, 20, 16)
PAPER = (255, 246, 236)

# geometry in a 1024 box
R = 230                                               # corner radius of the tile
BARS = [(252, 262, 352, 762), (672, 262, 772, 762)]   # x0 y0 x1 y1, rounded ends
WAVE = [((302, 512), (372, 432), (442, 432), (512, 512)), ((512, 512), (582, 592), (652, 592), (722, 512))]
STROKE = 72


def bez(p0, p1, p2, p3, n=120):
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        yield (u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
               u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1])


def glyph(draw, s, color, ox=0, oy=0, scale=1.0):
    k = s / 1024 * scale
    off = s * (1 - scale) / 2
    X = lambda x: off + ox + x * k
    for x0, y0, x1, y1 in BARS:
        draw.rounded_rectangle([X(x0), X(y0) + oy, X(x1), X(y1) + oy], radius=(x1 - x0) / 2 * k, fill=color)
    w = STROKE * k
    for seg in WAVE:
        for x, y in bez(*seg):
            draw.ellipse([X(x) - w / 2, X(y) + oy - w / 2, X(x) + w / 2, X(y) + oy + w / 2], fill=color)


def gradient(s):
    g = Image.new("RGB", (s, s))
    px = g.load()
    for y in range(s):
        for x in range(s):
            t = (x + y) / (2 * (s - 1))
            px[x, y] = tuple(round(a + (b - a) * t) for a, b in zip(TOP, BOTTOM))
    return g


def tile(size, ss=4, pad=0.0):
    """The app icon: gradient tile, rounded, dark glyph; drawn large then scaled down for clean edges."""
    S = size * ss
    base = gradient(256).resize((S, S), Image.BICUBIC).convert("RGBA")
    mask = Image.new("L", (S, S), 0)
    m = ImageDraw.Draw(mask)
    inset = S * pad
    m.rounded_rectangle([inset, inset, S - inset, S - inset], radius=R / 1024 * (S - 2 * inset), fill=255)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(base, (0, 0), mask)
    d = ImageDraw.Draw(img)
    glyph(d, S, INK, scale=1 - 2 * pad)
    return img.resize((size, size), Image.LANCZOS)


def mark(size, color, ss=4):
    """The glyph alone, for tray, light/dark backgrounds and the title bar."""
    S = size * ss
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    glyph(ImageDraw.Draw(img), S, color + (255,), scale=1.18)
    return img.resize((size, size), Image.LANCZOS)


def svg(kind: str) -> str:
    bars = "".join(f'<rect x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" rx="{(x1 - x0) / 2}"/>' for x0, y0, x1, y1 in BARS)
    (a, b, c, d), (_, e, f, g) = WAVE
    wave = (f'<path d="M{a[0]} {a[1]} C{b[0]} {b[1]} {c[0]} {c[1]} {d[0]} {d[1]} C{e[0]} {e[1]} {f[0]} {f[1]} {g[0]} {g[1]}" '
            f'fill="none" stroke-width="{STROKE}" stroke-linecap="round"/>')
    if kind == "app":
        return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
                f'<stop offset="0" stop-color="rgb{TOP}"/><stop offset="1" stop-color="rgb{BOTTOM}"/></linearGradient></defs>'
                f'<rect width="1024" height="1024" rx="{R}" fill="url(#g)"/>'
                f'<g fill="rgb{INK}" stroke="rgb{INK}">{bars}{wave}</g></svg>')
    col = {"dark": "rgb" + str(INK), "light": "rgb" + str(PAPER), "current": "currentColor"}[kind]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="132 92 760 840"><g fill="{col}" stroke="{col}">{bars}{wave}</g></svg>')


def installer_art():
    """NSIS header (150x57) and welcome sidebar (164x314): the tile on the gradient, as 24-bit BMP."""
    head = Image.new("RGB", (150, 57), (255, 255, 255))
    head.paste(tile(49), (96, 4), tile(49))
    side = gradient(64).resize((164, 314), Image.BICUBIC)
    t = mark(112, INK)
    side.paste(t, (26, 60), t)
    return head, side


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    tile(1024).save(os.path.join(OUT, "herzian-1024.png"))
    for s in (16, 24, 32, 48, 64, 128, 256, 512):
        tile(s).save(os.path.join(OUT, f"herzian-{s}.png"))
    for name, col in (("mark-dark", INK), ("mark-light", PAPER)):
        for s in (16, 32, 64, 256, 512):
            mark(s, col).save(os.path.join(OUT, f"{name}-{s}.png"))
    for s in (16, 32):                                   # the tray: light on Windows' dark taskbar
        mark(s, PAPER).save(os.path.join(OUT, f"tray-{s}.png"))
    tile(256).save(os.path.join(OUT, "favicon.ico"), sizes=[(16, 16), (32, 32), (48, 48), (64, 64)])
    for k in ("app", "dark", "light", "current"):
        with open(os.path.join(OUT, f"herzian-{k}.svg"), "w", encoding="utf-8", newline="\n") as f:
            f.write(svg(k))
    head, side = installer_art()
    head.save(os.path.join(OUT, "nsis-header.bmp"))
    side.save(os.path.join(OUT, "nsis-sidebar.bmp"))
    print("wrote", len(os.listdir(OUT)), "files to", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
