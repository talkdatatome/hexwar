"""Graph relations between units and nodes: ZOC, range."""
from __future__ import annotations

from .predicates import step_ctx


def zoc_nodes(state, faction: str) -> set[str]:
    """Nodes in the zone of control exerted by ``faction``'s on-map units."""
    pol = state.content.zoc
    board = state.board
    out: set[str] = set()
    for u in state.units.values():
        if u.faction != faction or u.status != "map":
            continue
        if not state.utype(u).exerts_zoc or not pol.exerted_by(state.unit_ctx(u)):
            continue
        for n in board.neighbors(u.loc):
            if pol.blocked_by is not None and pol.blocked_by(step_ctx(board, u.loc, n)):
                continue
            out.add(n)
    return out


def engaged(state, unit) -> bool:
    return unit.status == "map" and unit.loc in zoc_nodes(state, state.enemy_of(unit.faction))


def in_range(state, a: str, b: str, rng: int) -> bool:
    return 1 <= state.board.hops(a, b) <= rng
