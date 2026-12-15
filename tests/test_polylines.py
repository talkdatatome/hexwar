"""Roads and rivers as polylines: parsing, validation, networks, off-map ends, migration."""
import json
from pathlib import Path

import pytest

from conftest import blank, flat_raw, variant
from hexwar import GameState, legal_moves, load_pack_dict
from hexwar.geometry import OffsetHexGrid
from hexwar.polylines import GridIndex, MapError, build_network, build_river, parse_line
from hexwar.tools.migrate_map import chains, migrate

OLD = Path(__file__).parent / "data" / "dom_oldformat.json"


@pytest.fixture(scope="module")
def gi():
    return GridIndex(OffsetHexGrid((1, 9), (1, 11), "even-q"))


def test_polyline_forms_are_equivalent():
    assert parse_line("0607-0708-0707") == parse_line(["0607", "0708", "0707"]) == ("0607", "0708", "0707")
    assert parse_line(" 0607 - 0708 ") == ("0607", "0708")


@pytest.mark.parametrize("line, msg", [
    ("0607-0809", "not adjacent"),
    ("0607-0708-0607", "doubles back"),
    ("0607", "at least two"),
    ("0607-9999", "neither on the map"),
    ("0101-0001-0002", "may only end a road"),
    ("0000-0001", "never touches the map"),
])
def test_bad_road_lines(gi, line, msg):
    with pytest.raises(MapError, match=msg):
        build_network("X", [line], gi)


ROADS = {"A": ["0607-0708-0707", "0708-0807-0907"], "B": ["0709-0708-0808-0908"],
         "C": ["0001-0101-0200"], "R1": ["0005-0106-0206-0307"], "R6": ["0905-1004"]}


@pytest.fixture
def roads_raw():
    raw = flat_raw()
    raw["map"]["roads"] = dict(ROADS)
    return raw


@pytest.fixture
def roads(roads_raw):
    return load_pack_dict(roads_raw)


def test_two_networks_through_one_hex_stay_separate(roads):
    b = GameState.blank(roads).board
    a, bb = b.road_networks["A"], b.road_networks["B"]
    assert a.junction["0708"] == {"0607", "0707", "0807"}
    assert bb.junction["0708"] == {"0709", "0808"}
    assert "road:A" in b.step_tags("0607", "0708") and "road:B" in b.step_tags("0708", "0808")
    assert "road:A" not in b.step_tags("0708", "0808")


def test_switching_roads_in_a_hex_still_costs_road_rate(roads):
    # Drive on Metz prices roads per hexside crossed (Fig. 4: units join roads mid-move),
    # so arriving on road A and leaving on road B costs 1 + 1.
    s = blank(roads, {"11/5": "0607"})
    r = legal_moves(s, "11/5")["0808"]
    assert r.path == ["0607", "0708", "0808"] and r.cost == 2


def test_dead_ends_and_junctions(gi):
    net = build_network("X", ["0303-0304-0305", "0304-0404"], gi)
    assert net.junction["0304"] == {"0303", "0305", "0404"}
    assert net.dead_ends == {"0303", "0305", "0404"}


def test_offmap_ends_mark_the_right_map_edge(roads):
    s = GameState.blank(roads)
    b, m = s.board, s.masks
    assert {"0001", "0200"} <= b.road_networks["C"].junction["0101"]
    assert m.cost("foot", "0101", "W").value == 1          # road leaves SW, off the west edge
    assert m.cost("foot", "0101", "N").value == 1          # and NE, off the north edge
    assert m.cost("foot", "0102", "W").value == 2          # no road there: terrain cost
    assert m.cost("foot", "US_C", "0106").value == 1       # road in from the box (R1 starts at 0005)
    assert m.cost("foot", "0905", "E").value == 1          # Fig. 5 style road exit


def test_road_junction_must_name_roads_through_the_hex(roads_raw):
    roads_raw["map"]["road_junctions"] = [["0708", "A", "C"]]
    with pytest.raises(ValueError, match="doesn't pass through 0708"):
        GameState.blank(load_pack_dict(roads_raw))
    roads_raw["map"]["road_junctions"] = [["0708", "A", "B"]]
    assert GameState.blank(load_pack_dict(roads_raw)).board.road_junctions == [("0708", ("A", "B"))]


def test_features_may_be_a_single_string(flat_raw_fx):
    flat_raw_fx["map"]["hexes"]["0304"] = {"features": "town"}
    n = GameState.blank(load_pack_dict(flat_raw_fx)).board.nodes["0304"]
    assert n.features == {"town"} and n.has("town")


def test_old_format_one_hex_road_is_ignored(flat_raw_fx):
    flat_raw_fx["map"]["overlays"] = {"road": [["0101"], ["0105", "0106"]]}
    with pytest.warns(UserWarning, match="single hex"):
        b = GameState.blank(load_pack_dict(flat_raw_fx)).board
    assert "road" in b.step_tags("0105", "0106")


def test_old_format_non_adjacent_road_is_an_error(flat_raw_fx):
    flat_raw_fx["map"]["overlays"] = {"road": [["0709", "0708", "0707", "0908"]]}
    with pytest.raises(MapError, match="0707 and 0908 are not adjacent"):
        GameState.blank(load_pack_dict(flat_raw_fx))


# ----------------------------------------------------------------- rivers
def test_river_chain_tags_and_corners(gi):
    r = build_river("Moselle", [["0608|0708", "0607|0708", "0607|0707"]], gi)
    ln = r.lines[0]
    assert len(ln.corners) == 4                              # 3 hexsides -> 4 corner points
    assert ln.corners[1] == frozenset({"0608", "0708", "0607"})
    assert r.sides == {frozenset(s) for s in [("0608", "0708"), ("0607", "0708"), ("0607", "0707")]}


def test_river_must_be_continuous(gi):
    with pytest.raises(MapError, match="don't meet at a corner"):
        build_river("X", [["0608|0708", "0303|0304"]], gi)
    with pytest.raises(MapError, match="not a hexside"):
        build_river("X", [["0608|0808"]], gi)


def test_rivers_on_the_board(flat_raw_fx):
    flat_raw_fx["map"]["rivers"] = {"Moselle": ["0608|0708", "0607|0708"]}   # single chain shorthand
    s = blank(load_pack_dict(flat_raw_fx), {"11/5": "0608"})
    assert {"river", "river:Moselle"} <= s.board.step_tags("0608", "0708")
    assert s.masks.cost("foot", "0607", "0708").kind == "all_remaining"


# -------------------------------------------------------------- migration
def test_chains_splits_at_junctions_and_keeps_cycles():
    paths = chains({("a", "b"), ("b", "c"), ("b", "d"), ("x", "y"), ("y", "z"), ("z", "x")})
    as_sets = sorted(sorted(p) for p in paths)
    assert ["a", "b"] in as_sets and ["b", "c"] in as_sets and ["b", "d"] in as_sets
    assert any(len(p) == 4 and p[0] == p[-1] for p in paths)    # x-y-z-x loop


def test_migration_preserves_movement(dom):
    old_raw = json.loads(OLD.read_text())
    new_raw, notes = migrate(old_raw)
    m = new_raw["map"]
    assert "overlays" not in m and "rivers" in m and "roads" in m
    assert all("road_entries" not in s for s in m["sources"].values())
    assert any("0307 joins 3" in n for n in notes)
    old = GameState.blank(load_pack_dict(old_raw)).masks._cost["foot"]
    new = GameState.blank(load_pack_dict(new_raw)).masks._cost["foot"]
    assert old.keys() == new.keys()
    changed = {k for k in old if old[k] != new[k]}
    # Only difference: a road that comes in from a box off one edge also leaves by that
    # edge at road cost (it's the same road crossing the map edge).
    entry_roads = {h for (src, h), sc in new.items() if src.startswith(("US_", "DE_")) and sc.value == 1}
    assert changed and all(k[1] in ("W", "N", "E", "S") and k[0] in entry_roads and new[k].value == 1
                           for k in changed)


def test_migration_keeps_other_hexside_tags():
    raw = json.loads(OLD.read_text())
    raw["map"]["hexsides"].append({"between": ["0303", "0304"], "tags": ["ridge", "river"]})
    new, _ = migrate(raw)
    assert new["map"]["hexsides"] == [{"between": ["0303", "0304"], "tags": ["ridge"]}]
    assert sum(len(c) for r in new["map"]["rivers"].values() for c in r) == 2


def test_migration_is_idempotent(dom_raw):
    once, _ = migrate(dom_raw)
    twice, notes = migrate(once)
    assert twice == once


def test_migration_reports_bad_old_roads():
    raw = json.loads(OLD.read_text())
    raw["map"]["overlays"]["road"] += [["0101"], ["0709", "0708", "0707", "0908"]]
    raw["map"]["hexes"]["0304"] = {"features": "town"}
    new, notes = migrate(raw)
    text = "\n".join(notes)
    assert "single hex" in text and "0707 and 0908 are not adjacent" in text
    assert new["map"]["hexes"]["0304"]["features"] == ["town"]
    GameState.blank(load_pack_dict(new))       # and the result loads
