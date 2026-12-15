"""Combat: eligibility -> strength -> differential -> shifts -> CRT -> effects.

Each stage reads its contributors from the content pack. Decisions that
belong to a player (which retreat path, whether to advance) go through a
``chooser(kind, who, options)`` callback so agents/UI/tests can decide.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace

from .movement import apply_path
from .relations import zoc_nodes
from .state import IllegalAction


@dataclass
class CombatOdds:
    attack: int
    defense: int
    raw_diff: int
    diff: int
    base_column: int
    left: int
    right: int
    column: int
    label: str


@dataclass
class CombatReport:
    code: str
    roll: int
    odds: CombatOdds | None
    retreats: dict[str, list[str] | None] = field(default_factory=dict)
    eliminated: list[str] = field(default_factory=list)
    advances: list[tuple[str, list[str]]] = field(default_factory=list)


def default_chooser(kind, who, options):
    if kind == "retreat":
        return options[0]
    if kind == "advance":
        return None
    if kind == "stacking":
        return options[1:]
    raise ValueError(kind)


# ------------------------------------------------------------- validation
def validate(state, attackers, defender, supporters=()):
    if state.phase != "combat":
        raise IllegalAction("not a combat phase")
    units = state.units
    if not attackers:
        raise IllegalAction("at least one attacker is required")
    everyone = list(attackers) + list(supporters)
    if len(set(everyone)) != len(everyone):
        raise IllegalAction("a unit may only take part once")
    d = units[defender]
    if d.faction == state.faction or d.status != "map":
        raise IllegalAction(f"{defender} is not an enemy unit on the map")
    if defender in state.defended:
        raise IllegalAction(f"{defender} has already been attacked this turn")
    for role, ids in (("attack", attackers), ("support", supporters)):
        for uid in ids:
            u = units[uid]
            if u.faction != state.faction or u.status != "map":
                raise IllegalAction(f"{uid} is not an active-faction unit on the map")
            if uid in state.attacked:
                raise IllegalAction(f"{uid} has already attacked this turn")
            cap = state.utype(u).capability(role)
            if cap is None:
                raise IllegalAction(f"{uid} cannot {role}")
            h = state.board.hops(u.loc, d.loc)
            if not 1 <= h <= cap.range:
                raise IllegalAction(f"{uid} is out of {role} range of {defender} ({h} > {cap.range})")


def _combine(values, rule):
    if not values:
        return 0
    v = max(values) if rule.get("mode", "max") == "max" else sum(values)
    return min(v, rule["cap"]) if "cap" in rule else v


def odds(state, attackers, defender, supporters=(), check=True) -> CombatOdds:
    if check:
        validate(state, attackers, defender, supporters)
    spec = state.content.combat
    units = state.units
    d = units[defender]
    att = sum(units[a].cf for a in attackers) + sum(units[s].cf for s in supporters)
    raw = att - d.cf
    diff = max(spec.diff_min, min(spec.diff_max, raw))
    base = spec.column_for(diff)
    ctx = SimpleNamespace(board=state.board, attackers=[units[a] for a in attackers],
                          supporters=[units[s] for s in supporters], defender=d, options=state.options)
    left, right = [], []
    for rule in spec.shifts:
        if rule.option and rule.option not in state.options:
            continue
        if rule.when(ctx):
            (left if rule.stage == "left" else right).append(rule.value)
    lv = _combine(left, spec.combine.get("left", {"mode": "max"}))
    rv = _combine(right, spec.combine.get("right", {"mode": "sum"}))
    col = max(0, min(len(spec.columns) - 1, base - lv + rv))
    return CombatOdds(att, d.cf, raw, diff, base, lv, rv, col, spec.columns[col].label)


# ---------------------------------------------------------------- retreat
def retreat_paths(state, uid: str, n: int, opponents: list[str]) -> list[list[str]]:
    """All legal n-step retreat paths for a unit (excluding its start)."""
    spec = state.content.retreat
    board = state.board
    unit = state.units[uid]
    origin = unit.loc
    ezoc = zoc_nodes(state, state.enemy_of(unit.faction))
    mode = state.utype(unit).modes[0]
    hops = board.hops

    def ok(x, y):
        if board.nodes[y].kind != "hex" or y == origin:
            return False
        for name, *args in spec.forbid:
            if name == "occupied" and state.occupants.get(y):
                return False
            if name == "into_zoc" and y in ezoc:
                return False
            if name == "across" and args[0] in board.step_tags(x, y):
                return False
        if not state.masks.cost(mode, x, y).passable:
            return False
        for rule in spec.away:
            if rule == "origin_strict" and not hops(origin, y) > hops(origin, x):
                return False
            if rule == "opponents_nondecreasing" and any(hops(o, y) < hops(o, x) for o in opponents):
                return False
            if rule == "opponents_strict" and any(hops(o, y) <= hops(o, x) for o in opponents):
                return False
        return True

    out: list[list[str]] = []

    def dfs(x, path):
        if len(path) == n:
            out.append(list(path))
            return
        for y in board.neighbors(x):
            if y not in path and ok(x, y):
                path.append(y)
                dfs(y, path)
                path.pop()

    dfs(origin, [])
    return out


# ---------------------------------------------------------------- resolve
@dataclass
class Decision:
    """A choice the engine needs from a player before combat can continue."""
    kind: str          # "retreat" | "advance"
    faction: str       # who must answer
    who: str           # retreating unit id, or "attacker"/"defender" for advances
    options: list      # retreat: [path, ...]; advance: [(unit, trail), ...] (None = decline)


@dataclass
class CombatProgress:
    """Everything needed to resume a combat mid-resolution (pure data).

    ``step`` indexes the result's effect list; ``sub`` indexes units within a
    multi-unit effect (e.g. several attackers retreating on A1). Effects
    before ``(step, sub)`` have been applied; the one at it has not.
    """
    attackers: list[str]
    defender: str
    supporters: list[str]
    roll: int
    code: str
    column: int
    origins: dict[str, str]
    step: int = 0
    sub: int = 0
    retreats: dict[str, list[str] | None] = field(default_factory=dict)
    eliminated: list[str] = field(default_factory=list)
    advances: list[tuple[str, list[str]]] = field(default_factory=list)
    odds: CombatOdds | None = field(default=None, compare=False, repr=False)


def start_combat(state, attackers, defender, roll: int, supporters=(), check=True) -> CombatProgress:
    """Validate, roll up the result, and mark the participants as used."""
    attackers, supporters = list(attackers), list(supporters)
    o = odds(state, attackers, defender, supporters, check=check)
    spec = state.content.combat
    if roll not in spec.table:
        raise IllegalAction(f"roll {roll} not on the CRT")
    code = spec.table[roll][o.column]
    state.attacked.update(attackers + supporters)
    state.defended.add(defender)
    origins = {uid: state.units[uid].loc for uid in attackers + [defender]}
    return CombatProgress(attackers, defender, supporters, roll, code, o.column, origins, odds=o)


def run_combat(state, p: CombatProgress):
    """Apply the result's effects from wherever ``p`` says we are.

    Yields :class:`Decision` objects and expects the chosen option back.
    Can be restarted from a deserialised ``p`` at any yield point.
    """
    units = state.units
    effects = state.content.combat.results[p.code]
    att_faction = units[p.attackers[0]].faction
    def_faction = units[p.defender].faction
    while p.step < len(effects):
        kind, side, arg = effects[p.step]
        if kind == "retreat":
            if side == "defender":
                movers = [p.defender]
            else:
                movers = [a for a in p.attackers
                          if state.utype(units[a]).capability("attack").takes_results]
            while p.sub < len(movers):
                uid = movers[p.sub]
                if units[uid].status == "map":
                    if side == "defender":
                        opponents = [units[a].loc for a in p.attackers if units[a].status == "map"]
                    else:
                        d = units[p.defender]
                        opponents = [d.loc] if d.status == "map" else [p.origins[p.defender]]
                    paths = retreat_paths(state, uid, arg, opponents)
                    if not paths:
                        state.eliminate(uid)
                        p.eliminated.append(uid)
                        p.retreats[uid] = None
                    else:
                        choice = yield Decision("retreat", units[uid].faction, uid, paths)
                        choice = list(choice) if choice is not None else None
                        if choice not in paths:
                            raise IllegalAction(f"chosen retreat {choice} is not legal")
                        apply_path(state, uid, [units[uid].loc] + choice)
                        p.retreats[uid] = choice
                p.sub += 1
        elif kind == "eliminate":
            for uid in ([p.defender] if side == "defender" else p.attackers):
                if units[uid].status == "map":
                    state.eliminate(uid)
                    p.eliminated.append(uid)
        elif kind == "advance":
            options = _advance_options(state, p, side, arg)
            if options:
                faction = att_faction if side == "attacker" else def_faction
                choice = yield Decision("advance", faction, side, options)
                if choice is not None:
                    choice = (choice[0], list(choice[1]))
                    if choice not in options:
                        raise IllegalAction(f"chosen advance {choice} is not legal")
                    uid, trail = choice
                    apply_path(state, uid, [units[uid].loc] + trail)
                    p.advances.append(choice)
        else:
            raise IllegalAction(f"unknown combat effect {kind!r}")
        p.step += 1
        p.sub = 0
    return CombatReport(p.code, p.roll, p.odds, dict(p.retreats), list(p.eliminated), list(p.advances))


def resolve_iter(state, attackers, defender, roll: int, supporters=(), check=True):
    """Generator form of :func:`resolve` (see :func:`run_combat`)."""
    p = start_combat(state, attackers, defender, roll, supporters, check)
    return (yield from run_combat(state, p))


def resolve(state, attackers, defender, roll: int, supporters=(), chooser=default_chooser) -> CombatReport:
    """Resolve one combat, asking ``chooser(kind, who, options)`` for decisions."""
    gen = resolve_iter(state, attackers, defender, roll, supporters)
    try:
        d = next(gen)
        while True:
            d = gen.send(chooser(d.kind, d.who, d.options))
    except StopIteration as stop:
        return stop.value


def _advance_options(state, p: CombatProgress, side, how):
    units = state.units
    attackers, defender, origins = p.attackers, p.defender, p.origins
    if side == "attacker" and how == "follow_retreat":
        if defender not in p.retreats:
            return []
        trail_nodes = [origins[defender]] + (p.retreats[defender] or [])[:-1]
        movers = [a for a in attackers if units[a].status == "map"
                  and state.utype(units[a]).capability("attack").may_advance]
        opts = []
        for a in movers:
            for k in range(1, len(trail_nodes) + 1):
                trail = trail_nodes[:k]
                if all(not state.occupants.get(t) for t in trail):
                    opts.append((a, trail))
        return opts
    if side == "defender" and how == "vacated":
        d = units[defender]
        if d.status != "map" or not any(a in p.retreats for a in attackers):
            return []
        vacated = sorted({origins[a] for a in attackers if a in p.retreats
                          and not state.occupants.get(origins[a])})
        return [(defender, [h]) for h in vacated]
    raise IllegalAction(f"unknown advance rule {side}/{how}")
