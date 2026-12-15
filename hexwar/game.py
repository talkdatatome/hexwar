"""Phase sequencing and end-of-phase housekeeping."""
from __future__ import annotations

from . import scoring
from .combat import default_chooser


def enforce_stacking(state, chooser=default_chooser) -> list[str]:
    """Eliminate units over the stacking limit (owner chooses which)."""
    limit = state.content.stacking_limit
    removed = []
    for node, ids in list(state.occupants.items()):
        if len(ids) > limit:
            doomed = chooser("stacking", node, list(ids))
            if len(ids) - len(doomed) > limit:
                raise ValueError("stacking chooser must remove enough units")
            for uid in doomed:
                state.eliminate(uid)
                removed.append(uid)
    return removed


def end_phase(state, chooser=default_chooser):
    enforce_stacking(state, chooser)
    if state.phase == "move":
        state.moved.clear()
    else:
        state.attacked.clear()
        state.defended.clear()
    state.step += 1
    if state.step == len(state.content.sequence):
        scoring.end_of_turn(state)
        state.step = 0
        state.mode_uses.clear()
        if state.turn >= state.content.turns:
            state.over = True
        else:
            state.turn += 1
