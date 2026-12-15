"""Movement: constrained least-cost search over a mode's static mask."""
from __future__ import annotations

import heapq
from dataclasses import dataclass

from .masks import StepCost
from .predicates import step_ctx
from .relations import zoc_nodes
from .state import ExitRecord, IllegalAction

INF = float("inf")


@dataclass
class Route:
    dest: str
    cost: float
    path: list[str]  # includes the start node
    mode: str


# ------------------------------------------------------------ permission
def _mode_for(state, unit, mode_name):
    ut = state.utype(unit)
    if mode_name is None:
        mode_name = ut.modes[0]
    if mode_name not in ut.modes:
        raise IllegalAction(f"{unit.id} cannot use movement mode {mode_name!r}")
    return state.content.modes[mode_name]


def check_can_move(state, unit, mode):
    if state.over:
        raise IllegalAction("game is over")
    if state.phase != "move":
        raise IllegalAction("not a movement phase")
    if unit.faction != state.faction:
        raise IllegalAction(f"{unit.id} does not belong to the active faction")
    if unit.id in state.moved:
        raise IllegalAction(f"{unit.id} has already moved this phase")
    if unit.status not in ("map", "box"):
        raise IllegalAction(f"{unit.id} is not in play ({unit.status})")
    if unit.status == "box" and state.turn < unit.available_turn:
        raise IllegalAction(f"{unit.id} arrives on turn {unit.available_turn}")
    if mode.option and mode.option not in state.options:
        raise IllegalAction(f"optional rule {mode.option!r} is not in use")
    if mode.capacity_per_turn is not None and \
            state.mode_uses[(unit.faction, mode.name)] >= mode.capacity_per_turn:
        raise IllegalAction(f"{mode.name} capacity used up this turn")
    if mode.kind == "drop":
        if unit.status != "box" or (mode.from_sources and unit.loc not in mode.from_sources):
            raise IllegalAction(f"{unit.id} can only use {mode.name} from {mode.from_sources}")
    elif state.board.nodes[unit.loc].kind == "source" and not any(
            True for _ in state.masks.out_steps(mode.name, unit.loc)):
        raise IllegalAction(f"{unit.loc} has no entry edges for mode {mode.name}")
    ezoc = zoc_nodes(state, state.enemy_of(unit.faction))
    for req in mode.requires:
        name, *args = req
        if name == "not_engaged":
            if unit.status == "map" and unit.loc in ezoc:
                raise IllegalAction(f"{unit.id} is engaged")
        elif name == "start_on_layer":
            if not state.board.has_layer_from(unit.loc, args[0]):
                raise IllegalAction(f"{unit.id} is not on a {args[0]} edge")
        else:
            raise IllegalAction(f"unknown mode requirement {name!r}")


def can_move(state, uid, mode_name=None) -> tuple[bool, str]:
    unit = state.units[uid]
    try:
        check_can_move(state, unit, _mode_for(state, unit, mode_name))
    except IllegalAction as e:
        return False, str(e)
    return True, ""


# ---------------------------------------------------------------- search
class _Search:
    """Shared step logic so route search and explicit-path validation agree."""

    def __init__(self, state, unit, mode):
        self.state, self.unit, self.mode = state, unit, mode
        self.board = state.board
        self.enemy = state.enemy_of(unit.faction)
        self.ezoc = zoc_nodes(state, self.enemy)
        self.start = unit.loc
        self.budget = unit.mf if mode.budget == "mf" else INF
        start_node = self.board.nodes[self.start]
        self.engaged = start_node.kind == "hex" and self.start in self.ezoc
        self.withdrawal = self._withdrawal_rule() if self.engaged else None
        self.fallback = self._fallback_entries() if start_node.kind == "source" else None

    def _withdrawal_rule(self):
        for exc in self.state.content.zoc.exceptions:
            if exc.option and exc.option not in self.state.options:
                continue
            if exc.who(self.state.unit_ctx(self.unit)):
                return exc
        return None

    def _fallback_entries(self):
        """All entry hexes enemy-held: enter at the closest legal hex instead."""
        entries = self.state.masks.out_steps(self.mode.name, self.start)
        if not entries or any(self.state.faction_at(v) != self.enemy for v, _ in entries):
            return None
        targets = [v for v, _ in entries]
        best, cands = None, []
        for h in self.board.hex_ids():
            if self.state.occupants.get(h):
                continue
            t = self.state.content.terrain[self.board.nodes[h].terrain]
            if t.move_cost is None:
                continue
            d = min(self.board.hops(e, h) for e in targets)
            if best is None or d < best:
                best, cands = d, [(h, StepCost("fixed", t.move_cost))]
            elif d == best:
                cands.append((h, StepCost("fixed", t.move_cost)))
        return cands

    def steps_from(self, x):
        if x == self.start and self.fallback is not None:
            return self.fallback
        return self.state.masks.out_steps(self.mode.name, x)

    def expandable(self, x) -> bool:
        if x == self.start:
            return not self.engaged or self.withdrawal is not None
        if self.board.nodes[x].kind == "sink":
            return False
        return not (x in self.ezoc and self.mode.zoc_enter == "stop")

    def try_step(self, x, y, sc: StepCost, spent: float) -> float | None:
        """Return total MF spent after stepping x->y, or None if illegal."""
        kind = self.board.nodes[y].kind
        if kind == "source":
            return None
        if self.state.faction_at(y) == self.enemy:
            return None
        if y in self.ezoc and self.mode.zoc_enter == "forbidden":
            return None
        first = x == self.start
        extra = 0
        if first and self.engaged:
            if self.withdrawal is None or not self._withdrawal_ok(x, y):
                return None
            extra = self.withdrawal.extra_cost
        if sc.kind == "fixed":
            total = spent + sc.value + extra
        elif sc.kind == "all_remaining":
            if (sc.first_step_only and not first) or self.budget == INF or spent > 0:
                return None
            total = self.budget + extra
        else:
            return None
        return total if total <= self.budget else None

    def _withdrawal_ok(self, x, y) -> bool:
        if self.board.nodes[y].kind != "hex":
            return False
        for con in self.withdrawal.constraints:
            name, *args = con
            if name == "not_into_zoc" and y in self.ezoc:
                return False
            if name == "not_toward_enemy_edge":
                attr, sign = self.state.content.factions[self.unit.faction].advance_axis
                if sign * self.board.nodes[y].attrs[attr] > sign * self.board.nodes[x].attrs[attr]:
                    return False
            if name == "not_across" and args[0] in self.board.step_tags(x, y):
                return False
        return True

    def is_destination(self, y) -> bool:
        kind = self.board.nodes[y].kind
        if kind == "sink":
            return True
        if kind != "hex":
            return False
        return len(self.state.occupants.get(y, [])) < self.state.content.stacking_limit

    def run(self) -> dict[str, Route]:
        best = {self.start: 0}
        prev: dict[str, str | None] = {self.start: None}
        heap = [(0, 0, self.start)]
        tick = 0
        while heap:
            c, _, x = heapq.heappop(heap)
            if c > best[x] or not self.expandable(x):
                continue
            for y, sc in self.steps_from(x):
                nc = self.try_step(x, y, sc, c)
                if nc is not None and nc < best.get(y, INF):
                    best[y], prev[y] = nc, x
                    tick += 1
                    heapq.heappush(heap, (nc, tick, y))
        routes = {}
        for y, cost in best.items():
            if y == self.start or not self.is_destination(y):
                continue
            path, n = [], y
            while n is not None:
                path.append(n)
                n = prev[n]
            routes[y] = Route(y, cost, path[::-1], self.mode.name)
        return routes

    def validate(self, path: list[str]) -> Route:
        if not path or path[0] != self.start:
            raise IllegalAction("path must start at the unit's location")
        spent: float = 0
        for i, (x, y) in enumerate(zip(path, path[1:])):
            if not self.expandable(x):
                raise IllegalAction(f"cannot continue moving from {x}")
            sc = dict(self.steps_from(x)).get(y)
            if sc is None:
                raise IllegalAction(f"no {self.mode.name} step {x}->{y}")
            nc = self.try_step(x, y, sc, spent)
            if nc is None:
                raise IllegalAction(f"illegal step {x}->{y}")
            spent = nc
        if len(path) < 2 or not self.is_destination(path[-1]):
            raise IllegalAction(f"{path[-1]} is not a legal destination")
        return Route(path[-1], spent, list(path), self.mode.name)


def _drop_targets(state, unit, mode) -> dict[str, Route]:
    board = state.board
    ezoc = zoc_nodes(state, state.enemy_of(unit.faction))
    routes = {}
    for h in board.hex_ids():
        if state.occupants.get(h):
            continue
        if mode.zoc_enter == "forbidden" and h in ezoc:
            continue
        if mode.drop_target(step_ctx(board, unit.loc, h)):
            routes[h] = Route(h, 0, [unit.loc, h], mode.name)
    return routes


# ------------------------------------------------------------------ API
def legal_moves(state, uid: str, mode_name: str | None = None) -> dict[str, Route]:
    """All legal destinations for a unit (empty if it may not move)."""
    unit = state.units[uid]
    mode = _mode_for(state, unit, mode_name)
    try:
        check_can_move(state, unit, mode)
    except IllegalAction:
        return {}
    state.masks.check()
    if mode.kind == "drop":
        return _drop_targets(state, unit, mode)
    return _Search(state, unit, mode).run()


def move(state, uid: str, dest: str, mode_name: str | None = None,
         path: list[str] | None = None) -> Route:
    """Move a unit. Uses the cheapest route unless an explicit path is given
    (paths matter: every hex passed through changes control)."""
    unit = state.units[uid]
    mode = _mode_for(state, unit, mode_name)
    check_can_move(state, unit, mode)
    state.masks.check()
    if mode.kind == "drop":
        routes = _drop_targets(state, unit, mode)
        if dest not in routes:
            raise IllegalAction(f"{dest} is not a legal drop hex")
        route = routes[dest]
    elif path is not None:
        route = _Search(state, unit, mode).validate(path)
        if route.dest != dest:
            raise IllegalAction("path does not end at dest")
    else:
        routes = _Search(state, unit, mode).run()
        if dest not in routes:
            raise IllegalAction(f"{dest} is not reachable by {uid}")
        route = routes[dest]
    apply_path(state, uid, route.path)
    state.moved.add(uid)
    state.mode_uses[(unit.faction, mode.name)] += 1
    return route


def apply_path(state, uid: str, path: list[str]):
    """Move a unit along a path, updating control of every hex entered."""
    unit = state.units[uid]
    for n in path[1:]:
        if state.board.nodes[n].kind == "hex":
            state.control[n] = unit.faction
    dest = path[-1]
    if state.board.nodes[dest].kind == "sink":
        state.remove(uid, "exited")
        state.exits.append(ExitRecord(uid, unit.faction, dest, state.turn))
    else:
        state.place(uid, dest)
