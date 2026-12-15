"""Ad-hoc text render of a position for terminals, logs and snapshot tests.

Each hex is a two-line cell laid out in the grid's column stagger:

    0509.F G        line 1: hex id, terrain glyph, feature glyphs, controller
    G:Fhnjk         line 2: faction:unit label (first 5 chars), or blank

Hexside features (rivers) and roads cannot be shown in a character grid:
use the SVG viewer for those.
"""
from __future__ import annotations

from ..relations import zoc_nodes

CELL = 9


def _glyphs(cfg):
    terrain = {k: v.get("glyph", "?") for k, v in cfg.get("terrain", {}).items()}
    features = {k: v.get("glyph", "*") for k, v in cfg.get("features", {}).items()}
    return terrain, features


def render_text(match_or_state, zoc: str | None = None, color: bool = False) -> str:
    """Return a text picture of the position.

    zoc: optional faction whose zone of control is marked with ``z`` in line 2
    of empty hexes. color: wrap unit labels in ANSI colours (terminal only).
    """
    match = match_or_state if hasattr(match_or_state, "declared") else None
    st = match.state if match is not None else match_or_state
    content = st.content
    cfg = content.render or {}
    terrain_g, feature_g = _glyphs(cfg)
    fac_cfg = cfg.get("factions", {})
    short = {f: fac_cfg.get(f, {}).get("short", f[0]) for f in content.factions}
    ansi = {f: c for f, c in zip(content.factions, ("\x1b[32m", "\x1b[34m", "\x1b[33m", "\x1b[35m"))}
    reset = "\x1b[0m"
    zset = zoc_nodes(st, zoc) if zoc else set()

    b = st.board
    parity = content.map_spec["grid"].get("parity", "even-q")
    hexes = [b.nodes[h] for h in b.hex_ids()]
    cols = sorted({n.attrs["col"] for n in hexes})
    rows = sorted({n.attrs["row"] for n in hexes})
    height = 2 * len(rows) + 1
    width = CELL * len(cols)
    canvas = [[" "] * width for _ in range(height)]
    colour_spans = []  # (line, start, end, faction)

    def put(line, col0, text):
        for i, ch in enumerate(text[:CELL - 1]):
            canvas[line][col0 + i] = ch

    for n in hexes:
        ci = cols.index(n.attrs["col"])
        ri = rows.index(n.attrs["row"])
        shifted = (n.attrs["col"] % 2 == 0) if parity == "even-q" else (n.attrs["col"] % 2 == 1)
        line = 2 * ri + (1 if shifted else 0)
        x = ci * CELL
        feats = "".join(feature_g.get(f, "*") for f in sorted(n.features))
        ctl = st.control.get(n.id)
        l1 = f"{n.id}{terrain_g.get(n.terrain, '?')}{feats}"
        l1 = l1.ljust(CELL - 2) + (short[ctl].lower() if ctl in short else " ")
        put(line, x, l1)
        units = st.units_at(n.id)
        if units:
            u = units[0]
            more = "+" if len(units) > 1 else ""
            l2 = f"{short[u.faction]}:{u.id[:5]}{more}"
            put(line + 1, x, l2)
            colour_spans.append((line + 1, x, x + len(l2), u.faction))
        elif n.id in zset:
            put(line + 1, x, "  z")
    lines = ["".join(row).rstrip() for row in canvas]
    if color:
        for li, a, z, f in sorted(colour_spans, key=lambda t: -t[1]):
            s = lines[li]
            lines[li] = s[:a] + ansi[f] + s[a:z] + reset + s[z:]

    header = f"{content.name} | turn {st.turn} {st.faction} {st.phase}" + (" | OVER" if st.over else "")
    out = [header, ""] + lines + [""]
    boxes = {}
    gone = []
    for u in st.units.values():
        if u.status == "box":
            boxes.setdefault(u.loc, []).append(u.id)
        elif u.status in ("exited", "eliminated"):
            gone.append(f"{u.id} ({u.status})")
    for box, ids in sorted(boxes.items()):
        out.append(f"{box}: {', '.join(ids)}")
    if gone:
        out.append("off map: " + ", ".join(gone))
    if match is not None:
        if match.declared:
            out.append("declared: " + "  ".join(
                f"{'+'.join(c['attackers'])}>{c['hex']}{' (done)' if c['defender'] in match.resolved else ''}"
                for c in match.declared))
        aw = match.awaiting()
        if aw:
            out.append(f"awaiting {aw['kind']} ({aw['faction']}): " + " ".join(aw["options"]))
    return "\n".join(out)
