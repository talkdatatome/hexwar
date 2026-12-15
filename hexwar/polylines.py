"""Polylines for map features: roads through hexes, rivers along hexsides.

Road polyline   = a walk through hexes:        "0607-0708-0707"  or ["0607", "0708", "0707"]
River polyline  = a chain of hexsides:          ["0608|0708", "0707|0708", "0707|0807"]

A polyline records three things: the vertices, the edges between consecutive
vertices (hexsides crossed), and the turns at interior vertices (which
hexsides connect inside a hex). Roads are grouped into named networks: within
a network every hex it touches is a junction; different networks passing
through the same hex are NOT connected unless listed in ``road_junctions``.

The ends of a road may be off-map hexes in the one-hex ring around the grid
(e.g. "0001-0101-0200"), which says exactly which hexside the road leaves by.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .geometry import OffsetHexGrid


class MapError(ValueError):
    pass


# ----------------------------------------------------------------- parsing
def parse_line(spec) -> tuple[str, ...]:
    if isinstance(spec, str):
        parts = [p.strip() for p in spec.split("-")]
    elif isinstance(spec, (list, tuple)):
        parts = [str(p).strip() for p in spec]
    else:
        raise MapError(f"a road polyline must be a list or a dash string, got {spec!r}")
    if any(not p for p in parts):
        raise MapError(f"empty hex id in polyline {spec!r}")
    return tuple(parts)


def parse_side(spec) -> tuple[str, str]:
    if isinstance(spec, str):
        parts = [p.strip() for p in spec.split("|")]
    else:
        parts = [str(p).strip() for p in spec]
    if len(parts) != 2 or not all(parts):
        raise MapError(f"a hexside is written 'a|b', got {spec!r}")
    return parts[0], parts[1]


# ------------------------------------------------------------------- grid
class GridIndex:
    """Ids and adjacency for the grid plus its off-map ring."""

    def __init__(self, grid: OffsetHexGrid):
        self.grid = grid
        self.onmap = {grid.hex_id(c, r): (c, r) for c, r in grid.cells()}
        self.ring = {grid.hex_id(c, r): (c, r) for c, r in grid.ring()}
        self.coords = {**self.onmap, **self.ring}

    def known(self, h) -> bool:
        return h in self.coords

    def is_ring(self, h) -> bool:
        return h in self.ring

    def neighbors(self, h) -> set[str]:
        c, r = self.coords[h]
        return {self.grid.hex_id(cc, rr) for cc, rr in self.grid.all_neighbors(c, r)}

    def adjacent(self, a, b) -> bool:
        return b in self.neighbors(a)

    def center(self, h, size=1.0):
        return self.grid.center(*self.coords[h], size)

    def corners_of_side(self, a, b) -> set[frozenset]:
        """The two hex corners at the ends of hexside a|b (each = its 3 hexes)."""
        common = self.neighbors(a) & self.neighbors(b)
        return {frozenset((a, b, c)) for c in common}


# ------------------------------------------------------------------ roads
@dataclass
class RoadNetwork:
    id: str
    lines: list[tuple[str, ...]]
    sides: set[frozenset] = field(default_factory=set)          # every hexside crossed (on and off map)
    junction: dict[str, set[str]] = field(default_factory=dict)  # on-map hex -> neighbours joined there
    dead_ends: set[str] = field(default_factory=set)             # on-map hexes where the road stops
    offmap: list[tuple[str, str]] = field(default_factory=list)  # (on-map hex, off-map hex) road ends


def build_network(net_id: str, specs, gi: GridIndex) -> RoadNetwork:
    net = RoadNetwork(net_id, [parse_line(s) for s in specs])
    ends: list[str] = []
    for line in net.lines:
        where = f"road {net_id} {'-'.join(line)}"
        if len(line) < 2:
            raise MapError(f"{where}: needs at least two hexes")
        for h in line:
            if not gi.known(h):
                raise MapError(f"{where}: {h} is neither on the map nor in the off-map ring")
        for i, (a, b) in enumerate(zip(line, line[1:])):
            if not gi.adjacent(a, b):
                raise MapError(f"{where}: {a} and {b} are not adjacent")
            if i and line[i - 1] == b:
                raise MapError(f"{where}: doubles back at {a}")
        for i, h in enumerate(line[1:-1], 1):
            if gi.is_ring(h):
                raise MapError(f"{where}: off-map hex {h} may only end a road")
        if gi.is_ring(line[0]) and gi.is_ring(line[-1]) and len(line) == 2:
            raise MapError(f"{where}: never touches the map")
        for a, b in zip(line, line[1:]):
            net.sides.add(frozenset((a, b)))
            for x, y in ((a, b), (b, a)):
                if not gi.is_ring(x):
                    net.junction.setdefault(x, set()).add(y)
                    if gi.is_ring(y):
                        net.offmap.append((x, y))
        ends += [line[0], line[-1]]
    for h in ends:
        if not gi.is_ring(h) and len(net.junction.get(h, ())) == 1:
            net.dead_ends.add(h)
    net.offmap = sorted(set(net.offmap))
    return net


# ----------------------------------------------------------------- rivers
@dataclass
class RiverLine:
    sides: list[tuple[str, str]]
    corners: list[frozenset]  # the chain's corner points, in order (for drawing)


@dataclass
class River:
    id: str
    lines: list[RiverLine]

    @property
    def sides(self) -> set[frozenset]:
        return {frozenset(s) for ln in self.lines for s in ln.sides}


def build_river(river_id: str, specs, gi: GridIndex) -> River:
    if specs and isinstance(specs[0], str):
        specs = [specs]          # a single chain given directly
    lines = []
    for chain in specs:
        sides = [parse_side(s) for s in chain]
        where = f"river {river_id} [{', '.join(a + '|' + b for a, b in sides)}]"
        if not sides:
            raise MapError(f"{where}: empty")
        for a, b in sides:
            for h in (a, b):
                if h not in gi.onmap:
                    raise MapError(f"{where}: {h} is not a hex on the map")
            if not gi.adjacent(a, b):
                raise MapError(f"{where}: {a}|{b} is not a hexside ({a} and {b} aren't adjacent)")
        corner_sets = [gi.corners_of_side(a, b) for a, b in sides]
        path: list[frozenset] = []
        for i in range(len(sides) - 1):
            shared = corner_sets[i] & corner_sets[i + 1]
            if not shared:
                a, b = sides[i]
                c, d = sides[i + 1]
                raise MapError(f"{where}: {a}|{b} and {c}|{d} don't meet at a corner, so the "
                               f"river isn't continuous there (split it into two lines?)")
            path.append(next(iter(shared)))
        if len(sides) == 1:
            path = sorted(corner_sets[0], key=sorted)
        else:
            first = next(iter(corner_sets[0] - {path[0]}))
            last = next(iter(corner_sets[-1] - {path[-1]}))
            path = [first] + path + [last]
        lines.append(RiverLine(sides, path))
    return River(river_id, lines)
