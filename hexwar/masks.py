"""Static per-mode movement masks.

Cost-rule predicates may only use static terms (edge tags, node tags,
node kind), so every (mode, u -> v) step cost can be resolved once.
Dynamic constraints (occupancy, ZOC, MF budget, first-step rules) are
applied on top at search time.

If the board changes, every query raises StaleBoardError until
``recompute()`` is called.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .graph import StaleBoardError
from .predicates import step_ctx


@dataclass(frozen=True)
class StepCost:
    kind: str  # "fixed" | "all_remaining" | "impassable"
    value: int = 0
    first_step_only: bool = False

    @property
    def passable(self) -> bool:
        return self.kind != "impassable"


IMPASSABLE = StepCost("impassable")


class StaticMasks:
    def __init__(self, board, content):
        self.board = board
        self.content = content
        self.version = -1
        self.recompute()

    def recompute(self):
        self.board.recompute()
        self._cost: dict[str, dict[tuple[str, str], StepCost]] = {}
        self._out: dict[str, dict[str, list[tuple[str, StepCost]]]] = {}
        for mode in self.content.modes.values():
            if mode.kind != "path":
                continue
            table: dict[tuple[str, str], StepCost] = {}
            for layer in mode.layers:
                for u, v in self.board.layer_steps(layer):
                    if (u, v) not in table:
                        table[(u, v)] = self._resolve(mode, u, v)
            out = defaultdict(list)
            for (u, v), sc in table.items():
                if sc.passable:
                    out[u].append((v, sc))
            for lst in out.values():
                lst.sort(key=lambda t: t[0])
            self._cost[mode.name] = table
            self._out[mode.name] = dict(out)
        self.version = self.board.version

    def _resolve(self, mode, u, v) -> StepCost:
        ctx = step_ctx(self.board, u, v)
        for rule in mode.cost_rules:
            if not rule.when(ctx):
                continue
            if rule.kind == "fixed":
                return StepCost("fixed", rule.value)
            if rule.kind in ("target_terrain", "source_terrain"):
                node = self.board.nodes[v if rule.kind == "target_terrain" else u]
                t = self.content.terrain.get(node.terrain)
                if t is None or t.move_cost is None:
                    return IMPASSABLE
                return StepCost("fixed", t.move_cost)
            if rule.kind == "all_remaining":
                return StepCost("all_remaining", first_step_only=rule.first_step_only)
            return IMPASSABLE
        return IMPASSABLE

    def check(self):
        if self.version != self.board.version:
            raise StaleBoardError("board changed since masks were built; call recompute()")

    def out_steps(self, mode: str, u: str) -> list[tuple[str, StepCost]]:
        self.check()
        return self._out[mode].get(u, [])

    def cost(self, mode: str, u: str, v: str) -> StepCost:
        self.check()
        return self._cost[mode].get((u, v), IMPASSABLE)

    def passable_steps(self, mode: str) -> set[tuple[str, str]]:
        """The static mask itself: every step this mode can ever take."""
        self.check()
        return {k for k, sc in self._cost[mode].items() if sc.passable}
