"""Movement rules (§8) reproduced from the rulebook figures."""
import pytest

from conftest import DE_SETUP, blank, drop_target, edit
from hexwar import (GameState, IllegalAction, can_move, end_phase, legal_moves, move,
                      zoc_nodes)


@pytest.fixture
def fig4(dom):
    units = dict(DE_SETUP)
    units.update({"2/5": "US_C", "10/5": "US_S", "11/5": "US_S", "CCB/7": "US_S", "CCR/7": "US_S"})
    return blank(dom, units)


# ------------------------------------------------------------------ Fig. 4
def test_fig4_road_movement_costs(fig4):
    r = legal_moves(fig4, "2/5")["0307"]
    assert r.cost == 3 and r.path == ["US_C", "0106", "0206", "0307"]
    assert legal_moves(fig4, "10/5")["0407"].cost == 4
    assert legal_moves(fig4, "CCR/7")["0408"].cost == 7      # 3 road hexes + woods
    ccb = legal_moves(fig4, "CCB/7")
    assert "0510" in ccb and ccb["0510"].cost == 7, (
        "map data: Fig. 4 has CCB/7 enter 0111 (2 MF) and 0211 (2 MF), then follow the road 3 hexes "
        "to 0510 (7 MF). The only 3-hex path is 0211-0311-0410-0510, so the map needs a road along it. "
        f"Roads at 0311 go to: {sorted(n for n in fig4.board.neighbors('0311') if 'road' in fig4.board.step_tags('0311', n))}")


def test_fig4_road_must_cross_the_hexside(fig4):
    # 0211 has a road, but it does not connect to 0111: clear + clear = 4.
    assert legal_moves(fig4, "CCB/7")["0211"].cost == 4


def test_movement_stops_on_entering_enemy_zoc(fig4):
    dezoc = zoc_nodes(fig4, "DE")
    for uid in ("CCB/7", "CCR/7", "10/5"):
        for r in legal_moves(fig4, uid).values():
            assert not dezoc.intersection(r.path[1:-1]), (uid, r.path)
    assert "0407" in dezoc and "0407" in legal_moves(fig4, "10/5")


def test_engaged_unit_cannot_leave_zoc(dom):
    s = blank(dom, {"Fhnjkr/462": "0509", "11/5": "0408", "CCR/7": "0409"})
    assert legal_moves(s, "11/5") == {}
    assert legal_moves(s, "CCR/7") == {}


# ------------------------------------------------------- tactical withdrawal
def test_tactical_withdrawal_us(flat):
    units = {"Fhnjkr/462": "0509", "1010/462": "0507", "CCR/7": "0408", "11/5": "0409"}
    assert legal_moves(blank(flat, units), "CCR/7") == {}
    s = blank(flat, units, options=["tactical_withdrawal"])
    moves = legal_moves(s, "CCR/7")
    assert {r.path[1] for r in moves.values()} == {"0308", "0309"}  # 0407/0409/0508 are ZOC
    assert moves["0309"].cost == 2 + 4
    assert legal_moves(s, "11/5") == {}                  # infantry may not withdraw


def test_tactical_withdrawal_de_not_toward_us_and_not_across_river(flat):
    s = blank(flat, {"106/2": "0605", "CCA/7": "0706"}, turn=2, faction="DE",
              options=["tactical_withdrawal"])
    moves = legal_moves(s, "106/2")
    assert {r.path[1] for r in moves.values()} == {"0604"}   # 0505/0506 are toward the US
    assert moves["0604"].cost == 6 and moves["0603"].cost == 8
    s.board.add_edge_tags("0605", "0604", {"river"})
    s.recompute()
    assert legal_moves(s, "106/2") == {}


# ---------------------------------------------------------------- rivers
def test_river_crossing_takes_all_mf_and_must_be_first_step(flat):
    s = edit(blank(flat, {"11/5": "0608", "10/5": "0508"}), rivers=[("0608", "0708"), ("0607", "0708")])
    m = legal_moves(s, "11/5")
    assert m["0708"].cost == 4 and m["0708"].path == ["0608", "0708"]
    assert all("0708" not in r.path[:-1] for r in m.values())  # cannot continue after crossing
    assert "0708" not in legal_moves(s, "10/5")                  # river would not be first step


def test_road_bridges_the_river(flat):
    s = edit(blank(flat, {"11/5": "0608"}), rivers=[("0608", "0708")], roads=[("0608", "0708")])
    m = legal_moves(s, "11/5")
    assert m["0708"].cost == 1
    assert m["0808"].cost == 3


# ------------------------------------------------------------ occupancy
def test_friendly_pass_through_enemy_blocks(flat):
    s = blank(flat, {"10/5": "0303", "11/5": "0304"})
    m = legal_moves(s, "10/5")
    assert "0304" not in m                       # can't end stacked
    assert m["0305"].path == ["0303", "0304", "0305"]
    s.place("11/5", "0310")
    s.place("1126/559", "0305")                  # enemy two hexes away
    m = legal_moves(s, "10/5")
    assert "0305" not in m                       # never into an enemy hex
    assert m["0304"].cost == 2                   # its ZOC hex: enter and stop
    assert all("0304" not in r.path[1:-1] for r in m.values())


def test_one_move_per_unit_per_phase(fig4):
    move(fig4, "2/5", "0307")
    with pytest.raises(IllegalAction):
        move(fig4, "2/5", "0308")
    assert legal_moves(fig4, "2/5") == {}


def test_explicit_path_validation_and_control(flat):
    s = blank(flat, {"CCB/7": "US_S", "CCR/7": "US_S", "Fhnjkr/462": "0509"})
    alt = ["US_S", "0110", "0210", "0311", "0410", "0510"]
    r = move(s, "CCB/7", "0510", path=alt)          # 5 clear hexes, no roads: 10 MF
    assert r.cost == 10
    assert all(s.control[h] == "US" for h in alt[1:])
    with pytest.raises(IllegalAction):              # repeats a hex: not a real step
        move(s, "CCR/7", "0409", path=["US_S", "0110", "0209", "0309", "0409", "0409"])
    with pytest.raises(IllegalAction):              # 12 MF: over budget
        move(s, "CCR/7", "0411", path=["US_S", "0111", "0211", "0210", "0310", "0311", "0411"])


def test_control_is_last_unit_through(flat):
    s = blank(flat, {"2/5": "0303", "1126/559": "0403"}, faction="US")
    s.place("1126/559", "0503")                      # keep it out of the way while the US moves
    move(s, "2/5", "0305", path=["0303", "0304", "0305"])
    assert s.control["0304"] == s.control["0305"] == "US"   # 0304 passed through, not stopped in
    s.set_phase(1, "DE", "move")
    s.place("1126/559", "0403")
    s.moved.discard("1126/559")
    move(s, "1126/559", "0304", path=["0403", "0304"])     # enters US ZOC and stops
    assert s.control["0304"] == "DE"                 # the last unit through wins
    assert s.control["0305"] == "US" and s.control["0303"] == "US"


# ---------------------------------------------------------------- Fig. 5
def test_fig5_leaving_the_map(dom):
    s = blank(dom, {"357/90": "0904", "11/5": "0905"})
    assert legal_moves(s, "11/5")["E"].cost == 1     # road runs off-map
    # Fig. 5's direct exit from 0904 costs the woods hex it leaves from...
    from hexwar.movement import _Search
    unit = s.units["357/90"]
    assert _Search(s, unit, dom.modes["foot"]).validate(["0904", "E"]).cost == 4
    # ...but passing through friendly 0905 and exiting by road is cheaper.
    via = s.masks.cost("foot", "0904", "0905").value + 1
    assert via < 4
    assert legal_moves(s, "357/90")["E"].path == ["0904", "0905", "E"]
    assert legal_moves(s, "357/90")["E"].cost == via
    move(s, "11/5", "E")
    assert s.units["11/5"].status == "exited"
    assert s.exits[0].sink == "E" and s.exits[0].turn == 1


# ---------------------------------------------------------------- Fig. 6
def test_fig6_reinforcement_entry(dom):
    s = blank(dom, {"358/90": "0601", "106/2": "DE_N"}, turn=2, faction="DE")
    m = legal_moves(s, "106/2")
    assert "0601" not in m
    assert m["0701"].cost == 2 and m["0501"].cost == 3        # both adjacent to 0601: stop
    assert m["0401"].cost == 1 and m["0801"].cost == 1 and m["0901"].cost == 2
    # continues after the road entry: 1 MF for 0401 + the map's terrain cost of 0402
    assert m["0402"].cost == 1 + dom.terrain[s.board.nodes["0402"].terrain].move_cost
    for r in m.values():
        assert "0701" not in r.path[1:-1] and "0501" not in r.path[1:-1]


def test_reinforcement_waits_for_its_turn(dom):
    s = blank(dom, {"106/2": "DE_N"}, turn=1, faction="DE")
    assert legal_moves(s, "106/2") == {}
    ok, why = can_move(s, "106/2")
    assert not ok and "turn 2" in why


def test_reinforcement_blocked_entries_fall_back_to_nearest(dom):
    blockers = dict(zip(["357/90", "358/90", "2/5", "10/5", "11/5", "CCA/7"],
                        ["0401", "0501", "0601", "0701", "0801", "0901"]))
    s = blank(dom, {**blockers, "106/2": "DE_N"}, turn=2, faction="DE")
    m = legal_moves(s, "106/2")
    entries = list(blockers.values())
    assert m and not set(m) & set(entries)
    first_hexes = {r.path[1] for r in m.values()}
    assert all(min(s.board.hops(e, h) for e in entries) == 1 for h in first_hexes)


# ---------------------------------------------------------------- airborne
def test_airborne_only_with_option(dom):
    assert GameState.new_game(dom).units["502/101"].status == "unused"
    s = GameState.new_game(dom, options=["us_airborne"])
    assert s.units["502/101"].loc == "US_AIR"
    assert legal_moves(s, "502/101") == {}                    # no foot entry from US_AIR
    drops = legal_moves(s, "502/101", "airdrop")
    hex_in_zoc, _ = drop_target(s)
    assert hex_in_zoc in drops                                 # clear, in German ZOC: allowed
    assert "0509" not in drops                                 # occupied
    not_clear = [h for h in s.board.hex_ids() if s.board.nodes[h].terrain != "clear"]
    assert not_clear and not set(not_clear) & set(drops)       # only clear hexes


def test_airborne_drop_stops_and_can_attack(dom):
    s = GameState.new_game(dom, options=["us_airborne"])
    hex_in_zoc, foe = drop_target(s)
    move(s, "502/101", hex_in_zoc, "airdrop")
    assert s.units["502/101"].loc == hex_in_zoc
    assert legal_moves(s, "502/101") == {}
    end_phase(s)
    from hexwar import odds
    assert odds(s, ["502/101"], foe).raw_diff == 3 - s.units[foe].cf
