"""SVG rendering of a board and the dynamic state on it.

Everything is split into named layers so the HTML viewer can toggle them:

    base      terrain, features, objectives, regions, rivers on hexsides,
              roads through hexsides, boxes and map-edge exits   (static)
    control   faction-tinted inner outline of every controlled hex
    zoc:<F>   hatching over hexes in faction F's zone of control
    units     counters on the map and in boxes
    declared  declared combats: attacker arrows + CRT column on the target
    action    what the last action did: move/retreat/advance paths,
              combat result, eliminations
    awaiting  options for a pending retreat/advance decision
    moves     per-unit legal destinations with MF cost (hidden until a
              unit is selected in the viewer)
"""
from __future__ import annotations

from html import escape

from ..movement import legal_moves
from ..relations import zoc_nodes
from .layout import Layout

DEFAULT_TERRAIN = {"fill": "#dddddd", "glyph": "?"}
DEFAULT_FACTION_COLOURS = [
    {"fill": "#a9c47f", "ink": "#1f2b12", "accent": "#4d7a1f"},
    {"fill": "#aab4c0", "ink": "#14181d", "accent": "#46586b"},
]


_UNIT_HEX = [(1.0, 0.0), (0.5, 0.866), (-0.5, 0.866), (-1.0, 0.0), (-0.5, -0.866), (0.5, -0.866)]
# building blocks for one upper corner: (x offset from centre, y, width, height) in hex sizes
_BLOCKS = [(0.27, -0.72, 0.15, 0.18), (0.45, -0.61, 0.12, 0.14), (0.30, -0.52, 0.13, 0.06),
           (0.60, -0.45, 0.07, 0.07)]


def _f(x):
    return f"{x:.1f}"


def _pts(points):
    return " ".join(f"{_f(x)},{_f(y)}" for x, y in points)


class Renderer:
    """Holds layout + presentation config for one content pack."""

    def __init__(self, state):
        self.state = state
        content = state.content
        self.cfg = content.render or {}
        cap = {}
        for d in content.units.values():
            if "box" in d.setup:
                cap[d.setup["box"]] = cap.get(d.setup["box"], 0) + 1
        self.lay = Layout(state.board, content.map_spec, self.cfg.get("hex_size", 34), cap)
        self.s = self.lay.size
        fc = self.cfg.get("factions", {})
        self.fac = {f: {**DEFAULT_FACTION_COLOURS[i % 2], **fc.get(f, {})}
                    for i, f in enumerate(content.factions)}

    # ----------------------------------------------------------- helpers
    def terrain(self, name):
        return {**DEFAULT_TERRAIN, **self.cfg.get("terrain", {}).get(name, {})}

    def edge_style(self, tag):
        return self.cfg.get("edges", {}).get(tag)

    def node_xy(self, nid):
        return self.lay.centers[nid]

    # -------------------------------------------------------------- defs
    def defs(self):
        out = ['<defs>']
        for f, c in self.fac.items():
            out.append(f'<pattern id="zoc-{escape(f)}" width="7" height="7" patternUnits="userSpaceOnUse" '
                       f'patternTransform="rotate({45 if len(out) % 2 else -45})">'
                       f'<line x1="0" y1="0" x2="0" y2="7" stroke="{c["accent"]}" stroke-width="2.2" '
                       f'stroke-opacity="0.55"/></pattern>')
        for name, colour in (("move", "#222"), ("retreat", "#c62828"), ("advance", "#1b7d2e"),
                             ("attack", "#b71c1c"), ("option", "#6a1b9a")):
            out.append(f'<marker id="arrow-{name}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" '
                       f'markerHeight="5" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
                       f'fill="{colour}"/></marker>')
        s = self.s
        out.append(f'<polygon id="hx-sel" points="{_pts(self._origin_corners(0.9))}" fill="#ffeb3b" '
                   f'fill-opacity="0.45" stroke="#f9a825" stroke-width="2"/>')
        out.append(f'<polygon id="hx-alt" points="{_pts(self._origin_corners(0.9))}" fill="none" '
                   f'stroke="#f9a825" stroke-width="2.5" stroke-dasharray="4 2"/>')
        for f, c in self.fac.items():
            out.append(f'<polygon id="ctl-{escape(f)}" points="{_pts(self._origin_corners(0.86))}" fill="none" '
                       f'stroke="{c["accent"]}" stroke-width="2.4" stroke-opacity="0.75"/>')
            out.append(f'<polygon id="zh-{escape(f)}" points="{_pts(self._origin_corners(0.97))}" '
                       f'fill="url(#zoc-{escape(f)})"/>')
        for i, u in enumerate(self.state.units.values()):
            out.append(f'<g id="cnt-{i}">{self._counter_body(u)}</g>')
        out.append('</defs>')
        return "".join(out)

    def _origin_corners(self, scale):
        import math
        r = self.s * scale
        return [(r * math.cos(math.radians(60 * i)), r * math.sin(math.radians(60 * i))) for i in range(6)]

    def _use(self, ref, x, y, extra=""):
        return f'<use href="#{ref}" x="{_f(x)}" y="{_f(y)}"{extra}/>'

    # -------------------------------------------------------------- base
    def base(self):
        st, lay, s = self.state, self.lay, self.s
        b = st.board
        out = [f'<rect x="0" y="0" width="{_f(lay.width)}" height="{_f(lay.height)}" fill="#f7f5ef"/>']
        regions = self.cfg.get("regions", {})
        for hid in b.hex_ids():
            n = b.nodes[hid]
            t = self.terrain(n.terrain)
            x, y = lay.centers[hid]
            out.append(f'<polygon class="hex" data-hex="{hid}" points="{_pts(lay.corners(hid))}" '
                       f'fill="{t["fill"]}" stroke="#7d7a6c" stroke-width="0.8"/>')
            if n.terrain == "woods":
                for dx, dy in ((-0.35, 0.15), (0.0, 0.35), (0.35, 0.12)):
                    out.append(f'<circle cx="{_f(x + dx * s)}" cy="{_f(y + dy * s)}" r="{_f(0.13 * s)}" '
                               f'fill="#6f9457" opacity="0.55"/>')
            elif n.terrain == "rough":
                for dx in (-0.3, 0.15):
                    out.append(f'<path d="M{_f(x + dx * s)},{_f(y + 0.35 * s)} l{_f(0.13 * s)},{_f(-0.22 * s)} '
                               f'l{_f(0.13 * s)},{_f(0.22 * s)}" fill="none" stroke="#8b7448" stroke-width="1.4"/>')
            for reg, style in regions.items():
                if n.has(reg):
                    out.append(f'<polygon points="{_pts(lay.corners(hid, 0.78))}" fill="none" '
                               f'stroke="{style.get("stroke", "#36c")}" stroke-width="1" '
                               f'stroke-dasharray="3 3" opacity="0.7"/>')
            out.append(f'<text class="hexid" x="{_f(x)}" y="{_f(y - 0.62 * s)}" font-size="{_f(0.24 * s)}" '
                       f'text-anchor="middle" fill="#5b5849">{hid}</text>')
            if "town" in n.features:
                out.append(self._town(x, y, hid))
            if "fortified" in n.features:
                out.append(self._fort_ring(x, y, s))
        objective_at = {}
        for name, hid in b.objectives.items():
            objective_at[hid] = name
            out.append(f'<polygon class="objective" points="{_pts(lay.corners(hid, 0.94))}" fill="none" '
                       f'stroke="#b8860b" stroke-width="2.2" stroke-dasharray="6 3"><title>objective: '
                       f'{escape(name)}</title></polygon>')
        labels = []   # drawn last, above roads and rivers
        for hid in b.hex_ids():
            n = b.nodes[hid]
            name = n.attrs.get("name") or objective_at.get(hid)
            if name:
                labels.append(self._place_label(lay.centers[hid], name, hid in objective_at))

        # rivers first (named polylines along hex corners), then other hexside tags
        out.append(self.rivers())
        for e in b.all_edges():
            if e.layer != "adjacency" or not e.tags:
                continue
            named_river = any(tag.startswith("river:") for tag in e.tags)
            for tag in sorted(e.tags):
                style = self.edge_style(tag)
                if not style or (tag == "river" and named_river):
                    continue
                (x1, y1), (x2, y2) = lay.edge(e.u, e.v)
                out.append(f'<line class="side-{escape(tag)}" x1="{_f(x1)}" y1="{_f(y1)}" x2="{_f(x2)}" '
                           f'y2="{_f(y2)}" stroke="{style["stroke"]}" stroke-width="{style["width"]}" '
                           f'stroke-linecap="round"/>')
        # other overlay layers (rail ...) centre to centre; roads drawn per network
        drawn = set()
        for layer in sorted({e.layer for e in b.all_edges()} - {"adjacency", "entry", "exit"}):
            style = self.edge_style(layer) or {"stroke": "#555", "width": 2}
            for e in b.all_edges():
                if e.layer != layer:
                    continue
                if layer == "road" and any(tag.startswith("road:") for tag in e.tags):
                    continue          # part of a named network: drawn by roads()
                key = (layer, *sorted((e.u, e.v)))
                if key in drawn:
                    continue
                drawn.add(key)
                (ax, ay), (bx, by) = lay.centers[e.u], lay.centers[e.v]
                dash = f' stroke-dasharray="{style["dash"]}"' if "dash" in style else ""
                out.append(f'<line class="edge-{escape(layer)}" x1="{_f(ax)}" y1="{_f(ay)}" x2="{_f(bx)}" '
                           f'y2="{_f(by)}" stroke="{style["stroke"]}" stroke-width="{style["width"]}" '
                           f'stroke-linecap="round"{dash}/>')
        out.append(self.roads())
        # boxes and exits
        road = self.edge_style("road") or {"stroke": "#8b5a2b", "width": 3}
        for nid, (bx, by, w, h) in lay.boxes.items():
            out.append(f'<rect x="{_f(bx)}" y="{_f(by)}" width="{_f(w)}" height="{_f(h)}" rx="4" '
                       f'fill="#ffffff" stroke="#888" stroke-dasharray="4 2"/>')
            out.append(f'<text x="{_f(bx + w / 2)}" y="{_f(by + 0.3 * s)}" font-size="{_f(0.24 * s)}" '
                       f'text-anchor="middle" fill="#555">{escape(nid)}</text>')
        anchored = {(node, h) for node, h, _ in b.anchor_links}
        for u, v in b.layer_steps("entry"):
            if "road" in b.step_tags(u, v) and (u, v) not in anchored:
                (x, y), (bx, by) = lay.centers[v], lay.centers[u]
                out.append(self._stub(x, y, bx, by, road))
        for nid, n in b.nodes.items():
            if n.kind == "sink":
                x, y = lay.centers[nid]
                out.append(f'<text x="{_f(x)}" y="{_f(y + 0.1 * s)}" font-size="{_f(0.3 * s)}" text-anchor="middle" '
                           f'fill="#999" font-weight="bold">{escape(nid)}</text>')
        for u, v in b.layer_steps("exit"):
            if "road" in b.step_tags(u, v) and (v, u) not in anchored:
                (x, y), (bx, by) = lay.centers[u], lay.centers[v]
                out.append(self._stub(x, y, bx, by, road))
        out.extend(labels)
        out.append(self.legend())
        return "".join(out)

    # ---------------------------------------------------------- features
    def feature_style(self, name):
        defaults = {"town": {"tint": "#c9a993", "tint_opacity": 0.55, "ink": "#6b3a26"},
                    "fortified": {"ink": "#3b3b3b"}}
        return {**defaults.get(name, {}), **self.cfg.get("features", {}).get(name, {})}

    def _town(self, x, y, hid=None, s=None):
        """Urban tint over the terrain + building blocks in the two upper corners
        (counters sit in the middle of the hex, so the blocks stay visible)."""
        s = s or self.s
        st = self.feature_style("town")
        pts = _pts([(x + s * 0.98 * c, y + s * 0.98 * d) for c, d in _UNIT_HEX])
        out = [f'<polygon points="{pts}" fill="{st["tint"]}" fill-opacity="{st["tint_opacity"]}"/>']
        for side in (-1, 1):
            for bx, by, bw, bh in _BLOCKS:
                out.append(f'<rect x="{_f(x + side * bx * s - (bw * s if side < 0 else 0))}" '
                           f'y="{_f(y + by * s)}" width="{_f(bw * s)}" height="{_f(bh * s)}" '
                           f'fill="{st["ink"]}"/>')
        return "".join(out)

    def _fort_ring(self, x, y, s):
        """Sawtooth ring just inside the hex edge (the usual fortification symbol)."""
        ink = self.feature_style("fortified")["ink"]
        pts = []
        teeth = 5
        for i in range(6):
            (ax, ay), (bx, by) = _UNIT_HEX[i], _UNIT_HEX[(i + 1) % 6]
            for k in range(teeth * 2):
                f = k / (teeth * 2)
                r = 0.89 if k % 2 == 0 else 0.81
                pts.append((x + s * r * (ax + (bx - ax) * f), y + s * r * (ay + (by - ay) * f)))
        return (f'<polygon class="fort" points="{_pts(pts)}" fill="none" stroke="{ink}" '
                f'stroke-width="{_f(max(0.8, 0.04 * s))}" stroke-linejoin="miter"/>')

    def _place_label(self, center, name, objective):
        x, y = center
        s = self.s
        colour = "#8d6e00" if objective else self.feature_style("town")["ink"]
        return (f'<text class="place" x="{_f(x)}" y="{_f(y + 0.76 * s)}" font-size="{_f(0.22 * s)}" '
                f'text-anchor="middle" font-weight="bold" fill="{colour}" stroke="#f7f5ef" '
                f'stroke-width="{_f(0.09 * s)}" paint-order="stroke" stroke-linejoin="round">'
                f'{escape(name)}</text>')

    def legend(self):
        """Key to the map symbols, in the right-hand margin."""
        lay, s = self.lay, self.s
        x0 = lay.map_box[2] + 1.0 * s
        y = lay.map_box[1] + 0.3 * s
        r = 0.32 * s
        out = [f'<g class="legend"><text x="{_f(x0)}" y="{_f(y)}" font-size="{_f(0.26 * s)}" '
               f'font-weight="bold" fill="#5b5849">Key</text>']
        y += 0.55 * s

        def mini(fill):
            return (f'<polygon points="{_pts([(cx + r * c, cy + r * d) for c, d in _UNIT_HEX])}" '
                    f'fill="{fill}" stroke="#7d7a6c" stroke-width="0.6"/>')

        def row(label, body):
            nonlocal y
            out.append(body)
            out.append(f'<text x="{_f(x0 + 0.9 * s)}" y="{_f(y + 0.09 * s)}" font-size="{_f(0.22 * s)}" '
                       f'fill="#3d3b33">{escape(label)}</text>')
            y += 0.78 * s

        terrains = self.cfg.get("terrain", {})
        for name in self.state.content.terrain:
            cx, cy = x0 + 0.35 * s, y
            mv = self.state.content.terrain[name].move_cost
            row(f"{name} ({mv if mv is not None else 'impassable'})", mini(terrains.get(name, {}).get("fill", "#ddd")))
        cx, cy = x0 + 0.35 * s, y
        row("town", mini(self.terrain("clear")["fill"]) + self._town(cx, cy, s=r))
        cx, cy = x0 + 0.35 * s, y
        row("fortified", mini(self.terrain("clear")["fill"]) + self._fort_ring(cx, cy, r))
        cx, cy = x0 + 0.35 * s, y
        row("objective", mini(self.terrain("clear")["fill"]) +
            f'<polygon points="{_pts([(cx + 0.94 * r * c, cy + 0.94 * r * d) for c, d in _UNIT_HEX])}" '
            f'fill="none" stroke="#b8860b" stroke-width="1.6" stroke-dasharray="3 2"/>')
        for tag, label in (("river", "river (hexside)"), ("road", "road")):
            st = self.edge_style(tag)
            if st:
                row(label, f'<line x1="{_f(x0 + 0.02 * s)}" y1="{_f(y)}" x2="{_f(x0 + 0.68 * s)}" y2="{_f(y)}" '
                           f'stroke="{st["stroke"]}" stroke-width="{st["width"]}" stroke-linecap="round"/>')
        out.append("</g>")
        return "".join(out)

    # ------------------------------------------------------- polylines
    def _corner(self, corner):
        pts = [self.lay.pt(h) for h in corner]
        return sum(p[0] for p in pts) / 3, sum(p[1] for p in pts) / 3

    def rivers(self):
        b = self.state.board
        style = self.edge_style("river") or {"stroke": "#2f6fd0", "width": 5}
        out = []
        for rid, river in b.rivers.items():
            for ln in river.lines:
                pts = [self._corner(c) for c in ln.corners]
                out.append(f'<polyline class="river-line" data-river="{escape(rid)}" points="{_pts(pts)}" '
                           f'fill="none" stroke="{style["stroke"]}" stroke-width="{style["width"]}" '
                           f'stroke-linecap="round" stroke-linejoin="round"><title>{escape(rid)}</title></polyline>')
        return "".join(out)

    def roads(self):
        """Each network drawn inside each hex it touches: from the midpoints of the
        hexsides it uses to its own junction point. Where several networks share a
        hex (and aren't declared joined) their junction points are pulled toward their
        own hexsides, so separate roads don't appear to meet."""
        b, lay = self.state.board, self.lay
        style = self.edge_style("road") or {"stroke": "#8b5a2b", "width": 3}
        per_hex: dict = {}
        for nid, net in b.road_networks.items():
            for h, nbrs in net.junction.items():
                per_hex.setdefault(h, []).append((nid, nbrs, h in net.dead_ends))
        joined = {(h, n) for h, nets in b.road_junctions for n in nets}
        paths: dict = {nid: [] for nid in b.road_networks}
        for h, items in per_hex.items():
            cx, cy = lay.pt(h)
            separate = [nid for nid, _, _ in items if (h, nid) not in joined]
            for nid, nbrs, dead in items:
                mids = [((cx + lay.pt(n)[0]) / 2, (cy + lay.pt(n)[1]) / 2) for n in sorted(nbrs)]
                jx, jy = cx, cy
                if len(items) > 1 and nid in separate and len(separate) > 1:
                    mx = sum(m[0] for m in mids) / len(mids)
                    my = sum(m[1] for m in mids) / len(mids)
                    jx, jy = 0.55 * cx + 0.45 * mx, 0.55 * cy + 0.45 * my
                if len(mids) == 2 and not dead:
                    (ax, ay), (bx, by) = mids
                    paths[nid].append(f"M{_f(ax)},{_f(ay)} Q{_f(jx)},{_f(jy)} {_f(bx)},{_f(by)}")
                else:
                    paths[nid].extend(f"M{_f(mx)},{_f(my)} L{_f(jx)},{_f(jy)}" for mx, my in mids)
                for n in nbrs:                       # road running off the map
                    if b.grid_index.is_ring(n):
                        (ox, oy) = lay.pt(n)
                        mx, my = (cx + ox) / 2, (cy + oy) / 2
                        paths[nid].append(f"M{_f(mx)},{_f(my)} L{_f(mx + 0.6 * (ox - mx))},{_f(my + 0.6 * (oy - my))}")
        out = []
        for nid, segs in paths.items():
            if not segs:
                continue
            d = " ".join(segs)
            out.append(f'<g class="road-net" data-road="{escape(nid)}"><title>road {escape(nid)}</title>'
                       f'<path d="{d}" fill="none" stroke="#f7f5ef" stroke-opacity="0.85" '
                       f'stroke-width="{style["width"] + 3}" stroke-linecap="round" stroke-linejoin="round"/>'
                       f'<path d="{d}" fill="none" stroke="{style["stroke"]}" stroke-width="{style["width"]}" '
                       f'stroke-linecap="round" stroke-linejoin="round"/></g>')
        return "".join(out)

    def _stub(self, x, y, tx, ty, style):
        """A short road segment from a hex centre toward an off-map node."""
        dx, dy = tx - x, ty - y
        d = (dx * dx + dy * dy) ** 0.5 or 1
        ex, ey = x + dx / d * self.s * 1.05, y + dy / d * self.s * 1.05
        return (f'<line x1="{_f(x)}" y1="{_f(y)}" x2="{_f(ex)}" y2="{_f(ey)}" stroke="{style["stroke"]}" '
                f'stroke-width="{style["width"]}" stroke-linecap="round"/>')

    # ----------------------------------------------------------- control
    def control(self):
        out = []
        for hid, f in sorted(self.state.control.items()):
            if hid in self.lay.centers and f in self.fac:
                out.append(self._use(f"ctl-{escape(f)}", *self.lay.centers[hid]))
        return "".join(out)

    def zoc(self, faction):
        return "".join(self._use(f"zh-{escape(faction)}", *self.lay.centers[h])
                       for h in sorted(zoc_nodes(self.state, faction)))

    # ------------------------------------------------------------- units
    def _symbol(self, x, y, kind, ink):
        s = self.s
        w, h = 0.5 * s, 0.3 * s
        x0, y0 = x - w / 2, y - h / 2
        out = [f'<rect x="{_f(x0)}" y="{_f(y0)}" width="{_f(w)}" height="{_f(h)}" fill="none" '
               f'stroke="{ink}" stroke-width="1.1"/>']
        if kind in ("infantry", "mech", "airborne"):
            out.append(f'<path d="M{_f(x0)},{_f(y0)} L{_f(x0 + w)},{_f(y0 + h)} M{_f(x0 + w)},{_f(y0)} '
                       f'L{_f(x0)},{_f(y0 + h)}" stroke="{ink}" stroke-width="1"/>')
        if kind in ("armour", "mech"):
            out.append(f'<ellipse cx="{_f(x)}" cy="{_f(y)}" rx="{_f(w * 0.34)}" ry="{_f(h * 0.3)}" '
                       f'fill="none" stroke="{ink}" stroke-width="1"/>')
        if kind == "airborne":
            out.append(f'<path d="M{_f(x - w * 0.25)},{_f(y0 + h)} q{_f(w * 0.125)},{_f(-h * 0.35)} '
                       f'{_f(w * 0.25)},0 q{_f(w * 0.125)},{_f(-h * 0.35)} {_f(w * 0.25)},0" '
                       f'fill="none" stroke="{ink}" stroke-width="1"/>')
        if kind == "artillery":
            out.append(f'<circle cx="{_f(x)}" cy="{_f(y)}" r="{_f(h * 0.18)}" fill="{ink}"/>')
        return "".join(out)

    def _counter_body(self, unit):
        """Counter artwork centred on (0, 0)."""
        s = self.s
        c = self.fac[unit.faction]
        w, h = 1.15 * s, 0.95 * s
        kind = self.cfg.get("unit_symbols", {}).get(unit.type, unit.type)
        label = self.cfg.get("labels", {}).get(unit.id, unit.id)
        return "".join([
            f'<title>{escape(unit.id)} ({escape(unit.type)}) CF {unit.cf} MF {unit.mf}</title>',
            f'<rect x="{_f(-w / 2)}" y="{_f(-h / 2)}" width="{_f(w)}" height="{_f(h)}" rx="2.5" '
            f'fill="{c["fill"]}" stroke="{c["ink"]}" stroke-width="1"/>',
            f'<text x="0" y="{_f(-0.27 * s)}" font-size="{_f(0.2 * s)}" text-anchor="middle" '
            f'fill="{c["ink"]}">{escape(label)}</text>',
            self._symbol(0, -0.02 * s, kind, c["ink"]),
            f'<text x="0" y="{_f(0.4 * s)}" font-size="{_f(0.26 * s)}" text-anchor="middle" '
            f'font-weight="bold" fill="{c["ink"]}">{unit.cf}-{unit.mf}</text>'])

    def counter(self, unit, x, y):
        st, s = self.state, self.s
        idx = list(st.units).index(unit.id)
        w, h = 1.15 * s, 0.95 * s
        moved = unit.id in st.moved
        used = unit.id in st.attacked
        out = [f'<g class="unit" data-uid="{escape(unit.id)}" style="cursor:pointer">',
               self._use(f"cnt-{idx}", x, y, ' opacity="0.72"' if moved else "")]
        if moved:
            out.append(f'<circle cx="{_f(x + w / 2 - 0.12 * s)}" cy="{_f(y - h / 2 + 0.12 * s)}" '
                       f'r="{_f(0.07 * s)}" fill="#333"/>')
        if used:
            out.append(f'<circle cx="{_f(x - w / 2 + 0.12 * s)}" cy="{_f(y - h / 2 + 0.12 * s)}" '
                       f'r="{_f(0.08 * s)}" fill="#c62828"/>')
        out.append('</g>')
        return "".join(out)

    def units(self):
        st, lay = self.state, self.lay
        out = []
        in_box: dict[str, list] = {}
        for u in st.units.values():
            if u.status == "map":
                ids = st.occupants.get(u.loc, [])
                k = ids.index(u.id) if u.id in ids else 0
                x, y = lay.centers[u.loc]
                out.append(self.counter(u, x + 0.18 * self.s * k, y + 0.18 * self.s * k))
            elif u.status == "box":
                in_box.setdefault(u.loc, []).append(u)
        for box, us in in_box.items():
            if box not in lay.boxes:
                continue
            for u, (x, y) in zip(us, lay.box_slots(box, len(us))):
                out.append(self.counter(u, x, y))
        return "".join(out)

    # ------------------------------------------------------------ combat
    def declared(self, match):
        if match is None:
            return ""
        out = []
        s = self.s
        for c in match.declared:
            tx, ty = self.lay.centers[c["hex"]]
            for role, ids in (("attack", c["attackers"]), ("option", c["support"])):
                for uid in ids:
                    u = self.state.units[uid]
                    if u.status != "map":
                        continue
                    out.append(self._arrow([self.lay.centers[u.loc], (tx, ty)], role, shorten=0.45,
                                           dash="4 3" if role == "option" else None))
            label = c.get("column_label")
            if label is None:
                from ..combat import odds
                if c["defender"] not in match.resolved:
                    try:
                        label = odds(self.state, c["attackers"], c["defender"], c["support"], check=False).label
                    except Exception:
                        label = "?"
            if label:
                done = c["defender"] in match.resolved
                out.append(f'<g><rect x="{_f(tx - 0.42 * s)}" y="{_f(ty + 0.48 * s)}" width="{_f(0.84 * s)}" '
                           f'height="{_f(0.32 * s)}" rx="3" fill="{"#999" if done else "#b71c1c"}"/>'
                           f'<text x="{_f(tx)}" y="{_f(ty + 0.72 * s)}" font-size="{_f(0.23 * s)}" '
                           f'text-anchor="middle" fill="#fff" font-weight="bold">{escape(label)}</text></g>')
        return "".join(out)

    def _arrow(self, pts, kind, shorten=0.0, dash=None, width=3.0):
        if len(pts) < 2:
            return ""
        pts = list(pts)
        if shorten:
            (ax, ay), (bx, by) = pts[-2], pts[-1]
            dx, dy = bx - ax, by - ay
            d = (dx * dx + dy * dy) ** 0.5 or 1
            pts[-1] = (bx - dx / d * shorten * self.s, by - dy / d * shorten * self.s)
        colour = {"move": "#222", "retreat": "#c62828", "advance": "#1b7d2e", "attack": "#b71c1c",
                  "option": "#6a1b9a"}[kind]
        d = f' stroke-dasharray="{dash}"' if dash else ""
        return (f'<polyline points="{_pts(pts)}" fill="none" stroke="{colour}" stroke-width="{width}" '
                f'stroke-linejoin="round" stroke-opacity="0.85" marker-end="url(#arrow-{kind})"{d}/>')

    def action(self, events, prev_locs):
        """Draw what the last submitted action did."""
        out = []
        c = self.lay.centers
        s = self.s
        for ev in events or []:
            kind = ev.get("event")
            if kind in ("move", "exit"):
                out.append(self._arrow([c[n] for n in ev["path"]], "move", shorten=0.3))
            elif kind == "retreat":
                start = prev_locs.get(ev["unit"])
                pts = ([c[start]] if start in c else []) + [c[n] for n in ev["path"]]
                out.append(self._arrow(pts, "retreat", shorten=0.3, dash="6 3"))
            elif kind == "advance" and ev.get("unit"):
                start = prev_locs.get(ev["unit"])
                pts = ([c[start]] if start in c else []) + [c[n] for n in ev["path"]]
                out.append(self._arrow(pts, "advance", shorten=0.3))
            elif kind == "combat":
                x, y = c[ev["hex"]]
                label = f'{ev["result"]} · roll {ev["roll"]} · {ev["column"]}'
                w = (0.16 * len(label) + 0.3) * s
                out.append(f'<g><rect x="{_f(x - w / 2)}" y="{_f(y - 1.3 * s)}" width="{_f(w)}" '
                           f'height="{_f(0.42 * s)}" rx="4" fill="#212121" fill-opacity="0.9"/><text x="{_f(x)}" '
                           f'y="{_f(y - 1.0 * s)}" font-size="{_f(0.26 * s)}" text-anchor="middle" fill="#fff" '
                           f'font-weight="bold">{escape(label)}</text></g>')
            elif kind in ("combat_done", "eliminated"):
                gone = ev.get("eliminated", []) if kind == "combat_done" else [ev["unit"]]
                for uid in gone:
                    loc = prev_locs.get(uid)
                    if loc in c:
                        x, y = c[loc]
                        r = 0.42 * s
                        out.append(f'<path d="M{_f(x - r)},{_f(y - r)} L{_f(x + r)},{_f(y + r)} M{_f(x + r)},'
                                   f'{_f(y - r)} L{_f(x - r)},{_f(y + r)}" stroke="#c62828" stroke-width="5" '
                                   f'stroke-linecap="round" opacity="0.85"><title>{escape(uid)} eliminated'
                                   f'</title></path>')
        return "".join(out)

    def awaiting(self, match):
        if match is None or not match.pending:
            return ""
        _, d, _ = match.pending
        c = self.lay.centers
        out = []
        per_target: dict = {}
        first = 2 if d.kind == "advance" else 1   # option 1 of an advance is "decline"
        for i, opt in enumerate(d.options):
            if d.kind == "retreat":
                start = self.state.units[d.who].loc
                pts = [c[start]] + [c[n] for n in opt]
                label_at = c[opt[-1]]
            else:
                uid, trail = opt
                pts = [c[self.state.units[uid].loc]] + [c[n] for n in trail]
                label_at = c[trail[-1]]
            out.append(self._arrow(pts, "option", shorten=0.25, dash="2 3", width=2.2))
            k = per_target.get(label_at, 0)
            per_target[label_at] = k + 1
            lx = label_at[0] - 0.45 * self.s + (k % 4) * 0.3 * self.s
            ly = label_at[1] - 0.15 * self.s + (k // 4) * 0.3 * self.s
            n = i + first
            out.append(f'<g><title>option {n}</title><circle cx="{_f(lx)}" cy="{_f(ly)}" '
                       f'r="{_f(0.14 * self.s)}" fill="#6a1b9a"/><text x="{_f(lx)}" y="{_f(ly + 0.07 * self.s)}" '
                       f'font-size="{_f(0.19 * self.s)}" text-anchor="middle" fill="#fff">{n}</text></g>')
        return "".join(out)

    def moves(self, match):
        """Legal destinations per unit (class mv, shown on selection)."""
        st = self.state
        if st.phase != "move" or st.over or (match is not None and (match.pending or match.stacking)):
            return ""
        out = []
        s = self.s
        for u in st.units.values():
            if u.faction != st.faction or u.status not in ("map", "box") or u.id in st.moved:
                continue
            modes = st.utype(u).modes
            for mode in modes:
                routes = legal_moves(st, u.id, mode)
                if not routes:
                    continue
                main = mode == modes[0]
                g = [f'<g class="mv" data-uid="{escape(u.id)}" data-mode="{escape(mode)}">']
                for dest, r in sorted(routes.items()):
                    x, y = self.lay.centers[dest]
                    if st.board.nodes[dest].kind == "hex":
                        g.append(self._use("hx-sel" if main else "hx-alt", x, y))
                    cost = "∞" if r.cost == float("inf") else (int(r.cost) if r.cost == int(r.cost) else r.cost)
                    tag = "" if main else f" {mode}"
                    g.append(f'<text x="{_f(x)}" y="{_f(y + 0.12 * s)}" font-size="{_f(0.34 * s)}" '
                             f'text-anchor="middle" font-weight="bold" fill="#5d4037">{cost}{escape(tag)}</text>')
                g.append("</g>")
                out.append("".join(g))
        return "".join(out)

    # ------------------------------------------------------------ whole
    def dynamic_layers(self, match=None, events=None, prev_locs=None, moves=True) -> dict[str, str]:
        layers = {"control": self.control()}
        for f in self.state.content.factions:
            layers[f"zoc:{f}"] = self.zoc(f)
        layers["units"] = self.units()
        layers["declared"] = self.declared(match)
        layers["action"] = self.action(events, prev_locs or {})
        layers["awaiting"] = self.awaiting(match)
        if moves:
            layers["moves"] = self.moves(match)
        return layers

    def document(self, match=None, layers=("control", "units", "declared", "action", "awaiting"),
                 events=None, prev_locs=None, title=None) -> str:
        dyn = self.dynamic_layers(match, events, prev_locs)
        body = [self.defs(), self.base()]
        for name in layers:
            body.append(f'<g class="layer-{escape(name)}">{dyn.get(name, "")}</g>')
        if title:
            body.append(f'<text x="10" y="22" font-size="16" font-weight="bold">{escape(title)}</text>')
        w, h = self.lay.width, self.lay.height
        return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {_f(w)} {_f(h)}" width="{_f(w)}" '
                f'height="{_f(h)}" font-family="Helvetica, Arial, sans-serif">' + "".join(body) + "</svg>")


def render_svg(match_or_state, path=None, **kw) -> str:
    """Render a Match or GameState to an SVG document (optionally write it)."""
    match = match_or_state if hasattr(match_or_state, "declared") else None
    state = match.state if match is not None else match_or_state
    svg = Renderer(state).document(match, **kw)
    if path:
        with open(path, "w") as fh:
            fh.write(svg)
    return svg
