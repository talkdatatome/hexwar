"""Action notation: compact strings <-> Action objects <-> JSON dicts.

Compact form (chess-like, one token per action, no spaces):

    10/5-0407                       move, engine picks the cheapest route
    CCB/7-0110-0210-0311-0410-0510  move along this exact route (hexes entered)
    10/5-0407-0408                  route starting with the unit's own hex = exact route
    2/5-0903@rail                   move using a named movement mode
    11/5-E                          exit through the E map edge
    CCB/7+CCR/7+11/5>0509           declare a combat (attackers > target hex or unit id)
    10/5>0507^155/XX                ... with supporting units after ^
    CCB/7+CCR/7>0509;10/5>0507      declare several combats at once
    !0509                           resolve the declared combat on 0509 (server rolls)
    !0509#1:D2                      ... as recorded: roll 1, result D2 (replay/trusted only)
    <Fhnjkr/462-0608-0607           retreat decision
    =11/5-0509-0608                 advance-after-combat decision
    =                               decline to advance
    ~10/5                           eliminate a unit to fix over-stacking
    .                               end the current phase
    (<...)                          parenthesised tokens are comments (forced choices in records)

JSON form: ``{"type": "move", "unit": "10/5", "to": "0407"}`` etc.; see ``to_json``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Union

ID = r"[A-Za-z0-9_/]+"


class NotationError(ValueError):
    pass


@dataclass(frozen=True)
class Move:
    unit: str
    route: tuple[str, ...]  # 1 hex = destination; 2+ = exact route (may begin with start hex)
    mode: str | None = None

    @property
    def dest(self) -> str:
        return self.route[-1]


@dataclass(frozen=True)
class Combat:
    attackers: tuple[str, ...]
    target: str  # hex id or unit id
    support: tuple[str, ...] = ()


@dataclass(frozen=True)
class Declare:
    combats: tuple[Combat, ...]


@dataclass(frozen=True)
class Resolve:
    target: str
    roll: int | None = None
    expect: str | None = None  # result annotation, checked on replay


@dataclass(frozen=True)
class Retreat:
    unit: str
    path: tuple[str, ...]


@dataclass(frozen=True)
class Advance:
    unit: str | None  # None = decline
    path: tuple[str, ...] = ()


@dataclass(frozen=True)
class Remove:
    unit: str


@dataclass(frozen=True)
class End:
    pass


Action = Union[Move, Declare, Resolve, Retreat, Advance, Remove, End]

# --------------------------------------------------------------- compact
_MOVE = re.compile(rf"({ID})((?:-{ID})+)(?:@({ID}))?")
_COMBAT = re.compile(rf"({ID}(?:\+{ID})*)>({ID})(?:\^({ID}(?:\+{ID})*))?")
_RESOLVE = re.compile(rf"!({ID})(?:#(\d+))?(?::(\S+))?")
_RETREAT = re.compile(rf"<({ID})((?:-{ID})+)")
_ADVANCE = re.compile(rf"=({ID})((?:-{ID})+)")
_REMOVE = re.compile(rf"~({ID})")


def _hexes(s: str) -> tuple[str, ...]:
    return tuple(s[1:].split("-"))


def parse(token: str) -> Action:
    s = token.strip()
    if s in (".", "end"):
        return End()
    if s == "=":
        return Advance(None)
    m = None
    if s.startswith("!") and (m := _RESOLVE.fullmatch(s)):
        return Resolve(m[1], int(m[2]) if m[2] else None, m[3])
    if s.startswith("<") and (m := _RETREAT.fullmatch(s)):
        return Retreat(m[1], _hexes(m[2]))
    if s.startswith("=") and (m := _ADVANCE.fullmatch(s)):
        return Advance(m[1], _hexes(m[2]))
    if s.startswith("~") and (m := _REMOVE.fullmatch(s)):
        return Remove(m[1])
    if ">" in s:
        combats = []
        for part in (p.strip() for p in s.split(";")):
            if not part:
                continue
            m = _COMBAT.fullmatch(part)
            if not m:
                raise NotationError(f"bad combat {part!r}")
            combats.append(Combat(tuple(m[1].split("+")), m[2],
                                  tuple(m[3].split("+")) if m[3] else ()))
        return Declare(tuple(combats))
    if m := _MOVE.fullmatch(s):
        return Move(m[1], _hexes(m[2]), m[3])
    raise NotationError(f"cannot parse action {token!r}")


def _fmt_combat(c: Combat) -> str:
    s = "+".join(c.attackers) + ">" + c.target
    return s + ("^" + "+".join(c.support) if c.support else "")


def format(action: Action) -> str:  # noqa: A001 - mirrors parse()
    a = action
    if isinstance(a, Move):
        return f"{a.unit}-{'-'.join(a.route)}" + (f"@{a.mode}" if a.mode else "")
    if isinstance(a, Declare):
        return ";".join(_fmt_combat(c) for c in a.combats)
    if isinstance(a, Resolve):
        return f"!{a.target}" + (f"#{a.roll}" if a.roll is not None else "") + \
            (f":{a.expect}" if a.expect is not None else "")
    if isinstance(a, Retreat):
        return f"<{a.unit}-{'-'.join(a.path)}"
    if isinstance(a, Advance):
        return "=" if a.unit is None else f"={a.unit}-{'-'.join(a.path)}"
    if isinstance(a, Remove):
        return f"~{a.unit}"
    if isinstance(a, End):
        return "."
    raise NotationError(f"not an action: {a!r}")


# ------------------------------------------------------------------ JSON
def to_json(action: Action) -> dict:
    a = action
    if isinstance(a, Move):
        d = {"type": "move", "unit": a.unit}
        if len(a.route) == 1:
            d["to"] = a.route[0]
        else:
            d["path"] = list(a.route)
        if a.mode:
            d["mode"] = a.mode
        return d
    if isinstance(a, Declare):
        return {"type": "declare", "combats": [
            {"attackers": list(c.attackers), "target": c.target, "support": list(c.support)}
            for c in a.combats]}
    if isinstance(a, Resolve):
        d = {"type": "resolve", "target": a.target}
        if a.roll is not None:
            d["roll"] = a.roll
        if a.expect is not None:
            d["expect"] = a.expect
        return d
    if isinstance(a, Retreat):
        return {"type": "retreat", "unit": a.unit, "path": list(a.path)}
    if isinstance(a, Advance):
        return {"type": "advance", "unit": a.unit, "path": list(a.path)}
    if isinstance(a, Remove):
        return {"type": "remove", "unit": a.unit}
    if isinstance(a, End):
        return {"type": "end"}
    raise NotationError(f"not an action: {a!r}")


def from_json(d: dict) -> Action:
    t = d.get("type")
    try:
        if t == "move":
            route = tuple(d["path"]) if "path" in d else (d["to"],)
            return Move(d["unit"], route, d.get("mode"))
        if t == "attack":  # shorthand for a one-combat declaration
            return Declare((Combat(tuple(d["attackers"]), d["target"], tuple(d.get("support", ()))),))
        if t == "declare":
            return Declare(tuple(Combat(tuple(c["attackers"]), c["target"], tuple(c.get("support", ())))
                                 for c in d["combats"]))
        if t == "resolve":
            return Resolve(d["target"], d.get("roll"), d.get("expect"))
        if t == "retreat":
            return Retreat(d["unit"], tuple(d["path"]))
        if t == "advance":
            return Advance(d.get("unit"), tuple(d.get("path", ())))
        if t == "remove":
            return Remove(d["unit"])
        if t == "end":
            return End()
    except KeyError as e:
        raise NotationError(f"{t} action is missing field {e}") from None
    raise NotationError(f"unknown action type {t!r}")


def coerce(action) -> Action:
    if isinstance(action, str):
        return parse(action)
    if isinstance(action, dict):
        return from_json(action)
    return action
