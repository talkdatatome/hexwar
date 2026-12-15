"""Graph structure, geometry and static masks."""
import pytest

from conftest import blank
from hexwar import GameState, StaleBoardError, legal_moves, load_pack_dict, zoc_nodes
from hexwar.content import ContentError
from hexwar.predicates import PredicateError


def test_board_shape(dom):
    s = GameState.blank(dom)
    kinds = [n.kind for n in s.board.nodes.values()]
    assert kinds.count("hex") == 99
    assert kinds.count("source") == 5
    assert kinds.count("sink") == 4


def test_even_q_neighbours_match_fig9(dom):
    # Fig. 9: 0509 retreats via 0608 to 0607, and 0708 is across a river from 0608.
    b = GameState.blank(dom).board
    assert b.neighbors("0509") == ["0408", "0409", "0508", "0510", "0608", "0609"]
    assert b.neighbors("0608") == ["0508", "0509", "0607", "0609", "0708", "0709"]
    assert b.hops("0509", "0607") == 2


def test_fig3_zoc_overlap_and_crosses_rivers(dom):
    s = blank(dom, {"CCB/7": "0510", "8/3": "0609"})
    assert "0509" in zoc_nodes(s, "US") and "0509" in zoc_nodes(s, "DE")
    # ZOC extends across river hexsides
    s.place("8/3", "0608")
    assert "0708" in zoc_nodes(s, "DE")
    assert "river" in s.board.step_tags("0608", "0708")
    assert "river" in s.board.step_tags("0708", "0608")


def test_hexside_must_join_adjacent_hexes(dom_raw):
    dom_raw["map"].setdefault("hexsides", []).append({"between": ["0101", "0303"], "tags": ["river"]})
    with pytest.raises(ValueError):
        GameState.blank(load_pack_dict(dom_raw))


def test_static_mask_costs(dom):
    m = GameState.blank(dom).masks
    assert m.cost("foot", "0106", "0206").value == 1           # road
    assert m.cost("foot", "0608", "0708").kind == "all_remaining"  # river, no bridge
    assert m.cost("foot", "0608", "0708").first_step_only
    assert m.cost("foot", "0905", "E").value == 1              # road runs off-map
    assert m.cost("foot", "0904", "E").value == 4              # exit = cost of hex left (woods)
    assert m.cost("foot", "US_C", "0106").value == 1           # road entry from box
    assert m.cost("foot", "DE_N", "0501").value == 3           # rough entry
    assert not m.cost("foot", "0106", "US_C").passable         # never back into a box
    assert not m.cost("foot", "0101", "0303").passable         # not an edge at all


def test_board_change_requires_recompute(flat):
    s = blank(flat, {"2/5": "US_C"})
    assert legal_moves(s, "2/5")["0105"].cost == 2
    s.board.set_terrain("0105", "woods")
    with pytest.raises(StaleBoardError):
        legal_moves(s, "2/5")
    with pytest.raises(StaleBoardError):
        s.board.neighbors("0105")
    s.recompute()
    assert legal_moves(s, "2/5")["0105"].cost == 4


def test_cost_rules_reject_dynamic_predicates(dom_raw):
    dom_raw["movement_modes"]["foot"]["cost"].insert(0, {"when": ["unit_tag", "armoured"], "cost": 1})
    with pytest.raises(PredicateError):
        load_pack_dict(dom_raw)


def test_crt_shape_is_validated(dom_raw):
    dom_raw["combat"]["table"]["3"] = ["A1", "-"]
    with pytest.raises(ContentError):
        load_pack_dict(dom_raw)


def test_unknown_mode_is_rejected(dom_raw):
    dom_raw["unit_types"]["infantry"]["modes"] = ["hover"]
    with pytest.raises(ContentError):
        load_pack_dict(dom_raw)
