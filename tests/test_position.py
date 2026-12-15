"""Position strings: exact round trips at every action boundary, resume, records."""
import random

import pytest

from hexwar import Match, notation as nt
from hexwar.position import PositionError

FIG = ["2/5-0307", "10/5-0407", "CCR/7-0110-0209-0309-0408", "11/5-0409", "CCB/7-0510", ".",
       "CCB/7+CCR/7+11/5>0509;10/5>0507", "!0507#2", "!0509#1"]


def test_initial_position_text(dom):
    pos = Match(dom).position()
    assert pos.startswith("drive_on_metz 1 US move u:357/90@US_N,358/90@US_N,2/5@US_C,")
    assert "502/101=unused" in pos and "106/2@DE_N" in pos
    assert "c:DE=0403,0502,0505,0507,0509,0609,0611,0709,0807,0808" in pos
    assert pos.endswith("x:- s:- m:- o:- d:- f:-")


def test_pending_decision_is_captured_and_resumes(figmap):
    m = Match(figmap, trusted_rolls=True)
    for tok in FIG:
        m.submit(tok)
    pos = m.position()
    assert " p:def=Fhnjkr/462,roll=1,code=D2," in pos
    assert "d:CCB/7+CCR/7+11/5>Fhnjkr/462@0509!,10/5>1010/462@0507!" in pos
    m2 = Match.from_position(figmap, pos, trusted_rolls=True)
    assert m2.position() == pos
    assert m2.awaiting() == m.awaiting()
    for x in (m, m2):
        x.submit("=11/5-0509-0608")
    assert m.position() == m2.position()


def test_record_from_a_position_replays(figmap):
    m = Match(figmap, trusted_rolls=True)
    for tok in FIG:
        m.submit(tok)
    resumed = Match.from_position(figmap, m.position(), trusted_rolls=True)
    for tok in ["=11/5-0509-0608", ".", "29/3-0610"]:
        resumed.submit(tok)
    rec = resumed.to_record()
    assert '[Position "drive_on_metz 1 US combat' in rec
    assert Match.from_record(rec, figmap).position() == resumed.position()


def _tokens_of(actions):
    return sorted(nt.format(a) for a in actions)


@pytest.mark.parametrize("seed", [11, 12, 13, 14])
def test_round_trip_at_every_step_of_random_games(dom, seed):
    rng = random.Random(seed)
    m = Match(dom, seed=seed, options=["division_command", "tactical_withdrawal", "us_airborne"])
    pendings = 0
    while not m.state.over:
        pos = m.position()
        twin = Match.from_position(dom, pos, trusted_rolls=True)
        assert twin.position() == pos
        assert _tokens_of(twin.legal_actions()) == _tokens_of(m.legal_actions())
        pendings += m.pending is not None
        acts = m.legal_actions()
        non_end = [a for a in acts if not isinstance(a, nt.End)]
        a = rng.choice(non_end) if non_end and rng.random() < 0.85 else rng.choice(acts)
        m.submit(a)
        played = m.record[-1][3] if not m.record[-1][3].startswith("(") else None
        # replay the same action (with the recorded roll) on the twin
        last_main = next(r[3] for r in reversed(m.record) if not r[3].startswith("("))
        twin.submit(last_main if isinstance(a, nt.Resolve) else a)
        assert twin.position() == m.position(), (played, pos)
    assert pendings > 0


@pytest.mark.parametrize("bad", [
    "other_pack 1 US move u:-",
    "drive_on_metz 1 US move",
    "drive_on_metz 1 US fly u:-",
    "drive_on_metz 1 US move q:1",
    "drive_on_metz 1 US move u:357/90@US_N",                     # units missing
    "drive_on_metz 1 US move u:357/90@nowhere",
])
def test_bad_positions_are_rejected(dom, bad):
    with pytest.raises(PositionError):
        Match.from_position(dom, bad)
