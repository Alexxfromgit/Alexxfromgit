"""Build the Open Source description cards and the hero banner for README.md.

Each card is a 1200x600 SVG drawn in its project's own fonts and colours. The fonts are subset to
the card's text and embedded as base64 WOFF2, because GitHub renders README images with no access
to external fonts.

    pip install fonttools brotli
    python scripts/build-project-cards.py

Source fonts and their OFL licenses live in scripts/fonts/. Copy (names, summaries, platforms and
stacks) mirrors xenvaultinteractive-com/lib/projects.ts; update both together.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path
from xml.sax.saxutils import escape

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / "scripts" / "fonts"
OUT = ROOT / "assets" / "projects"
W, H = 1200, 600

_font_cache: dict[tuple, TTFont] = {}


def load_font(file: str, axes: dict[str, float] | None) -> TTFont:
    key = (file, tuple(sorted((axes or {}).items())))
    if key not in _font_cache:
        font = TTFont(FONTS / file)
        if "fvar" in font:
            font = instancer.instantiateVariableFont(font, axes or {}, inplace=False)
        _font_cache[key] = font
    return _font_cache[key]


class Face:
    """One embedded font on one card. Records every character drawn with it."""

    def __init__(self, card: "Card", key: str, file: str, axes: dict[str, float] | None = None):
        self.family = f"{card.slug}-{key}"
        self.font = load_font(file, axes)
        self.chars: set[str] = set()
        self._cmap = self.font.getBestCmap()
        self._hmtx = self.font["hmtx"]
        self._upem = self.font["head"].unitsPerEm

    def width(self, text: str, size: float, spacing: float = 0) -> float:
        units = 0
        for ch in text:
            glyph = self._cmap.get(ord(ch)) or ".notdef"
            units += self._hmtx[glyph][0]
        return units * size / self._upem + spacing * len(text)

    def wrap(self, text: str, size: float, max_width: float) -> list[str]:
        lines, line = [], ""
        for word in text.split():
            trial = f"{line} {word}".strip()
            if line and self.width(trial, size) > max_width:
                lines.append(line)
                line = word
            else:
                line = trial
        return lines + [line] if line else lines

    def text(self, x, y, s, size, fill, spacing=0, anchor="start", extra="") -> str:
        self.chars.update(s)
        ls = f' letter-spacing="{spacing}"' if spacing else ""
        an = f' text-anchor="{anchor}"' if anchor != "start" else ""
        return (f'<text x="{x}" y="{y}" font-family="{self.family}" font-size="{size}" '
                f'fill="{fill}" xml:space="preserve"{ls}{an}{extra}>{escape(s)}</text>')

    def lines(self, x, y, lines, size, leading, fill, **kw) -> str:
        return "\n".join(self.text(x, y + i * leading, s, size, fill, **kw) for i, s in enumerate(lines))

    def headline(self, x, y, text, size, leading, max_width, fill, accent_phrase="", accent="", spacing=0):
        """Wrapped display text with one phrase picked out in the accent colour.

        Returns (svg, y of the last line, width of the last line).
        """
        words = text.split()
        marked = [False] * len(words)
        if accent_phrase:
            target = accent_phrase.split()
            for i in range(len(words) - len(target) + 1):
                if words[i:i + len(target)] == target:
                    marked[i:i + len(target)] = [True] * len(target)
                    break
            else:
                raise ValueError(f"{accent_phrase!r} not in {text!r}")
        rows, row = [], []
        for word, hot in zip(words, marked):
            trial = " ".join(w for w, _ in row + [(word, hot)])
            if row and self.width(trial, size, spacing) > max_width:
                rows.append(row)
                row = []
            row.append((word, hot))
        rows.append(row)
        ls = f' letter-spacing="{spacing}"' if spacing else ""
        out = []
        for n, row in enumerate(rows):
            spans, run, run_hot = [], [], row[0][1]
            for word, hot in row + [("", None)]:
                if hot != run_hot and run:
                    chunk = " ".join(run) + (" " if word else "")
                    self.chars.update(chunk)
                    spans.append(f'<tspan fill="{accent if run_hot else fill}">{escape(chunk)}</tspan>')
                    run = []
                run_hot = hot
                if word:
                    run.append(word)
            out.append(f'<text x="{x}" y="{y + n * leading}" font-family="{self.family}" font-size="{size}" '
                       f'xml:space="preserve"{ls}>{"".join(spans)}</text>')
        last = " ".join(w for w, _ in rows[-1])
        return "\n".join(out), y + (len(rows) - 1) * leading, self.width(last, size, spacing)

    def font_face(self) -> str:
        opts = subset.Options()
        opts.flavor = "woff2"
        opts.layout_features = ["kern", "liga", "calt", "tnum"]
        opts.name_IDs = []
        opts.notdef_outline = True
        sub = subset.Subsetter(opts)
        font = TTFont(io.BytesIO(_to_bytes(self.font)))
        sub.populate(text="".join(sorted(self.chars)) + " ")
        sub.subset(font)
        buf = io.BytesIO()
        font.flavor = "woff2"
        font.save(buf)
        data = base64.b64encode(buf.getvalue()).decode()
        return f"@font-face{{font-family:'{self.family}';src:url(data:font/woff2;base64,{data}) format('woff2');}}"


def _to_bytes(font: TTFont) -> bytes:
    buf = io.BytesIO()
    font.flavor = None
    font.save(buf)
    return buf.getvalue()


class Card:
    def __init__(self, slug: str, title: str):
        self.slug, self.title = slug, title
        self.faces: list[Face] = []

    def face(self, key, file, axes=None) -> Face:
        f = Face(self, key, file, axes)
        self.faces.append(f)
        return f

    def render(self, body: str, defs: str = "", w: int = W, h: int = H) -> str:
        css = "".join(f.font_face() for f in self.faces if f.chars)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
                f'role="img" aria-label="{escape(self.title)}">\n'
                f"<defs><style>{css}</style>{defs}</defs>\n{body}\n</svg>\n")


# ─────────────────────────────── 1 · Emma Space ───────────────────────────────
def emmaspace() -> str:
    c = Card("emmaspace", "Emma Space")
    display = c.face("display", "Manrope-VF.ttf", {"wght": 800})
    body = c.face("body", "Manrope-VF.ttf", {"wght": 500})
    mono = c.face("mono", "SpaceMono-Regular.ttf")
    mono_b = c.face("monob", "SpaceMono-Bold.ttf")
    head, head_end, _ = display.headline(80, 196, "A fast disk-space analyzer.", 60, 68, 720, "#f4f3ff",
                                         "disk-space analyzer.", "#84e5ff", spacing=-2)
    sub = body.wrap("NTFS MFT scanning, treemap, duplicates and snapshots.", 36, 740)
    tiles = [  # treemap: x, y, w, h, colour, opacity
        (840, 64, 170, 120, "#a8b4ff", 0.9), (1014, 64, 110, 72, "#84e5ff", 0.85), (1014, 140, 52, 44, "#6E4CF5", 0.9),
        (1070, 140, 54, 44, "#a8b4ff", 0.45), (840, 188, 96, 62, "#84e5ff", 0.5), (940, 188, 70, 62, "#6E4CF5", 0.75),
        (1014, 188, 110, 62, "#a8b4ff", 0.6),
    ]
    rects = "\n".join(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{col}" opacity="{op}">'
        f'<animate attributeName="opacity" values="{op};{op * 0.55:.2f};{op}" dur="{5 + i * 0.7:.1f}s" repeatCount="indefinite"/></rect>'
        for i, (x, y, w, h, col, op) in enumerate(tiles))
    stars = "\n".join(
        f'<circle cx="{x}" cy="{y}" r="{r}" fill="#f4f3ff" opacity="{o}">'
        f'<animate attributeName="opacity" values="{o};.05;{o}" dur="{2.5 + i * 0.9:.1f}s" begin="{i * 0.4:.1f}s" repeatCount="indefinite"/></circle>'
        for i, (x, y, r, o) in enumerate([
            (120, 50, 1.4, .5), (420, 90, 1, .4), (700, 40, 1.6, .55), (760, 300, 1, .35), (1150, 330, 1.3, .45),
            (560, 560, 1.2, .35), (980, 540, 1, .4), (300, 300, 0.9, .3), (640, 380, 1.1, .4), (1160, 40, 1.2, .5)]))
    defs = ('<radialGradient id="glow" cx="85%" cy="15%" r="70%"><stop offset="0" stop-color="#4f5bd5" stop-opacity=".45"/>'
            '<stop offset="1" stop-color="#080b19" stop-opacity="0"/></radialGradient>'
            '<linearGradient id="beam" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#84e5ff" stop-opacity="0"/>'
            '<stop offset=".85" stop-color="#84e5ff" stop-opacity=".35"/><stop offset="1" stop-color="#ffffff" stop-opacity=".9"/></linearGradient>'
            '<clipPath id="map"><rect x="840" y="64" width="284" height="186" rx="6"/></clipPath>')
    # an MFT scan sweeping down the treemap, then a short pause
    scan = """<g clip-path="url(#map)"><rect x="840" y="-40" width="284" height="40" fill="url(#beam)">
  <animate attributeName="y" values="24;250;250" keyTimes="0;.7;1" dur="3.6s" repeatCount="indefinite"/></rect></g>"""
    cursor_x = 80 + mono_b.width("SCANNING C:\\", 24, 5) + 6
    body_svg = f"""<rect width="{W}" height="{H}" fill="#080b19"/>
<rect width="{W}" height="{H}" fill="url(#glow)"><animate attributeName="opacity" values="1;.6;1" dur="7s" repeatCount="indefinite"/></rect>
{stars}
{rects}
{scan}
{mono_b.text(80, 112, "SCANNING C:\\", 24, "#84e5ff", spacing=5)}
<rect x="{cursor_x:.0f}" y="92" width="13" height="24" fill="#84e5ff"><animate attributeName="opacity" values="1;1;0;0" keyTimes="0;.5;.5;1" dur="1.1s" repeatCount="indefinite"/></rect>
{head}
{body.lines(80, head_end + 60, sub, 36, 48, "#b7bddb")}
<line x1="80" y1="430" x2="1120" y2="430" stroke="#262d4c" stroke-width="2"/>
{emma_platforms(mono_b, mono)}"""
    return c.render(body_svg, defs)


# ─────────────────────────────── 2 · Ferry ───────────────────────────────
def ferry() -> str:
    c = Card("ferry", "Ferry")
    heavy = c.face("heavy", "Recursive-Variable.woff2", {"wght": 1000})
    bold = c.face("bold", "Recursive-Variable.woff2", {"wght": 700})
    body = c.face("body", "Recursive-Variable.woff2", {"wght": 400})
    head, head_end, head_w = heavy.headline(80, 180, "Send files and folders peer to peer.", 66, 72, 700, "#f6eff5",
                                            "peer to peer.", "#ff2d95", spacing=-2)
    sub = body.wrap("Encrypted, resumable transfers and no accounts.", 34, 700)
    perf = "\n".join(f'<circle cx="{1094}" cy="{y}" r="5" fill="#110b14"/>' for y in range(96, 262, 22))
    ticket = f"""<g transform="translate(0 -20) rotate(-6 960 170)">
  <rect x="820" y="80" width="300" height="190" rx="16" fill="#fbf6fa"/>
  <rect x="820" y="80" width="300" height="46" rx="16" fill="#ff2d95"/>
  <rect x="820" y="110" width="300" height="16" fill="#ff2d95"/>
  {bold.text(842, 112, "SHARE TICKET", 20, "#fbf6fa", spacing=3)}
  {heavy.text(842, 178, "FRY-7Q2", 38, "#2a0d20")}
  {body.text(842, 214, "4 files · 2.1 GB", 20, "#2a0d20")}
  {body.text(842, 244, "end-to-end encrypted", 18, "#b8106a")}
  {perf}
</g>"""
    defs = ('<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#110b14"/>'
            '<stop offset="1" stop-color="#08060b"/></linearGradient>'
            '<radialGradient id="neon" cx="80%" cy="30%" r="55%"><stop offset="0" stop-color="#ff2d95" stop-opacity=".35"/>'
            '<stop offset="1" stop-color="#ff2d95" stop-opacity="0"/></radialGradient>'
            '<filter id="blur"><feGaussianBlur stdDeviation="4"/></filter>')
    chips, centres, x = [], [], 80
    for i, label in enumerate(["Windows", "macOS", "Linux", "Android"]):
        w = body.width(label, 28) + 44
        # each platform lights up in turn, like a transfer hopping between devices
        chips.append(f'<rect x="{x}" y="478" width="{w:.0f}" height="52" rx="26" fill="#ff2d95" fill-opacity="0" stroke="#ff2d95" stroke-width="2">'
                     f'<animate attributeName="fill-opacity" values=".4;0;0;.4" keyTimes="0;.18;.97;1" dur="4s" begin="{i:.0f}s" repeatCount="indefinite"/></rect>')
        chips.append(body.text(x + 22, 513, label, 28, "#f6eff5"))
        centres.append(x + w / 2)
        x += w + 14
    # a packet hops over the chips, landing on each one as it lights up
    hop = f"M {centres[0]:.0f} 478" + "".join(
        f" Q {(a + b) / 2:.0f} 432, {b:.0f} 478" for a, b in zip(centres, centres[1:]))
    hopper = (f'<circle r="7" fill="#fbf6fa"><animateMotion dur="4s" keyPoints="0;.333;.667;1;1" keyTimes="0;.25;.5;.75;1" calcMode="linear" repeatCount="indefinite" path="{hop}"/>'
              '<animate attributeName="opacity" values="1;1;0;0" keyTimes="0;.75;.8;1" dur="4s" repeatCount="indefinite"/></circle>')
    chips.append(f'<path d="{hop}" fill="none" stroke="#ff2d95" stroke-width="1.5" stroke-dasharray="3 7" opacity=".5"/>')
    chips.append(hopper)
    route = "M 800 330 C 900 300, 1000 360, 1120 320"
    packets = "\n".join(
        f'<circle r="{r}" fill="{col}"><animateMotion dur="3s" begin="{b}s" repeatCount="indefinite" path="{route}"/>'
        f'<animate attributeName="opacity" values="0;1;1;0" keyTimes="0;.1;.85;1" dur="3s" begin="{b}s" repeatCount="indefinite"/></circle>'
        for r, col, b in [(6, "#fbf6fa", 0), (4, "#ff7ac0", 1), (4, "#e2b354", 2)])
    dot_x, dot_y = 80 + head_w + 12, head_end - 8
    body_svg = f"""<rect width="{W}" height="{H}" fill="url(#bg)"/>
<rect width="{W}" height="{H}" fill="url(#neon)"><animate attributeName="opacity" values="1;.55;1" dur="5s" repeatCount="indefinite"/></rect>
<path d="{route}" stroke="#ff2d95" stroke-width="3" fill="none" filter="url(#blur)" opacity=".8"><animate attributeName="opacity" values=".8;.35;.8" dur="2s" repeatCount="indefinite"/></path>
<path d="{route}" stroke="#ff7ac0" stroke-width="1.5" fill="none"/>
{packets}
<g><animateTransform attributeName="transform" type="translate" values="0 0;0 -8;0 0" dur="5s" repeatCount="indefinite"/>
{ticket}
</g>
{head}
<circle cx="{dot_x:.0f}" cy="{dot_y}" r="9" fill="#ff2d95" fill-opacity=".35"><animate attributeName="r" values="9;22;9" dur="2s" repeatCount="indefinite"/><animate attributeName="fill-opacity" values=".35;0;.35" dur="2s" repeatCount="indefinite"/></circle>
<circle cx="{dot_x:.0f}" cy="{dot_y}" r="9" fill="#ff2d95"/>
{body.lines(80, head_end + 58, sub, 34, 46, "#b3a3b4")}
{"".join(chips)}"""
    return c.render(body_svg, defs)


# ─────────────────────────────── 3 · UPS-BMC ───────────────────────────────
def ups_bmc() -> str:
    c = Card("ups-bmc", "UPS-BMC")
    display = c.face("display", "Inter-VF.ttf", {"wght": 700, "opsz": 32})
    body = c.face("body", "Inter-VF.ttf", {"wght": 400, "opsz": 24})
    semi = c.face("semi", "Inter-VF.ttf", {"wght": 600, "opsz": 14})
    mono = c.face("mono", "JetBrainsMono-VF.ttf", {"wght": 600})
    head, _, _ = display.headline(80, 184, "Outage reports and battery health for USB HID UPS units.", 52, 62, 760,
                                  "#e6edf3", "battery health", "#22c55e", spacing=-1)
    segs = "\n".join(
        f'<rect x="{900 + i * 40}" y="122" width="32" height="76" rx="4" fill="#22c55e" opacity="{0.35 + i * 0.13:.2f}">'
        f'<animate attributeName="opacity" values="{0.35 + i * 0.13:.2f};1;{0.35 + i * 0.13:.2f}" dur="2.4s" begin="{i * 0.3:.1f}s" repeatCount="indefinite"/></rect>'
        for i in range(5))
    def flip(values: list[str], x, y, size, col, dur=6) -> str:
        """Cycle through readings, one at a time, like a live value."""
        n, out = len(values), []
        for i, v in enumerate(values):
            on = ";".join("1" if j == i else "0" for j in range(n)) + (";1" if i == 0 else ";0")
            keys = ";".join(f"{j / n:.3f}" for j in range(n)) + ";1"
            out.append(mono.text(x, y, v, size, col, extra=f' opacity="{1 if i == 0 else 0}"').replace(
                "</text>", f'<animate attributeName="opacity" values="{on}" keyTimes="{keys}" calcMode="discrete" dur="{dur}s" repeatCount="indefinite"/></text>'))
        return "\n".join(out)

    tiles = []
    for i, (label, values, col) in enumerate([("CHARGE", ["100%"], "#22c55e"), ("RUNTIME", ["42 min", "41 min", "42 min"], "#60a5fa"),
                                              ("LOAD", ["18%", "21%", "17%", "19%"], "#f59e0b")]):
        x = 80 + i * 220
        tiles.append(f'<rect x="{x}" y="360" width="200" height="96" rx="12" fill="#161b22" stroke="#262d36"/>')
        tiles.append(semi.text(x + 20, 394, label, 16, "#8b949e", spacing=2))
        tiles.append(flip(values, x + 20, 438, 32, col) if len(values) > 1 else mono.text(x + 20, 438, values[0], 32, col))
    # mains voltage trace under the battery: drawn left to right, with a live dot riding it
    pts = [(880 + i * 12, 290 + (8 if i % 7 == 3 else -6 if i % 5 == 1 else 0) + (i % 3) * 2) for i in range(20)]
    trace = "M " + " L ".join(f"{x} {y}" for x, y in pts)
    sparkline = f"""<rect x="880" y="236" width="232" height="96" rx="12" fill="#161b22" stroke="#262d36"/>
{semi.text(896, 262, "MAINS", 14, "#8b949e", spacing=2)}
{flip(["230 V", "231 V", "229 V"], 1096, 262, 16, "#60a5fa", dur=4).replace('<text ', '<text text-anchor="end" ')}
<path d="{trace}" fill="none" stroke="#60a5fa" stroke-width="2.5" stroke-linejoin="round" pathLength="1" stroke-dasharray="1" stroke-dashoffset="1">
  <animate attributeName="stroke-dashoffset" values="1;0;0" keyTimes="0;.75;1" dur="4s" repeatCount="indefinite"/></path>
<circle r="4" fill="#60a5fa"><animateMotion dur="4s" keyPoints="0;1;1" keyTimes="0;.75;1" calcMode="linear" repeatCount="indefinite" path="{trace}"/>
  <animate attributeName="opacity" values="1;1;0" keyTimes="0;.95;1" dur="4s" repeatCount="indefinite"/></circle>"""
    body_svg = f"""<rect width="{W}" height="{H}" fill="#0d1117"/>
<rect x="880" y="104" width="232" height="112" rx="14" fill="#161b22" stroke="#262d36" stroke-width="2"/>
<rect x="1112" y="138" width="12" height="44" rx="3" fill="#262d36"/>
{segs}
{sparkline}
<circle cx="92" cy="96" r="8" fill="#22c55e"><animate attributeName="opacity" values="1;.35;1" dur="1.6s" repeatCount="indefinite"/></circle>
{mono.text(112, 104, "ON LINE · AC POWER", 24, "#22c55e", spacing=2)}
{head}
{"".join(tiles)}
<rect x="760" y="360" width="360" height="96" rx="12" fill="#161b22" stroke="#262d36"/>
{semi.text(780, 394, "BATTERY HEALTH", 16, "#8b949e", spacing=2)}
<rect x="780" y="416" width="320" height="14" rx="7" fill="#262d36"/>
<rect x="780" y="416" width="282" height="14" rx="7" fill="#22c55e"><animate attributeName="width" values="14;282;282" keyTimes="0;.4;1" dur="6s" repeatCount="indefinite"/></rect>
{mono.text(1100, 394, "88%", 16, "#22c55e", anchor="end")}
{ups_platforms(semi, mono)}"""
    return c.render(body_svg)


# ─────────────────────────────── 4 · Mountly ───────────────────────────────
def mountly() -> str:
    c = Card("mountly", "Mountly")
    display = c.face("display", "Inter-VF.ttf", {"wght": 700, "opsz": 32})
    body = c.face("body", "Inter-VF.ttf", {"wght": 400, "opsz": 24})
    semi = c.face("semi", "Inter-VF.ttf", {"wght": 600, "opsz": 14})
    mono = c.face("mono", "CascadiaMono-VF.ttf", {"wght": 400})
    head, head_end, _ = display.headline(80, 188, "Virtual drives for Windows.", 66, 74, 700, "#EEEAF6",
                                         "Virtual drives", "#2DD4BF", spacing=-2)
    sub = mono.wrap("Mount ISO, VHD/VHDX, BIN/CUE, NRG, MDS/MDF and CloneCD images.", 26, 780)
    defs = ('<linearGradient id="iri" x1="0" y1="0" x2="1" y2="1">'
            + "".join(f'<stop offset="{o}" stop-color="{col}"/>' for o, col in
                      [(0, "#2DD4BF"), (.25, "#60A5FA"), (.5, "#8B5CF6"), (.75, "#FF4FA3"), (1, "#F5B84A")])
            + '</linearGradient><radialGradient id="sheen" cx="35%" cy="30%" r="70%">'
              '<stop offset="0" stop-color="#ffffff" stop-opacity=".35"/><stop offset="1" stop-color="#ffffff" stop-opacity="0"/></radialGradient>'
            # a moving copy of the iridescent gradient for the shimmering underline
            '<linearGradient id="iriShift" gradientUnits="userSpaceOnUse" x1="80" y1="0" x2="200" y2="0" spreadMethod="reflect">'
            + "".join(f'<stop offset="{o}" stop-color="{col}"/>' for o, col in
                      [(0, "#2DD4BF"), (.25, "#60A5FA"), (.5, "#8B5CF6"), (.75, "#FF4FA3"), (1, "#F5B84A")])
            + '<animateTransform attributeName="gradientTransform" type="translate" from="0 0" to="240 0" dur="3s" repeatCount="indefinite"/>'
              '</linearGradient>')
    # mounting progress: a teal arc closes around the disc, holds, then resets
    progress = """<g transform="translate(1010 180) rotate(-90)">
  <circle r="138" fill="none" stroke="#15141D" stroke-width="6"/>
  <circle r="138" fill="none" stroke="#2DD4BF" stroke-width="6" stroke-linecap="round" pathLength="1" stroke-dasharray="1" stroke-dashoffset="1">
    <animate attributeName="stroke-dashoffset" values="1;0;0;1" keyTimes="0;.55;.85;1" dur="5s" repeatCount="indefinite"/>
    <animate attributeName="stroke-opacity" values="1;1;.3;0" keyTimes="0;.55;.85;1" dur="5s" repeatCount="indefinite"/>
  </circle>
</g>"""
    # a laser read head sweeping across the tracks
    laser = """<g transform="translate(1010 180)">
  <circle r="5" fill="#ffffff" opacity=".9"><animate attributeName="cx" values="44;110;44" dur="2.6s" repeatCount="indefinite"/></circle>
  <circle r="12" fill="#2DD4BF" opacity=".25"><animate attributeName="cx" values="44;110;44" dur="2.6s" repeatCount="indefinite"/></circle>
</g>"""
    disc = """<g transform="translate(1010 180) scale(.87)">
  <g><animateTransform attributeName="transform" type="rotate" from="0" to="360" dur="9s" repeatCount="indefinite"/>
    <circle r="138" fill="url(#iri)"/>
    <circle r="138" fill="url(#sheen)"/>
  </g>
  <circle r="138" fill="none" stroke="#0B0A10" stroke-opacity=".25" stroke-width="1" stroke-dasharray="2 6"/>
  <circle r="100" fill="none" stroke="#ffffff" stroke-opacity=".18" stroke-width="1"/>
  <circle r="70" fill="none" stroke="#ffffff" stroke-opacity=".14" stroke-width="1"/>
  <circle r="40" fill="#15141D"/>
  <circle r="18" fill="#0B0A10" stroke="#2DD4BF" stroke-width="2"/>
</g>"""
    body_svg = f"""<rect width="{W}" height="{H}" fill="#0B0A10"/>
{progress}
{disc}
{laser}
{mono.text(80, 104, "M:\\ ISO · VHDX · BIN/CUE", 24, "#2DD4BF", spacing=1)}
<rect x="{80 + mono.width("M:\\ ISO · VHDX · BIN/CUE", 24, 1) + 6:.0f}" y="84" width="12" height="24" fill="#2DD4BF"><animate attributeName="opacity" values="1;1;0;0" keyTimes="0;.5;.5;1" dur="1.1s" repeatCount="indefinite"/></rect>
{head}
<rect x="80" y="{head_end + 30}" width="120" height="6" rx="3" fill="url(#iriShift)"><animate attributeName="width" values="120;200;120" dur="5s" repeatCount="indefinite"/></rect>
{mono.lines(80, head_end + 86, sub, 26, 38, "#8E89A3")}
<line x1="80" y1="436" x2="1120" y2="436" stroke="#15141D" stroke-width="2"/>
{mountly_platforms(semi, mono)}"""
    return c.render(body_svg, defs)


# ─────────────────────────────── 5 · PDF Meta Viewer ───────────────────────────────
def pdf_meta_viewer() -> str:
    c = Card("pdf-meta-viewer", "PDF Meta Viewer")
    display = c.face("display", "Inter-VF.ttf", {"wght": 700, "opsz": 32})
    body = c.face("body", "Inter-VF.ttf", {"wght": 400, "opsz": 24})
    semi = c.face("semi", "Inter-VF.ttf", {"wght": 600, "opsz": 14})
    mono = c.face("mono", "JetBrainsMono-VF.ttf", {"wght": 400})
    head, head_end, _ = display.headline(80, 176, "Inspect PDF metadata.", 76, 84, 620, "#24272C",
                                         "PDF metadata.", "#CE3E43", spacing=-2)
    sub = body.wrap("Preview extracted text and export JSON, on your own machine.", 36, 1000)
    rows = [("dc:title", "Annual report"), ("pdf:PDFVersion", "1.7"), ("xmp:CreatorTool", "Writer")]
    table = []
    for i, (k, v) in enumerate(rows):
        y = 120 + i * 34
        table.append(f'<rect x="760" y="{y - 24}" width="340" height="32" fill="{"#F7F8FA" if i % 2 else "#FFFFFF"}"/>')
        table.append(mono.text(772, y, k, 16, "#6E7580"))
        table.append(mono.text(950, y, v, 16, "#24272C"))
    body_svg = f"""<rect width="{W}" height="{H}" fill="#E9EBEF"/>
<rect x="40" y="36" width="1120" height="528" rx="20" fill="#FFFFFF" stroke="#D5D9DF"/>
<path d="M 40 56 a 20 20 0 0 1 20 -20 h 1080 a 20 20 0 0 1 20 20 v 18 h -1120 z" fill="#F2F3F5"/>
<line x1="40" y1="74" x2="1160" y2="74" stroke="#D5D9DF"/>
{semi.text(64, 62, "PDF Meta Viewer — report.pdf", 16, "#6E7580")}
<rect x="40" y="73" width="0" height="3" fill="#CE3E43">
  <animate attributeName="width" values="0;1120;1120;0" keyTimes="0;.45;.9;1" dur="6s" repeatCount="indefinite"/>
  <animate attributeName="opacity" values="1;1;0;0" keyTimes="0;.45;.6;1" dur="6s" repeatCount="indefinite"/></rect>
<rect x="748" y="88" width="364" height="116" rx="10" fill="none" stroke="#D5D9DF"/>
{"".join(table)}
<rect x="752" y="96" width="356" height="32" rx="4" fill="#CE3E43" fill-opacity=".08" stroke="#CE3E43" stroke-opacity=".6">
  <animate attributeName="y" values="96;130;164" calcMode="discrete" dur="3s" repeatCount="indefinite"/></rect>
<g opacity="0"><animate attributeName="opacity" values="1;0;0" keyTimes="0;.45;1" calcMode="discrete" dur="6s" repeatCount="indefinite"/>
  <circle cx="764" cy="222" r="7" fill="none" stroke="#3770BE" stroke-width="2.5" stroke-dasharray="30 14">
    <animateTransform attributeName="transform" type="rotate" from="0 764 222" to="360 764 222" dur="1s" repeatCount="indefinite"/></circle>
  {semi.text(780, 228, "Analysing report.pdf…", 15, "#3770BE")}
</g>
<g opacity="0"><animate attributeName="opacity" values="0;1;1" keyTimes="0;.45;1" calcMode="discrete" dur="6s" repeatCount="indefinite"/>
  <rect x="756" y="214" width="16" height="16" rx="3" fill="#268B56"/>
  <path d="M 760 222 l 3 3 l 6 -6" stroke="#ffffff" stroke-width="2" fill="none"/>
  {semi.text(780, 228, "Analysed · 42 fields", 15, "#268B56")}
</g>
{head}
{body.lines(80, head_end + 66, sub, 36, 46, "#6E7580")}
{pdf_platforms(semi)}"""
    return c.render(body_svg)


# ─────────────────────────────── 6 · DashCluster ───────────────────────────────
def dashcluster() -> str:
    c = Card("dashcluster", "DashCluster")
    display = c.face("display", "SairaCondensed-Bold.ttf")
    body = c.face("body", "SairaCondensed-Regular.ttf")
    seg = c.face("seg", "DSEG7Classic-Bold.ttf")
    head, head_end, _ = display.headline(80, 200, "INSTRUMENT CLUSTER FOR RACING GAMES", 68, 70, 640, "#c9d1d9",
                                         "RACING GAMES", "#ff6b5e", spacing=1)
    sub = body.wrap("Customizable, with live telemetry on any screen and a visual editor.", 38, 640)
    colours = ["#3ccf4e", "#3ccf4e", "#3ccf4e", "#f5c518", "#f5c518", "#ff3b30", "#ff3b30", "#3b8cff"]
    lights = "\n".join(
        f'<circle cx="{786 + i * 44}" cy="96" r="13" fill="{col}">'
        f'<animate attributeName="opacity" values=".15;.15;1;1;.15" keyTimes="0;{i / 10:.2f};{i / 10 + .05:.2f};.9;1" dur="2.6s" repeatCount="indefinite"/></circle>'
        for i, col in enumerate(colours))
    cycle = 2.6  # one gear pull, in step with the shift lights

    def stepped(values: list[str], slots: list[float], x, y, size, col) -> str:
        """Show values[i] from slots[i] until the next slot: a 7-segment readout ticking over."""
        out = []
        for i, v in enumerate(values):
            on = ["1" if j == i else "0" for j in range(len(values))]
            keys = ";".join(f"{t:.3f}" for t in slots) + ";1"
            vals = ";".join(on) + ";" + on[0]
            out.append(seg.text(x, y, v, size, col, anchor="end", extra=f' opacity="{on[0]}"').replace(
                "</text>", f'<animate attributeName="opacity" values="{vals}" keyTimes="{keys}" calcMode="discrete" dur="{cycle}s" repeatCount="indefinite"/></text>'))
        return "\n".join(out)

    speed = stepped(["212", "231", "249", "266", "281", "288", "274"], [0, .14, .28, .42, .56, .7, .9], 1100, 304, 120, "#58a6ff")
    gear = stepped(["4", "5"], [0, .9], 832, 392, 48, "#ff6b5e")
    rpm_cols = "".join(f'<rect x="{776 + i * 21}" y="158" width="17" height="10" rx="2" fill="{"#ff3b30" if i > 12 else "#f5c518" if i > 9 else "#3ccf4e"}" opacity=".12"/>' for i in range(16))
    rpm = f"""{rpm_cols}
<clipPath id="rpmClip"><rect x="776" y="158" width="40" height="10"><animate attributeName="width" values="40;332;332;40" keyTimes="0;.85;.9;1" dur="{cycle}s" repeatCount="indefinite"/></rect></clipPath>
<g clip-path="url(#rpmClip)">{rpm_cols.replace('opacity=".12"', 'opacity="1"')}</g>"""
    body_svg = f"""<rect width="{W}" height="{H}" fill="#05070a"/>
<rect x="756" y="68" width="372" height="56" rx="28" fill="#0b0e13" stroke="#2a3038"/>
{lights}
<rect x="756" y="146" width="372" height="270" rx="18" fill="#0b0e13" stroke="#2a3038" stroke-width="2"/>
{rpm}
{seg.text(1100, 304, "888", 120, "#58a6ff", anchor="end", extra=' opacity=".08"')}
{speed}
{display.text(1100, 342, "KM/H", 26, "#8b96a5", anchor="end", spacing=4)}
{seg.text(832, 392, "8", 48, "#ff6b5e", anchor="end", extra=' opacity=".1"')}
{gear}
{display.text(846, 392, "GEAR", 20, "#8b96a5", spacing=3)}
{seg.text(1100, 392, "1:32.4", 34, "#c9d1d9", anchor="end")}
{display.text(80, 100, "FORZA HORIZON · FORZA MOTORSPORT", 24, "#58a6ff", spacing=3)}
<rect x="80" y="116" width="80" height="6" fill="#ff6b5e"/><rect x="164" y="116" width="40" height="6" fill="#58a6ff"/>
{head}
{body.lines(80, head_end + 58, sub, 38, 46, "#9aa4b2")}
<line x1="80" y1="446" x2="1120" y2="446" stroke="#2a3038" stroke-width="2"/>
{dash_platforms(display, body, cycle)}"""
    return c.render(body_svg)


# ─────────────────────────────── 7 · EcuDiagSim ───────────────────────────────
def ecudiagsim() -> str:
    c = Card("ecudiagsim", "EcuDiagSim")
    display = c.face("display", "Inter-VF.ttf", {"wght": 700, "opsz": 32})
    body = c.face("body", "Inter-VF.ttf", {"wght": 400, "opsz": 24})
    semi = c.face("semi", "Inter-VF.ttf", {"wght": 600, "opsz": 14})
    mono = c.face("mono", "JetBrainsMono-VF.ttf", {"wght": 400})
    head, head_end, _ = display.headline(80, 168, "A virtual car with networked ECUs on a simulated CAN bus.", 46, 54, 640,
                                         "#e4e8ee", "simulated CAN bus.", "#4aa8ff", spacing=-1)
    sub = body.wrap("Inject faults, then diagnose them with OBD-II and UDS.", 32, 640)
    lamps = []
    for i, (label, col, blink) in enumerate([("ENG", "#3ccf8e", False), ("ABS", "#3ccf8e", False),
                                             ("BCM", "#f5a524", True), ("TCM", "#ff4d5e", True), ("IPC", "#3a404c", False)]):
        x = 800 + i * 64
        anim = (f'<animate attributeName="opacity" values="1;.25;1" dur="{1.2 + i * .3:.1f}s" repeatCount="indefinite"/>'
                if blink else "")
        lamps.append(f'<circle cx="{x}" cy="112" r="14" fill="{col}">{anim}</circle>')
        lamps.append(mono.text(x, 150, label, 14, "#8a93a3", anchor="middle"))
    trace = [("0x7E0", "02 01 0C 00 00 00 00 00", "#e4e8ee"), ("0x7E8", "04 41 0C 1A F8 00 00 00", "#3ccf8e"),
             ("0x7E1", "03 7F 22 31 00 00 00 00", "#ff4d5e")]
    # request, response, then a negative response: frames appear one by one, then the trace clears
    trace_svg = "\n".join(
        mono.text(776, 210 + i * 30, f"{ident}  {data}", 16, col, extra=' opacity="0"').replace(
            "</text>", f'<animate attributeName="opacity" values="0;0;1;1;0" keyTimes="0;{.08 + i * .18:.2f};{.1 + i * .18:.2f};.9;1" dur="6s" repeatCount="indefinite"/></text>')
        for i, (ident, data, col) in enumerate(trace))
    # CAN_H / CAN_L differential signal scrolling under the panel
    bits = "0110100111010010110010111001"
    def wave(y_hi, y_lo, start):
        d, x, level = f"M {start} {y_lo}", start, "0"
        for b in bits * 2:
            if b != level:
                d += f" L {x} {y_hi if b == '1' else y_lo}"
                level = b
            x += 13
            d += f" L {x} {y_hi if level == '1' else y_lo}"
        return d
    period = 13 * len(bits)
    can = f"""<clipPath id="bus"><rect x="752" y="378" width="368" height="44"/></clipPath>
<g clip-path="url(#bus)">
  <g><animateTransform attributeName="transform" type="translate" from="0 0" to="-{period} 0" dur="5s" repeatCount="indefinite"/>
    <path d="{wave(386, 398, 752)}" fill="none" stroke="#4aa8ff" stroke-width="2"/>
    <path d="{wave(414, 402, 752)}" fill="none" stroke="#a78bfa" stroke-width="2" opacity=".7"/>
  </g>
</g>
{mono.text(1116, 374, "CAN_H / CAN_L · 500 kbit/s", 12, "#8a93a3", anchor="end")}"""
    body_svg = f"""<rect width="{W}" height="{H}" fill="#12151a"/>
<rect x="752" y="72" width="368" height="292" rx="6" fill="#1a1e25" stroke="#2e3440" stroke-width="2"/>
{"".join(lamps)}
<line x1="768" y1="174" x2="1104" y2="174" stroke="#2e3440"/>
{trace_svg}
<rect x="768" y="292" width="336" height="52" rx="6" fill="#0e1014" stroke="#f5a524" stroke-opacity=".2"><animate attributeName="stroke-opacity" values=".2;.9;.2" dur="1.8s" repeatCount="indefinite"/></rect>
{mono.text(784, 324, "DTC P0335  crank sensor", 16, "#f5a524")}
<rect x="{784 + mono.width("DTC P0335  crank sensor", 16) + 4:.0f}" y="310" width="9" height="18" fill="#f5a524"><animate attributeName="opacity" values="1;1;0;0" keyTimes="0;.5;.5;1" dur="1s" repeatCount="indefinite"/></rect>
{can}
{semi.text(80, 100, "CAN · OBD-II · UDS", 24, "#4aa8ff", spacing=3)}
{head}
{body.lines(80, head_end + 52, sub, 32, 42, "#8a93a3")}
<line x1="80" y1="436" x2="1120" y2="436" stroke="#2e3440" stroke-width="2"/>
{ecu_platforms(semi, mono)}"""
    return c.render(body_svg)


# ─────────────────────────────── Platform rows ───────────────────────────────
# Each card shows its platforms as one animated row in the project's own visual language.

def emma_platforms(label: Face, mono: Face) -> str:
    """Treemap tiles: each OS is scanned in turn, a fill bar sizing it up."""
    out = [label.text(80, 514, "PLATFORMS", 22, "#a8b4ff", spacing=3)]
    x, cycle = 270, 3.6
    for i, (name, col) in enumerate([("Windows", "#a8b4ff"), ("macOS", "#84e5ff"), ("Linux", "#9B82FF")]):
        w = mono.width(name, 28) + 48
        begin = f"{i * cycle / 3:.1f}s"
        out.append(f'<rect x="{x}" y="476" width="{w:.0f}" height="58" rx="8" fill="#10152c" stroke="#262d4c" stroke-width="2"/>')
        out.append(f'<rect x="{x + 6}" y="524" width="0" height="4" rx="2" fill="{col}">'
                   f'<animate attributeName="width" values="0;{w - 12:.0f};{w - 12:.0f};0" keyTimes="0;.3;.85;1" dur="{cycle}s" begin="{begin}" repeatCount="indefinite"/></rect>')
        out.append(f'<rect x="{x}" y="476" width="{w:.0f}" height="58" rx="8" fill="none" stroke="#84e5ff" stroke-width="2" stroke-opacity="0">'
                   f'<animate attributeName="stroke-opacity" values="0;1;0;0" keyTimes="0;.1;.33;1" dur="{cycle}s" begin="{begin}" repeatCount="indefinite"/></rect>')
        out.append(mono.text(x + 24, 514, name, 28, "#f4f3ff"))
        x += w + 16
    return "\n".join(out)


def ups_platforms(semi: Face, mono: Face) -> str:
    """A status strip: live LED, the platform, and the USB HID link being polled."""
    dots = "".join(
        f'<circle cx="{1046 + i * 22}" cy="518" r="5" fill="#22c55e" opacity=".2">'
        f'<animate attributeName="opacity" values=".2;1;.2;.2" keyTimes="0;.15;.4;1" dur="1.5s" begin="{i * .25:.2f}s" repeatCount="indefinite"/></circle>'
        for i in range(3))
    return f"""<rect x="80" y="484" width="1040" height="68" rx="12" fill="#161b22" stroke="#262d36"/>
<clipPath id="strip"><rect x="80" y="484" width="1040" height="68" rx="12"/></clipPath>
<g clip-path="url(#strip)"><rect x="80" y="484" width="160" height="3" fill="#22c55e" opacity=".8">
  <animate attributeName="x" values="-80;1120" dur="2.5s" repeatCount="indefinite"/></rect></g>
<circle cx="114" cy="518" r="8" fill="#22c55e" fill-opacity=".4"><animate attributeName="r" values="8;20;8" dur="1.6s" repeatCount="indefinite"/><animate attributeName="fill-opacity" values=".4;0;.4" dur="1.6s" repeatCount="indefinite"/></circle>
<circle cx="114" cy="518" r="8" fill="#22c55e"/>
{semi.text(142, 526, "PLATFORM", 20, "#8b949e", spacing=3)}
{mono.text(290, 530, "Windows", 32, "#e6edf3")}
{mono.text(1024, 526, "USB HID", 20, "#8b949e", anchor="end", spacing=2)}
{dots}"""


def mountly_platforms(semi: Face, mono: Face) -> str:
    """A drive pill with a spinning mini disc; its status flips from mounting to mounted with the ring."""
    text_w = mono.width("Windows", 30)
    badge_x = 330 + text_w + 24
    badge_w = mono.width("mounting…", 24) + 32
    pill_w = badge_x + badge_w + 14 - 250
    on = lambda vals: f'<animate attributeName="opacity" values="{vals}" keyTimes="0;.55;1" calcMode="discrete" dur="5s" repeatCount="indefinite"/>'
    return f"""{semi.text(80, 516, "PLATFORM", 22, "#2DD4BF", spacing=3)}
<rect x="250" y="476" width="{pill_w:.0f}" height="64" rx="32" fill="#15141D" stroke="url(#iriShift)" stroke-width="2.5"/>
<g transform="translate(290 508)">
  <g><animateTransform attributeName="transform" type="rotate" from="0" to="360" dur="2s" repeatCount="indefinite"/>
    <circle r="20" fill="url(#iri)"/><circle r="20" fill="url(#sheen)"/></g>
  <circle r="6" fill="#0B0A10"/>
</g>
{mono.text(330, 518, "Windows", 30, "#EEEAF6")}
<rect x="{badge_x:.0f}" y="487" width="{badge_w:.0f}" height="42" rx="21" fill="#2DD4BF" fill-opacity=".12" stroke="#2DD4BF" stroke-opacity=".5"/>
<g>{on("1;0;0")}{mono.text(badge_x + 16, 516, "mounting…", 24, "#8E89A3")}</g>
<g opacity="0">{on("0;1;1")}{mono.text(badge_x + 16, 516, "mounted", 24, "#2DD4BF")}</g>"""


def pdf_platforms(semi: Face) -> str:
    """FlatLaf buttons: a pointer visits each platform and presses it."""
    chips, centres, x = [], [], 80
    for i, name in enumerate(["Windows", "macOS", "Linux", "Android"]):
        w = semi.width(name, 26) + 40
        chips.append(f'<rect x="{x}" y="470" width="{w:.0f}" height="50" rx="14" fill="#CE3E43">'
                     f'<animate attributeName="fill" values="#CE3E43;#A42C31;#CE3E43;#CE3E43" keyTimes="0;.06;.14;1" dur="4s" begin="{i}s" repeatCount="indefinite"/></rect>')
        chips.append(semi.text(x + 20, 504, name, 26, "#ffffff"))
        centres.append(x + w * .6)
        x += w + 12
    stops = []
    for cx in centres:
        stops += [f"{cx:.0f} 498", f"{cx:.0f} 498"]
    values = ";".join(stops + [stops[0]])
    keys = "0;.15;.25;.4;.5;.65;.75;.9;1"
    cursor = (f'<g><animateTransform attributeName="transform" type="translate" values="{values}" keyTimes="{keys}" dur="4s" repeatCount="indefinite"/>'
              '<path d="M 0 0 L 0 24 L 6 18 L 10 28 L 15 26 L 11 16 L 18 16 Z" fill="#24272C" stroke="#ffffff" stroke-width="2" stroke-linejoin="round"/></g>')
    return "\n".join(chips) + "\n" + cursor


def dash_platforms(display: Face, body: Face, cycle: float) -> str:
    """Each platform has a shift-light segment under it that lights up in sequence with the rev cycle."""
    out = [display.text(80, 520, "PLATFORMS", 28, "#ff6b5e", spacing=4)]
    x = 270
    for i, (name, col) in enumerate([("Windows", "#3ccf4e"), ("macOS", "#f5c518"), ("Linux", "#ff3b30"), ("Web", "#3b8cff")]):
        w = body.width(name, 38)
        out.append(body.text(x, 518, name, 38, "#c9d1d9"))
        out.append(f'<rect x="{x}" y="532" width="{w:.0f}" height="6" fill="{col}" opacity=".15">'
                   f'<animate attributeName="opacity" values=".15;.15;1;1;.15" keyTimes="0;{i * .2:.2f};{i * .2 + .05:.2f};.9;1" dur="{cycle}s" repeatCount="indefinite"/></rect>')
        x += w + 44
    return "\n".join(out)


def ecu_platforms(semi: Face, mono: Face) -> str:
    """ECU nodes on a bus: a CAN frame runs along it and each node flashes as the frame reaches it."""
    out = [semi.text(80, 516, "PLATFORMS", 22, "#4aa8ff", spacing=3),
           '<line x1="270" y1="548" x2="1120" y2="548" stroke="#2e3440" stroke-width="3"/>']
    x, dur = 290, 3.0
    for name in ["Windows", "macOS", "Linux"]:
        w = mono.width(name, 26) + 44
        cx = x + w / 2
        t = (cx - 270) / 850
        out.append(f'<line x1="{cx:.0f}" y1="530" x2="{cx:.0f}" y2="548" stroke="#2e3440" stroke-width="2"/>')
        out.append(f'<rect x="{x}" y="478" width="{w:.0f}" height="52" rx="6" fill="#1a1e25" stroke="#2e3440" stroke-width="2">'
                   f'<animate attributeName="stroke" values="#2e3440;#2e3440;#4aa8ff;#2e3440;#2e3440" keyTimes="0;{max(t - .02, 0):.3f};{t:.3f};{min(t + .15, .99):.3f};1" dur="{dur}s" repeatCount="indefinite"/></rect>')
        out.append(f'<circle cx="{x + 16}" cy="504" r="5" fill="#3ccf8e">'
                   f'<animate attributeName="opacity" values=".3;.3;1;.3;.3" keyTimes="0;{max(t - .02, 0):.3f};{t:.3f};{min(t + .15, .99):.3f};1" dur="{dur}s" repeatCount="indefinite"/></circle>')
        out.append(mono.text(x + 30, 513, name, 26, "#e4e8ee"))
        x += w + 40
    out.append(f'<rect x="270" y="543" width="28" height="10" rx="2" fill="#4aa8ff"><animate attributeName="x" values="262;1100" dur="{dur}s" repeatCount="indefinite"/></rect>')
    return "\n".join(out)


# ─────────────────────────────── Hero banner ───────────────────────────────
TAGLINES = [
    "cross-platform apps · .net · swift · kotlin",
    "test frameworks for mobile, desktop & apis",
    "automate it once — never again",
]


def hero() -> str:
    """Slim gothic banner: 亚历山大大帝 with a typed tagline underneath. Both fonts are embedded."""
    import random
    hw, hh = 1200, 150
    c = Card("hero", "亚历山大大帝 — Alexxfromgit")
    title = c.face("title", "NotoSerifSC-Bold-title-subset.ttf")
    tag = c.face("tag", "MajorMonoDisplay-Regular.ttf")

    rnd = random.Random(7)
    stars = "".join(f'<circle cx="{rnd.randint(10, hw - 10)}" cy="{rnd.randint(6, hh - 6)}" r="{rnd.choice([.4, .5, .7, .9])}" '
                    f'opacity="{rnd.choice([.3, .5, .7])}"/>' for _ in range(70))
    twinkles = "".join(
        f'<circle cx="{rnd.randint(30, hw - 30)}" cy="{rnd.randint(12, hh - 12)}" r="{rnd.choice([1, 1.3, 1.5])}">'
        f'<animate attributeName="opacity" values=".15;.95;.15" dur="{rnd.uniform(2.8, 5.2):.1f}s" begin="{rnd.uniform(0, 3):.1f}s" repeatCount="indefinite"/></circle>'
        for _ in range(12))

    # title, with an ornamented rule on each side
    size, spacing = 54, 12
    tw = title.width("亚历山大大帝", size, spacing) - spacing
    left, right = 600 - tw / 2 - 36, 600 + tw / 2 + 36
    rule = f"""<g stroke="#3a0006" stroke-width="1.2">
  <line x1="150" y1="66" x2="{left:.0f}" y2="66" stroke="url(#ruleL)"/><line x1="{right:.0f}" y1="66" x2="1050" y2="66" stroke="url(#ruleR)"/></g>
<g fill="#c41e3a">
  <path d="M {left:.0f} 60 l 6 6 l -6 6 l -6 -6 z"><animate attributeName="opacity" values=".6;1;.6" dur="3.5s" repeatCount="indefinite"/></path>
  <path d="M {right:.0f} 60 l 6 6 l -6 6 l -6 -6 z"><animate attributeName="opacity" values=".6;1;.6" dur="3.5s" repeatCount="indefinite"/></path>
</g>
<circle r="2.2" fill="#ff2a4a"><animateMotion dur="6s" repeatCount="indefinite" path="M 150 66 L {left - 12:.0f} 66"/>
  <animate attributeName="opacity" values="0;1;1;0" keyTimes="0;.2;.8;1" dur="6s" repeatCount="indefinite"/></circle>
<circle r="2.2" fill="#ff2a4a"><animateMotion dur="6s" repeatCount="indefinite" path="M 1050 66 L {right + 12:.0f} 66"/>
  <animate attributeName="opacity" values="0;1;1;0" keyTimes="0;.2;.8;1" dur="6s" repeatCount="indefinite"/></circle>"""
    stain = f"""<rect x="{600 - tw / 2 - 20:.0f}" y="54" width="{tw + 40:.0f}" height="26" fill="url(#blood)" filter="url(#rough)" opacity=".35">
  <animate attributeName="opacity" values=".25;.45;.25" dur="4.5s" repeatCount="indefinite"/></rect>"""

    # tagline typed out one line at a time, then erased, like the old typing widget
    slot, step, erase_step = 4.2, 0.055, 0.02
    total = slot * len(TAGLINES)
    lines = []
    for i, text in enumerate(TAGLINES):
        size_t, y = 22, 129
        full = tag.width(text, size_t)
        x0 = 600 - full / 2
        t0 = i * slot
        pts = [(0.0, 0.0)]
        for k in range(1, len(text) + 1):
            pts.append((t0 + 0.25 + k * step, tag.width(text[:k], size_t)))
        erase0 = t0 + slot - 0.25 - len(text) * erase_step
        for k in range(1, len(text) + 1):
            pts.append((erase0 + k * erase_step, tag.width(text[:len(text) - k], size_t)))
        keys = ";".join(f"{t / total:.4f}" for t, _ in pts)
        widths = [w for _, w in pts]
        anim = lambda attr, vals: (f'<animate attributeName="{attr}" values="{";".join(f"{v:.1f}" for v in vals)}" keyTimes="{keys}" '
                                   f'calcMode="discrete" dur="{total:.1f}s" repeatCount="indefinite"/>')
        visible = f'<animate attributeName="opacity" values="0;1;0" keyTimes="0;{t0 / total:.4f};{(t0 + slot) / total:.4f}" calcMode="discrete" dur="{total:.1f}s" repeatCount="indefinite"/>'
        if i == 0:
            visible = f'<animate attributeName="opacity" values="1;0" keyTimes="0;{slot / total:.4f}" calcMode="discrete" dur="{total:.1f}s" repeatCount="indefinite"/>'
        lines.append(f"""<clipPath id="type{i}"><rect x="{x0:.1f}" y="100" width="0" height="40">{anim("width", widths)}</rect></clipPath>
<g opacity="{1 if i == 0 else 0}">{visible}
  <g clip-path="url(#type{i})">{tag.text(round(x0, 1), y, text, size_t, "#e0344f")}</g>
  <rect x="{x0:.1f}" y="110" width="11" height="24" fill="#e0344f">{anim("x", [x0 + w + 4 for w in widths])}
    <animate attributeName="opacity" values="1;1;.15;.15" keyTimes="0;.5;.5;1" dur=".9s" repeatCount="indefinite"/></rect>
</g>""")

    defs = """<radialGradient id="fogL" cx="20%" cy="50%" r="40%"><stop offset="0" stop-color="#3a3742" stop-opacity=".35"/><stop offset="1" stop-opacity="0"/></radialGradient>
<radialGradient id="fogR" cx="80%" cy="50%" r="40%"><stop offset="0" stop-color="#322f3a" stop-opacity=".32"/><stop offset="1" stop-opacity="0"/></radialGradient>
<radialGradient id="vig" cx="50%" cy="50%" r="70%"><stop offset=".45" stop-opacity="0"/><stop offset="1" stop-opacity=".9"/></radialGradient>
<linearGradient id="blood" x1="0" x2="1"><stop offset="0" stop-color="#3a0006" stop-opacity=".6"/><stop offset=".5" stop-color="#c41e3a"/><stop offset="1" stop-color="#3a0006" stop-opacity=".6"/></linearGradient>
<linearGradient id="ruleL" x1="0" x2="1"><stop offset="0" stop-color="#3a0006" stop-opacity="0"/><stop offset="1" stop-color="#c41e3a"/></linearGradient>
<linearGradient id="ruleR" x1="0" x2="1"><stop offset="0" stop-color="#c41e3a"/><stop offset="1" stop-color="#3a0006" stop-opacity="0"/></linearGradient>
<filter id="rough" x="-10%" y="-50%" width="120%" height="200%"><feTurbulence type="fractalNoise" baseFrequency="0.03 0.08" numOctaves="3" seed="7"/><feDisplacementMap in="SourceGraphic" scale="10"/></filter>
<filter id="glow" x="-20%" y="-50%" width="140%" height="200%"><feGaussianBlur stdDeviation="6"/></filter>"""
    body = f"""<rect width="{hw}" height="{hh}" fill="#000"/>
<rect width="{hw}" height="{hh}" fill="url(#fogL)"/><rect width="{hw}" height="{hh}" fill="url(#fogR)"/>
<g fill="#fff">{stars}{twinkles}</g>
<rect width="{hw}" height="{hh}" fill="url(#vig)"/>
<g stroke="#3a0006" fill="none" opacity=".6"><path d="M 14 14 v 26 M 14 14 h 26"/><path d="M 1186 14 v 26 M 1186 14 h -26"/>
<path d="M 14 136 v -26 M 14 136 h 26"/><path d="M 1186 136 v -26 M 1186 136 h -26"/></g>
{stain}
{rule}
{title.text(600 + spacing / 2, 86, "亚历山大大帝", size, "#c41e3a", spacing=spacing, anchor="middle", extra=' filter="url(#glow)" opacity=".45"')}
{title.text(600 + spacing / 2, 86, "亚历山大大帝", size, "#d4ccc0", spacing=spacing, anchor="middle").replace("</text>", '<animate attributeName="opacity" values=".88;1;.88" dur="6s" repeatCount="indefinite"/></text>')}
{chr(10).join(lines)}"""
    return c.render(body, defs, hw, hh)


CARDS = {
    "emmaspace": emmaspace, "ferry": ferry, "ups-bmc": ups_bmc, "mountly": mountly,
    "pdf-meta-viewer": pdf_meta_viewer, "dashcluster": dashcluster, "ecudiagsim": ecudiagsim,
}

if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for slug, build in CARDS.items():
        path = OUT / f"{slug}-card.svg"
        path.write_text(build(), encoding="utf-8")
        print(f"{path.relative_to(ROOT)}  {path.stat().st_size / 1024:.0f} KiB")
    banner = ROOT / "assets" / "hero-banner.svg"
    banner.write_text(hero(), encoding="utf-8")
    print(f"{banner.relative_to(ROOT)}  {banner.stat().st_size / 1024:.0f} KiB")
