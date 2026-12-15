"""One-line position strings (FEN-like).

A position captures *every* piece of dynamic state, so a game can resume
from any action boundary, including the middle of a combat that is waiting
for a retreat or advance decision. Dice RNG state is not included (the
server rolls fresh dice after a resume).

Layout: a 4-token header, then space-separated ``key:value`` fields
(``-`` = empty). Fields may appear in any order when parsing.

    drive_on_metz 1 US combat
      u:357/90@US_N,...,CCB/7@0510'*,Fhnjkr/462@0607!,...,502/101=unused
      c:US=0106,0206,...;DE=0403,...
      x:11/5>E@1            exits: unit>sink@turn
      s:0.CCA/7=2,0.10/5=L  streak counters per scoring rule (L = latched)
      m:US.rail=1           uses this turn of movement modes that have a capacity
      o:division_command    optional rules in use
      d:CCB/7+CCR/7+11/5>Fhnjkr/462@0509!,10/5>1010/462@0507
                            declared combats: attackers[^support]>defender@hex, ! = resolved
      p:def=...,roll=1,code=D2,col=4,at=0.0,org=...,ret=...,elim=...,adv=...
                            combat in progress (only while a decision is pending)
      f:over,stk            flags

Unit markers: ``@node`` = on the map or in a box; ``=status`` otherwise.
Suffixes: ``'`` moved this phase, ``*`` committed to combat this turn,
``!`` attacked this turn (as defender).
"""
from __future__ import annotations

import re
from collections import Counter

from .combat import CombatProgress, run_combat
from .state import ExitRecord, GameState, IllegalAction

ID = r"[A-Za-z0-9_/]+"
_UNIT = re.compile(rf"({ID})(?:@({ID})|=(off|exited|eliminated|unused))(['*!]*)")
_DECL = re.compile(rf"({ID}(?:\+{ID})*)(?:\^({ID}(?:\+{ID})*))?>({ID})@({ID})(!?)")
FIELD_ORDER = ["u", "c", "x", "s", "m", "o", "d", "p", "f"]


class PositionError(ValueError):
    pass


def _flags(s, uid):
    return ("'" if uid in s.moved else "") + ("*" if uid in s.attacked else "") + \
        ("!" if uid in s.defended else "")


def _path(p):
    return "-".join(p)


def to_position(match) -> str:
    s, content = match.state, match.content
    fields = {}
    units = []
    for uid in content.units:
        u = s.units[uid]
        where = f"@{u.loc}" if u.status in ("map", "box") else f"={u.status}"
        units.append(uid + where + _flags(s, uid))
    fields["u"] = ",".join(units)
    ctl = []
    for f in content.factions:
        hexes = sorted(h for h, owner in s.control.items() if owner == f)
        if hexes:
            ctl.append(f"{f}=" + ",".join(hexes))
    fields["c"] = ";".join(ctl)
    fields["x"] = ",".join(f"{e.unit_id}>{e.sink}@{e.turn}" for e in s.exits)
    keys = sorted({k for k, v in s.streaks.items() if v} | s.latched)
    fields["s"] = ",".join(f"{i}.{uid}=" + ("L" if (i, uid) in s.latched else str(s.streaks[(i, uid)]))
                           for i, uid in keys)
    capped = {name for name, mode in content.modes.items() if mode.capacity_per_turn is not None}
    fields["m"] = ",".join(f"{f}.{mode}={n}" for (f, mode), n in sorted(s.mode_uses.items())
                           if n and mode in capped)
    fields["o"] = ",".join(sorted(s.options))
    decl = []
    for c in match.declared:
        tok = "+".join(c["attackers"])
        if c["support"]:
            tok += "^" + "+".join(c["support"])
        tok += f">{c['defender']}@{c['hex']}" + ("!" if c["defender"] in match.resolved else "")
        decl.append(tok)
    fields["d"] = ",".join(decl)
    if match.pending:
        p = match.pending[2]["progress"]
        ret = ";".join(f"{u}:{_path(r) if r is not None else 'x'}" for u, r in p.retreats.items())
        adv = ";".join(f"{u}:{_path(t)}" for u, t in p.advances)
        org = ";".join(f"{u}@{h}" for u, h in p.origins.items())
        fields["p"] = (f"def={p.defender},roll={p.roll},code={p.code},col={p.column},at={p.step}.{p.sub},"
                       f"org={org},ret={ret},elim={';'.join(p.eliminated)},adv={adv}")
    flags = [f for f, on in (("over", s.over), ("stk", match.stacking)) if on]
    fields["f"] = ",".join(flags)
    head = f"{content.id} {s.turn} {s.faction} {s.phase}"
    body = " ".join(f"{k}:{fields[k] or '-'}" for k in FIELD_ORDER if k in fields)
    return f"{head} {body}"


def _split(v, sep=","):
    return [] if v in ("", "-") else v.split(sep)


def from_position(match_cls, content, text: str, seed=None, trusted_rolls=False, auto_forced=True):
    parts = text.split()
    if len(parts) < 4:
        raise PositionError("position needs a 4-token header: pack turn faction phase")
    pack, turn, faction, phase = parts[:4]
    if pack != content.id:
        raise PositionError(f"position is for pack {pack!r}, not {content.id!r}")
    fields = {}
    for tok in parts[4:]:
        k, sep, v = tok.partition(":")
        if not sep or k not in FIELD_ORDER:
            raise PositionError(f"bad field {tok!r}")
        fields[k] = v
    if "u" not in fields:
        raise PositionError("position has no unit field (u:)")

    state = GameState.blank(content, _split(fields.get("o", "-")))
    try:
        state.set_phase(int(turn), faction, phase)
    except ValueError:
        raise PositionError(f"{faction} {phase} is not in this pack's turn sequence") from None

    seen = set()
    for entry in _split(fields["u"]):
        m = _UNIT.fullmatch(entry)
        if not m or m[1] not in state.units:
            raise PositionError(f"bad unit entry {entry!r}")
        uid, loc, status, flags = m[1], m[2], m[3], m[4]
        seen.add(uid)
        if loc is not None:
            if loc not in state.board.nodes:
                raise PositionError(f"unknown node {loc!r}")
            state.place(uid, loc)
        else:
            state.units[uid].status, state.units[uid].loc = status, None
        if "'" in flags:
            state.moved.add(uid)
        if "*" in flags:
            state.attacked.add(uid)
        if "!" in flags:
            state.defended.add(uid)
    missing = set(content.units) - seen
    if missing:
        raise PositionError(f"units missing from position: {sorted(missing)}")

    state.control = {}
    for chunk in _split(fields.get("c", "-"), ";"):
        f, _, hexes = chunk.partition("=")
        for h in _split(hexes):
            state.control[h] = f
    for e in _split(fields.get("x", "-")):
        m = re.fullmatch(rf"({ID})>({ID})@(\d+)", e)
        if not m:
            raise PositionError(f"bad exit {e!r}")
        state.exits.append(ExitRecord(m[1], state.units[m[1]].faction, m[2], int(m[3])))
    for e in _split(fields.get("s", "-")):
        m = re.fullmatch(rf"(\d+)\.({ID})=(L|\d+)", e)
        if not m:
            raise PositionError(f"bad streak {e!r}")
        key = (int(m[1]), m[2])
        if m[3] == "L":
            state.latched.add(key)
            state.streaks[key] = content.scoring[key[0]].turns
        else:
            state.streaks[key] = int(m[3])
    state.mode_uses = Counter()
    for e in _split(fields.get("m", "-")):
        f, _, rest = e.partition(".")
        mode, _, n = rest.partition("=")
        state.mode_uses[(f, mode)] = int(n)
    flags = set(_split(fields.get("f", "-")))
    state.over = "over" in flags

    match = match_cls(content, state=state, seed=seed, trusted_rolls=trusted_rolls,
                      auto_forced=auto_forced)
    for e in _split(fields.get("d", "-")):
        m = _DECL.fullmatch(e)
        if not m:
            raise PositionError(f"bad declared combat {e!r}")
        match.declared.append({"attackers": m[1].split("+"), "support": m[2].split("+") if m[2] else [],
                               "defender": m[3], "hex": m[4]})
        if m[5]:
            match.resolved.add(m[3])
    match.declaring = not match.resolved
    match.stacking = "stk" in flags

    if "p" in fields:
        kv = dict(item.partition("=")[::2] for item in fields["p"].split(","))
        c = next((c for c in match.declared if c["defender"] == kv.get("def")), None)
        if c is None:
            raise PositionError("pending combat has no matching declared combat")
        step, sub = (int(x) for x in kv["at"].split("."))
        p = CombatProgress(
            attackers=list(c["attackers"]), defender=c["defender"], supporters=list(c["support"]),
            roll=int(kv["roll"]), code=kv["code"], column=int(kv["col"]),
            origins=dict(o.split("@") for o in _split(kv.get("org", ""), ";")),
            step=step, sub=sub,
            retreats={u: (None if r == "x" else r.split("-"))
                      for u, r in (x.split(":") for x in _split(kv.get("ret", ""), ";"))},
            eliminated=_split(kv.get("elim", ""), ";"),
            advances=[(u, t.split("-")) for u, t in (x.split(":") for x in _split(kv.get("adv", ""), ";"))],
        )
        c["progress"] = p
        gen = run_combat(state, p)
        try:
            decision = next(gen)
        except StopIteration:
            raise PositionError("pending combat has no decision left to make") from None
        except IllegalAction as e:
            raise PositionError(f"pending combat cannot resume: {e}") from None
        match.pending = (gen, decision, c)
    match.start_position = text
    return match
