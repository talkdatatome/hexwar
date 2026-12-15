"""Victory points (§10) as data-driven triggers."""
from conftest import blank, variant
from hexwar import GameState, end_phase, legal_moves, move, score, victory
from hexwar.state import ExitRecord


def _east_of_moselle(s, min_col=7):
    for h in s.board.hex_ids():
        if s.board.nodes[h].attrs["col"] >= min_col:
            s.board.add_node_tags(h, {"east_of_moselle"})
    s.recompute()


def _run_turns(s, n):
    for _ in range(n * len(s.content.sequence)):
        end_phase(s)


def test_streak_needs_three_full_turns(dom):
    s = blank(dom, {"CCA/7": "0705"})
    _east_of_moselle(s)
    _run_turns(s, 2)
    assert score(s)["US"] == 0
    _run_turns(s, 1)
    assert score(s)["US"] == 5


def test_streak_latches_even_if_unit_later_removed(dom):
    s = blank(dom, {"CCA/7": "0705"})
    _east_of_moselle(s)
    _run_turns(s, 3)
    s.eliminate("CCA/7")
    _run_turns(s, 1)
    assert score(s)["US"] == 5


def test_streak_resets_if_broken(dom):
    s = blank(dom, {"CCA/7": "0705"})
    _east_of_moselle(s)
    _run_turns(s, 2)
    s.place("CCA/7", "0305")
    _run_turns(s, 1)
    s.place("CCA/7", "0705")
    _run_turns(s, 2)
    assert score(s)["US"] == 0
    _run_turns(s, 1)
    assert score(s)["US"] == 5


def test_exit_points(dom):
    s = blank(dom, {"11/5": "0905"})
    move(s, "11/5", "E")
    assert score(s)["US"] == 5

    s = blank(dom, {"8/3": "0611", "1126/559": "0311", "1125/559": "0102"}, turn=3, faction="DE")
    move(s, "8/3", "S")              # panzer-grenadier on turn 3: 8 - 3
    move(s, "1126/559", "S")         # infantry: no points for the south edge
    move(s, "1125/559", "W")         # any unit off the west edge: 10
    assert score(s)["DE"] == 5 + 10


def test_objective_control(dom):
    s = blank(dom)
    s.control.update({"0701": "US", "0807": "US"})
    assert score(s)["US"] == 10 + 20


def test_vp_values_are_data(dom_raw):
    rule = next(r for r in dom_raw["scoring"] if r.get("objective") == "Thionville")
    content = variant(dom_raw, lambda raw: rule.update(points=5))
    s = blank(content)
    s.control["0701"] = "US"
    assert score(s)["US"] == 5


def test_victory_levels(dom):
    def outcome(us_hexes=(), de_exit_turn=None, us_exits=0):
        s = blank(dom)
        for h in us_hexes:
            s.control[h] = "US"
        if de_exit_turn:
            s.exits.append(ExitRecord("8/3", "DE", "S", de_exit_turn))
        for _ in range(us_exits):
            s.exits.append(ExitRecord("11/5", "US", "E", 1))
        v = victory(s)
        return v.winner, v.margin, v.label

    assert outcome(["0807"]) == ("US", 20, "Decisive")
    assert outcome(["0701"]) == ("US", 10, "Substantial")
    assert outcome(["0701"], de_exit_turn=7) == ("US", 9, "Marginal")
    assert outcome(us_exits=1, de_exit_turn=7) == ("US", 4, "Insignificant")
    assert outcome(de_exit_turn=3, us_exits=1) == (None, 0, "Draw")


def test_full_game_runs_to_completion(dom):
    s = GameState.new_game(dom)
    assert legal_moves(s, "CCA/7")
    _run_turns(s, 7)
    assert s.over and s.turn == 7
    assert victory(s).label in {"Draw", "Insignificant", "Marginal", "Substantial", "Decisive"}
