"""Diagrams for explainers (docs/tutorials.md): boxes, arrows and words drawn as SVG in the
shell's own colors (editbrain_shell/theme.py), each part named so a line of narration
can bring it in. A scene is {id: svg}; a frame shows the parts brought in so far."""

from __future__ import annotations

from xml.sax.saxutils import escape

W, H = 1920, 1080
# The dark theme's colors (theme.py COLORS).
WINDOW, BASE, RAISED, LINE, LINE_STRONG = "#141518", "#1b1c20", "#222328", "#2a2c31", "#3a3c43"
TEXT, DIM, BRIGHT = "#d3d4d8", "#979aa3", "#f2f3f5"
SOURCE, RECORD, OK, WARN, INFO, MARKER = "#e0a040", "#5a9ad8", "#5fd47e", "#e8b24a", "#7ab4ea", "#4cc06a"
FONT = "Inter, sans-serif"


def box(x, y, w, h, title, sub="", colour=INFO, size=34):
    """A rounded box with a colored top edge, its title and a line or two under it."""
    lines = sub.split("\n") if sub else []
    ty = y + h / 2 - (len(lines) * (size * 0.74)) / 2 + size * 0.35
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{RAISED}" stroke="{LINE_STRONG}" stroke-width="2"/>',
           f'<rect x="{x}" y="{y}" width="{w}" height="8" rx="4" fill="{colour}"/>',
           f'<text x="{x + w / 2}" y="{ty}" fill="{BRIGHT}" font-family="{FONT}" font-size="{size}" font-weight="600" text-anchor="middle">{escape(title)}</text>']
    for n, ln in enumerate(lines):
        out.append(f'<text x="{x + w / 2}" y="{ty + size * 1.0 + n * size * 0.8}" fill="{DIM}" font-family="{FONT}" '
                   f'font-size="{size * 0.7:.0f}" text-anchor="middle">{escape(ln)}</text>')
    return "\n".join(out)


def arrow(x1, y1, x2, y2, label="", colour=TEXT, both=False, dy=-14):
    """A line with a head (both ends with `both`), its label over its middle."""
    heads = f'marker-end="url(#head)"' + (' marker-start="url(#tail)"' if both else "")
    out = [f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{colour}" stroke-width="4" {heads}/>']
    if label:
        out.append(f'<text x="{(x1 + x2) / 2}" y="{(y1 + y2) / 2 + dy}" fill="{TEXT}" font-family="{FONT}" font-size="26" '
                   f'text-anchor="middle">{escape(label)}</text>')
    return "\n".join(out)


def words(x, y, text, size=30, colour=TEXT, anchor="middle", weight="400"):
    return "\n".join(f'<text x="{x}" y="{y + n * size * 1.3}" fill="{colour}" font-family="{FONT}" font-size="{size}" '
                     f'font-weight="{weight}" text-anchor="{anchor}">{escape(ln)}</text>' for n, ln in enumerate(text.split("\n")))


def heading(text):
    return words(W / 2, 110, text, size=52, colour=BRIGHT, weight="600")


def svg(parts):
    """A frame: the background, then each part given, in order."""
    defs = (f'<defs><marker id="head" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto">'
            f'<path d="M0,0 L10,5 L0,10 z" fill="{TEXT}"/></marker>'
            f'<marker id="tail" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="5" markerHeight="5" orient="auto">'
            f'<path d="M10,0 L0,5 L10,10 z" fill="{TEXT}"/></marker></defs>')
    body = "\n".join(parts)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">{defs}'
            f'<rect width="{W}" height="{H}" fill="{WINDOW}"/>{body}'
            f'<text x="{W - 40}" y="{H - 30}" fill="{DIM}" font-family="{FONT}" font-size="22" text-anchor="end">editbrain</text></svg>')
