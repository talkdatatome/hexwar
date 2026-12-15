"""Screen geometry for the board: hex centres, corners, shared edges,
and positions for the virtual nodes (reinforcement boxes, map-edge exits)."""
from __future__ import annotations

import math

SQ3 = math.sqrt(3)


class Layout:
    def __init__(self, board, map_spec: dict, size: float = 34.0, box_capacity: dict | None = None):
        self.board = board
        self.size = s = size
        parity = map_spec["grid"].get("parity", "even-q")
        hexes = [n for n in board.nodes.values() if n.kind == "hex"]
        cols = [n.attrs["col"] for n in hexes]
        rows = [n.attrs["row"] for n in hexes]
        self.cmin, self.rmin = min(cols), min(rows)
        self.margin_x = 4.2 * s
        self.margin_y = 2.6 * s
        self.centers: dict[str, tuple[float, float]] = {}
        for n in hexes:
            c, r = n.attrs["col"], n.attrs["row"]
            shifted = (c % 2 == 0) if parity == "even-q" else (c % 2 == 1)
            x = self.margin_x + s + 1.5 * s * (c - self.cmin)
            y = self.margin_y + SQ3 / 2 * s + SQ3 * s * (r - self.rmin) + (SQ3 / 2 * s if shifted else 0)
            self.centers[n.id] = (x, y)
        self.ring_centers: dict[str, tuple[float, float]] = {}
        gi = getattr(board, "grid_index", None)
        if gi is not None:
            for hid, (c, r) in gi.ring.items():
                shifted = (c % 2 == 0) if parity == "even-q" else (c % 2 == 1)
                self.ring_centers[hid] = (
                    self.margin_x + s + 1.5 * s * (c - self.cmin),
                    self.margin_y + SQ3 / 2 * s + SQ3 * s * (r - self.rmin) + (SQ3 / 2 * s if shifted else 0))
        xs = [p[0] for p in self.centers.values()]
        ys = [p[1] for p in self.centers.values()]
        self.map_box = (min(xs) - s, min(ys) - SQ3 / 2 * s, max(xs) + s, max(ys) + SQ3 / 2 * s)
        self.width = self.map_box[2] + self.margin_x
        self.height = self.map_box[3] + self.margin_y
        self.boxes: dict[str, tuple[float, float, float, float]] = {}  # source -> x, y, w, h
        self.box_capacity = box_capacity or {}
        self._place_virtual()

    # ------------------------------------------------------------ geometry
    def pt(self, hid):
        """Centre of an on-map hex, virtual node, or off-map ring hex."""
        return self.centers[hid] if hid in self.centers else self.ring_centers[hid]

    def corners(self, hid, scale=1.0):
        x, y = self.centers[hid]
        r = self.size * scale
        return [(x + r * math.cos(math.radians(60 * i)), y + r * math.sin(math.radians(60 * i)))
                for i in range(6)]

    def edge(self, a, b):
        """Endpoints of the shared side of adjacent hexes a and b."""
        (ax, ay), (bx, by) = self.centers[a], self.centers[b]
        mx, my = (ax + bx) / 2, (ay + by) / 2
        dx, dy = bx - ax, by - ay
        d = math.hypot(dx, dy) or 1.0
        px, py = -dy / d, dx / d
        h = self.size / 2
        return (mx + px * h, my + py * h), (mx - px * h, my - py * h)

    def edge_mid(self, a, b):
        (ax, ay), (bx, by) = self.centers[a], self.centers[b]
        return (ax + bx) / 2, (ay + by) / 2

    # ------------------------------------------------------ virtual nodes
    def _side(self, pts):
        x0, y0, x1, y1 = self.map_box
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        mx = sum(p[0] for p in pts) / len(pts)
        my = sum(p[1] for p in pts) / len(pts)
        # normalise by map aspect so "west" and "north" compete fairly
        dx, dy = (mx - cx) / (x1 - x0), (my - cy) / (y1 - y0)
        if abs(dx) >= abs(dy):
            return ("W" if dx < 0 else "E"), mx, my
        return ("N" if dy < 0 else "S"), mx, my

    def _place_virtual(self):
        s = self.size
        x0, y0, x1, y1 = self.map_box
        cw, ch = 1.15 * s, 0.95 * s  # counter footprint
        for n in self.board.nodes.values():
            if n.kind not in ("source", "sink"):
                continue
            layer = "entry" if n.kind == "source" else "exit"
            pts = [self.centers[v if n.kind == "source" else u]
                   for u, v in self.board.layer_steps(layer) if (u if n.kind == "source" else v) == n.id]
            if n.kind == "sink":
                side, mx, my = self._side(pts) if pts else ("S", (x0 + x1) / 2, y1)
                off = 0.55 * s
                pos = {"W": (x0 - off, my), "E": (x1 + off, my), "N": (mx, y0 - off), "S": (mx, y1 + off)}[side]
                self.centers[n.id] = pos
                continue
            cap = max(1, self.box_capacity.get(n.id, 4))
            if pts:
                side, mx, my = self._side(pts)
            else:
                side, mx, my = "S", x0 + 2 * s, y1
            if side in ("W", "E"):
                w, h = cw + 0.3 * s, cap * (ch + 0.12 * s) + 0.5 * s
                bx = (x0 - 1.35 * s - w) if side == "W" else (x1 + 1.35 * s)
                by = my - h / 2
            else:
                w, h = cap * (cw + 0.12 * s) + 0.3 * s, ch + 0.8 * s
                bx = mx - w / 2
                by = (y0 - 0.9 * s - h) if side == "N" else (y1 + 0.9 * s)
            self.boxes[n.id] = (bx, by, w, h)
            self.centers[n.id] = (bx + w / 2, by + h / 2)
        self._unoverlap_boxes()

    def _unoverlap_boxes(self):
        items = sorted(self.boxes.items(), key=lambda kv: (round(kv[1][0]), kv[1][1]))
        for i, (a, (ax, ay, aw, ah)) in enumerate(items):
            for b, (bx, by, bw, bh) in items[:i]:
                bx, by, bw, bh = self.boxes[b]
                if ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah:
                    if abs(ax - bx) < 1:      # same column: push down
                        ay = by + bh + 0.2 * self.size
                    else:
                        ax = bx + bw + 0.2 * self.size
            self.boxes[a] = (ax, ay, aw, ah)
            self.centers[a] = (ax + aw / 2, ay + ah / 2)
        if self.boxes:
            self.height = max(self.height, max(y + h for _, y, _, h in self.boxes.values()) + self.size)
            self.width = max(self.width, max(x + w for x, _, w, _ in self.boxes.values()) + self.size)

    def box_slots(self, source_id, n):
        """Centres for n counters inside a reinforcement box."""
        bx, by, w, h = self.boxes[source_id]
        s = self.size
        cw, ch = 1.15 * s, 0.95 * s
        out = []
        vertical = h > w
        for i in range(n):
            if vertical:
                out.append((bx + w / 2, by + 0.45 * s + ch / 2 + i * (ch + 0.12 * s)))
            else:
                out.append((bx + 0.15 * s + cw / 2 + i * (cw + 0.12 * s), by + 0.55 * s + ch / 2))
        return out
