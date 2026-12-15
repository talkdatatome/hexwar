"""Victory points as data-driven triggers."""
from __future__ import annotations

from dataclasses import dataclass


def eval_points(expr, turn: int) -> int:
    """int | "turn" | [op, a, b] with op in add/sub/mul/max/min."""
    if isinstance(expr, int):
        return expr
    if expr == "turn":
        return turn
    op, a, b = expr
    a, b = eval_points(a, turn), eval_points(b, turn)
    return {"add": a + b, "sub": a - b, "mul": a * b, "max": max(a, b), "min": min(a, b)}[op]


def end_of_turn(state):
    """Update streak counters. Called once after every full turn."""
    for i, rule in enumerate(state.content.scoring):
        if rule.kind != "streak":
            continue
        for u in state.units.values():
            if u.faction != rule.faction:
                continue
            key = (i, u.id)
            if key in state.latched:
                continue
            here = (u.status == "map" and state.board.nodes[u.loc].has(rule.region)
                    and rule.who(state.unit_ctx(u)))
            state.streaks[key] = state.streaks.get(key, 0) + 1 if here else 0
            if state.streaks[key] >= rule.turns:
                state.latched.add(key)


def score(state) -> dict[str, int]:
    totals = {f: 0 for f in state.content.factions}
    for i, rule in enumerate(state.content.scoring):
        if rule.kind == "streak":
            n = sum(1 for (j, _) in state.latched if j == i)
            totals[rule.faction] += n * eval_points(rule.points, state.turn)
        elif rule.kind == "exit":
            for ex in state.exits:
                u = state.units[ex.unit_id]
                if ex.faction == rule.faction and ex.sink in rule.sinks and rule.who(state.unit_ctx(u)):
                    totals[rule.faction] += eval_points(rule.points, ex.turn)
        elif rule.kind == "control_at_end":
            hex_id = state.board.objectives[rule.objective]
            if state.control.get(hex_id) == rule.faction:
                totals[rule.faction] += eval_points(rule.points, state.turn)
        else:
            raise ValueError(f"unknown scoring kind {rule.kind!r}")
    return totals


@dataclass
class Victory:
    scores: dict[str, int]
    winner: str | None
    margin: int
    label: str


def victory(state) -> Victory:
    s = score(state)
    ranked = sorted(s.items(), key=lambda kv: kv[1], reverse=True)
    margin = ranked[0][1] - ranked[1][1]
    if margin == 0:
        return Victory(s, None, 0, state.content.draw_label)
    label = next(lbl for lo, lbl in state.content.victory_levels if margin >= lo)
    return Victory(s, ranked[0][0], margin, label)
