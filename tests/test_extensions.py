"""Rule extensions written purely as content-pack data: no engine changes.

Each test starts from the Drive on Metz pack and adds data for
water hexes, rail lines or indirect-fire artillery.
"""
import pytest

from conftest import blank, flat_raw, variant
from hexwar import IllegalAction, raw_pack, legal_moves, move, odds, resolve, retreat_paths, zoc_nodes


# ---------------------------------------------------------------- water
def _with_water(raw, zoc_blocked=False):
    raw["terrain"]["water"] = {"move_cost": None, "tags": ["water"]}
    # Impassable terrain must be ruled out ABOVE the river rule, or a river
    # hexside into water would price the step as "all remaining MF".
    raw["movement_modes"]["foot"]["cost"].insert(0, {
        "when": ["and", ["target_has", "water"], ["not", ["edge_has", "road"]]], "cost": "impassable"})
    raw["map"]["hexes"].update({"0405": {"terrain": "water"}, "0406": {"terrain": "water"}})
    raw["movement_modes"]["naval"] = {
        "layers": ["adjacency"],
        "cost": [{"when": ["not", ["target_has", "water"]], "cost": "impassable"},
                 {"when": "always", "cost": 1}],
    }
    raw["unit_types"]["boat"] = {"modes": ["naval"]}
    raw["units"].append({"id": "PT1", "faction": "US", "type": "boat", "cf": 1, "mf": 3,
                         "setup": {"box": "US_S"}})
    if zoc_blocked:
        raw["zoc"]["blocked_by"] = ["target_has", "water"]


def test_water_is_adjacent_but_not_walkable(flat_raw_fx):
    content = variant(flat_raw_fx, _with_water)
    s = blank(content, {"10/5": "0305", "PT1": "0405"})
    assert "0405" in s.board.neighbors("0305")                    # geometry unchanged
    assert not s.masks.cost("foot", "0305", "0405").passable      # mask says no
    assert "0405" not in legal_moves(s, "10/5")
    boat = legal_moves(s, "PT1")
    assert set(boat) == {"0406"} and boat["0406"].cost == 1


def test_river_into_water_is_still_impassable(flat_raw_fx):
    content = variant(flat_raw_fx, _with_water)
    s = blank(content, {"10/5": "0305"})
    s.board.add_edge_tags("0305", "0405", {"river"})
    s.recompute()
    assert not s.masks.cost("foot", "0305", "0405").passable
    assert "0405" not in legal_moves(s, "10/5")


def test_causeway_road_crosses_water(flat_raw_fx):
    def mutate(raw):
        _with_water(raw)
        raw["map"]["overlays"].setdefault("road", []).append(["0305", "0405"])
    s = blank(variant(flat_raw_fx, mutate), {"10/5": "0305"})
    assert legal_moves(s, "10/5")["0405"].cost == 1


def test_zoc_over_water_is_a_data_choice(flat_raw_fx):
    s = blank(variant(flat_raw_fx, _with_water), {"Utrfhr/462": "0505"})
    assert "0405" in zoc_nodes(s, "DE")
    s = blank(variant(flat_raw(), lambda r: _with_water(r, zoc_blocked=True)),
              {"Utrfhr/462": "0505"})
    assert "0405" not in zoc_nodes(s, "DE") and "0504" in zoc_nodes(s, "DE")


def test_retreat_cannot_enter_water(flat_raw_fx):
    s = blank(variant(flat_raw_fx, _with_water), {"Utrfhr/462": "0306", "CCA/7": "0206"},
              phase="combat")
    paths = retreat_paths(s, "Utrfhr/462", 1, ["0206"])
    assert paths and all(p[0] not in ("0405", "0406") for p in paths)


# ----------------------------------------------------------------- rail
def _with_rail(raw):
    raw["map"].setdefault("overlays", {})["rail"] = [["0103", "0503"], ["0503", "0903"]]   # long edges
    raw["movement_modes"]["rail"] = {
        "layers": ["rail"],
        "cost": [{"when": "always", "cost": 0}],
        "budget": "unlimited",
        "zoc_enter": "forbidden",
        "requires": ["not_engaged", ["start_on_layer", "rail"]],
        "capacity_per_turn": 1,
    }
    raw["unit_types"]["infantry"]["modes"] = ["foot", "rail"]


def test_rail_moves_along_non_adjacent_edges(dom_raw):
    s = blank(variant(dom_raw, _with_rail), {"2/5": "0103", "10/5": "0503"})
    assert s.board.hops("0103", "0503") == 4                       # hop distance is geometric
    m = legal_moves(s, "2/5", "rail")
    assert set(m) == {"0903"} and m["0903"].cost == 0              # passes friendly 0503
    move(s, "2/5", "0903", "rail")
    assert legal_moves(s, "10/5", "rail") == {}                    # capacity 1 per turn
    assert legal_moves(s, "10/5")                                  # foot still fine


def test_rail_cannot_enter_zoc_or_start_engaged(dom_raw):
    content = variant(dom_raw, _with_rail)
    s = blank(content, {"2/5": "0103", "1125/559": "0502"})        # 0502 is adjacent to 0503
    assert set(legal_moves(s, "2/5", "rail")) == set()             # 0503 forbidden, 0903 beyond it
    s = blank(content, {"2/5": "0503", "1126/559": "0403"})        # engaged at start
    with pytest.raises(IllegalAction, match="engaged"):
        move(s, "2/5", "0103", "rail")


# ------------------------------------------------------------- artillery
def _with_artillery(raw):
    raw["unit_types"]["artillery"] = {
        "modes": ["foot"], "exerts_zoc": False,
        "capabilities": [{"role": "support", "range": 3, "takes_results": False, "may_advance": False}],
    }
    raw["units"].append({"id": "155/XX", "faction": "US", "type": "artillery", "parent": "XX",
                         "cf": 4, "mf": 2, "setup": {"box": "US_S"}})


@pytest.fixture
def arty(dom_raw):
    content = variant(dom_raw, _with_artillery)
    return blank(content, {"1010/462": "0507", "10/5": "0407", "155/XX": "0306"}, phase="combat")


def test_artillery_supports_from_range(arty):
    assert arty.board.hops("0306", "0507") == 2
    o = odds(arty, ["10/5"], "1010/462", supporters=["155/XX"])
    assert (o.attack, o.raw_diff, o.label) == (9, 8, "+2,+3")


def test_artillery_cannot_attack_alone_or_out_of_range(arty):
    with pytest.raises(IllegalAction, match="cannot attack"):
        odds(arty, ["155/XX"], "1010/462")
    arty.place("155/XX", "0103")
    with pytest.raises(IllegalAction, match="out of support range"):
        odds(arty, ["10/5"], "1010/462", supporters=["155/XX"])


def test_artillery_ignores_attacker_retreat_and_exerts_no_zoc(arty):
    assert "0305" not in zoc_nodes(arty, "US")
    r = resolve(arty, ["10/5"], "1010/462", roll=5, supporters=["155/XX"])
    assert r.code == "A1"
    assert arty.units["10/5"].loc != "0407"
    assert arty.units["155/XX"].loc == "0306"
