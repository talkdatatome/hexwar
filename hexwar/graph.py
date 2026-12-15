"""Board graph: nodes (hexes + virtual source/sink nodes) and layered edges.

* The ``adjacency`` layer is pure geometry: every pair of touching hexes,
  whatever the terrain. ZOC, melee range, hop distance and retreats use it.
* Overlay layers (``road``, ``rail``, ...) add candidate movement edges;
  they may join non-adjacent nodes.
* ``entry`` edges run from reinforcement boxes (source nodes) to entry
  hexes; ``exit`` edges run from border hexes to off-map sinks.

Derived structures (neighbour lists, step tags, all-pairs hop distance)
are built by :meth:`Board.recompute`. Any mutation bumps ``version`` and
every derived query raises :class:`StaleBoardError` until ``recompute()``
is called again.
"""
from __future__ import annotations

import warnings
from collections import defaultdict, deque
from dataclasses import dataclass, field

from .geometry import OffsetHexGrid
from .polylines import GridIndex, build_network, build_river, parse_line

ADJ = "adjacency"
UNREACHABLE = 10**9


class StaleBoardError(RuntimeError):
    """The board changed since the last recompute()."""


@dataclass
class Node:
    id: str
    kind: str = "hex"  # "hex" | "source" | "sink"
    terrain: str | None = None
    features: set[str] = field(default_factory=set)
    tags: set[str] = field(default_factory=set)
    attrs: dict = field(default_factory=dict)
    all_tags: frozenset[str] = frozenset()

    def has(self, tag: str) -> bool:
        return tag in self.all_tags


@dataclass
class Edge:
    u: str
    v: str
    layer: str
    tags: set[str] = field(default_factory=set)
    directed: bool = False


class Board:
    def __init__(self, terrain_tags: dict[str, frozenset[str]]):
        self.terrain_tags = dict(terrain_tags)
        self.nodes: dict[str, Node] = {}
        self._edges: dict[tuple, Edge] = {}
        self.objectives: dict[str, str] = {}
        self.grid_index = None
        self.road_networks: dict = {}
        self.rivers: dict = {}
        self.road_junctions: list = []
        self.anchor_links: set = set()   # (source/sink id, on-map hex, off-map hex)
        self.version = 0
        self._built_version = -1

    # ------------------------------------------------------------ mutation
    def _touch(self):
        self.version += 1

    def add_node(self, node: Node):
        self.nodes[node.id] = node
        self._touch()

    @staticmethod
    def _key(u, v, layer, directed):
        return (layer, u, v, True) if directed else (layer, *sorted((u, v)), False)

    def add_edge(self, u, v, layer, tags=(), directed=False) -> Edge:
        for n in (u, v):
            if n not in self.nodes:
                raise KeyError(f"unknown node {n!r}")
        key = self._key(u, v, layer, directed)
        edge = self._edges.get(key)
        if edge is None:
            edge = self._edges[key] = Edge(u, v, layer, set(tags), directed)
        else:
            edge.tags.update(tags)
        self._touch()
        return edge

    def remove_edge(self, u, v, layer, directed=False):
        del self._edges[self._key(u, v, layer, directed)]
        self._touch()

    def add_edge_tags(self, u, v, tags, layer=ADJ):
        self.add_edge(u, v, layer, tags)

    def remove_edge_tags(self, u, v, tags, layer=ADJ):
        self._edges[self._key(u, v, layer, False)].tags.difference_update(tags)
        self._touch()

    def set_terrain(self, node_id, terrain):
        if terrain not in self.terrain_tags:
            raise KeyError(f"unknown terrain {terrain!r}")
        self.nodes[node_id].terrain = terrain
        self._touch()

    def add_node_tags(self, node_id, tags):
        self.nodes[node_id].tags.update(tags)
        self._touch()

    def add_features(self, node_id, features):
        self.nodes[node_id].features.update(features)
        self._touch()

    # ------------------------------------------------------------- derived
    def recompute(self):
        for n in self.nodes.values():
            t = {n.terrain} if n.terrain else set()
            t |= self.terrain_tags.get(n.terrain, frozenset())
            n.all_tags = frozenset(t | n.features | n.tags)

        self._pair_edges: dict[tuple[str, str], list[Edge]] = defaultdict(list)
        self._layer_steps: dict[str, list[tuple[str, str]]] = defaultdict(list)
        self._out_layers: dict[str, set[str]] = defaultdict(set)
        neigh: dict[str, list[str]] = defaultdict(list)
        for e in self._edges.values():
            dirs = [(e.u, e.v)] if e.directed else [(e.u, e.v), (e.v, e.u)]
            for a, b in dirs:
                self._pair_edges[(a, b)].append(e)
                self._layer_steps[e.layer].append((a, b))
                self._out_layers[a].add(e.layer)
                if e.layer == ADJ and self.nodes[a].kind == "hex" and self.nodes[b].kind == "hex":
                    neigh[a].append(b)
        self._neighbors = {k: sorted(v) for k, v in neigh.items()}
        self._step_tags: dict[tuple[str, str], frozenset[str]] = {}
        for pair, edges in self._pair_edges.items():
            tags: set[str] = set()
            for e in edges:
                tags |= e.tags
                tags.add(e.layer)
            self._step_tags[pair] = frozenset(tags)

        # All-pairs hop distance over the geometric adjacency layer.
        self._hops: dict[str, dict[str, int]] = {}
        for src in self.hex_ids():
            dist = {src: 0}
            q = deque([src])
            while q:
                x = q.popleft()
                for y in self._neighbors.get(x, ()):
                    if y not in dist:
                        dist[y] = dist[x] + 1
                        q.append(y)
            self._hops[src] = dist
        self._built_version = self.version

    def check(self):
        if self._built_version != self.version:
            raise StaleBoardError("board changed since last recompute(); call recompute()")

    # ------------------------------------------------------------- queries
    def _raw_layer_steps(self, layer):
        """Directed steps of a layer, usable before recompute() (build time)."""
        for e in self._edges.values():
            if e.layer == layer:
                yield (e.u, e.v)
                if not e.directed:
                    yield (e.v, e.u)

    def all_edges(self) -> list[Edge]:
        return list(self._edges.values())

    def hex_ids(self):
        return [n.id for n in self.nodes.values() if n.kind == "hex"]

    def neighbors(self, node_id) -> list[str]:
        self.check()
        return self._neighbors.get(node_id, [])

    def hops(self, a, b) -> int:
        self.check()
        return self._hops.get(a, {}).get(b, UNREACHABLE)

    def step_tags(self, u, v) -> frozenset[str]:
        self.check()
        return self._step_tags.get((u, v), frozenset())

    def edges_between(self, u, v) -> list[Edge]:
        self.check()
        return list(self._pair_edges.get((u, v), []))

    def layer_steps(self, layer) -> list[tuple[str, str]]:
        self.check()
        return list(self._layer_steps.get(layer, []))

    def has_layer_from(self, node_id, layer) -> bool:
        self.check()
        return layer in self._out_layers.get(node_id, ())


# --------------------------------------------------------------- building
def build_board(map_spec: dict, terrain_tags: dict[str, frozenset[str]]) -> Board:
    """Build a board from a content-pack ``map`` section."""
    board = Board(terrain_tags)
    g = map_spec["grid"]
    if g.get("type", "offset_hex") != "offset_hex":
        raise ValueError(f"unsupported grid type {g.get('type')!r}")
    grid = OffsetHexGrid(tuple(g["cols"]), tuple(g["rows"]), g.get("parity", "even-q"),
                         g.get("id_format", "{col:02d}{row:02d}"))
    default = map_spec.get("default_terrain", "clear")
    overrides = map_spec.get("hexes", {})
    for col, row in grid.cells():
        hid = grid.hex_id(col, row)
        o = overrides.get(hid, {})
        attrs = {"col": col, "row": row}
        if o.get("name"):
            attrs["name"] = o["name"]
        board.nodes[hid] = Node(hid, "hex", o.get("terrain", default), _as_set(o.get("features")),
                                _as_set(o.get("tags")), attrs)
    for hid in overrides:
        if hid not in board.nodes:
            raise KeyError(f"hex override {hid!r} is off the grid")
    for col, row in grid.cells():
        a = grid.hex_id(col, row)
        for c, r in grid.neighbors(col, row):
            board.add_edge(a, grid.hex_id(c, r), ADJ)
    gi = GridIndex(grid)
    board.grid_index = gi

    for region, hexes in map_spec.get("regions", {}).items():
        for h in hexes:
            board.nodes[h].tags.add(region)

    for sid, s in map_spec.get("sources", {}).items():
        board.add_node(Node(sid, "source", attrs={"faction": s.get("faction")}))
        roads = set(s.get("road_entries", ()))
        for h in s.get("entries", ()):
            board.add_edge(sid, h, "entry", {"road"} if h in roads else set(), directed=True)

    for sid, s in map_spec.get("sinks", {}).items():
        board.add_node(Node(sid, "sink"))
        roads = set(s.get("road_exits", ()))
        where = s.get("where", {})
        for h in board.hex_ids():
            if all(board.nodes[h].attrs.get(k) == v for k, v in where.items()):
                board.add_edge(h, sid, "exit", {"road"} if h in roads else set(), directed=True)

    # hexside features given one by one (any tag)
    for side in map_spec.get("hexsides", []):
        a, b = side["between"]
        if not gi.adjacent(a, b) or a not in gi.onmap or b not in gi.onmap:
            raise ValueError(f"hexside {a}|{b}: hexes are not adjacent")
        board.add_edge(a, b, ADJ, side.get("tags", ()))

    # rivers: polylines along hexsides
    for rid, chains in map_spec.get("rivers", {}).items():
        river = build_river(rid, chains, gi)
        board.rivers[rid] = river
        for ln in river.lines:
            for a, b in ln.sides:
                board.add_edge(a, b, ADJ, {"river", f"river:{rid}"})

    # roads: named networks of polylines (old "overlays.road" = one network)
    road_specs = dict(map_spec.get("roads", {}))
    legacy = map_spec.get("overlays", {}).get("road")
    if legacy:
        kept = []
        for line in legacy:
            if len(parse_line(line)) < 2:   # the old loader ignored these; keep doing so
                warnings.warn(f"old-format road {line!r} has a single hex and is ignored")
                continue
            kept.append(line)
        road_specs["roads"] = list(road_specs.get("roads", [])) + kept
    for nid, lines in road_specs.items():
        net = build_network(nid, lines, gi)
        board.road_networks[nid] = net
        for side in net.sides:
            a, b = tuple(side)
            if a in gi.onmap and b in gi.onmap:
                board.add_edge(a, b, "road", {f"road:{nid}"})
        for h, o in net.offmap:
            _link_offmap_road(board, gi, h, o, nid)
    for j in map_spec.get("road_junctions", []):
        h, *nets = j
        for n in nets:
            if n not in board.road_networks or h not in board.road_networks[n].junction:
                raise ValueError(f"road junction {j}: road {n!r} doesn't pass through {h}")
        board.road_junctions.append((h, tuple(nets)))

    for layer, lines in map_spec.get("overlays", {}).items():
        if layer == "road":
            continue
        for line in lines:
            line = parse_line(line)
            for a, b in zip(line, line[1:]):
                board.add_edge(a, b, layer)

    board.objectives = dict(map_spec.get("objectives", {}))
    for name, h in board.objectives.items():
        board.nodes[h].tags.add(f"objective:{name}")
    board.recompute()
    return board


def _as_set(value) -> set[str]:
    """Features/tags may be written as one string or a list of strings."""
    if value is None:
        return set()
    if isinstance(value, str):
        return {value}
    return set(value)


def _cr(board, hid):
    a = board.nodes[hid].attrs
    return a["col"], a["row"]


def _direction(gi, hexes):
    """Unit vector from the map centre toward the centroid of some hexes."""
    cs = [gi.center(h) for h in gi.onmap]
    mx, my = sum(x for x, _ in cs) / len(cs), sum(y for _, y in cs) / len(cs)
    pts = [gi.center(h) for h in hexes]
    x, y = sum(p[0] for p in pts) / len(pts) - mx, sum(p[1] for p in pts) / len(pts) - my
    d = (x * x + y * y) ** 0.5 or 1.0
    return x / d, y / d


def _link_offmap_road(board, gi, h, o, nid):
    """A road from on-map h to off-map o: mark the matching exit and/or entry edge
    as a road, choosing the map edge (sink) or box (source) on o's side of h."""
    (hx, hy), (ox, oy) = gi.center(h), gi.center(o)
    vx, vy = ox - hx, oy - hy
    d = (vx * vx + vy * vy) ** 0.5
    vx, vy = vx / d, vy / d
    for layer, other_is in (("exit", "v"), ("entry", "u")):
        best, best_score = None, 0.0
        for u, v in board._raw_layer_steps(layer):
            node = v if other_is == "v" else u
            mine = u if other_is == "v" else v
            if mine != h:
                continue
            members = [a if other_is == "v" else b for a, b in board._raw_layer_steps(layer)
                       if (b if other_is == "v" else a) == node]
            dx, dy = _direction(gi, members)
            score = vx * dx + vy * dy
            if score > best_score:
                best, best_score = node, score
        if best is not None:
            if layer == "exit":
                board.add_edge(h, best, "exit", {"road", f"road:{nid}"}, directed=True)
            else:
                board.add_edge(best, h, "entry", {"road", f"road:{nid}"}, directed=True)
            board.anchor_links.add((best, h, o))
