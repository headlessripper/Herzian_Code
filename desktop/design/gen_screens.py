"""Generate the Herzian Code screen artboards (Aretlyx desktop language, Herzian Code themes)."""
import json, os, sys

OUT = sys.argv[1]  # .../screens/project

# ---------- icons (lucide, 24 grid, stroke) ----------
P = {
 'terminal': '<polyline points="4 17 10 11 4 5"/><line x1="12" x2="20" y1="19" y2="19"/>',
 'workflow': '<rect width="8" height="8" x="3" y="3" rx="2"/><path d="M7 11v4a2 2 0 0 0 2 2h4"/><rect width="8" height="8" x="13" y="13" rx="2"/>',
 'brain': '<path d="M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18Z"/><path d="M12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18Z"/><path d="M12 5v13"/>',
 'wrench': '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>',
 'monitor': '<rect width="20" height="14" x="2" y="3" rx="2"/><line x1="8" x2="16" y1="21" y2="21"/><line x1="12" x2="12" y1="17" y2="21"/>',
 'cpu': '<rect width="16" height="16" x="4" y="4" rx="2"/><rect width="6" height="6" x="9" y="9" rx="1"/><path d="M15 2v2M15 20v2M2 15h2M2 9h2M20 15h2M20 9h2M9 2v2M9 20v2"/>',
 'help': '<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><path d="M12 17h.01"/>',
 'settings': '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
 'search': '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
 'plus': '<path d="M5 12h14"/><path d="M12 5v14"/>',
 'clip': '<path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48"/>',
 'camera': '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/><circle cx="12" cy="13" r="3"/>',
 'upright': '<path d="M7 7h10v10"/><path d="M7 17 17 7"/>',
 'up': '<path d="m5 12 7-7 7 7"/><path d="M12 19V5"/>',
 'check': '<path d="M20 6 9 17l-5-5"/>',
 'x': '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
 'zap': '<path d="M4 14a1 1 0 0 1-.78-1.63l9.9-10.2a.5.5 0 0 1 .86.46l-1.92 6.02A1 1 0 0 0 13 10h7a1 1 0 0 1 .78 1.63l-9.9 10.2a.5.5 0 0 1-.86-.46l1.92-6.02A1 1 0 0 0 11 14z"/>',
 'sparkles': '<path d="M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z"/>',
 'down': '<path d="m6 9 6 6 6-6"/>',
 'left': '<path d="m15 18-6-6 6-6"/>',
 'right': '<path d="m9 18 6-6-6-6"/>',
 'bell': '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
 'shield': '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/>',
 'palette': '<circle cx="13.5" cy="6.5" r=".5"/><circle cx="17.5" cy="10.5" r=".5"/><circle cx="8.5" cy="7.5" r=".5"/><circle cx="6.5" cy="12.5" r=".5"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.926 0 1.648-.746 1.648-1.688 0-.437-.18-.835-.437-1.125-.29-.289-.438-.652-.438-1.125a1.64 1.64 0 0 1 1.668-1.668h1.996c3.051 0 5.555-2.503 5.555-5.554C21.965 6.012 17.461 2 12 2z"/>',
 'blocks': '<rect width="7" height="7" x="14" y="3" rx="1"/><path d="M10 21V8a1 1 0 0 0-1-1H4a1 1 0 0 0-1 1v12a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-5a1 1 0 0 0-1-1H3"/>',
 'user': '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
 'pr': '<circle cx="18" cy="18" r="3"/><circle cx="6" cy="6" r="3"/><path d="M13 6h3a2 2 0 0 1 2 2v7"/><line x1="6" x2="6" y1="9" y2="21"/>',
 'branch': '<line x1="6" x2="6" y1="3" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/>',
 'globe': '<circle cx="12" cy="12" r="10"/><path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"/><path d="M2 12h20"/>',
 'folder': '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
 'tasks': '<path d="m3 17 2 2 4-4"/><path d="m3 7 2 2 4-4"/><path d="M13 6h8"/><path d="M13 12h8"/><path d="M13 18h8"/>',
 'chat': '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
 'diff': '<path d="M12 3v14"/><path d="M5 10h14"/><path d="M5 21h14"/>',
 'download': '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" x2="12" y1="15" y2="3"/>',
 'pin': '<path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/>',
 'eye': '<path d="M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0"/><circle cx="12" cy="12" r="3"/>',
 'moon': '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
 'stop': '<rect width="14" height="14" x="5" y="5" rx="2"/>',
 'pause': '<rect x="14" y="4" width="4" height="16" rx="1"/><rect x="6" y="4" width="4" height="16" rx="1"/>',
 'file': '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="m10 13-2 2 2 2"/><path d="m14 17 2-2-2-2"/>',
 'alert': '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
 'plug': '<path d="M12 22v-5"/><path d="M9 8V2"/><path d="M15 8V2"/><path d="M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z"/>',
 'hammer': '<path d="m15 12-8.373 8.373a1 1 0 1 1-3-3L12 9"/><path d="m18 15 4-4"/><path d="m21.5 11.5-1.914-1.914A2 2 0 0 1 19 8.172V7l-2.26-2.26a6 6 0 0 0-4.202-1.756L9 2.96l.92.82A6.18 6.18 0 0 1 12 8.4V10l2 2h1.172a2 2 0 0 1 1.414.586L18.5 14.5"/>',
 'coffee': '<path d="M10 2v2"/><path d="M14 2v2"/><path d="M16 8a1 1 0 0 1 1 1v8a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4V9a1 1 0 0 1 1-1h14a4 4 0 1 1 0 8h-1"/><path d="M6 2v2"/>',
 'history': '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>',
 'refresh': '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>',
 'arrow': '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>',
 'square': '<rect width="18" height="18" x="3" y="3" rx="2"/>',
 'type': '<polyline points="4 7 4 4 20 4 20 7"/><line x1="9" x2="15" y1="20" y2="20"/><line x1="12" x2="12" y1="4" y2="20"/>',
 'pen': '<path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"/>',
 'scan': '<path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/><path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/>',
 'lock': '<rect width="18" height="11" x="3" y="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
 'key': '<circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6"/><path d="m15.5 7.5 3 3L22 7l-3-3"/>',
 'volume': '<path d="M11 4.702a.705.705 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416a1.4 1.4 0 0 1 .997.413l3.383 3.384A.705.705 0 0 0 11 19.298z"/><path d="M16 9a5 5 0 0 1 0 6"/>',
 'mail': '<rect width="20" height="16" x="2" y="4" rx="2"/><path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/>',
 'db': '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5V19A9 3 0 0 0 21 19V5"/><path d="M3 12A9 3 0 0 0 21 12"/>',
 'github': '<path d="M15 22v-4a4.8 4.8 0 0 0-1-3.5c3 0 6-2 6-5.5.08-1.25-.27-2.48-1-3.5.28-1.15.28-2.35 0-3.5 0 0-1 0-3 1.5-2.64-.5-5.36-.5-8 0C6 2 5 2 5 2c-.3 1.15-.3 2.35 0 3.5A5.403 5.403 0 0 0 4 9c0 3.5 3 5.5 6 5.5-.39.49-.68 1.05-.85 1.65-.17.6-.22 1.23-.15 1.85v4"/><path d="M9 18c-4.51 2-5-2-7-2"/>',
 'book': '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H19a1 1 0 0 1 1 1v18a1 1 0 0 1-1 1H6.5a1 1 0 0 1 0-5H20"/>',
 'layers': '<path d="m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z"/><path d="m22 17.65-9.17 4.16a2 2 0 0 1-1.66 0L2 17.65"/><path d="m22 12.65-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65"/>',
 'dots': '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>',
 'send': '<path d="M14.536 21.686a.5.5 0 0 0 .937-.024l6.5-19a.496.496 0 0 0-.635-.635l-19 6.5a.5.5 0 0 0-.024.937l7.93 3.18a2 2 0 0 1 1.112 1.11z"/><path d="m21.854 2.147-10.94 10.939"/>',
 'type2': '<path d="M4 7V4h16v3"/><path d="M9 20h6"/><path d="M12 4v16"/>',
}

def I(n, s=18, st=''):
    return ('<svg class="i" width="%d" height="%d" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"%s>%s</svg>') % (
            s, s, (' style="%s"' % st) if st else '', P[n])

FONTS = ('<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Instrument+Sans:wght@400;500;600;700'
         '&amp;family=Instrument+Serif:ital@0;1&amp;family=JetBrains+Mono:wght@400;500&amp;display=swap">')

def page(name, title, body, w=1440, h=900):
    html = '''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Herzian Code: %s</title>
<script src="./support.js"></script>
<link rel="stylesheet" href="ac.css">
</head>
<body>
<x-dc>
<helmet>
%s
<style>body{margin:0}</style>
</helmet>
%s
</x-dc>
<script type="text/x-dc" data-dc-script data-props='{"$preview":{"width":%d,"height":%d}}'>
class Component extends DCLogic {
  renderVals() { return {}; }
}
</script>
</body>
</html>
''' % (title, FONTS, body, w, h)
    open(os.path.join(OUT, name), 'w', encoding='utf-8', newline='\n').write(html)

# ---------- shell ----------
def rail(on='code'):
    items = [('code', 'Code', 'terminal', 'Main.dc.html', ''), ('agents', 'Agents', 'workflow', 'Agents.dc.html', 'run'),
             ('memory', 'Memory', 'brain', 'Memory.dc.html', ''), ('tools', 'Tools', 'wrench', 'Tools.dc.html', 'wait'),
             None, ('pc', 'This PC', 'monitor', 'Bubble.dc.html', ''), ('bridge', 'Bridge', 'cpu', 'Bubble.dc.html', '')]
    h = '<nav class="rail" aria-label="Herzian Code"><a class="logo" href="Empty.dc.html" aria-label="Herzian Code home">&#945;</a>'
    for it in items:
        if it is None:
            h += '<div class="rdiv"></div>'; continue
        k, label, ic, href, pip = it
        pp = ('<span class="pip%s"></span>' % (' wait' if pip == 'wait' else '')) if pip else ''
        h += '<a class="rt%s" href="%s"%s>%s%s%s</a>' % (' on' if k == on else '', href,
             ' aria-current="page"' if k == on else '', pp, I(ic, 20), label)
    h += ('<div class="grow"></div><a class="rbtn" href="Main.dc.html" aria-label="Help">%s</a>'
          '<a class="rbtn%s" href="SettingsCode.dc.html" aria-label="Settings">%s</a><div class="me" aria-label="Nate">N</div></nav>') % (
          I('help', 20), ' on' if on == 'settings' else '', I('settings', 20))
    return h

SESS = [('Pinned', [('CSV importer: quoted newlines', 'run', '38m', 'csv'), ('Upgrade httpx to 0.28', 'wait', '2m', 'httpx')]),
        ('Today', [('Flaky test in test_people', 'done', '3h', ''), ('Port the bridge to macOS', 'fail', '5h', '')]),
        ('This week', [('Proof run: harder claims', 'done', 'Mon', ''), ('Memory soak, 90 days', 'done', 'Sun', '')])]

def side(on='csv', state=None):
    h = ('<aside class="side" aria-label="Sessions"><div class="side-h"><b>Sessions</b>'
         '<a class="ib sm" href="Empty.dc.html" aria-label="New session">%s</a></div>'
         '<div class="search" style="width:auto;height:34px;font-size:13px;margin-bottom:4px">%s Find a session<span class="kbd">Ctrl K</span></div>') % (I('plus', 16), I('search', 15))
    for grp, rows in SESS:
        h += '<div class="sl">%s</div>' % grp
        for name, st, m, key in rows:
            if key == on and state:
                st = state
            h += '<a class="si%s" href="Main.dc.html"><span class="dot %s"></span><span class="n">%s</span><span class="m">%s</span></a>' % (
                ' on' if key == on else '', st, name, m)
    h += ('<div class="sl">Alpha suggests</div><a class="si idea" href="Empty.dc.html"><span class="dot idea"></span>'
          '<span class="n">Prune 6 stale worktrees</span></a>'
          '<div class="grow"></div><a class="proj" href="Bubble.dc.html"><span class="ic">%s</span><span class="col" style="gap:1px">'
          '<b style="font-weight:600">Alpha_Project</b><span class="mono dim" style="font-size:11px">This PC · Legion</span></span>'
          '<span style="margin-left:auto;color:var(--text-3)">%s</span></a></aside>') % (I('monitor', 16), I('down', 16))
    return h

def topbar_session(done=False):
    right = ('<span class="pill">%s Ask first %s</span>'
             '<a class="pill" href="Cortex.dc.html"><span class="c">%s</span>qwen2.5-coder:7b<span class="dim">local</span>%s</a>'
             '<span class="pill mono" style="font-size:12px">$0.00 · %s</span>') % (
             I('shield', 15, 'color:var(--acc)'), I('down', 14, 'color:var(--text-3)'), I('zap', 15),
             I('down', 14, 'color:var(--text-3)'), '52/60 min' if done else '38/60 min')
    act = ('<a class="btn pri" href="Changes.dc.html">%s Put on the ground</a>' % I('check', 16)) if done else (
           '<button class="btn" type="button">%s Pause</button>' % I('pause', 15))
    return ('<header class="top"><div class="crumb">%s<b>CSV importer: quoted newlines</b>'
            '<span class="mono">%s alpha-code/20261110-0412</span></div><div class="grow"></div>%s'
            '<button class="ib" type="button" aria-label="Notifications">%s</button>%s</header>') % (
            '', I('branch', 13, 'display:inline;vertical-align:-2px'), right, I('bell', 17), act)

def crit(kind, text):
    ic = {'pass': I('check', 13), 'fail': I('x', 13), '': '<span style="width:13px;height:13px;border-radius:50%;border:1.5px solid currentColor;display:inline-block"></span>'}[kind]
    return '<span class="crit %s">%s%s</span>' % (kind, ic, text)

def mission(done=False):
    steps = ''.join('<i class="%s"></i>' % c for c in (['d'] * 7 if done else ['d', 'd', 'd', 'n', '', '', '']))
    c = (crit('pass', 'pytest tests/io') + crit('pass', 'pytest tests/api') + crit('pass', 'ruff check')) if done else (
        crit('pass', 'pytest tests/io') + crit('fail', 'pytest tests/api') + crit('', 'ruff check'))
    now = ('All done-when checks pass · 4 decisions · 1 procedure learned' if done else
           'Now: <b style="color:var(--text);font-weight:500">fix the tokenizer\'s quote state</b> · 3 decisions · 1 constraint · '
           '<a href="Agents.dc.html" style="color:var(--acc-3)">2 specialists out</a>')
    return ('<section class="mission" aria-label="Mission"><div class="row" style="justify-content:space-between">'
            '<span class="label" style="color:var(--acc-3)">Mission · %s</span><div class="meta"><span>step %s/200</span><span>plan %s/7</span></div></div>'
            '<h2 class="goal">Make the CSV importer accept quoted newlines without breaking the public API</h2>'
            '<div class="row wrap">%s</div>'
            '<div class="col" style="gap:8px"><div class="steps" aria-label="Plan progress">%s</div><div class="now">%s</div></div></section>') % (
            'done' if done else 'step 4 of 7', '57' if done else '41', '7' if done else '4', c, steps, now)

def convo_mid():
    return ('<section class="convo" aria-label="Conversation">'
     '<div class="mu">Quoted fields with newlines in them split into two rows. Fix it, and don\'t change the public API.</div>'
     '<div class="ma"><span class="av">&#945;</span><div class="mb"><div class="who"><b>Alpha</b>step 38</div>'
     '<div>Found it: the tokenizer resets its quote state at every line break. I\'ll keep the fix inside the tokenizer so <code>read_csv()</code> keeps returning an iterator.</div>'
     '<div class="tool"><div class="h"><span class="ic">%s</span><span class="nm">edit</span><span class="arg">csvio/tokenizer.py · quote state</span>'
     '<span class="mono dim" style="font-size:11px">0.4 s</span><span class="ok">%s</span></div>'
     '<dl><dt>Expected</dt><dd>one hunk, the quoted-newline branch</dd><dt>Got</dt><dd>1 hunk, +6 &#8722;2</dd></dl></div>'
     '<div class="tool surprise"><div class="h"><span class="ic" style="color:var(--acc)">%s</span><span class="nm">run_tests</span><span class="arg">pytest tests/api -q</span>'
     '<span class="tag v">%s Surprise</span><span class="bad">%s</span></div>'
     '<dl><dt>Expected</dt><dd>all 48 pass; the API was not touched</dd><dt>Got</dt><dd>2 failed: read_csv() now returns a list, not an iterator</dd>'
     '<dt>Replanned</dt><dd class="hi">keep the iterator; buffer one quoted field inside the tokenizer</dd></dl></div>'
     '<div class="decision">%s<span><b>Decision</b> Keep read_csv() lazy; the tokenizer buffers one quoted field</span><button type="button">Pin</button><button type="button">Overrule</button></div>'
     '</div></div>'
     '<div class="ma"><span class="av">&#945;</span><div class="mb"><div class="who"><b>Alpha</b>step 41</div>'
     '<div class="ask" role="alertdialog" aria-label="Permission needed"><div class="row"><span class="dot wait"></span><b style="font-weight:600">Alpha wants to run a command</b>'
     '<span class="tag a" style="margin-left:auto">not on the allow-list</span></div><pre>uv pip install pytest-benchmark==5.1.0</pre>'
     '<div class="muted" style="font-size:12.5px">To check the buffer doesn\'t slow large files. Installs always need your yes.</div>'
     '<div class="row"><button class="btn pri sm" type="button">Allow once</button><button class="btn sm" type="button">Always allow uv pip</button>'
     '<button class="btn sm ghost" type="button">Deny</button><span class="mono dim" style="font-size:11px;margin-left:auto">Esc to deny</span></div></div>'
     '</div></div></section>') % (I('file', 15), I('check', 16), I('alert', 15), I('zap', 11), I('x', 16), I('pin', 15))

def convo_done():
    return ('<section class="convo" aria-label="Conversation">'
     '<div class="mu">Quoted fields with newlines in them split into two rows. Fix it, and don\'t change the public API.</div>'
     '<div class="ma"><span class="av">&#945;</span><div class="mb"><div class="who"><b>Alpha</b>step 57</div>'
     '<div>Done. Quoted fields can hold newlines now, <code>read_csv()</code> still streams, and all three checks pass. Two files changed; the benchmark shows no slowdown on a 200 MB file (1.9 s before, 1.9 s after).</div>'
     '<div class="tool"><div class="h"><span class="ic" style="color:var(--mind)">%s</span><span class="nm">learned</span><span class="arg">procedure for csvio</span><span class="tag c">kept</span></div>'
     '<dl><dt>Next time</dt><dd class="hi">run tests/io first: 9 s, and it catches tokenizer breaks</dd><dt>From</dt><dd>the surprise at step 38</dd></dl></div>'
     '<div class="row wrap"><a class="btn pri" href="Changes.dc.html">%s Put on the ground</a><button class="btn" type="button">%s Open PR</button>'
     '<button class="btn ghost" type="button">Keep working</button></div></div></div></section>') % (I('brain', 15), I('check', 16), I('pr', 15))

def composer(ph='Answer Alpha, or tell it what to do next'):
    return ('<div class="cwrap"><div class="composer"><label for="msg" style="position:absolute;left:-9999px">Message Alpha</label>'
            '<textarea id="msg" placeholder="%s"></textarea><div class="row">'
            '<button class="ib" type="button" aria-label="Attach">%s</button><a class="ib" href="Screenshot.dc.html" aria-label="Screenshot">%s</a>'
            '<button class="chip" type="button">%s Plan</button><button class="chip on" type="button">%s Ask first</button><button class="chip" type="button">%s Accept edits</button>'
            '<a class="btn pri" href="Main.dc.html" style="margin-left:auto">Send %s</a></div></div></div>') % (
            ph, I('clip', 16), I('camera', 16), I('eye', 14), I('shield', 14), I('check', 14), I('up', 16))

TABS = [('term', 'Terminal', 'terminal', 'Main.dc.html'), ('changes', 'Changes', 'diff', 'Changes.dc.html'),
        ('browser', 'Browser', 'globe', 'Browser.dc.html'), ('files', 'Files', 'folder', 'Files.dc.html'),
        ('tasks', 'Tasks', 'tasks', 'Tasks.dc.html'), ('chat', 'Side chat', 'chat', 'SideChat.dc.html')]

def dock(on, inner):
    t = ''
    for k, label, ic, href in TABS:
        n = {'changes': '<span class="n">2</span>', 'tasks': '<span class="n">4</span>'}.get(k, '')
        t += '<a class="%s" href="%s"%s>%s%s%s</a>' % ('on' if k == on else '', href, ' aria-current="page"' if k == on else '', I(ic, 14), label if k in (on,) or k in ('term','changes') else '', n)
    return '<aside class="dock" aria-label="Panes" style="width:460px;flex:none"><div class="dock-tabs"><nav class="seg" aria-label="Panes">%s</nav></div>%s</aside>' % (t, inner)

def session_page(name, title, on, inner, done=False, theme=''):
    body = ('<div class="app g-session %s">%s%s<div class="col" style="height:100%%">%s<div class="row" style="flex:1;min-height:0;align-items:stretch;gap:0">'
            '<main class="col" style="flex:1;min-height:0">%s%s%s</main>%s</div></div></div>') % (
            theme, rail('code'), side('csv', 'done' if done else None), topbar_session(done), mission(done),
            convo_done() if done else convo_mid(), composer(), dock(on, inner))
    page(name, title, body)

# ---------- dock contents ----------
TERM = ('<div class="dock-sub"><span class="dot run"></span>PowerShell · alpha-code/20261110-0412<span class="grow"></span>'
        '<span class="mono">pwsh 7.5</span><button class="ib sm" type="button" aria-label="New terminal">%s</button></div>'
        '<pre class="term"><span class="p">PS alpha-code/20261110-0412&gt;</span> pytest tests/io -q\n'
        '<span class="ok">........................................  40 passed in 9.12s</span>\n'
        '<span class="p">PS alpha-code/20261110-0412&gt;</span> pytest tests/api -q\n..F.......F.....................................\n'
        '<span class="bad">FAILED tests/api/test_reader.py::test_read_csv_is_lazy</span>\n<span class="bad">  assert isinstance(rows, Iterator)  # got list</span>\n'
        '<span class="bad">FAILED tests/api/test_reader.py::test_streams_large_file</span>\n<span class="dim">2 failed, 46 passed in 3.41s</span>\n'
        '<span class="p">PS alpha-code/20261110-0412&gt;</span> git diff --stat\n csvio/tokenizer.py | 8 ++++++--\n'
        '<span class="dim"># waiting for your yes on: uv pip install pytest-benchmark</span>\n<span class="p">PS alpha-code/20261110-0412&gt;</span> <span style="background:var(--mind);color:var(--term)">&#160;</span></pre>') % I('plus', 15)

CHANGES = ('<div class="dock-sub">%s<span class="mono">alpha-code/20261110-0412 &#8594; main</span><span class="grow"></span>'
     '<span class="tag l">+14 &#8722;4</span><nav class="seg" aria-label="Diff view"><button type="button">Unified</button><button class="on" type="button">Split</button></nav></div>'
     '<div class="files"><div class="file on"><span class="s">M</span>csvio/tokenizer.py<span class="n ok">+11 &#8722;3</span></div>'
     '<div class="file"><span class="s">A</span>tests/io/test_quoted_newlines.py<span class="n ok">+3 &#8722;1</span></div></div>'
     '<div class="diff" role="region" aria-label="Diff of csvio/tokenizer.py"><div class="hk">@@ -41,9 +41,17 @@ class Tokenizer:</div>'
     '<div>     def feed(self, chunk: str) -&gt; Iterator[list[str]]:</div><div>         for ch in chunk:</div>'
     '<div class="de">-            if ch == "\\n":</div><div class="de">-                self.in_quotes = False</div>'
     '<div class="ad">+            if ch == "\\n" and self.in_quotes:</div><div class="ad">+                self.field.append(ch)  # data</div>'
     '<div class="ad">+                continue</div><div class="ad">+            if ch == "\\n":</div><div>                 yield self._end_row()</div>'
     '<div class="hk">@@ -88,4 +96,7 @@ class Tokenizer:</div><div class="ad">+    def _end_row(self) -&gt; list[str]:</div>'
     '<div class="ad">+        row, self.row = self.row + [self._take()], []</div><div class="ad">+        return row</div></div>'
     '<div class="dock-foot"><div class="row"><button class="btn sm" type="button">Revert hunk</button><button class="btn sm" type="button">Accept hunk</button>'
     '<span class="muted" style="font-size:12px;margin-left:auto">%s nategreat/csvio</span></div>'
     '<div class="row"><a class="btn pri" href="Changes.dc.html">%s Put on the ground</a><button class="btn" type="button">Commit</button>'
     '<button class="btn" type="button">%s Push and PR</button></div>'
     '<div class="muted" style="font-size:12px">Put on the ground applies these changes to your checkout of <span class="mono">main</span>. Push and PR always ask first.</div></div>') % (
     I('branch', 14), I('github', 13, 'display:inline;vertical-align:-2px'), I('check', 16), I('pr', 15))

BROWSER = ('<div class="dock-sub" style="gap:6px"><button class="ib sm" type="button" aria-label="Back">%s</button><button class="ib sm" type="button" aria-label="Forward">%s</button>'
     '<button class="ib sm" type="button" aria-label="Reload">%s</button><div class="field row" style="flex:1;height:30px;font:12px var(--mono);color:var(--text-2)">%s localhost:8000/docs/reading</div>'
     '<a class="ib sm" href="Screenshot.dc.html" aria-label="Screenshot">%s</a></div>'
     '<div style="flex:1;min-height:0;padding:14px;background:var(--well);overflow:hidden">'
     '<div style="background:#FBFAF8;color:#18181B;border-radius:12px;height:100%%;overflow:hidden;font:14px/1.6 var(--sans)">'
     '<div style="display:flex;align-items:center;gap:10px;padding:12px 18px;border-bottom:1px solid #E6E4DE"><b style="font-weight:600">csvio</b><span style="color:#71717A;font-size:12.5px">docs / reading files</span></div>'
     '<div style="padding:18px 20px;display:flex;flex-direction:column;gap:12px">'
     '<div style="font:400 26px/1.1 var(--serif)">Reading files</div>'
     '<div style="color:#52525B;font-size:13px"><span style="font-family:var(--mono);background:#F2F1ED;padding:1px 6px;border-radius:5px">read_csv(path, *, quotechar=\'"\')</span> returns an iterator of rows. It never loads the whole file.</div>'
     '<div style="position:relative;border:2px solid var(--acc);border-radius:10px;padding:10px 12px;background:color-mix(in srgb,var(--acc) 8%%,#fff)">'
     '<span style="position:absolute;top:-11px;left:10px;font:500 10.5px var(--mono);background:var(--acc);color:var(--on-acc);padding:2px 7px;border-radius:5px">ALPHA IS READING</span>'
     '<div style="font-size:13px;color:#18181B">Quoted fields may contain the delimiter, the quote character doubled, and line breaks.</div></div>'
     '<div style="height:10px;width:80%%;background:#ECEAE5;border-radius:4px"></div><div style="height:10px;width:64%%;background:#ECEAE5;border-radius:4px"></div>'
     '<div style="height:10px;width:72%%;background:#ECEAE5;border-radius:4px"></div></div></div></div>'
     '<div class="dock-foot" style="gap:8px"><div class="row wrap"><span class="label">Allowed here</span><span class="chip sm">localhost</span><span class="chip sm">docs.python.org</span>'
     '<span class="chip sm">github.com</span><span class="chip sm dash">%s site</span></div>'
     '<div class="muted" style="font-size:12px">Alpha clicks, types and takes screenshots in this browser. A new site asks you first; sign-ins stay yours.</div></div>') % (
     I('left', 15), I('right', 15), I('refresh', 14), I('lock', 12), I('camera', 15), I('plus', 12))

def tree_row(depth, ic, name, mark='', on=False, dim=False):
    col = {'M': 'var(--acc)', 'A': 'var(--ok)', '': ''}[mark]
    return ('<div class="file%s" style="padding-left:%dpx%s">%s<span>%s</span>%s</div>') % (
        ' on' if on else '', 10 + depth * 16, ';color:var(--text-3)' if dim else '', I(ic, 14, 'color:var(--text-3)'), name,
        ('<span class="n" style="color:%s">%s</span>' % (col, mark)) if mark else '')

FILES = ('<div class="dock-sub"><div class="field row" style="flex:1;height:30px;font-size:12.5px;color:var(--text-3)">%s Find a file</div>'
     '<nav class="seg" aria-label="Show"><button class="on" type="button">All</button><button type="button">Changed <span class="n">2</span></button></nav></div>'
     '<div class="files" style="flex:none;padding:6px 6px 10px">%s</div>'
     '<div class="dock-sub" style="border-top:1px solid var(--line)">%s<span class="mono" style="color:var(--text)">csvio/tokenizer.py</span><span class="grow"></span>'
     '<span class="tag a">edited by Alpha · step 38</span></div>'
     '<pre class="term" style="font-size:12px"><span class="dim">41</span>  <span style="color:var(--acc-3)">def</span> feed(self, chunk: str):\n<span class="dim">42</span>      <span style="color:var(--acc-3)">for</span> ch <span style="color:var(--acc-3)">in</span> chunk:\n'
     '<span class="dim">43</span>          <span style="color:var(--acc-3)">if</span> ch == <span class="ok">"\\n"</span> <span style="color:var(--acc-3)">and</span> self.in_quotes:\n'
     '<span class="dim">44</span>              self.field.append(ch)\n<span class="dim">45</span>              <span style="color:var(--acc-3)">continue</span>\n'
     '<span class="dim">46</span>          <span style="color:var(--acc-3)">if</span> ch == <span class="ok">"\\n"</span>:\n<span class="dim">47</span>              <span style="color:var(--acc-3)">yield</span> self._end_row()</pre>') % (
     I('search', 14),
     tree_row(0, 'folder', 'csvio') + tree_row(1, 'file', 'tokenizer.py', 'M', True) + tree_row(1, 'file', 'reader.py') +
     tree_row(1, 'file', '__init__.py') + tree_row(0, 'folder', 'tests') + tree_row(1, 'folder', 'io') +
     tree_row(2, 'file', 'test_quoted_newlines.py', 'A') + tree_row(1, 'folder', 'api', dim=True) +
     tree_row(0, 'file', 'pyproject.toml') + tree_row(0, 'file', 'README.md'),
     I('file', 14))

def task(ic, color, name, sub, pct=None, st='run', btn='stop'):
    bar = ('<div class="bar" style="margin-top:8px"><i style="width:%d%%"></i></div>' % pct) if pct is not None else ''
    b = {'stop': '<button class="ib sm" type="button" aria-label="Stop">%s</button>' % I('stop', 13),
         'answer': '<a class="btn pri sm" href="Main.dc.html">Answer</a>', 'none': '',
         'run': '<button class="btn sm" type="button">Run now</button>'}[btn]
    return ('<div class="li" style="align-items:center"><span class="ic" style="width:32px;height:32px;border-radius:9px;background:var(--raised);display:grid;place-items:center;color:%s;flex:none">%s</span>'
            '<div class="t"><div class="row"><span class="dot %s"></span>%s</div><div>%s</div>%s</div>%s</div>') % (color, I(ic, 16), st, name, sub, bar, b)

TASKS = ('<div class="dock-sub">4 running in the background · 1 waiting on you<span class="grow"></span><span class="mono">this PC</span></div>'
     '<div style="flex:1;min-height:0;padding:14px;display:flex;flex-direction:column;gap:14px;overflow:hidden">'
     '<div class="list">%s%s%s%s%s</div>'
     '<div class="label" style="margin-top:4px">Scheduled</div><div class="list">%s%s</div></div>'
     '<div class="dock-foot"><div class="row"><span class="ic" style="color:var(--acc)">%s</span><div class="col grow"><span style="font-size:13.5px">Keep this PC awake while tasks run</span>'
     '<span class="muted" style="font-size:12px">through the Bridge; the screen may still turn off</span></div><button class="switch on" role="switch" aria-checked="true" aria-label="Keep awake"></button></div></div>') % (
     task('workflow', 'var(--mind)', 'Investigator · where read_csv() is iterated', 'qwen3:8b · step 6 of 30', 20),
     task('terminal', 'var(--mind)', 'Test runner · benchmark 200 MB file', 'qwen2.5-coder:7b · step 3 of 15', 20),
     task('download', 'var(--mind)', 'Ollama pull qwen2.5-coder:7b', '3.1 of 4.7 GB · 4 min left', 66),
     task('eye', 'var(--mind)', 'Watching tests/io', 'reruns on save · last pass 2 min ago', None, 'run'),
     task('shield', 'var(--wait)', 'Upgrade httpx: wants to push', 'waiting for you since 2 min', None, 'wait', 'answer'),
     task('moon', 'var(--acc-3)', 'Sleep: consolidate today', 'tonight at 2:00 · 3 sessions, 41 entries', None, '', 'run'),
     task('history', 'var(--text-3)', 'Proof run, 10 trials', 'when the cortex is free', None, '', 'run'),
     I('coffee', 18))

SIDECHAT = ('<div class="dock-sub">%s Doesn\'t change the mission or touch files<span class="grow"></span><button class="btn sm ghost" type="button">Clear</button></div>'
     '<div style="flex:1;min-height:0;padding:16px;display:flex;flex-direction:column;gap:16px;overflow:hidden">'
     '<div class="mu" style="max-width:88%%">Why does the tokenizer keep its own buffer instead of using the csv module?</div>'
     '<div class="ma"><span class="av" style="width:24px;height:24px;font-size:16px">&#945;</span><div class="mb" style="font-size:13.5px">'
     '<div>Two reasons from this repo: the csv module reads line by line, so a quoted newline arrives in two calls, and <code>read_csv()</code> promises to stream, which rules out reading the whole file.</div>'
     '<div class="muted" style="font-size:12.5px">From: tokenizer.py:12, the docstring of read_csv(), and decision at step 38.</div>'
     '<div class="row"><button class="btn sm" type="button">%s Add to mission as a constraint</button></div></div></div>'
     '<div class="mu" style="max-width:88%%">ok. how long will the benchmark take?</div>'
     '<div class="ma"><span class="av" style="width:24px;height:24px;font-size:16px">&#945;</span><div class="mb" style="font-size:13.5px">'
     '<div>About 40 s once you allow the install. The Test runner has done three of fifteen steps.</div></div></div></div>'
     '<div style="padding:12px 14px 14px;border-top:1px solid var(--line)"><div class="composer" style="padding:10px;gap:8px;border-radius:14px">'
     '<textarea aria-label="Side chat" placeholder="Ask on the side" style="height:22px;font-size:14px"></textarea><div class="row"><span class="mono dim" style="font-size:11px">same mind, separate thread</span>'
     '<button class="btn pri sm" type="button" style="margin-left:auto">%s</button></div></div></div>') % (
     I('chat', 14), I('plus', 14), I('up', 15))

# ---------- canvases ----------
def canvas_top(title, views, legend, live='Live · step 41'):
    seg = ''.join('<button class="%s" type="button">%s</button>' % ('on' if i == 0 else '', v) for i, v in enumerate(views))
    lg = ''.join('<span><i style="%s"></i>%s</span>' % (st, t) for st, t in legend)
    return ('<header class="top"><a class="btn sm ghost" href="Main.dc.html">%s CSV importer</a><b style="font-size:17px;font-weight:600">%s</b>'
            '<nav class="seg" aria-label="View">%s</nav><div class="grow"></div><div class="legend">%s</div>'
            '<span class="pill" style="font-size:12.5px"><span class="dot run"></span>%s</span></header>') % (I('left', 15), title, seg, lg, live)

def curve(x1, y1, x2, y2, cls='', label='', lx=None, ly=None):
    my = (y1 + y2) / 2
    st = {'': 'stroke="var(--line-3)" stroke-width="1.5"', 'flow': 'stroke="var(--mind)" stroke-width="1.5"',
          'read': 'stroke="var(--acc)" stroke-width="1.5" stroke-dasharray="5 5"', 'wait': 'stroke="var(--line-3)" stroke-width="1.5" stroke-dasharray="4 5"',
          'grad': 'stroke="url(#eg)" stroke-width="2"'}[cls]
    s = '<path d="M%d %d C %d %d, %d %d, %d %d" fill="none" %s/>' % (x1, y1, x1, my, x2, my, x2, y2, st)
    if label:
        s += '<text x="%d" y="%d" fill="var(--text-3)" font-family="JetBrains Mono, monospace" font-size="10.5">%s</text>' % (lx, ly, label)
    return s

def edges(w, h, paths):
    return ('<svg class="edges" width="%d" height="%d" viewBox="0 0 %d %d" aria-hidden="true"><defs><linearGradient id="eg" x1="0" x2="1">'
            '<stop offset="0" stop-color="var(--acc)"/><stop offset="1" stop-color="var(--mind)"/></linearGradient></defs>%s</svg>') % (w, h, w, h, ''.join(paths))

def node(x, y, cls, ic, icc, name, cx, desc='', meta=None, w=250, extra=''):
    m = ('<div class="nm"><span>%s</span><span>%s</span></div>' % meta) if meta else ''
    d = ('<div class="nd">%s</div>' % desc) if desc else ''
    pos = ('left:%dpx;top:%dpx;' % (x, y)) if x is not None else ''
    return ('<div class="node %s" style="%swidth:%dpx">'
            '<div class="nh"><span class="ic" style="color:%s">%s</span><span class="nn">%s</span><span class="cx">%s</span></div>%s%s%s</div>') % (
            cls, pos, w, icc, I(ic, 16), name, cx, d, extra, m)

def canvas_page(name, title, on, top, board, insp, theme=''):
    body = ('<div class="app g-canvas %s">%s<div class="col" style="height:100%%">%s%s</div><aside class="insp">%s</aside></div>') % (
        theme, rail(on), top, board, insp)
    page(name, title, body)

def agents():
    W, H = 984, 836
    paths = [curve(491, 168, 177, 236, '', 'spawned', 250, 205), curve(491, 168, 805, 236, '', 'spawned', 680, 205),
             curve(491, 168, 491, 236, 'wait'), curve(177, 362, 177, 420, 'flow', 'writes', 186, 396),
             curve(805, 362, 805, 420, 'flow', 'writes', 814, 396),
             '<path d="M302 452 C 336 452, 336 104, 366 104" fill="none" stroke="var(--acc)" stroke-width="1.5" stroke-dasharray="5 5"/>'
             '<text x="308" y="300" fill="var(--acc-3)" font-family="JetBrains Mono, monospace" font-size="10.5" transform="rotate(-90 308 300)">reads next step</text>']
    meter = lambda p: '<div class="bar"><i style="width:%d%%"></i></div>' % p
    b = ('<div class="board">%s' % edges(W, H, paths) +
         node(366, 36, 'alpha', 'sparkles', 'var(--acc)', 'Alpha', 'qwen2.5-coder:7b', 'Holds the mission. Sent out two questions and reads what comes back.', ('step 41/200', 'plan 4/7'), extra=meter(57)) +
         node(52, 236, 'run', 'search', 'var(--mind)', 'Investigator', 'qwen3:8b', 'Where else is read_csv() iterated?', ('step 6/30', 'track 18/21'), extra=meter(20)) +
         node(366, 236, 'wait', 'eye', 'var(--wait)', 'Reviewer', 'queued', 'Starts when tests pass: checks the diff against the constraint', ('0/20', 'track 9/11')) +
         node(680, 236, 'run', 'terminal', 'var(--mind)', 'Test runner', 'qwen2.5-coder:7b', 'Benchmark the buffer on a 200 MB file', ('step 3/15', 'track 40/42'), extra=meter(20)) +
         '<div class="entry unv" style="left:52px;top:420px"><div class="row"><span class="tag g">investigation</span><span class="tag g" style="border:1px dashed var(--text-4)">unverified</span></div>'
         '<div>read_csv() is iterated lazily in 3 places: cli.py:41, export.py:88, stream.py:12</div><div class="muted" style="font-size:11.5px">by Investigator · Alpha checks one before trusting it</div></div>'
         '<div class="entry conf" style="left:680px;top:420px"><div class="row"><span class="tag r">failure</span><span class="tag l">%s confirmed</span></div>'
         '<div>Buffering whole rows doubled memory on the 200 MB file</div><div class="muted" style="font-size:11.5px">by Test runner · exit 1 at step 2</div></div>' % I('check', 11) +
         '<div class="zone" style="left:32px;top:584px;width:918px;height:220px"><div class="row"><span class="label">Resting ground</span>'
         '<span class="muted" style="font-size:12.5px">Finished specialists keep what they confirmed. Alpha wakes one for similar work.</span></div>'
         '<div class="row" style="gap:14px;margin-top:14px;align-items:flex-start">' +
         node(None, None, 'rest', 'terminal', 'var(--text-3)', 'Test runner · csvio', 'resting', 'Keeps: run tests/io first, it takes 9 s', ('3 jobs', 'track 40/42'), w=282) +
         node(None, None, 'rest', 'search', 'var(--text-3)', 'Investigator · httpx', 'resting', 'Keeps: 0.28 removed app=; use transport=', ('1 job', 'track 6/6'), w=282) +
         node(None, None, 'rest', 'eye', 'var(--text-3)', 'Reviewer · Alpha_Project', 'resting', 'Keeps: check git diff --stat for CRLF', ('7 jobs', 'track 9/11'), w=282) +
         '</div></div></div>')
    insp = ('<div class="col" style="gap:4px"><span class="label">Selected</span><div class="row"><b style="font-size:17px;font-weight:600">Investigator</b><span class="cx">qwen3:8b</span></div>'
            '<div class="muted" style="font-size:12.5px">Read-only tools: read, glob, grep, note. Its own budget of 30 steps. It may not edit, and learning never widens that.</div></div>'
            '<div class="row wrap"><button class="btn sm" type="button">%s Watch its steps</button><a class="btn sm" href="Cortex.dc.html">%s Switch cortex</a><button class="btn sm danger" type="button">%s Stop</button></div>'
            '<div class="label" style="margin-top:6px">Shared state · this job</div><div class="list">'
            '<div class="li"><span class="dot unv"></span><div class="t"><div>read_csv() iterated in 3 places</div><div>investigation · Investigator · unverified</div></div></div>'
            '<div class="li"><span class="dot fail"></span><div class="t"><div>Buffering whole rows doubled memory</div><div>failure · Test runner · confirmed</div></div></div>'
            '<div class="li"><span class="dot" style="background:var(--acc)"></span><div class="t"><div>Keep read_csv() lazy</div><div>decision · Alpha · step 38</div></div></div>'
            '<div class="li"><span class="dot run"></span><div class="t"><div>Don\'t change the public API</div><div>constraint · Nate · step 1</div></div></div></div>'
            '<div class="card" style="padding:12px 14px;font-size:12.5px;color:var(--text-2);line-height:1.5">Specialists don\'t message each other. They write here, tagged with who wrote it, and only confirmed entries reach Alpha\'s lasting memory when it sleeps.</div>') % (
            I('eye', 14), I('zap', 14), I('stop', 13))
    canvas_page('Agents.dc.html', 'Agents', 'agents',
                canvas_top('Agents', ['The team', 'One agent', 'Resting ground'],
                           [('background:var(--acc)', 'Alpha'), ('background:var(--mind)', 'running'), ('background:var(--wait)', 'waiting'), ('border:1.5px dashed var(--text-2)', 'unverified')]),
                b, insp)

def mem_pill(cx, cy, cls, text):
    w = int(len(text) * 6.7 + 44)
    return '<span class="mem %s" style="left:%dpx;top:%dpx"><i></i>%s</span>' % (cls, cx - w // 2, cy - 16, text), w

def memory():
    W, H = 984, 780
    hubs = {'nate': (250, 330), 'proj': (650, 360)}
    pills = [('nate', 250, 190, 'told', 'prefers terse reports'), ('nate', 118, 258, 'lived', 'said &#8220;just implement&#8221;'),
             ('nate', 130, 430, 'told', 'Aretlyx is his SaaS'), ('nate', 300, 480, 'told', 'two laptops: Legion, Dell'),
             ('proj', 640, 196, 'lived sel rec', 'LF line endings; check diff --stat'), ('proj', 850, 290, 'inf', 'Proof runs need the cortex up'),
             ('proj', 860, 450, 'told', 'every tunable lives in .env'), ('proj', 640, 530, 'read', 'Qwen3.5-9B on llama-server :8080'),
             ('proj', 470, 640, 'told stale', 'web UI on Flask'), ('proj', 840, 640, 'lived rec', 'procedure: run tests/io first')]
    paths = [curve(250, 330, 650, 360, 'grad', 'works on', 410, 336)]
    html = ''
    for hub, x, y, cls, t in pills:
        hx, hy = hubs[hub]
        paths.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="1.3"%s/>' % (
            hx, hy, x, y, 'var(--mind)' if 'rec' in cls else 'var(--line-3)', ' stroke-dasharray="4 4"' if 'inf' in cls else ''))
        html += mem_pill(x, y, cls, t)[0]
    paths.append('<line x1="300" y1="480" x2="640" y2="530" stroke="var(--line-3)" stroke-width="1.3" stroke-dasharray="2 5"/>')
    hub = lambda cx, cy, init, name, bg: ('<span class="mem hub" style="left:%dpx;top:%dpx"><span class="hi" style="background:%s;color:var(--on-acc)">%s</span>%s</span>' % (
        cx - 70, cy - 22, bg, init, name))
    html += hub(250, 330, 'N', 'Nate', 'var(--grad)') + hub(670, 360, I('folder', 14), 'Alpha_Project', 'var(--mind)')
    board = ('<div class="board">%s%s</div>' % (edges(W, H, paths), html) +
             '<div class="row" style="flex:none;height:56px;padding:0 24px;border-top:1px solid var(--line);gap:16px;background:var(--rail)">'
             '<span class="label">Time</span><div style="flex:1;position:relative;height:24px">'
             '<div style="position:absolute;left:0;right:0;top:11px;height:3px;background:var(--track);border-radius:2px"></div>'
             '<div style="position:absolute;left:0;width:78%;top:11px;height:3px;background:var(--grad);border-radius:2px"></div>'
             '<div style="position:absolute;left:30%;top:2px;color:var(--acc-3)">' + I('moon', 12) + '</div><div style="position:absolute;left:61%;top:2px;color:var(--acc-3)">' + I('moon', 12) + '</div>'
             '<div style="position:absolute;left:78%;top:3px;width:18px;height:18px;margin-left:-9px;border-radius:50%;background:var(--text);border:4px solid var(--acc)"></div></div>'
             '<span class="mono muted" style="font-size:12px">as of Nov 4 · 2 sleeps since</span>'
             '<nav class="seg" aria-label="Highlight"><button class="on" type="button">Recalled now</button><button type="button">Changed by sleep</button><button type="button">Contradicted</button></nav></div>')
    insp = ('<div class="col" style="gap:6px"><span class="label">Selected · lived</span><b style="font-size:17px;font-weight:600;line-height:1.3">LF line endings; check git diff --stat before committing</b>'
            '<div class="row wrap"><span class="tag c">confidence 0.94</span><span class="tag g">recalled at step 12</span><span class="tag g">decays slowly</span></div></div>'
            '<div class="label">Why Alpha believes this</div><div class="list">'
            '<div class="li"><span class="dot" style="background:var(--told)"></span><div class="t"><div>Nate said so</div><div>told · CLAUDE.md, Oct 2</div></div></div>'
            '<div class="li"><span class="dot run"></span><div class="t"><div>A commit rewrote 40 files as CRLF</div><div>lived · &#8220;Phase 9 battery&#8221;, Oct 9 · caught by diff --stat</div></div></div>'
            '<div class="li"><span class="dot run"></span><div class="t"><div>Reviewer confirmed it twice</div><div>lived · promoted at sleep, Nov 4</div></div></div></div>'
            '<div class="label">Changed over time</div><div class="col" style="gap:8px;font-size:13px">'
            '<div class="row"><span class="mono dim" style="width:52px;font-size:11.5px">Oct 2</span>learned from Nate</div>'
            '<div class="row"><span class="mono dim" style="width:52px;font-size:11.5px">Oct 9</span>strengthened by a mistake it made</div>'
            '<div class="row"><span class="mono dim" style="width:52px;font-size:11.5px">Nov 4</span>sleep merged it with &#8220;pass newline=\\n&#8221;</div></div>'
            '<div class="row wrap"><button class="btn sm" type="button">%s Correct it</button><button class="btn sm" type="button">Forget it</button><button class="btn sm ghost" type="button">Open sessions</button></div>'
            '<div class="muted" style="font-size:12px;line-height:1.5">Every node keeps where it came from. Inferred ones never count as told, and your correction outranks anything Alpha concluded.</div>') % I('pen', 13)
    top = ('<header class="top"><a class="btn sm ghost" href="Main.dc.html">%s CSV importer</a><b style="font-size:17px;font-weight:600">Memory</b>'
           '<nav class="seg" aria-label="View"><button class="on" type="button">Graph</button><button type="button">Timeline</button><button type="button">Procedures</button></nav>'
           '<div class="search" style="width:200px;height:36px">%s Search memory</div><div class="grow"></div>'
           '<div class="legend"><span><i style="background:var(--mind)"></i>lived</span><span><i style="background:var(--told)"></i>told</span><span><i style="background:var(--read)"></i>read</span>'
           '<span><i style="border:1.5px dashed var(--text-2)"></i>inferred</span></div><span class="pill">%s Nate %s</span></header>') % (
           I('left', 15), I('search', 15), I('user', 14), I('down', 13, 'color:var(--text-3)'))
    canvas_page('Memory.dc.html', 'Memory', 'memory', top, board, insp)

def tools():
    def tn(x, y, cls, ic, icc, name, cx, desc, meta):
        return node(x, y, cls, ic, icc, name, cx, desc, meta, w=290)
    b = ('<div class="board">'
         '<div class="label" style="position:absolute;left:32px;top:24px">Built in</div><div class="label" style="position:absolute;left:352px;top:24px">Forged by Alpha</div>'
         '<div class="label" style="position:absolute;left:672px;top:24px">Plugins and connectors</div>' +
         tn(32, 50, '', 'file', 'var(--text-2)', 'edit', 'writes', '', ('412 uses', '98% as predicted')) +
         tn(32, 140, '', 'terminal', 'var(--text-2)', 'shell', 'asks first', '', ('288 uses', '91% as predicted')) +
         tn(32, 230, '', 'check', 'var(--text-2)', 'run_tests', 'reads', '', ('196 uses', '72% as predicted')) +
         tn(32, 320, '', 'camera', 'var(--text-2)', 'screenshot', 'asks each time', '', ('31 uses', 'this PC only')) +
         tn(32, 410, '', 'globe', 'var(--text-2)', 'browser', 'asks per site', '', ('54 uses', '87% as predicted')) +
         '<div class="muted" style="position:absolute;left:36px;top:504px;font-size:12px">+ 14 more: read, glob, grep, web_fetch, todo, note, ask_user</div>' +
         tn(352, 50, 'forged', 'hammer', 'var(--acc)', 'csv_fuzz', 'v3', 'Hostile CSV: quoted newlines, BOMs, mixed endings', ('6/6 tests', 'used in 3 jobs')) +
         tn(352, 180, 'forged', 'hammer', 'var(--acc)', 'crlf_guard', 'v1', 'Fails a commit that rewrites whole files as CRLF', ('4/4 tests', 'saved 2 commits')) +
         tn(352, 310, 'forged', 'hammer', 'var(--acc)', 'env_sync_check', 'v2', 'Finds Core.config settings missing from .env', ('5/5 tests', 'used in 7 jobs')) +
         tn(352, 440, 'trial', 'hammer', 'var(--wait)', 'bench_large_file', 'on trial', 'Forged at step 39 of this job; waiting for you', ('2/3 tests', 'sandbox only')) +
         tn(672, 50, 'plugin', 'github', 'var(--mind)', 'GitHub', 'connector', '', ('PRs, issues, CI', 'asks to push')) +
         tn(672, 140, 'plugin', 'plug', 'var(--mind)', 'Aretlyx', 'MCP · 56 tools', '', ('spends credits', 'asks first')) +
         tn(672, 230, 'rest', 'db', 'var(--text-3)', 'Postgres', 'off', '', ('plugin', 'unused 30 days')) +
         '<a class="chip dash" href="SettingsCustomize.dc.html" style="position:absolute;left:672px;top:322px;width:290px;justify-content:center">%s Add a connector or plugin</a>' % I('plus', 14))
    stages = [('pass', 'search', 'Noticed a gap', 'no tool timed a 200 MB read'), ('pass', 'pen', 'Wrote it', '38 lines, read-only'),
              ('fail', 'check', 'Tested it', '2/3: empty file case fails'), ('', 'eye', 'You review', 'its code and permissions'),
              ('', 'blocks', 'In the toolbox', 'v1, track record starts')]
    st = ''
    for i, (k, ic, t, s) in enumerate(stages):
        col = {'pass': 'var(--ok)', 'fail': 'var(--bad)', '': 'var(--text-4)'}[k]
        st += ('<div class="col" style="flex:1;gap:8px;min-width:0"><div class="row"><span style="width:30px;height:30px;border-radius:50%%;display:grid;place-items:center;'
               'border:1.5px solid %s;color:%s">%s</span>%s</div><b style="font-size:13.5px;font-weight:600">%s</b><span class="muted" style="font-size:12px">%s</span></div>') % (
               col, col, I(ic, 14), '<span style="flex:1;height:1.5px;background:var(--line-3)"></span>' if i < 4 else '', t, s)
    b += ('<div class="zone" style="left:32px;top:590px;width:930px;height:200px;border-style:solid;background:var(--panel)"><div class="row"><span class="label">The forge · bench_large_file</span>'
          '<span class="muted" style="font-size:12.5px;margin-left:auto">A forged tool stays in the sandbox until its tests pass and you approve it.</span></div>'
          '<div class="row" style="gap:12px;margin-top:22px;align-items:flex-start">%s</div></div></div>') % st
    insp = ('<div class="col" style="gap:6px"><span class="label">Selected · forged</span><div class="row"><b style="font-size:17px;font-weight:600">csv_fuzz</b><span class="cx">v3</span></div>'
            '<div class="muted" style="font-size:12.5px">Read-only · runs in the job\'s worktree · no network</div></div>'
            '<div class="label">Versions</div><div class="list">'
            '<div class="li"><span class="dot done"></span><div class="t"><div>v3 · adds BOM and mixed line endings</div><div>Nov 8 · after a surprise in &#8220;Flaky test in test_people&#8221;</div></div></div>'
            '<div class="li"><span class="dot"></span><div class="t"><div>v2 · quoted newlines</div><div>Oct 30</div></div></div>'
            '<div class="li"><span class="dot"></span><div class="t"><div>v1 · random rows</div><div>Oct 21 · forged in &#8220;CSV export&#8221;</div></div></div></div>'
            '<div class="label">When it surprised Alpha</div><div class="tool surprise"><div class="h"><span class="ic" style="color:var(--acc)">%s</span><span class="nm">csv_fuzz</span>'
            '<span class="arg">seed 41 · 500 rows</span><span class="tag v">Surprise</span></div><dl><dt>Expected</dt><dd>every row parses</dd><dt>Got</dt><dd>row 212 split in two</dd></dl></div>'
            '<div class="row wrap"><button class="btn sm" type="button">%s Open the code</button><button class="btn sm" type="button">Roll back to v2</button><button class="btn sm danger" type="button">Retire</button></div>') % (
            I('alert', 15), I('file', 14))
    canvas_page('Tools.dc.html', 'Tools', 'tools',
                canvas_top('Tools', ['Toolbox', 'Forge', 'Usage'],
                           [('background:var(--text-2)', 'built in'), ('background:var(--acc)', 'forged'), ('background:var(--mind)', 'plugin'), ('border:1.5px dashed var(--wait)', 'on trial')],
                           '23 tools · 4 forged'),
                b, insp)

# ---------- new session ----------
def empty(theme='', name='Empty.dc.html'):
    hero = ('<section class="hero"><div class="hero-l"><div class="col" style="gap:8px"><span class="muted" style="font-size:14px">Good evening, Nate</span>'
            '<h1>What should I work on?</h1></div>'
            '<div class="composer"><label for="obj" style="position:absolute;left:-9999px">Objective</label>'
            '<textarea id="obj" placeholder="Describe the outcome. I\'ll keep it as the mission and check every step against it."></textarea>'
            '<div class="row wrap"><button class="ib" type="button" aria-label="Attach">%s</button><span class="chip on">%s Alpha_Project</span>'
            '<span class="chip">%s from main</span><span class="chip">%s Ask first</span><span class="chip">%s Done when: tests pass</span>'
            '<a class="btn pri" href="Main.dc.html" style="margin-left:auto;height:38px">Start %s</a></div></div>'
            '<div class="row wrap"><span class="label">Constraints</span><span class="chip sm on">LF line endings %s</span><span class="chip sm on">every tunable lives in .env %s</span>'
            '<span class="muted" style="font-size:12px">remembered for this project</span></div></div>'
            '<div class="orb-wrap"><div class="orb-glow"></div><div class="orbit" style="width:300px;height:300px"></div><div class="orbit" style="width:240px;height:240px;transform:translate(-50%%,-50%%) rotateX(70deg) rotateZ(40deg)"></div>'
            '<div class="orb"></div><span class="sat" style="left:62px;top:212px"></span><span class="sat" style="left:268px;top:118px;width:7px;height:7px;background:var(--acc)"></span>'
            '<span class="mono" style="position:absolute;left:0;right:0;bottom:22px;text-align:center;font-size:11px;color:var(--text-3)">qwen2.5-coder:7b · memory 1,284 entries</span></div></section>') % (
            I('clip', 16), I('folder', 14), I('branch', 14), I('shield', 14), I('check', 14), I('upright', 16), I('x', 11), I('x', 11))
    projs = [('folder', 'var(--acc)', 'Alpha_Project', 'phase15e · 6 worktrees'), ('folder', 'var(--mind)', 'Reclip', 'Aretlyx · main'),
             ('folder', 'var(--read)', 'csvio', 'main · 2 sessions'), ('plus', 'var(--text-2)', 'Open a folder', 'or clone from GitHub')]
    pc = ''.join('<div class="pcard"><span class="ic" style="color:%s">%s</span><div class="col" style="gap:2px"><b>%s</b><span>%s</span></div></div>' % (c, I(ic, 18), n, s) for ic, c, n, s in projs)
    recent = [('done', 'Flaky test in test_people', 'done · 3h ago', None), ('wait', 'Upgrade httpx to 0.28', 'waiting on you · push', None),
              ('run', 'CSV importer: quoted newlines', 'step 41 of 200', 57), ('fail', 'Port the bridge to macOS', 'stopped · budget', None)]
    rc = ''.join('<a class="rcard" href="Main.dc.html"><span class="th"><span class="dot %s"></span></span><div class="col" style="gap:3px;flex:1;min-width:0">'
                 '<b style="font-size:13.5px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">%s</b><span class="muted" style="font-size:12px">%s</span>%s</div></a>' % (
                 st, n, s, ('<div class="bar"><i style="width:%d%%"></i></div>' % p) if p else '') for st, n, s, p in recent)
    top = ('<header class="top"><div class="search">%s Search sessions, files and memory<span class="kbd">Ctrl K</span></div><div class="grow"></div>'
           '<a class="pill" href="Cortex.dc.html"><span class="c">%s</span>qwen2.5-coder:7b<span class="dim">local</span></a>'
           '<a class="pill" href="Bubble.dc.html">%s Legion · RTX 4060</a><a class="btn pri" href="SettingsAppearance.dc.html">%s Themes</a></header>') % (
           I('search', 16), I('zap', 15), I('cpu', 15, 'color:var(--mind)'), I('palette', 15))
    body = ('<div class="app g-session %s">%s%s<main class="col" style="height:100%%">%s<div class="col" style="flex:1;min-height:0;padding:26px 32px;gap:26px;overflow:hidden">%s'
            '<div class="col" style="gap:12px"><div class="row" style="justify-content:space-between"><span class="h2">Projects on this PC</span><a class="muted" style="font-size:13px" href="Bubble.dc.html">This PC</a></div>'
            '<div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px">%s</div></div>'
            '<div class="col" style="gap:12px"><div class="row" style="gap:14px"><span class="h2">Recent</span><nav class="seg" aria-label="Filter"><button class="on" type="button">All</button><button type="button">Waiting</button><button type="button">Alpha suggests <span class="n">2</span></button></nav></div>'
            '<div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px">%s</div></div></div></main></div>') % (
            theme, rail('code'), side('none'), top, hero, pc, rc)
    page(name, 'new session', body)

# ---------- bubble ----------
def bubble():
    fp = lambda x, y, w, ic, icc, title, right, body: ('<section class="fp" style="left:%dpx;top:%dpx;width:%dpx" aria-label="%s"><div class="fp-h"><span class="ic" style="color:%s">%s</span>'
                                                      '<b>%s</b><span style="margin-left:auto" class="muted">%s</span></div><div class="fp-b">%s</div></section>') % (x, y, w, title, icc, I(ic, 16), title, right, body)
    thispc = ('<a class="si on" href="Main.dc.html"><span class="dot run"></span><span class="n">Alpha_Project</span><span class="m">phase15e</span></a>'
              '<div class="si"><span class="dot"></span><span class="n">Reclip (Aretlyx)</span><span class="m">main</span></div>'
              '<div class="si"><span class="dot"></span><span class="n">csvio</span><span class="m">main</span></div>'
              '<div class="row muted" style="font-size:12px;padding:2px 10px">6 worktrees · 2.4 GB · <a href="Empty.dc.html" style="color:var(--acc-3)">prune stale</a></div>'
              '<div class="row"><button class="btn sm" type="button">%s Open a folder</button><button class="btn sm" type="button">%s Clone</button></div>') % (I('folder', 14), I('github', 14))
    dl = ('<div class="col" style="gap:6px"><div class="row" style="font-size:13px">qwen2.5-coder:7b<span class="mono dim" style="margin-left:auto;font-size:11px">3.1 / 4.7 GB</span></div>'
          '<div class="bar"><i style="width:66%"></i></div><span class="muted" style="font-size:12px">Ollama · for the Coder specialist · 4 min left</span></div>'
          '<div class="col" style="gap:6px"><div class="row" style="font-size:13px">pytest-benchmark 5.1.0<span class="tag a" style="margin-left:auto">needs your yes</span></div>'
          '<span class="muted" style="font-size:12px">PyPI · asked in &#8220;CSV importer&#8221;</span></div>'
          '<div class="row" style="font-size:13px"><span class="dot done"></span>httpx-0.28.1 changelog.md<span class="mono dim" style="margin-left:auto;font-size:11px">done</span></div>')
    bridge = ('<div class="row wrap" style="gap:6px"><span class="cx">RTX 4060 · 8 GB</span><span class="cx">i7-13650HX</span><span class="cx">32 GB RAM</span><span class="cx">412 GB free</span></div>'
              '<div class="col" style="gap:6px"><div class="row muted" style="font-size:12px">GPU memory<span class="mono" style="margin-left:auto">6.2 / 8 GB · llama-server</span></div><div class="bar"><i style="width:77%"></i></div></div>'
              '<div class="list">'
              '<div class="li" style="align-items:center"><div class="t"><div>Keep this PC awake</div><div>while a job runs</div></div><button class="switch on" role="switch" aria-checked="true" aria-label="Keep awake"></button></div>'
              '<div class="li" style="align-items:center"><div class="t"><div>Screenshots</div><div>asks each time</div></div><button class="switch on" role="switch" aria-checked="true" aria-label="Screenshots"></button></div>'
              '<div class="li" style="align-items:center"><div class="t"><div>Change system settings</div><div>never; Alpha tells you how</div></div><span class="dim">' + I('lock', 15) + '</span></div></div>'
              '<span class="muted" style="font-size:12px">Last: read GPU temperature, 64 &#176;C, 2 min ago</span>')
    tasks = ('<a class="si" href="Main.dc.html"><span class="dot run"></span><span class="n">CSV importer: quoted newlines</span><span class="m">step 41</span></a>'
             '<a class="si" href="Main.dc.html"><span class="dot wait"></span><span class="n">Upgrade httpx: wants to push</span><span class="btn pri sm">Answer</span></a>'
             '<div class="si"><span class="dot"></span><span class="n">Sleep: consolidate today</span><span class="m">2:00</span></div>')
    fans = [(1418, 250, 'monitor', 'This PC', False), (1392, 312, 'download', 'Downloads', False), (1400, 378, 'cpu', 'Bridge', False), (1430, 440, 'tasks', 'Tasks', True)]
    fan = ''.join('<div class="fan" style="left:%dpx;top:%dpx;flex-direction:row-reverse"><span class="b%s">%s</span><span>%s</span></div>' % (x - 80, y, ' on' if on else '', I(ic, 17), t) for x, y, ic, t, on in fans)
    body = ('<div class="desk %s">' % '' +
            '<div class="muted" style="position:absolute;left:40px;top:24px;font-size:13px">The bubble floats over any app. Click it and four panels fan out; each opens on its own.</div>' +
            fp(40, 60, 360, 'monitor', 'var(--acc)', 'This PC', 'Legion · 3 projects', thispc) +
            fp(420, 60, 360, 'download', 'var(--mind)', 'Downloads', 'Alpha asks for each', dl) +
            fp(800, 60, 390, 'cpu', 'var(--mind)', 'Bridge', '<span class="dot run" style="display:inline-block"></span> on', bridge) +
            fp(950, 470, 380, 'tasks', 'var(--acc)', 'Tasks', '1 running · 1 waiting', tasks) +
            '<div class="fp" style="left:40px;top:470px;width:520px;padding:16px 18px" role="status" aria-label="Notification"><div class="row"><span class="logo" style="width:28px;height:28px;font-size:19px;border-radius:8px">&#945;</span>'
            '<b style="font-weight:600">Alpha needs you</b><span class="muted" style="margin-left:auto;font-size:12px">Windows notification · now</span></div>'
            '<div style="font-size:13.5px;margin:8px 0 12px;color:var(--text-2)">Upgrade httpx: tests pass. Alpha wants to push and open a PR on nategreat/csvio.</div>'
            '<div class="row"><button class="btn pri sm" type="button">Allow</button><button class="btn sm" type="button">Open session</button><button class="btn sm ghost" type="button">Later</button></div></div>' +
            fan + '<div class="bubble" style="left:1500px;top:340px" aria-label="Herzian Code bubble: 1 running, 1 waiting"><span class="ring"></span><span class="logo" style="width:38px;height:38px">&#945;</span>'
            '<span style="position:absolute;top:-4px;right:-4px;width:18px;height:18px;border-radius:50%;background:var(--wait);color:var(--on-acc);font:600 11px/18px var(--sans);text-align:center">1</span></div></div>')
    page('Bubble.dc.html', 'bubble', body, 1600, 760)

# ---------- overlays ----------
def main_backdrop(theme=''):
    return ('<div class="app g-session %s">%s%s<div class="col" style="height:100%%">%s<div class="row" style="flex:1;min-height:0;align-items:stretch;gap:0">'
            '<main class="col" style="flex:1;min-height:0">%s%s%s</main>%s</div></div>') % (
            theme, rail('code'), side('csv'), topbar_session(), mission(), convo_mid(), composer(), dock('term', TERM))

def screenshot():
    sel = ('<div style="position:absolute;left:612px;top:470px;width:560px;height:250px;border:2px solid var(--acc);border-radius:6px;box-shadow:0 0 0 9999px rgba(5,5,7,.6)">'
           + ''.join('<span style="position:absolute;%s;width:10px;height:10px;background:var(--text);border:2px solid var(--acc);border-radius:2px"></span>' % p for p in
                     ['left:-6px;top:-6px', 'right:-6px;top:-6px', 'left:-6px;bottom:-6px', 'right:-6px;bottom:-6px']) +
           '<span class="mono" style="position:absolute;left:0;top:-30px;font-size:11.5px;background:var(--acc);color:var(--on-acc);padding:3px 8px;border-radius:6px">560 &#215; 250</span>'
           '<div style="position:absolute;left:300px;top:96px;width:200px;height:2px;background:var(--bad);transform:rotate(-24deg);transform-origin:0 0"></div>'
           '<span style="position:absolute;left:390px;top:20px;font:600 13px var(--sans);color:var(--bad);background:rgba(5,5,7,.75);padding:3px 8px;border-radius:6px">this is the failing call</span></div>')
    bar = ('<div style="position:absolute;left:50%;top:24px;transform:translateX(-50%);display:flex;align-items:center;gap:8px;padding:8px;background:color-mix(in srgb,var(--panel) 96%,transparent);'
           'border:1px solid var(--frame);border-radius:16px;box-shadow:var(--lift)">'
           '<nav class="seg" aria-label="Capture"><button class="on" type="button">' + I('scan', 14) + ' Region</button><button type="button">' + I('monitor', 14) + ' Window</button><button type="button">Full screen</button></nav>'
           '<span style="width:1px;height:24px;background:var(--line-2)"></span>'
           '<button class="ib sm" type="button" aria-label="Arrow" style="background:var(--acc-bg);color:var(--acc-3)">' + I('arrow', 15) + '</button><button class="ib sm" type="button" aria-label="Box">' + I('square', 14) + '</button>'
           '<button class="ib sm" type="button" aria-label="Text">' + I('type2', 14) + '</button><button class="ib sm" type="button" aria-label="Pen">' + I('pen', 14) + '</button>'
           '<span style="width:1px;height:24px;background:var(--line-2)"></span><a class="btn sm ghost" href="Main.dc.html">Cancel</a><a class="btn pri sm" href="Main.dc.html">' + I('send', 14) + ' Send to Alpha</a></div>')
    hint = ('<div style="position:absolute;left:50%;bottom:28px;transform:translateX(-50%);display:flex;align-items:center;gap:10px;padding:10px 16px;background:color-mix(in srgb,var(--panel) 96%,transparent);'
            'border:1px solid var(--frame);border-radius:14px;font-size:13px;color:var(--text-2)"><span class="logo" style="width:24px;height:24px;font-size:16px;border-radius:7px">&#945;</span>'
            'Alpha asked: &#8220;show me where the API test fails.&#8221; Only the area you choose is sent, and it stays in this session.</div>')
    page('Screenshot.dc.html', 'screenshot', '<div style="position:relative">' + main_backdrop() + sel + bar + hint + '</div>')

def cortex():
    opt = lambda on, ic, icc, name, where, chips, note, dis=False: (
        '<label class="row" style="gap:14px;padding:14px 16px;border-radius:14px;border:1px solid %s;background:%s;%s">'
        '<span style="width:18px;height:18px;border-radius:50%%;border:2px solid %s;display:grid;place-items:center;flex:none">%s</span>'
        '<span class="ic" style="width:36px;height:36px;border-radius:10px;background:var(--raised);display:grid;place-items:center;color:%s;flex:none">%s</span>'
        '<span class="col grow" style="gap:4px"><span class="row"><b style="font-weight:600;font-size:14px">%s</b><span class="mono dim" style="font-size:11.5px">%s</span></span>'
        '<span class="row wrap" style="gap:6px">%s</span></span><span class="muted" style="font-size:12px;text-align:right;max-width:170px">%s</span></label>') % (
        'var(--acc-line)' if on else 'var(--line-2)', 'var(--acc-bg)' if on else 'var(--card)', 'opacity:.55' if dis else '',
        'var(--acc)' if on else 'var(--line-3)', '<span style="width:8px;height:8px;border-radius:50%;background:var(--acc)"></span>' if on else '',
        icc, I(ic, 18), name, where, ''.join('<span class="cx">%s</span>' % c for c in chips), note)
    modal = ('<div class="modal" role="dialog" aria-label="Switch cortex" style="width:760px;height:auto;display:flex;flex-direction:column">'
             '<div class="mhead" style="height:auto;padding:22px 26px 16px;border:0;align-items:flex-start"><div class="col" style="gap:4px"><b style="font-size:20px;font-weight:600">Switch cortex</b>'
             '<span class="muted" style="font-size:13px">The mind, its memory and the mission stay. Only the model it thinks with changes, from the next step.</span></div>'
             '<a class="ib" href="Main.dc.html" style="margin-left:auto" aria-label="Close">%s</a></div>'
             '<div class="col" style="gap:10px;padding:0 26px 18px">%s%s%s%s</div>'
             '<div class="row" style="padding:14px 26px;border-top:1px solid var(--line);gap:12px"><span class="muted" style="font-size:13px">Apply to</span>'
             '<nav class="seg" aria-label="Apply to"><button class="on" type="button">This session</button><button type="button">New sessions too</button></nav>'
             '<span class="row muted" style="font-size:12.5px;margin-left:12px"><button class="switch on" role="switch" aria-checked="true" aria-label="Keep specialist routing"></button>specialists keep their own routing</span></div>'
             '<div class="row" style="padding:14px 26px 20px;justify-content:flex-end;gap:10px"><a class="btn ghost" href="Main.dc.html">Cancel</a><a class="btn pri" href="Main.dc.html">Switch at step 42 %s</a></div></div>') % (
             I('x', 16),
             opt(False, 'zap', 'var(--mind)', 'qwen2.5-coder:7b', 'Ollama · this PC', ['32k context', '41 tok/s', 'code 37/42'], 'current'),
             opt(True, 'cpu', 'var(--acc)', 'Qwen3.5-9B', 'llama-server · Headless-X7:8080', ['64k context', '28 tok/s', 'planning 12/14'], 'best record on planning in this project'),
             opt(False, 'search', 'var(--mind)', 'qwen3:8b', 'Ollama · this PC', ['32k context', '38 tok/s', 'investigation 18/21'], 'the Investigator uses it now'),
             opt(False, 'sparkles', 'var(--acc-3)', 'Claude Opus 5.5', 'frontier', ['200k context', 'pre-production'], 'after deployment on Aretlyx', True),
             I('arrow', 15))
    page('Cortex.dc.html', 'switch cortex', '<div style="position:relative">' + main_backdrop() + '<div class="scrim"></div>' + modal + '</div>')

# ---------- settings ----------
SNAV = [('Code', 'terminal', 'SettingsCode.dc.html'), ('Notifications', 'bell', 'SettingsNotifications.dc.html'),
        ('Capabilities', 'shield', 'SettingsCapabilities.dc.html'), ('Your Alpha', 'brain', 'SettingsAlpha.dc.html'),
        ('Customize', 'blocks', 'SettingsCustomize.dc.html'), ('Appearance', 'palette', 'SettingsAppearance.dc.html')]

def sw(on=True, label=''):
    return '<button class="switch%s" role="switch" aria-checked="%s" aria-label="%s"></button>' % (' on' if on else '', 'true' if on else 'false', label)

def sr(t, sub, ctl):
    return '<div class="sr"><div class="t"><div>%s</div>%s</div>%s</div>' % (t, ('<div>%s</div>' % sub) if sub else '', ctl)

def sec(title, rows, right=''):
    return '<div class="sec"><div class="row" style="justify-content:space-between"><span class="h2" style="font-size:15px">%s</span>%s</div>%s</div>' % (title, right, ''.join(rows))

def seg(opts, on=0, label='Option'):
    return '<nav class="seg" aria-label="%s">%s</nav>' % (label, ''.join('<button class="%s" type="button">%s</button>' % ('on' if i == on else '', o) for i, o in enumerate(opts)))

def settings(name, on, title, sub, content, theme=''):
    nav = ''.join('<a class="mi%s" href="%s"%s>%s%s</a>' % (' on' if t == on else '', h, ' aria-current="page"' if t == on else '', I(ic, 16), t) for t, ic, h in SNAV)
    modal = ('<div class="modal" role="dialog" aria-label="Settings"><nav class="mnav" aria-label="Settings sections"><div class="t">Settings</div>%s<div class="grow"></div>'
             '<div class="muted" style="font-size:12px;padding:0 10px;line-height:1.5">Nate · Legion<br>Settings sync to your account. Each value is also a line in .env.</div></nav>'
             '<div class="mbody"><div class="mhead"><div class="col" style="gap:2px"><b style="font-size:18px;font-weight:600">%s</b><span class="muted" style="font-size:12.5px">%s</span></div>'
             '<a class="ib" href="Main.dc.html" style="margin-left:auto" aria-label="Close settings">%s</a></div><div class="mscroll">%s</div></div></div>') % (nav, title, sub, I('x', 16), content)
    page(name, 'Settings, ' + on, '<div style="position:relative">' + main_backdrop(theme) + '<div class="scrim"></div>' + modal + '</div>')

def all_settings():
    pill = lambda t, ic='zap': '<span class="pill" style="height:34px">%s%s %s</span>' % (I(ic, 14, 'color:var(--mind)'), t, I('down', 13, 'color:var(--text-3)'))
    field = lambda v, w=150, lab='': '<input class="field" value="%s" aria-label="%s" style="width:%dpx">' % (v, lab or v, w)
    settings('SettingsCode.dc.html', 'Code', 'Code', 'How Alpha works in your projects.',
        sec('Cortex', [sr('Default cortex', 'The model Alpha thinks with. Swap it any time; the mind and memory stay.', '<a href="Cortex.dc.html">' + pill('qwen2.5-coder:7b · local') + '</a>'),
                       sr('Route specialists by track record', 'Each specialty goes to the cortex that has done it best', sw(True, 'Route specialists')),
                       sr('Frontier cortex', 'Claude, for pre-production testing once deployed on Aretlyx', '<button class="btn sm" type="button">Connect</button>')]) +
        sec('Sessions', [sr('Default permission mode', 'Accept edits still asks for installs, pushes and anything outside the worktree', seg(['Plan', 'Ask first', 'Accept edits'], 1, 'Permission mode')),
                         sr('A worktree for every session', 'Each job gets its own branch; your checkout stays untouched', sw(True, 'Worktree')),
                         sr('Branch prefix', '', field('alpha-code/', 150, 'Branch prefix')),
                         sr('Budgets per job', 'Alpha stops and asks when one runs out', '<div class="row">' + field('200 steps', 100) + field('60 min', 84) + field('$0.50', 76) + '</div>'),
                         sr('Auto-archive', 'A day after its changes are on the ground or merged', sw(True, 'Auto-archive'))]) +
        sec('Commands', [sr('Allowed without asking', '<span class="mono">pytest · ruff check · git status · git diff · python -m Core.config sync</span>', '<button class="btn sm" type="button">Edit</button>'),
                         sr('Always ask', '<span class="mono">pip install · git push · rm -r · anything touching state/</span>', '<button class="btn sm" type="button">Edit</button>'),
                         sr('Terminal shell', 'For the Terminal pane and the shell tool', pill('PowerShell 7', 'terminal'))]))
    toast = ('<div class="card" style="padding:12px 14px;display:flex;gap:12px;align-items:flex-start;max-width:440px"><span class="logo" style="width:28px;height:28px;font-size:19px;border-radius:8px;flex:none">&#945;</span>'
             '<div class="col" style="gap:3px"><b style="font-size:13.5px;font-weight:600">Alpha finished: CSV importer</b><span class="muted" style="font-size:12.5px">All 3 checks pass. 2 files changed. Put on the ground?</span></div></div>')
    settings('SettingsNotifications.dc.html', 'Notifications', 'Notifications', 'When and how Alpha gets your attention.',
        sec('Tell me when', [sr('Alpha needs me', 'A permission ask, a question, or a budget running out', sw(True, 'Needs me')),
                             sr('A job finishes', 'With what changed and whether the done-when checks pass', sw(True, 'Job finishes')),
                             sr('A watched test fails', '', sw(True, 'Test fails')),
                             sr('A forged tool is ready for review', '', sw(True, 'Forged tool')),
                             sr('A specialist is surprised', 'Usually handled without you', sw(False, 'Specialist surprised')),
                             sr('Morning summary', 'What sleep consolidated, what changed in memory', sw(True, 'Morning summary'))]) +
        sec('How', [sr('Windows notifications', 'Even when Herzian Code is minimised', sw(True, 'Windows notifications')),
                    sr('Sound', '', '<span class="pill" style="height:34px">%s Soft chime %s</span>' % (I('volume', 14, 'color:var(--acc)'), I('down', 13, 'color:var(--text-3)'))),
                    sr('Badge on the bubble', 'A count of what waits on you', sw(True, 'Bubble badge')),
                    sr('Only when I\'m away from the app', '', sw(False, 'Only when away')),
                    sr('Email through Aretlyx', 'After deployment', '<span class="tag g">later</span>'),
                    sr('Quiet hours', 'Only &#8220;Alpha needs me&#8221; gets through', '<div class="row">' + field('23:00', 70) + '<span class="muted">to</span>' + field('07:00', 70) + '</div>')]) +
        sec('Preview', [toast]))
    cap = lambda ic, t, sub, ctl: '<div class="sr"><div class="row" style="gap:12px"><span class="ic" style="width:32px;height:32px;border-radius:9px;background:var(--raised);display:grid;place-items:center;color:var(--acc);flex:none">%s</span><div class="t"><div>%s</div><div>%s</div></div></div>%s</div>' % (I(ic, 16), t, sub, ctl)
    settings('SettingsCapabilities.dc.html', 'Capabilities', 'Capabilities', 'What Alpha may do on this PC. Learning can narrow these, never widen them.',
        sec('Hands', [cap('globe', 'Browser', 'Its own browser pane; a new site asks first', seg(['Off', 'Ask per site', 'On'], 1, 'Browser')),
                      cap('camera', 'Screenshots', 'Region, window or full screen; you see what is sent', seg(['Off', 'Ask', 'On'], 1, 'Screenshots')),
                      cap('cpu', 'Bridge: read hardware', 'GPU, memory, disks, temperatures', sw(True, 'Read hardware')),
                      cap('coffee', 'Bridge: keep this PC awake', 'While a job or task runs', sw(True, 'Keep awake')),
                      cap('lock', 'Change system settings', 'Never. Alpha tells you how instead.', '<span class="tag g">%s locked</span>' % I('lock', 11)),
                      cap('download', 'Downloads', 'Models, packages and files; each one asks', seg(['Off', 'Ask'], 1, 'Downloads'))]) +
        sec('Mind', [cap('workflow', 'Specialists', 'At most this many at once', '<div class="row">' + field('3', 54, 'Max specialists') + sw(True, 'Specialists') + '</div>'),
                     cap('hammer', 'Forge tools', 'New tools stay in the sandbox until you approve them', sw(True, 'Forge')),
                     cap('book', 'Learn from the web', 'Reads docs it needs and keeps where it read them', sw(True, 'Web learning')),
                     cap('moon', 'Sleep', 'Consolidates memory overnight', sw(True, 'Sleep'))]))
    settings('SettingsAlpha.dc.html', 'Your Alpha', 'Your Alpha', 'One mind across every session and every cortex.',
        sec('Instructions', ['<textarea class="box" rows="3" aria-label="Instructions">Keep reports terse: what changed and what failed. Don\'t narrate between steps.\nEvery tunable goes in .env through Core.config.setting. LF line endings.</textarea>',
                             '<div class="row muted" style="font-size:12.5px">Projects add their own from CLAUDE.md, AGENTS.md or ALPHA.md; those win inside the project.<span class="tag g" style="margin-left:auto">3 found</span></div>']) +
        sec('Memory', [sr('Remember across sessions', 'What it lived, was told and read, each with where it came from', sw(True, 'Remember')),
                       sr('Whose memory', 'Session tokens keep people apart on a shared PC', seg(['Per account', 'One shared'], 0, 'Memory scope')),
                       sr('Sleep at', 'Replays the day; only confirmed entries become lasting', '<div class="row">' + field('2:00', 64, 'Sleep time') + sw(True, 'Sleep') + '</div>'),
                       sr('What Alpha knows about you', '<span class="row wrap" style="gap:6px;margin-top:6px"><span class="chip sm">prefers terse reports</span><span class="chip sm">two laptops</span><span class="chip sm">Aretlyx is his SaaS</span><span class="chip sm dash">works late evenings · inferred</span></span>',
                          '<a class="btn sm" href="Memory.dc.html">Open memory</a>')],
            '<button class="btn sm danger" type="button">Forget everything about me</button>') +
        sec('Session tokens', ['<div class="table"><div class="tr"><span>Device</span><span>Token</span><span>Last used</span><span></span></div>'
                               '<div class="tr"><span class="row"><span class="dot run"></span>Legion · this PC</span><span class="mono muted">ac_sess_&#8226;&#8226;&#8226;&#8226;4f2a</span><span>now</span><button class="btn sm" type="button">Revoke</button></div>'
                               '<div class="tr"><span class="row"><span class="dot"></span>Dell · runs the mind</span><span class="mono muted">ac_sess_&#8226;&#8226;&#8226;&#8226;91c0</span><span>2 days ago</span><button class="btn sm" type="button">Revoke</button></div></div>'],
            '<button class="btn sm" type="button">%s New token</button>' % I('plus', 13)))
    conn = lambda ic, c, n, s, st: ('<div class="card" style="padding:14px;display:flex;flex-direction:column;gap:10px"><div class="row"><span class="ic" style="width:34px;height:34px;border-radius:10px;background:var(--raised);display:grid;place-items:center;color:%s">%s</span>'
                                    '<b style="font-weight:600">%s</b><span style="margin-left:auto">%s</span></div><span class="muted" style="font-size:12.5px">%s</span></div>') % (c, I(ic, 17), n, st, s)
    skill = lambda n, s, by: '<div class="li" style="align-items:center"><span class="dot %s"></span><div class="t"><div class="mono" style="font-size:13px">%s</div><div>%s</div></div><span class="tag %s">%s</span>%s</div>' % (
        'done' if by != 'off' else '', n, s, 'v' if by == 'forged by Alpha' else 'g', by, sw(by != 'off', n))
    settings('SettingsCustomize.dc.html', 'Customize', 'Customize', 'Connectors, skills and plugins. Alpha can also forge its own.',
        sec('Connectors', ['<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px">' +
                           conn('github', 'var(--text)', 'GitHub', 'PRs, issues, CI. Pushing always asks.', '<span class="tag l">connected</span>') +
                           conn('plug', 'var(--acc)', 'Aretlyx', 'MCP · 56 tools. Spends credits; asks first.', '<span class="tag l">connected</span>') +
                           conn('db', 'var(--mind)', 'Postgres', 'Read-only queries against a URL you give.', '<button class="btn sm" type="button">Connect</button>') + '</div>'],
            '<button class="btn sm" type="button">%s Add MCP server</button>' % I('plus', 13)) +
        sec('Skills', ['<div class="list">' + skill('run-proof', 'Proof run with McNemar and evidence', 'yours') + skill('commit-lf', 'Commit with LF and a diff --stat check', 'forged by Alpha') +
                       skill('memory-soak', '90-day memory soak, no model', 'yours') + skill('release-notes', 'Draft notes from merged PRs', 'off') + '</div>'],
            '<button class="btn sm" type="button">%s New skill</button>' % I('plus', 13)) +
        sec('Plugins', [sr('Browse plugins', 'Skills, connectors and panes bundled together', '<button class="btn sm" type="button">Open</button>')]))
    def theme_card(cls, name, sub, on=False):
        prev = ('<div class="%s" style="height:120px;border-radius:12px;background:var(--bg);border:1px solid var(--frame);display:grid;grid-template-columns:26px 1fr;overflow:hidden">'
                '<div style="background:var(--rail);border-right:1px solid var(--line);display:flex;flex-direction:column;align-items:center;gap:6px;padding-top:8px">'
                '<span style="width:14px;height:14px;border-radius:4px;background:var(--grad)"></span><span style="width:14px;height:14px;border-radius:4px;background:var(--rail-on)"></span><span style="width:10px;height:10px;border-radius:3px;background:var(--line-3)"></span></div>'
                '<div style="padding:10px;display:flex;flex-direction:column;gap:7px"><div style="height:30px;border-radius:7px;background:var(--hero);border:1px solid var(--hero-line)"></div>'
                '<div style="height:8px;width:70%%;border-radius:3px;background:var(--line-3)"></div><div style="display:flex;gap:5px"><span style="height:14px;width:30px;border-radius:4px;background:var(--acc-bg)"></span>'
                '<span style="height:14px;width:22px;border-radius:4px;background:var(--mind)"></span><span style="margin-left:auto;height:14px;width:36px;border-radius:5px;background:var(--grad)"></span></div></div></div>') % cls
        return ('<div class="col" style="gap:8px"><div style="border-radius:14px;padding:3px;border:2px solid %s">%s</div><div class="row"><b style="font-weight:600;font-size:13.5px">%s</b>%s</div>'
                '<span class="muted" style="font-size:12px;margin-top:-6px">%s</span></div>') % ('var(--acc)' if on else 'transparent', prev, name, '<span class="tag v" style="margin-left:auto">on</span>' if on else '', sub)
    settings('SettingsAppearance.dc.html', 'Appearance', 'Appearance', 'Herzian Code shares Aretlyx\'s layout and wears its own colours.',
        sec('Theme', ['<div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px">' + theme_card('t-ember', 'Ember', 'gold to coral; teal mind', True) +
                      theme_card('t-aretlyx', 'Aretlyx', 'violet to cyan, the sibling app') + theme_card('t-tide', 'Tide', 'teal to blue') + theme_card('t-paper', 'Paper', 'light, warm') + '</div>',
                      sr('Match Windows', 'Paper by day, your dark theme at night', sw(False, 'Match Windows'))]) +
        sec('Layout', [sr('Density', '', seg(['Comfortable', 'Compact'], 0, 'Density')), sr('Text size', '', seg(['13', '14', '15', '16'], 1, 'Text size')),
                       sr('Pane dock', 'Where Terminal, Changes and the rest sit', seg(['Right', 'Bottom'], 0, 'Dock position')),
                       sr('Code font', '', '<span class="pill" style="height:34px;font-family:var(--mono);font-size:12.5px">JetBrains Mono %s</span>' % I('down', 13, 'color:var(--text-3)'))]) +
        sec('Motion and bubble', [sr('Reduce motion', 'No springs or glows', sw(False, 'Reduce motion')),
                                  sr('Show the bubble over other apps', 'Snaps to the screen edge', sw(True, 'Bubble')),
                                  sr('Bubble ring shows', '', seg(['Job progress', 'Budget left', 'Off'], 0, 'Bubble ring'))]))

# ---------- build ----------
session_page('Main.dc.html', 'mid-job', 'term', TERM)
session_page('Changes.dc.html', 'Changes', 'changes', CHANGES, done=True)
session_page('Browser.dc.html', 'Browser pane', 'browser', BROWSER)
session_page('Files.dc.html', 'Files pane', 'files', FILES)
session_page('Tasks.dc.html', 'Tasks pane', 'tasks', TASKS)
session_page('SideChat.dc.html', 'Side chat', 'chat', SIDECHAT)
session_page('MainPaper.dc.html', 'Paper theme', 'term', TERM, theme='t-paper')
empty()
empty('t-tide', 'EmptyTide.dc.html')
agents(); memory(); tools(); bubble(); screenshot(); cortex(); all_settings()

X = 1520
rows = [('Working session', ['Main', 'Changes', 'Empty']),
        ('Panes', ['Browser', 'Files', 'Tasks', 'SideChat']),
        ('Canvases', ['Agents', 'Memory', 'Tools']),
        ('Bubble and overlays', ['Bubble', 'Screenshot', 'Cortex']),
        ('Settings', ['SettingsCode', 'SettingsNotifications', 'SettingsCapabilities']),
        ('Settings, continued', ['SettingsAlpha', 'SettingsCustomize', 'SettingsAppearance']),
        ('Themes', ['MainPaper', 'EmptyTide'])]
titles = {'Main': 'Main window, mid-job (Terminal)', 'Changes': 'Changes pane, job done', 'Empty': 'New session', 'Browser': 'Browser pane',
          'Files': 'Files pane', 'Tasks': 'Tasks pane (background work)', 'SideChat': 'Side chat', 'Agents': 'Agents canvas', 'Memory': 'Memory canvas',
          'Tools': 'Tools canvas and the forge', 'Bubble': 'Bubble and its panels', 'Screenshot': 'Screenshot overlay', 'Cortex': 'Switch cortex',
          'SettingsCode': 'Settings: Code', 'SettingsNotifications': 'Settings: Notifications', 'SettingsCapabilities': 'Settings: Capabilities',
          'SettingsAlpha': 'Settings: Your Alpha', 'SettingsCustomize': 'Settings: Customize', 'SettingsAppearance': 'Settings: Appearance',
          'MainPaper': 'Main window in Paper (light)', 'EmptyTide': 'New session in Tide'}
cv = json.load(open(os.path.join(OUT, 'canvas.json'), encoding='utf-8'))
boards, order, notes = {}, [], {}
y = 0
for ri, (rt, names) in enumerate(rows):
    notes['row%d' % ri] = {'x': 0, 'y': y - 260, 'text': rt, 'kind': 'title1', 'maxW': 4640}
    x = 0
    for n in names:
        f = n + '.dc.html'
        w, h = (1600, 760) if n == 'Bubble' else (1440, 900)
        b = {'x': x, 'y': y, 'w': w, 'h': h, 'title': titles[n]}
        if n != 'Bubble':
            b['expand'] = 'fill'
        boards[f] = b; order.append(f)
        x += w + 80
    y += 1300
cv['boards'], cv['order'], cv['notes'] = boards, order, notes
open(os.path.join(OUT, 'canvas.json'), 'w', encoding='utf-8', newline='\n').write(json.dumps(cv, indent=1))
print('ok', len(order))
