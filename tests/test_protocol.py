"""Turn protocol: compact notation, JSON actions, Match sessions, records."""
import json
import random

import pytest

from hexwar import IllegalAction, Match, ReplayMismatch, notation as nt

TOKENS = [
    "10/5-0407",
    "CCB/7-0110-0210-0311-0410-0510",
    "2/5-0903@rail",
    "11/5-E",
    "CCB/7+CCR/7+11/5>0509",
    "10/5>0507^155/XX",
    "CCB/7+CCR/7>0509;10/5>0507",
    "!0509",
    "!0509#1:D2",
    "!0507#2:-",
    "<Fhnjkr/462-0608-0607",
    "=11/5-0509-0608",
    "=",
    "~10/5",
    ".",
]


@pytest.mark.parametrize("token", TOKENS)
def test_compact_and_json_round_trip(token):
    a = nt.parse(token)
    assert nt.format(a) == token
    d = nt.to_json(a)
    assert nt.from_json(json.loads(json.dumps(d))) == a


@pytest.mark.parametrize("bad", ["10/5", "10/5--0407", ">0509", "!", "<10/5", "10 5-0407", "x"])
def test_bad_tokens_are_rejected(bad):
    with pytest.raises(nt.NotationError):
        nt.parse(bad)


def test_json_attack_shorthand():
    a = nt.from_json({"type": "attack", "attackers": ["10/5"], "target": "0507"})
    assert nt.format(a) == "10/5>0507"


# ------------------------------------------------------------ the Fig. 4-9 turn
FIG4_MOVES = ["2/5-0307", "10/5-0407", "CCR/7-0110-0209-0309-0408", "11/5-0409", "CCB/7-0510"]


@pytest.fixture
def fig_turn(figmap):
    m = Match(figmap, trusted_rolls=True)
    for tok in FIG4_MOVES:
        m.submit(tok)
    m.submit(".")
    return m


def test_fig4_to_fig9_turn_via_notation_and_json(fig_turn):
    m = fig_turn
    r = m.submit({"type": "declare", "combats": [
        {"attackers": ["CCB/7", "CCR/7", "11/5"], "target": "0509"},
        {"attackers": ["10/5"], "target": "0507"}]})
    assert [e["column"] for e in r["events"]] == ["+4,+5", "0"]          # Fig. 7

    r = m.submit("!0507#2")
    assert r["events"][0]["result"] == "-"                               # Fig. 9, north

    r = m.submit("!0509#1")
    assert r["events"][0]["result"] == "D2"
    forced = [e for e in r["events"] if e["event"] == "retreat"]
    assert forced == [{"event": "retreat", "unit": "Fhnjkr/462", "path": ["0608", "0607"],
                       "forced": True}]                                  # only legal route
    assert r["awaiting"]["kind"] == "advance" and r["awaiting"]["faction"] == "US"
    assert "=11/5-0509-0608" in r["awaiting"]["options"]

    r = m.submit("=11/5-0509-0608")
    done = r["events"][-1]
    assert done["event"] == "combat_done" and done["advances"] == [{"unit": "11/5", "path": ["0509", "0608"]}]
    snap = m.snapshot()
    assert snap["units"]["11/5"]["loc"] == "0608" and snap["units"]["Fhnjkr/462"]["loc"] == "0607"
    assert m.submit(".")["phase"] == "move" and m.state.faction == "DE"


def test_declaration_rules(fig_turn):
    m = fig_turn
    m.submit("CCB/7+CCR/7>0509")
    with pytest.raises(IllegalAction, match="already committed"):
        m.submit("CCR/7>0609")
    with pytest.raises(IllegalAction, match="already a declared target"):
        m.submit("11/5>0509")
    with pytest.raises(IllegalAction, match="must be resolved"):
        m.submit(".")
    with pytest.raises(IllegalAction, match="no unresolved declared combat"):
        m.submit("!0507")
    m.submit("!0509#4")                    # "+2,+3" column, roll 4: no effect
    with pytest.raises(IllegalAction, match="declarations are closed"):
        m.submit("10/5>0507")


def test_server_rolls_unless_trusted(figmap):
    m = Match(figmap, seed=1)
    for tok in FIG4_MOVES + ["."]:
        m.submit(tok)
    m.submit("10/5>0507")
    with pytest.raises(IllegalAction, match="rolled by the server"):
        m.submit("!0507#1")
    r = m.submit("!0507")
    assert 1 <= r["events"][0]["roll"] <= 6


def test_pending_decision_blocks_other_actions(fig_turn):
    m = fig_turn
    m.submit("CCB/7+CCR/7+11/5>0509")
    m.submit("!0509#1")
    with pytest.raises(IllegalAction, match="waiting for a decision"):
        m.submit(".")
    with pytest.raises(IllegalAction, match="not one of"):
        m.submit("=10/5-0509")
    r = m.submit("=")                       # decline
    assert r["events"][-1]["advances"] == [] and r["awaiting"] is None


def test_exact_route_by_prefixing_start_hex(dom):
    m = Match(dom)
    m.submit("2/5-0106")
    r = m.submit("10/5-0108")
    assert r["events"][0]["path"] == ["US_S", "0108"]
    m.state.moved.clear()
    r = m.submit("10/5-0108-0207")           # starts at its own hex: exact one-step route
    assert r["played"] == "10/5-0207"


def test_airdrop_in_notation(dom):
    from conftest import drop_target
    m = Match(dom, options=["us_airborne"])
    h, _ = drop_target(m.state)
    r = m.submit(f"502/101-{h}@airdrop")
    assert r["played"] == f"502/101-{h}@airdrop"
    assert m.snapshot()["units"]["502/101"]["loc"] == h


def test_submit_json_batch_and_errors(dom):
    m = Match(dom)
    out = json.loads(m.submit_json(json.dumps([{"type": "move", "unit": "2/5", "to": "0307"},
                                               {"type": "end"}])))
    assert [o["ok"] for o in out] == [True, True] and out[-1]["phase"] == "combat"
    err = json.loads(m.submit_json('{"type": "move", "unit": "2/5", "to": "0306"}'))
    assert err["ok"] is False and "not a movement phase" in err["error"]
    err = json.loads(m.submit_json('{"type": "fly"}'))
    assert err["ok"] is False


# --------------------------------------------------- whole games, records
def _random_game(dom, seed):
    rng = random.Random(seed)
    m = Match(dom, seed=seed)
    steps = 0
    while not m.state.over:
        acts = m.legal_actions()
        assert acts, m.status()
        non_end = [a for a in acts if not isinstance(a, nt.End)]
        a = rng.choice(non_end) if non_end and rng.random() < 0.85 else rng.choice(acts)
        r = m.submit(nt.format(a) if rng.random() < 0.5 else nt.to_json(a))
        json.dumps(r)                                   # every response is JSON-ready
        steps += 1
        assert steps < 5000
    return m


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_random_legal_play_finishes_and_replays(dom, seed):
    m = _random_game(dom, seed)
    snap = m.snapshot()
    assert snap["over"] and snap["result"]["label"]
    json.dumps(snap)
    replay = Match.from_record(m.to_record(), dom)
    r2 = replay.snapshot()
    assert r2["units"] == snap["units"] and r2["control"] == snap["control"]
    assert r2["scores"] == snap["scores"]


def test_tampered_record_is_detected(figmap):
    m = Match(figmap, trusted_rolls=True)
    for tok in FIG4_MOVES + [".", "10/5>0507", "!0507#2"]:
        m.submit(tok)
    rec = m.to_record()
    assert "!0507#2:-" in rec
    with pytest.raises(ReplayMismatch):
        Match.from_record(rec.replace("!0507#2:-", "!0507#2:D1"), figmap)


def test_record_format(fig_turn):
    m = fig_turn
    m.submit("CCB/7+CCR/7+11/5>0509;10/5>0507")
    m.submit("!0507#2")
    m.submit("!0509#1")
    m.submit("=11/5-0509-0608")
    m.submit(".")
    lines = m.to_record().splitlines()
    assert lines[0] == '[Pack "The Drive on Metz"]'
    assert lines[2].startswith("1 US move | 2/5-0106-0206-0307 ")
    assert lines[3] == ("1 US combat | CCB/7+CCR/7+11/5>0509;10/5>0507 !0507#2:- !0509#1:D2 "
                        "(<Fhnjkr/462-0608-0607) =11/5-0509-0608 .")
