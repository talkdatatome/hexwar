import json
from pathlib import Path

import pytest

from hexwar import GameState, load_pack, load_pack_dict, raw_pack


@pytest.fixture(scope="session")
def dom():
    return load_pack("drive_on_metz")


@pytest.fixture
def dom_raw():
    return raw_pack("drive_on_metz")


FIG_MAP = Path(__file__).parent / "data" / "dom_oldformat.json"


def figmap_raw():
    """The pack's rules and units on a frozen test map that contains just what the
    rulebook figures pin down (roads of Figs. 4-6, the Fig. 9 river, ...). Tests
    that script the Fig. 4-9 opening use this so editing the real map can't break
    them; the figure tests themselves still run on the real map."""
    raw = raw_pack("drive_on_metz")
    raw["map"] = json.loads(FIG_MAP.read_text())["map"]
    return raw


@pytest.fixture(scope="session")
def figmap():
    return load_pack_dict(figmap_raw())


def flat_raw():
    """The Drive on Metz pack with a blank map: every hex clear, no rivers, no
    roads, no regions. Rules, units and the grid are untouched. Generic rule
    tests use this and add exactly the terrain they need, so they don't depend
    on the real map's data; only the rulebook-figure tests use the real map."""
    raw = raw_pack("drive_on_metz")
    m = raw["map"]
    m["default_terrain"] = "clear"
    m["hexes"] = {}
    m["hexsides"] = []
    m["overlays"] = {}
    m["roads"] = {}
    m["rivers"] = {}
    m["road_junctions"] = []
    m["regions"] = {k: [] for k in m.get("regions", {})}
    for src in m.get("sources", {}).values():
        src.pop("road_entries", None)
    for sink in m.get("sinks", {}).values():
        sink.pop("road_exits", None)
    return raw


@pytest.fixture(scope="session")
def flat():
    return load_pack_dict(flat_raw())


@pytest.fixture
def flat_raw_fx():
    return flat_raw()


def edit(state, terrain=None, features=None, rivers=(), roads=()):
    """Change the board for one test, then recompute the masks."""
    for h, t in (terrain or {}).items():
        state.board.set_terrain(h, t)
    for h, fs in (features or {}).items():
        state.board.add_features(h, fs)
    for a, b in rivers:
        state.board.add_edge_tags(a, b, {"river"})
    for a, b in roads:
        state.board.add_edge(a, b, "road")
    state.recompute()
    return state


def drop_target(state, enemy="DE"):
    """A clear, empty hex in the enemy's ZOC and an enemy unit next to it,
    read from the map data rather than assumed."""
    from hexwar import zoc_nodes
    for h in sorted(zoc_nodes(state, enemy)):
        if state.board.nodes[h].terrain == "clear" and not state.occupants.get(h):
            foe = next(u.id for n in state.board.neighbors(h) for u in state.units_at(n)
                       if u.faction == enemy)
            return h, foe
    pytest.skip("map has no clear hex in enemy ZOC for an air drop")


def blank(content, units=None, turn=1, faction="US", phase="move", options=()):
    """A state with only the listed units placed: {unit_id: node}."""
    s = GameState.blank(content, options=list(options))
    for uid, node in (units or {}).items():
        s.place(uid, node)
    s.set_phase(turn, faction, phase)
    return s


DE_SETUP = {
    "1125/559": "0502", "1126/559": "0403", "Utrfhr/462": "0505", "1010/462": "0507",
    "Fhnjkr/462": "0509", "8/3": "0609", "29/3": "0611", "Metz": "0807",
    "37/17SS": "0808", "38/17SS": "0709",
}


class Picker:
    """Chooser that answers from a script, falling back to the defaults."""

    def __init__(self, retreat=None, advance=None):
        self.retreat, self.advance = retreat or {}, advance
        self.seen = {}

    def __call__(self, kind, who, options):
        self.seen[(kind, who)] = options
        if kind == "retreat":
            return self.retreat.get(who, options[0])
        if kind == "advance":
            return self.advance
        return options[1:]


def variant(raw, mutate):
    mutate(raw)
    return load_pack_dict(raw)
