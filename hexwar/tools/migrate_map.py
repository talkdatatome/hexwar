"""Convert a pack's map to the polyline format.

    python -m hexwar.tools.migrate_map packs/drive_on_metz.json            # in place, keeps a .bak
    python -m hexwar.tools.migrate_map old.json -o new.json

What it does:
  * "overlays.road" + "road_entries" / "road_exits"  ->  "roads": named networks of
    polylines whose ends run into the off-map ring (e.g. "0001-0101-0200").
  * "hexsides" tagged "river"                        ->  "rivers": hexside chains.
Other hexside tags stay in "hexsides". Nothing else in the pack changes.

The old format treated every hex where roads meet as a junction, so each
connected group of roads becomes one network (R1, R2, ...). Where two roads
only pass through the same hex without joining (like 0708), split them into
separate networks by hand; the report lists every hex with 3+ road sides so
you can check them against the printed map.
"""
from __future__ import annotations

import argparse
import copy
import json
import shutil
from collections import defaultdict
from pathlib import Path

from ..geometry import OffsetHexGrid
from ..polylines import GridIndex


def _grid(m):
    g = m["grid"]
    return OffsetHexGrid(tuple(g["cols"]), tuple(g["rows"]), g.get("parity", "even-q"),
                         g.get("id_format", "{col:02d}{row:02d}"))


def chains(edges):
    """Split an undirected edge set into maximal paths (cycles kept whole).
    Vertices where the degree isn't 2 end a chain. Returns vertex sequences."""
    adj = defaultdict(set)
    for a, b in edges:
        adj[a].add(b)
        adj[b].add(a)
    used = set()
    out = []

    def walk(start, nxt):
        path = [start, nxt]
        used.add(frozenset((start, nxt)))
        while len(adj[path[-1]]) == 2:
            cand = [v for v in adj[path[-1]] if frozenset((path[-1], v)) not in used]
            if not cand:
                break
            used.add(frozenset((path[-1], cand[0])))
            path.append(cand[0])
        return path

    for v in sorted(adj, key=lambda x: (len(adj[x]) == 2, str(sorted(x)) if isinstance(x, frozenset) else x)):
        if len(adj[v]) == 2:
            continue
        for w in sorted(adj[v], key=lambda x: str(sorted(x)) if isinstance(x, frozenset) else x):
            if frozenset((v, w)) not in used:
                out.append(walk(v, w))
    for v in sorted(adj, key=lambda x: str(sorted(x)) if isinstance(x, frozenset) else x):  # pure cycles
        for w in sorted(adj[v], key=lambda x: str(sorted(x)) if isinstance(x, frozenset) else x):
            if frozenset((v, w)) not in used:
                out.append(walk(v, w))
    return out


def _components(edges):
    adj = defaultdict(set)
    for a, b in edges:
        adj[a].add(b)
        adj[b].add(a)
    seen, comps = set(), []
    for v in sorted(adj):
        if v in seen:
            continue
        stack, comp = [v], set()
        while stack:
            x = stack.pop()
            if x in seen:
                continue
            seen.add(x)
            comp.add(x)
            stack.extend(adj[x] - seen)
        comps.append({e for e in edges if e[0] in comp})
    return comps


def _anchor(gi, h, side_hexes, notes, what):
    """The off-map neighbour of h on the side where side_hexes lie."""
    cs = [gi.center(x) for x in gi.onmap]
    mx, my = sum(x for x, _ in cs) / len(cs), sum(y for _, y in cs) / len(cs)
    px = sum(gi.center(x)[0] for x in side_hexes) / len(side_hexes) - mx
    py = sum(gi.center(x)[1] for x in side_hexes) / len(side_hexes) - my
    hx, hy = gi.center(h)
    scored = []
    for o in gi.neighbors(h):
        if not gi.is_ring(o):
            continue
        ox, oy = gi.center(o)
        scored.append(((ox - hx) * px + (oy - hy) * py, o))
    scored.sort(reverse=True)
    if not scored or scored[0][0] <= 0:
        notes.append(f"{what}: {h} has no off-map neighbour on that side; left out")
        return None
    if len(scored) > 1 and abs(scored[0][0] - scored[1][0]) < 1e-9:
        notes.append(f"{what}: road at {h} could leave via {scored[0][1]} or {scored[1][1]}; "
                     f"picked {scored[0][1]}, check the map")
    else:
        others = [o for _, o in scored[1:] if _ > 0]
        notes.append(f"{what}: road at {h} now runs off the map through {scored[0][1]}"
                     + (f" (the other side would be {others[0]})" if others else "") + "; check the map")
    return scored[0][1]


def migrate(raw: dict) -> tuple[dict, list[str]]:
    d = copy.deepcopy(raw)
    m = d["map"]
    gi = GridIndex(_grid(m))
    notes: list[str] = []

    # ---- roads
    overlays = m.get("overlays", {})
    old_lines = overlays.pop("road", []) or []
    if not overlays:
        m.pop("overlays", None)
    edges = set()
    for line in old_lines:
        line = line.split("-") if isinstance(line, str) else line
        if len(line) < 2:
            notes.append(f"road {line}: a single hex isn't a road; dropped (use an off-map end such as "
                         f"0001-0101-0200 to show a road leaving the map)")
            continue
        for a, b in zip(line, line[1:]):
            if not gi.adjacent(a, b):
                notes.append(f"road {'-'.join(line)}: {a} and {b} are not adjacent; that step was dropped, "
                             f"check the map")
                continue
            edges.add(tuple(sorted((a, b))))
    for sid, s in m.get("sources", {}).items():
        for h in s.pop("road_entries", []) or []:
            o = _anchor(gi, h, s.get("entries", [h]), notes, f"box {sid}")
            if o:
                edges.add(tuple(sorted((h, o))))
    for sid, s in m.get("sinks", {}).items():
        where = s.get("where", {})
        members = [h for h, (c, r) in gi.onmap.items()
                   if all({"col": c, "row": r}.get(k) == v for k, v in where.items())] or None
        for h in s.pop("road_exits", []) or []:
            o = _anchor(gi, h, members or [h], notes, f"exit {sid}")
            if o:
                edges.add(tuple(sorted((h, o))))
    roads = dict(m.get("roads", {}))
    for i, comp in enumerate(_components(edges), 1):
        name = f"R{i}"
        while name in roads:
            name += "x"
        roads[name] = ["-".join(p) for p in chains(comp)]
        deg = defaultdict(int)
        for a, b in comp:
            deg[a] += 1
            deg[b] += 1
        for h, n in sorted(deg.items()):
            if n >= 3 and h in gi.onmap:
                notes.append(f"road {name}: {h} joins {n} road hexsides; if those are separate roads "
                             f"that don't connect there, split them into different networks")
    if roads:
        m["roads"] = roads

    # ---- hex features/tags written as a single string
    for h, o in m.get("hexes", {}).items():
        for key in ("features", "tags"):
            if isinstance(o.get(key), str):
                o[key] = [o[key]]
                notes.append(f"hex {h}: {key} was a string; now a list {o[key]}")

    # ---- rivers
    sides = []
    keep = []
    for side in m.get("hexsides", []):
        tags = list(side.get("tags", []))
        if "river" in tags:
            sides.append(tuple(side["between"]))
            tags.remove("river")
        if tags:
            keep.append({**side, "tags": tags})
    if keep:
        m["hexsides"] = keep
    else:
        m.pop("hexsides", None)
    if sides:
        corner_edges = set()
        side_of = {}
        for a, b in sides:
            c1, c2 = sorted(gi.corners_of_side(a, b), key=sorted)
            corner_edges.add((c1, c2))
            side_of[frozenset((c1, c2))] = "|".join((a, b))
        rivers = dict(m.get("rivers", {}))
        for i, comp in enumerate(_components(corner_edges), 1):
            lines = []
            for path in chains(comp):
                lines.append([side_of[frozenset((x, y))] for x, y in zip(path, path[1:])])
            rivers[f"river{i}"] = lines
        m["rivers"] = rivers
        if len(rivers) > 1:
            notes.append(f"rivers: {len(rivers)} separate rivers found ({', '.join(rivers)}); rename them "
                         f"(e.g. Moselle) if you like")
    return d, notes


# --------------------------------------------------------------- output
def dumps(obj, indent=2, level=0) -> str:
    """JSON with short scalar lists kept on one line."""
    pad, inner = " " * (indent * level), " " * (indent * (level + 1))
    if isinstance(obj, dict):
        if not obj:
            return "{}"
        items = [f"{inner}{json.dumps(k)}: {dumps(v, indent, level + 1)}" for k, v in obj.items()]
        return "{\n" + ",\n".join(items) + "\n" + pad + "}"
    if isinstance(obj, list):
        if all(not isinstance(x, (dict, list)) for x in obj):
            one = "[" + ", ".join(json.dumps(x) for x in obj) + "]"
            if len(one) + len(pad) <= 110:
                return one
        items = [inner + dumps(x, indent, level + 1) for x in obj]
        return "[\n" + ",\n".join(items) + "\n" + pad + "]"
    return json.dumps(obj)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m hexwar.tools.migrate_map",
                                 description="Convert a pack's roads and rivers to polylines.")
    ap.add_argument("pack")
    ap.add_argument("-o", "--out", help="write here instead of in place (in place keeps a .bak copy)")
    a = ap.parse_args(argv)
    src = Path(a.pack)
    raw = json.loads(src.read_text())
    new, notes = migrate(raw)
    out = Path(a.out) if a.out else src
    if not a.out:
        shutil.copyfile(src, src.with_suffix(src.suffix + ".bak"))
    out.write_text(dumps(new) + "\n")
    m = new["map"]
    print(f"wrote {out}: {len(m.get('roads', {}))} road network(s), {len(m.get('rivers', {}))} river(s)")
    for n in notes:
        print("  note:", n)


if __name__ == "__main__":
    main()
