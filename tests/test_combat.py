"""Combat, retreat, advance and stacking (§6, §9) from the rulebook figures."""
import pytest

from conftest import Picker, blank, edit
from hexwar import GameState, IllegalAction, end_phase, odds, resolve, retreat_paths


@pytest.fixture
def fig7(dom):
    """Position after the US movement in Fig. 4, as used in Figs. 7 and 9."""
    return blank(dom, {
        "1010/462": "0507", "Fhnjkr/462": "0509", "8/3": "0609", "38/17SS": "0709",
        "10/5": "0407", "CCR/7": "0408", "11/5": "0409", "CCB/7": "0510",
    }, phase="combat")


# ------------------------------------------------------------------ odds
def test_fig7_column_shifts(fig7):
    o = odds(fig7, ["10/5"], "1010/462")
    assert (o.raw_diff, o.left, o.label) == (4, 3, "0")          # woods ⇐2, fort ⇐3: max = 3
    o = odds(fig7, ["CCB/7", "CCR/7", "11/5"], "Fhnjkr/462")
    assert (o.raw_diff, o.diff, o.left, o.label) == (14, 10, 3, "+4,+5")


def test_fig8_column_shift_and_division_command(dom):
    """Rulebook Fig. 8: 502/101 in 0606 gets a 3-column left shift, so the
    "+2,+3" column drops to "<=-1" ("0" with division command). That needs
    0606 to be fortified (woods alone gives only 2)."""
    n = GameState.blank(dom).board.nodes["0606"]
    assert "fortified" in n.features, (
        f"map data: 0606 is {n.terrain} with features {sorted(n.features)}; Fig. 8 needs it fortified "
        "(a 3-column shift). Check 0606 on the printed map; if the map is right, the figure is wrong "
        "and this test should be updated.")
    units = {"37/17SS": "0706", "38/17SS": "0707", "502/101": "0606"}
    o = odds(blank(dom, units, faction="DE", phase="combat"), ["37/17SS", "38/17SS"], "502/101")
    assert (o.raw_diff, o.label) == (2, "<=-1")
    s = blank(dom, units, faction="DE", phase="combat", options=["division_command"])
    o = odds(s, ["37/17SS", "38/17SS"], "502/101")
    assert (o.right, o.label) == (1, "0")


def test_division_bonus_caps_at_one(dom):
    units = {"CCA/7": "0406", "CCB/7": "0506", "10/5": "0407", "11/5": "0508", "Utrfhr/462": "0507"}
    s = blank(dom, units, phase="combat", options=["division_command"])
    assert odds(s, list(units)[:4], "Utrfhr/462").right == 1


def test_river_shift_only_if_all_attack_across(flat):
    s = edit(blank(flat, {"1010/462": "0708", "CCB/7": "0608"}, phase="combat"), rivers=[("0608", "0708")])
    o = odds(s, ["CCB/7"], "1010/462")
    assert (o.raw_diff, o.left, o.label) == (6, 3, "+1")   # "+6,+7" shifted 3 left
    s.place("11/5", "0707")
    o = odds(s, ["CCB/7", "11/5"], "1010/462")
    assert (o.left, o.label) == (0, ">=10")


def test_differential_clamped_low(dom):
    s = blank(dom, {"Utrfhr/462": "0305", "CCA/7": "0306"}, faction="DE", phase="combat")
    o = odds(s, ["Utrfhr/462"], "CCA/7")
    assert (o.raw_diff, o.diff, o.label) == (-5, -1, "<=-1")


def test_combat_legality(fig7, dom):
    with pytest.raises(IllegalAction):
        odds(fig7, ["10/5"], "Fhnjkr/462")                       # not adjacent
    resolve(fig7, ["10/5"], "1010/462", roll=2)
    fig7.place("2/5", "0406")
    with pytest.raises(IllegalAction, match="already been attacked"):
        odds(fig7, ["2/5"], "1010/462")
    with pytest.raises(IllegalAction):
        odds(fig7, ["10/5"], "Fhnjkr/462")                      # attacker already attacked
    with pytest.raises(IllegalAction):
        odds(blank(dom, {"10/5": "0407", "1010/462": "0507"}), ["10/5"], "1010/462")  # move phase


# ---------------------------------------------------------- Fig. 9 retreat
def test_fig9_no_effect(fig7):
    r = resolve(fig7, ["10/5"], "1010/462", roll=2)
    assert r.code == "-" and fig7.units["1010/462"].loc == "0507"


def test_fig9_d2_single_retreat_route_and_pursuit(fig7):
    pick = Picker(advance=("11/5", ["0509", "0608"]))
    r = resolve(fig7, ["CCB/7", "CCR/7", "11/5"], "Fhnjkr/462", roll=1, chooser=pick)
    assert r.code == "D2"
    assert pick.seen[("retreat", "Fhnjkr/462")] == [["0608", "0607"]]   # the only legal route
    assert fig7.units["Fhnjkr/462"].loc == "0607"
    advance_opts = pick.seen[("advance", "attacker")]
    assert ("11/5", ["0509"]) in advance_opts and ("CCB/7", ["0509", "0608"]) in advance_opts
    assert fig7.units["11/5"].loc == "0608"
    assert fig7.control["0509"] == fig7.control["0608"] == "US"


def test_fig9_blocked_retreat_eliminates(fig7):
    fig7.place("1010/462", "0607")          # as if 1010 had retreated there first
    pick = Picker()
    r = resolve(fig7, ["CCB/7", "CCR/7", "11/5"], "Fhnjkr/462", roll=1, chooser=pick)
    assert r.eliminated == ["Fhnjkr/462"]
    assert fig7.units["Fhnjkr/462"].status == "eliminated"
    assert all(trail == ["0509"] for _, trail in pick.seen[("advance", "attacker")])


def test_retreat_off_map_eliminates(dom):
    s = blank(dom, {"1010/462": "0101", "CCB/7": "0201"}, phase="combat")
    r = resolve(s, ["CCB/7"], "1010/462", roll=1)
    assert r.code == "D2" and r.eliminated == ["1010/462"]


def test_retreat_never_crosses_river_even_on_a_road(flat):
    s = edit(blank(flat, {"1010/462": "0608", "CCB/7": "0508"}, phase="combat"), rivers=[("0608", "0708")])
    assert retreat_paths(s, "1010/462", 1, ["0508"]) == [["0609"], ["0709"]]
    s.board.add_edge("0608", "0708", "road")
    s.recompute()
    assert retreat_paths(s, "1010/462", 1, ["0508"]) == [["0609"], ["0709"]]
    s.board.remove_edge_tags("0608", "0708", {"river"})
    s.recompute()
    assert ["0708"] in retreat_paths(s, "1010/462", 1, ["0508"])


def test_a1_attacker_retreats_and_defender_does_not_advance(flat):
    s = blank(flat, {"Utrfhr/462": "0606", "10/5": "0506"}, phase="combat")
    edit(s, terrain={"0606": "woods"}, features={"0606": {"fortified"}})   # ⇐3: "+2,+3" -> "<=-1"
    pick = Picker(advance=("Utrfhr/462", ["0506"]))   # would be refused if ever offered
    r = resolve(s, ["10/5"], "Utrfhr/462", roll=3, chooser=pick)
    assert r.code == "A1"
    assert pick.seen[("retreat", "10/5")] == [["0405"], ["0406"], ["0505"]]
    assert s.units["10/5"].loc == "0405"
    assert ("advance", "defender") not in pick.seen     # no advance decision at all
    assert s.units["Utrfhr/462"].loc == "0606" and r.advances == []


def test_only_one_attacker_advances(dom):
    s = blank(dom, {"1010/462": "0101", "CCB/7": "0201", "CCR/7": "0102"}, phase="combat")
    pick = Picker(advance=("CCB/7", ["0101"]))
    r = resolve(s, ["CCB/7", "CCR/7"], "1010/462", roll=1, chooser=pick)
    assert r.code.startswith("D") and r.eliminated == ["1010/462"]
    opts = pick.seen[("advance", "attacker")]
    assert {u for u, _ in opts} == {"CCB/7", "CCR/7"}   # either may go...
    assert r.advances == [("CCB/7", ["0101"])]          # ...but only one does
    assert s.units["CCR/7"].loc == "0102"


def test_advance_may_cross_river(flat):
    s = edit(blank(flat, {"1010/462": "0708", "CCB/7": "0608"}, phase="combat"), rivers=[("0608", "0708")])
    r = resolve(s, ["CCB/7"], "1010/462", roll=1, chooser=Picker(advance=("CCB/7", ["0708"])))
    assert r.code == "D1" and s.units["CCB/7"].loc == "0708"


# --------------------------------------------------------------- stacking
def test_end_of_phase_stacking_eliminates_excess(dom):
    s = blank(dom, {"10/5": "0305"})
    s.place("11/5", "0305")
    end_phase(s)
    assert len(s.occupants["0305"]) == 1
    assert s.units["11/5"].status == "eliminated"


def test_attack_limits_reset_each_turn(fig7):
    resolve(fig7, ["10/5"], "1010/462", roll=2)
    for _ in range(4):
        end_phase(fig7)
    assert (fig7.turn, fig7.faction, fig7.phase) == (2, "US", "combat")
    assert odds(fig7, ["10/5"], "1010/462").label == "0"
