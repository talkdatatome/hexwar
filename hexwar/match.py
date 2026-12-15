"""Match: a turn-protocol session that other programs drive with actions.

    m = Match(load_pack("drive_on_metz"), seed=7)
    m.submit("CCB/7-0510")                         # compact notation
    m.submit({"type": "move", "unit": "2/5", "to": "0307"})   # or JSON
    m.legal_actions()                               # what may be played now
    m.snapshot()                                    # JSON-ready state
    m.to_record()                                   # game record, replayable

Every ``submit`` returns a JSON-ready dict: what was played, the events it
caused, and what the game is waiting for next (``awaiting``), including
decisions owed by the *other* faction (retreats after a D result).

Combat follows §9: during a combat phase the attacker first declares
combats (one or many ``Declare`` actions), then resolves them one at a time
in any order (``Resolve``). The first ``Resolve`` closes declarations.
"""
from __future__ import annotations

import itertools
import json
import random

from . import combat as cb
from . import notation as nt
from .game import end_phase
from .movement import legal_moves, move
from .scoring import score, victory
from .state import GameState, IllegalAction


class ReplayMismatch(IllegalAction):
    pass


class Match:
    def __init__(self, content, options=None, seed=None, trusted_rolls=False,
                 auto_forced=True, state: GameState | None = None):
        self.content = content
        self.state = state or GameState.new_game(content, options)
        self.seed = seed
        self.rng = random.Random(seed)
        self.trusted_rolls = trusted_rolls
        self.auto_forced = auto_forced
        self.record: list[tuple[int, str, str, str]] = []
        self.start_position: str | None = None  # set when resumed from a position
        self._reset_phase()

    def _reset_phase(self):
        self.declared: list[dict] = []
        self.resolved: set[str] = set()
        self.declaring = True
        self.pending = None  # (generator, Decision, combat dict)
        self.stacking = False

    # ------------------------------------------------------------ status
    def _log(self, token):
        s = self.state
        self.record.append((s.turn, s.faction, s.phase, token))

    def awaiting(self) -> dict | None:
        if self.pending:
            d = self.pending[1]
            return {"kind": d.kind, "faction": d.faction, "who": d.who,
                    "options": [nt.format(a) for a in self._decision_actions()]}
        if self.stacking:
            return {"kind": "stacking", "faction": None,
                    "options": [nt.format(a) for a in self._stacking_actions()]}
        return None

    def status(self) -> dict:
        s = self.state
        return {"turn": s.turn, "faction": s.faction, "phase": s.phase, "over": s.over,
                "awaiting": self.awaiting()}

    def snapshot(self) -> dict:
        s = self.state
        out = self.status()
        out["units"] = {u.id: {"faction": u.faction, "loc": u.loc, "status": u.status,
                               "moved": u.id in s.moved, "attacked": u.id in s.attacked}
                        for u in s.units.values()}
        out["control"] = dict(sorted(s.control.items()))
        out["scores"] = score(s)
        out["declared"] = [self._combat_token(c) for c in self.declared]
        out["resolved"] = sorted(self.resolved)
        if s.over:
            v = victory(s)
            out["result"] = {"winner": v.winner, "margin": v.margin, "label": v.label}
        return out

    # ----------------------------------------------------------- helpers
    def _defender_for(self, target: str) -> str:
        s = self.state
        if target in s.board.nodes:
            ids = [u.id for u in s.units_at(target) if u.faction != s.faction]
            if len(ids) != 1:
                raise IllegalAction(f"no single enemy unit in {target}")
            return ids[0]
        if target not in s.units:
            raise IllegalAction(f"unknown unit or hex {target!r}")
        return target

    def _combat_token(self, c: dict) -> str:
        return nt.format(nt.Declare((nt.Combat(tuple(c["attackers"]), c["hex"], tuple(c["support"])),)))

    def _committed(self) -> set[str]:
        out = set()
        for c in self.declared:
            out.update(c["attackers"], c["support"])
        return out

    # ------------------------------------------------------------ submit
    def submit(self, action) -> dict:
        a = nt.coerce(action)
        s = self.state
        n_before = len(self.record)
        if s.over:
            raise IllegalAction("the game is over")
        if self.pending:
            if not isinstance(a, (nt.Retreat, nt.Advance)):
                raise IllegalAction(f"waiting for a decision: {self.pending[1].kind}")
            events = self._decide(a)
        elif self.stacking:
            if not isinstance(a, nt.Remove):
                raise IllegalAction("waiting for over-stacked units to be removed")
            events = self._remove(a)
        elif isinstance(a, nt.Move):
            events = self._move(a)
        elif isinstance(a, nt.Declare):
            events = self._declare(a)
        elif isinstance(a, nt.Resolve):
            events = self._resolve(a)
        elif isinstance(a, nt.End):
            events = self._end()
        else:
            raise IllegalAction(f"{nt.format(a)} is not expected now")
        return {"ok": True, "played": self.record[n_before][3] if len(self.record) > n_before else None,
                "events": events, **self.status()}

    def submit_json(self, text: str) -> str:
        """JSON in, JSON out; errors come back as {"ok": false, "error": ...}."""
        try:
            payload = json.loads(text)
            batch = payload if isinstance(payload, list) else [payload]
            results = [self.submit(p) for p in batch]
            return json.dumps(results if isinstance(payload, list) else results[0])
        except (IllegalAction, nt.NotationError, json.JSONDecodeError, KeyError) as e:
            return json.dumps({"ok": False, "error": str(e), **self.status()})

    # ---------------------------------------------------------- movement
    def _move(self, a: nt.Move):
        s = self.state
        unit = s.units.get(a.unit)
        if unit is None:
            raise IllegalAction(f"unknown unit {a.unit!r}")
        mode = a.mode
        mobj = s.content.modes[mode] if mode in s.content.modes else None
        if mode and mobj is None:
            raise IllegalAction(f"unknown movement mode {mode!r}")
        if mobj is not None and mobj.kind == "drop" or len(a.route) == 1 and a.route[0] != unit.loc:
            route = move(s, a.unit, a.dest, mode)
        else:
            path = list(a.route) if a.route[0] == unit.loc else [unit.loc] + list(a.route)
            route = move(s, a.unit, path[-1], mode, path=path)
        default = s.utype(unit).modes[0]
        token = nt.format(nt.Move(a.unit, tuple(route.path[1:]), None if route.mode == default else route.mode))
        self._log(token)
        kind = "exit" if s.board.nodes[route.dest].kind == "sink" else "move"
        return [{"event": kind, "unit": a.unit, "path": route.path, "cost": route.cost,
                 "mode": route.mode}]

    # ------------------------------------------------------------ combat
    def _declare(self, a: nt.Declare):
        s = self.state
        if s.phase != "combat":
            raise IllegalAction("not a combat phase")
        if not self.declaring:
            raise IllegalAction("declarations are closed once resolution starts")
        staged, committed = [], self._committed()
        targets = {c["defender"] for c in self.declared}
        for c in a.combats:
            defender = self._defender_for(c.target)
            parts = list(c.attackers) + list(c.support)
            if committed & set(parts):
                raise IllegalAction(f"{sorted(committed & set(parts))} already committed")
            if defender in targets:
                raise IllegalAction(f"{defender} is already a declared target")
            cb.validate(s, list(c.attackers), defender, list(c.support))
            committed |= set(parts)
            targets.add(defender)
            staged.append({"attackers": list(c.attackers), "support": list(c.support),
                           "defender": defender, "hex": s.units[defender].loc})
        self.declared.extend(staged)
        self._log(";".join(self._combat_token(c) for c in staged))
        events = []
        for c in staged:
            o = cb.odds(s, c["attackers"], c["defender"], c["support"], check=False)
            c["column_label"] = o.label
            events.append({"event": "declared", "defender": c["defender"], "hex": c["hex"],
                           "attackers": c["attackers"], "support": c["support"],
                           "column": o.label, "differential": o.raw_diff})
        return events

    def _resolve(self, a: nt.Resolve):
        s = self.state
        if s.phase != "combat":
            raise IllegalAction("not a combat phase")
        defender = self._defender_for(a.target) if a.target not in s.units else a.target
        c = next((c for c in self.declared if c["defender"] == defender), None)
        if c is None or defender in self.resolved:
            raise IllegalAction(f"no unresolved declared combat against {a.target}")
        table = s.content.combat.table
        if a.roll is not None:
            if not self.trusted_rolls:
                raise IllegalAction("dice are rolled by the server")
            roll = a.roll
        else:
            roll = self.rng.randint(min(table), max(table))
        o = cb.odds(s, c["attackers"], defender, c["support"])
        code = table[roll][o.column]
        if a.expect is not None and a.expect != code:
            raise ReplayMismatch(f"record says {a.expect}, engine gives {code}")
        self.declaring = False
        self.resolved.add(defender)
        self._log(f"!{c['hex']}#{roll}:{code}")
        c["progress"] = cb.start_combat(s, c["attackers"], defender, roll, c["support"], check=False)
        gen = cb.run_combat(s, c["progress"])
        events = [{"event": "combat", "defender": defender, "hex": c["hex"], "column": o.label,
                   "roll": roll, "result": code}]
        return events + self._start(gen, c)

    def _start(self, gen, c):
        try:
            d = next(gen)
        except StopIteration as stop:
            return self._finish(stop, c)
        return self._continue(gen, d, c)

    def _decision_actions(self):
        d = self.pending[1]
        if d.kind == "retreat":
            return [nt.Retreat(d.who, tuple(p)) for p in d.options]
        return [nt.Advance(None)] + [nt.Advance(u, tuple(t)) for u, t in d.options]

    def _decide(self, a):
        gen, d, c = self.pending
        if a not in self._decision_actions():
            raise IllegalAction(f"{nt.format(a)} is not one of {[nt.format(x) for x in self._decision_actions()]}")
        self._log(nt.format(a))
        if isinstance(a, nt.Retreat):
            value = list(a.path)
            ev = {"event": "retreat", "unit": a.unit, "path": value}
        else:
            value = None if a.unit is None else (a.unit, list(a.path))
            ev = {"event": "advance", "unit": a.unit, "path": list(a.path)}
        try:
            nxt = gen.send(value)
        except StopIteration as stop:
            return [ev] + self._finish(stop, c)
        self.pending = None
        return [ev] + self._continue(gen, nxt, c)

    def _continue(self, gen, d, c):
        """Handle the decision ``d`` just yielded (auto-forced or pending)."""
        events = []
        while True:
            if self.auto_forced and d.kind == "retreat" and len(d.options) == 1:
                path = d.options[0]
                self._log("(" + nt.format(nt.Retreat(d.who, tuple(path))) + ")")
                events.append({"event": "retreat", "unit": d.who, "path": path, "forced": True})
                try:
                    d = gen.send(path)
                except StopIteration as stop:
                    return events + self._finish(stop, c)
                continue
            self.pending = (gen, d, c)
            return events

    def _finish(self, stop, c):
        self.pending = None
        r = stop.value
        return [{"event": "combat_done", "defender": c["defender"], "result": r.code,
                 "eliminated": r.eliminated, "retreats": r.retreats,
                 "advances": [{"unit": u, "path": p} for u, p in r.advances]}]

    # ------------------------------------------------------- end of phase
    def _violations(self):
        lim = self.content.stacking_limit
        return {n: ids for n, ids in self.state.occupants.items() if len(ids) > lim}

    def _stacking_actions(self):
        return [nt.Remove(u) for ids in self._violations().values() for u in ids]

    def _end(self):
        s = self.state
        if s.phase == "combat" and any(c["defender"] not in self.resolved for c in self.declared):
            raise IllegalAction("all declared combats must be resolved first")
        self._log(".")
        if self._violations():
            self.stacking = True
            return [{"event": "stacking_violation", "hexes": sorted(self._violations())}]
        return self._finish_phase()

    def _remove(self, a: nt.Remove):
        if a not in self._stacking_actions():
            raise IllegalAction(f"{a.unit} is not in an over-stacked hex")
        self._log(nt.format(a))
        self.state.eliminate(a.unit)
        events = [{"event": "eliminated", "unit": a.unit, "reason": "stacking"}]
        if not self._violations():
            self.stacking = False
            events += self._finish_phase()
        return events

    def _finish_phase(self):
        s = self.state
        before = (s.turn, s.faction, s.phase)
        end_phase(s)
        self._reset_phase()
        ev = {"event": "phase_end", "ended": list(before)}
        if s.over:
            v = victory(s)
            ev["result"] = {"winner": v.winner, "margin": v.margin, "label": v.label, "scores": v.scores}
        return [ev]

    # ------------------------------------------------------ legal actions
    def legal_actions(self) -> list:
        s = self.state
        if s.over:
            return []
        if self.pending:
            return self._decision_actions()
        if self.stacking:
            return self._stacking_actions()
        out: list = []
        if s.phase == "move":
            for u in s.units.values():
                if u.faction != s.faction or u.status not in ("map", "box") or u.id in s.moved:
                    continue
                default = s.utype(u).modes[0]
                for mode in s.utype(u).modes:
                    for dest in legal_moves(s, u.id, mode):
                        out.append(nt.Move(u.id, (dest,), None if mode == default else mode))
            return out + [nt.End()]
        if self.declaring:
            out += [nt.Declare((c,)) for c in self.candidate_combats()]
        out += [nt.Resolve(c["hex"]) for c in self.declared if c["defender"] not in self.resolved]
        if all(c["defender"] in self.resolved for c in self.declared):
            out.append(nt.End())
        return out

    def combat_options(self) -> dict[str, dict]:
        """For each enemy unit that may still be declared against: its hex and the
        active-faction units able to attack it or support an attack on it."""
        s = self.state
        if s.phase != "combat" or not self.declaring or self.pending or s.over:
            return {}
        committed = self._committed()
        targets = {c["defender"] for c in self.declared}
        mine = [u for u in s.units.values() if u.faction == s.faction and u.status == "map"
                and u.id not in s.attacked and u.id not in committed]
        out = {}
        for d in s.units.values():
            if d.faction == s.faction or d.status != "map" or d.id in s.defended or d.id in targets:
                continue

            def able(role):
                res = []
                for u in mine:
                    cap = s.utype(u).capability(role)
                    if cap and 1 <= s.board.hops(u.loc, d.loc) <= cap.range:
                        res.append(u.id)
                return res

            att = able("attack")
            if att:
                out[d.id] = {"hex": d.loc, "attackers": att, "support": able("support")}
        return out

    def candidate_combats(self, max_support: int = 2) -> list[nt.Combat]:
        """Every single combat that could still be declared (attacker subsets)."""
        out = []
        for opt in self.combat_options().values():
            att, sup = opt["attackers"], opt["support"]
            for k in range(1, len(att) + 1):
                for group in itertools.combinations(att, k):
                    for j in range(0, min(len(sup), max_support) + 1):
                        for sgroup in itertools.combinations(sup, j):
                            out.append(nt.Combat(group, opt["hex"], sgroup))
        return out

    def can_end_phase(self) -> bool:
        if self.state.over or self.pending or self.stacking:
            return False
        return all(c["defender"] in self.resolved for c in self.declared)

    def main_tokens(self) -> list[str]:
        """Played tokens in order, without comments (forced choices)."""
        return [r[3] for r in self.record if not r[3].startswith("(")]

    def undo(self) -> "Match":
        """A new Match equal to this one minus the last action.

        Dice rolls can't be taken back: undo stops at the last resolve.
        The dice stream continues from where it was.
        """
        tokens = self.main_tokens()
        if not tokens:
            raise IllegalAction("nothing to undo")
        if tokens[-1].startswith("!"):
            raise IllegalAction("a resolved combat (die roll) can't be undone")
        if self.start_position is not None:
            m = Match.from_position(self.content, self.start_position, trusted_rolls=True,
                                    auto_forced=self.auto_forced)
        else:
            m = Match(self.content, options=sorted(self.state.options), trusted_rolls=True,
                      auto_forced=self.auto_forced)
        for tok in tokens[:-1]:
            m.submit(tok)
        m.trusted_rolls = self.trusted_rolls
        m.rng = self.rng
        m.seed = self.seed
        return m

    # ----------------------------------------------------------- records
    def to_record(self) -> str:
        lines = [f'[Pack "{self.content.name}"]',
                 f'[Options "{",".join(sorted(self.state.options))}"]']
        if self.seed is not None:
            lines.append(f'[Seed "{self.seed}"]')
        if self.start_position is not None:
            lines.append(f'[Position "{self.start_position}"]')
        for key, group in itertools.groupby(self.record, key=lambda r: r[:3]):
            turn, faction, phase = key
            lines.append(f"{turn} {faction} {phase} | " + " ".join(r[3] for r in group))
        return "\n".join(lines) + "\n"

    @staticmethod
    def _parse_record(text: str):
        options, start, body = [], None, []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("["):
                key, _, val = line[1:-1].partition(" ")
                val = val.strip().strip('"')
                if key == "Options":
                    options = [o for o in val.split(",") if o]
                elif key == "Position":
                    start = val
                continue
            body.append(line.split("|", 1)[1] if "|" in line else line)
        return options, start, body

    @staticmethod
    def record_tokens(text: str) -> list[str]:
        """The playable tokens of a record, comments removed."""
        _, _, body = Match._parse_record(text)
        return [tok for line in body for tok in line.split()
                if not (tok.startswith("(") and tok.endswith(")"))]

    # ---------------------------------------------------------- positions
    def position(self) -> str:
        from .position import to_position
        return to_position(self)

    @classmethod
    def from_position(cls, content, text: str, seed=None, trusted_rolls=False,
                      auto_forced=True) -> "Match":
        from .position import from_position
        return from_position(cls, content, text, seed=seed, trusted_rolls=trusted_rolls,
                             auto_forced=auto_forced)

    @classmethod
    def from_record(cls, text: str, content) -> "Match":
        """Replay a record. Rolls and results are taken from the record and checked."""
        options, start, body = cls._parse_record(text)
        if start is not None:
            m = cls.from_position(content, start, trusted_rolls=True)
        else:
            m = cls(content, options=options, trusted_rolls=True)
        for line in body:
            for tok in line.split():
                if tok.startswith("(") and tok.endswith(")"):
                    continue
                m.submit(tok)
        return m
