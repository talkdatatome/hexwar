"""A small, closed predicate DSL used by content packs.

Specs are JSON lists: ``["and", ["edge_has", "road"], ["target_has", "water"]]``
or a bare string for nullary ops (``"always"``). Each place a predicate is
used declares which operators it allows, so a cost rule cannot reference
dynamic state (that is what lets movement costs be precomputed into static
masks), and a typo fails at load time rather than mid-game.
"""
from __future__ import annotations

from collections import Counter
from types import SimpleNamespace
from typing import Any, Callable

Pred = Callable[[SimpleNamespace], bool]


class PredicateError(ValueError):
    pass


def _node(c, nid):
    return c.board.nodes[nid]


_OPS: dict[str, tuple[int, Callable[..., bool]]] = {
    "always": (0, lambda c: True),
    "never": (0, lambda c: False),
    # step context: board, u, v, step_tags
    "edge_has": (1, lambda c, t: t in c.step_tags),
    "target_has": (1, lambda c, t: _node(c, c.v).has(t)),
    "source_has": (1, lambda c, t: _node(c, c.u).has(t)),
    "target_kind": (1, lambda c, k: _node(c, c.v).kind == k),
    "source_kind": (1, lambda c, k: _node(c, c.u).kind == k),
    # unit context: unit, unit_tags
    "unit_type": (1, lambda c, t: c.unit.type == t),
    "unit_tag": (1, lambda c, t: t in c.unit_tags),
    "faction": (1, lambda c, f: c.unit.faction == f),
    # combat context: board, attackers, defender, options
    "defender_has": (1, lambda c, t: _node(c, c.defender.loc).has(t)),
    "all_attackers_across": (
        1,
        lambda c, t: bool(c.attackers)
        and all(t in c.board.step_tags(a.loc, c.defender.loc) for a in c.attackers),
    ),
    "same_parent_at_least": (
        1,
        lambda c, n: bool(c.attackers) and max(Counter(a.parent for a in c.attackers).values()) >= n,
    ),
    "option": (1, lambda c, o: o in c.options),
}

_LOGIC = {"and", "or", "not"}
STEP_OPS = frozenset({"always", "never", "edge_has", "target_has", "source_has", "target_kind",
                      "source_kind"} | _LOGIC)
UNIT_OPS = frozenset({"always", "never", "unit_type", "unit_tag", "faction"} | _LOGIC)
COMBAT_OPS = frozenset({"always", "never", "defender_has", "all_attackers_across",
                        "same_parent_at_least", "option"} | _LOGIC)


def compile_pred(spec: Any, allowed: frozenset[str]) -> Pred:
    if spec is None:
        return lambda c: True
    if isinstance(spec, str):
        spec = [spec]
    if not isinstance(spec, (list, tuple)) or not spec:
        raise PredicateError(f"bad predicate spec {spec!r}")
    op, *args = spec
    if op not in allowed:
        raise PredicateError(f"operator {op!r} is not allowed here; allowed: {sorted(allowed)}")
    if op in ("and", "or"):
        subs = [compile_pred(a, allowed) for a in args]
        if op == "and":
            return lambda c: all(s(c) for s in subs)
        return lambda c: any(s(c) for s in subs)
    if op == "not":
        if len(args) != 1:
            raise PredicateError("'not' takes exactly one argument")
        sub = compile_pred(args[0], allowed)
        return lambda c: not sub(c)
    arity, fn = _OPS[op]
    if len(args) != arity:
        raise PredicateError(f"{op!r} takes {arity} argument(s), got {len(args)}")
    return lambda c: fn(c, *args)


def step_ctx(board, u, v) -> SimpleNamespace:
    return SimpleNamespace(board=board, u=u, v=v, step_tags=board.step_tags(u, v))
