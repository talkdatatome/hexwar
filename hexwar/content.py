"""Content packs: every game-specific number and rule lives here, as data.

``load_pack`` turns a JSON document into typed, validated objects with
predicates compiled. The engine modules only ever read these objects.
"""
from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .predicates import COMBAT_OPS, STEP_OPS, UNIT_OPS, Pred, compile_pred

COST_KINDS = {"fixed", "target_terrain", "source_terrain", "all_remaining", "impassable"}
# Ids must survive the compact action notation (see notation.py), so they may
# not contain its punctuation: - + > ^ ; ! # @ : < = ~ . ( ) or whitespace.
ID_RE = re.compile(r"^[A-Za-z0-9_/]+$")
PACKS_DIR = Path(__file__).resolve().parent.parent / "packs"


class ContentError(ValueError):
    pass


@dataclass
class TerrainType:
    name: str
    move_cost: int | None  # None = impassable unless a cost rule says otherwise
    tags: frozenset[str]


@dataclass
class Capability:
    role: str  # "attack" | "support"
    range: int = 1
    takes_results: bool = True
    may_advance: bool = True


@dataclass
class UnitType:
    name: str
    tags: frozenset[str]
    modes: tuple[str, ...]
    exerts_zoc: bool
    capabilities: tuple[Capability, ...]

    def capability(self, role: str) -> Capability | None:
        return next((c for c in self.capabilities if c.role == role), None)


@dataclass
class CostRule:
    when: Pred
    kind: str
    value: int | None = None
    first_step_only: bool = False


@dataclass
class MovementMode:
    name: str
    kind: str = "path"  # "path" | "drop"
    layers: tuple[str, ...] = ()
    cost_rules: tuple[CostRule, ...] = ()
    budget: str = "mf"  # "mf" | "unlimited"
    zoc_enter: str = "stop"  # "stop" | "forbidden" | "ignore"
    requires: tuple = ()
    capacity_per_turn: int | None = None
    option: str | None = None
    drop_target: Pred | None = None
    from_sources: tuple[str, ...] | None = None


@dataclass
class ZocException:
    who: Pred
    extra_cost: int
    constraints: tuple
    option: str | None


@dataclass
class ZocPolicy:
    exerted_by: Pred
    blocked_by: Pred | None
    exceptions: tuple[ZocException, ...]


@dataclass
class ShiftRule:
    stage: str  # "left" | "right"
    when: Pred
    value: int
    option: str | None = None


@dataclass
class Column:
    label: str
    lo: float
    hi: float


@dataclass
class CombatSpec:
    diff_min: int
    diff_max: int
    columns: list[Column]
    table: dict[int, list[str]]
    shifts: list[ShiftRule]
    combine: dict[str, dict]
    results: dict[str, list]

    def column_for(self, diff: int) -> int:
        for i, col in enumerate(self.columns):
            if col.lo <= diff <= col.hi:
                return i
        raise ContentError(f"no CRT column for differential {diff}")


@dataclass
class RetreatSpec:
    away: tuple[str, ...]
    forbid: tuple


@dataclass
class ScoringRule:
    faction: str
    kind: str  # "streak" | "exit" | "control_at_end"
    points: Any
    who: Pred
    region: str | None = None
    turns: int | None = None
    sinks: tuple[str, ...] = ()
    objective: str | None = None


@dataclass
class FactionSpec:
    name: str
    advance_axis: tuple[str, int]


@dataclass
class UnitDef:
    id: str
    faction: str
    type: str
    parent: str | None
    echelon: str | None
    cf: int
    mf: int
    setup: dict


@dataclass
class Content:
    id: str
    name: str
    terrain: dict[str, TerrainType]
    unit_types: dict[str, UnitType]
    modes: dict[str, MovementMode]
    zoc: ZocPolicy
    combat: CombatSpec
    retreat: RetreatSpec
    scoring: list[ScoringRule]
    victory_levels: list[tuple[int, str]]
    draw_label: str
    factions: dict[str, FactionSpec]
    units: dict[str, UnitDef]
    turns: int
    sequence: list[tuple[str, str]]
    stacking_limit: int
    options: dict[str, bool]
    map_spec: dict
    render: dict = field(default_factory=dict)
    raw: dict = field(repr=False, default_factory=dict)

    def other_faction(self, faction: str) -> str:
        others = [f for f in self.factions if f != faction]
        if len(others) != 1:
            raise ContentError("other_faction() assumes exactly two factions")
        return others[0]


# ------------------------------------------------------------------ loading
def load_pack(path_or_name: str | Path) -> Content:
    p = Path(path_or_name)
    if not p.exists():
        p = PACKS_DIR / f"{path_or_name}.json"
    with open(p) as fh:
        return load_pack_dict(json.load(fh))


def raw_pack(name: str) -> dict:
    """Return a mutable copy of a pack's JSON (handy for variants and tests)."""
    with open(PACKS_DIR / f"{name}.json") as fh:
        return json.load(fh)


def _strip_comments(obj):
    if isinstance(obj, dict):
        return {k: _strip_comments(v) for k, v in obj.items() if not k.startswith("_")}
    if isinstance(obj, list):
        return [_strip_comments(v) for v in obj]
    return obj


def load_pack_dict(data: dict) -> Content:
    raw = copy.deepcopy(data)
    d = _strip_comments(data)

    terrain = {name: TerrainType(name, t.get("move_cost"), frozenset(t.get("tags", ())))
               for name, t in d["terrain"].items()}

    modes = {}
    for name, m in d["movement_modes"].items():
        rules = []
        for r in m.get("cost", []):
            kind = r["cost"] if isinstance(r["cost"], str) else "fixed"
            if kind not in COST_KINDS:
                raise ContentError(f"mode {name}: unknown cost kind {kind!r}")
            value = r["cost"] if isinstance(r["cost"], int) else None
            rules.append(CostRule(compile_pred(r.get("when", "always"), STEP_OPS), kind, value,
                                  bool(r.get("first_step_only", False))))
        modes[name] = MovementMode(
            name=name,
            kind=m.get("kind", "path"),
            layers=tuple(m.get("layers", ())),
            cost_rules=tuple(rules),
            budget=m.get("budget", "mf"),
            zoc_enter=m.get("zoc_enter", "stop"),
            requires=tuple(tuple(x) if isinstance(x, list) else (x,) for x in m.get("requires", ())),
            capacity_per_turn=m.get("capacity_per_turn"),
            option=m.get("option"),
            drop_target=compile_pred(m["target"], STEP_OPS) if "target" in m else None,
            from_sources=tuple(m["from_sources"]) if "from_sources" in m else None,
        )

    unit_types = {}
    for name, u in d["unit_types"].items():
        caps = tuple(Capability(**c) for c in u.get("capabilities", [{"role": "attack"}]))
        for mname in u["modes"]:
            if mname not in modes:
                raise ContentError(f"unit type {name}: unknown movement mode {mname!r}")
        unit_types[name] = UnitType(name, frozenset(u.get("tags", ())) | {name}, tuple(u["modes"]),
                                    u.get("exerts_zoc", True), caps)

    z = d["zoc"]
    zoc = ZocPolicy(
        exerted_by=compile_pred(z.get("exerted_by", "always"), UNIT_OPS),
        blocked_by=compile_pred(z["blocked_by"], STEP_OPS) if z.get("blocked_by") else None,
        exceptions=tuple(
            ZocException(compile_pred(e["who"], UNIT_OPS), e.get("extra_cost", 0),
                         tuple(tuple(c) if isinstance(c, list) else (c,) for c in e.get("constraints", ())),
                         e.get("option"))
            for e in z.get("exceptions", ())
        ),
    )

    c = d["combat"]
    columns = [Column(col["label"], col.get("min", float("-inf")), col.get("max", float("inf")))
               for col in c["columns"]]
    table = {int(k): v for k, v in c["table"].items()}
    for roll, row in table.items():
        if len(row) != len(columns):
            raise ContentError(f"CRT row {roll} has {len(row)} entries, expected {len(columns)}")
        for code in row:
            if code not in c["results"]:
                raise ContentError(f"CRT result {code!r} has no effect definition")
    combat = CombatSpec(
        diff_min=c["differential"]["min"], diff_max=c["differential"]["max"], columns=columns,
        table=table,
        shifts=[ShiftRule(s["stage"], compile_pred(s.get("when", "always"), COMBAT_OPS), s["value"],
                          s.get("option")) for s in c.get("shifts", [])],
        combine=c.get("combine", {"left": {"mode": "max"}, "right": {"mode": "sum"}}),
        results=c["results"],
    )

    r = d["retreat"]
    retreat = RetreatSpec(tuple(r.get("away", ())),
                          tuple(tuple(x) if isinstance(x, list) else (x,) for x in r.get("forbid", ())))

    scoring = []
    for s in d.get("scoring", []):
        scoring.append(ScoringRule(
            faction=s["faction"], kind=s["kind"], points=s["points"],
            who=compile_pred(s.get("who", "always"), UNIT_OPS), region=s.get("region"),
            turns=s.get("turns"), sinks=tuple(s.get("sinks", ())), objective=s.get("objective"),
        ))

    factions = {name: FactionSpec(name, tuple(f["advance_axis"])) for name, f in d["factions"].items()}

    for kind in ("sources", "sinks"):
        for name in d["map"].get(kind, {}):
            if not ID_RE.match(name):
                raise ContentError(f"{kind[:-1]} id {name!r} must match {ID_RE.pattern}")
    units = {}
    for u in d["units"]:
        if not ID_RE.match(u["id"]):
            raise ContentError(f"unit id {u['id']!r} must match {ID_RE.pattern}")
        if u["type"] not in unit_types:
            raise ContentError(f"unit {u['id']}: unknown type {u['type']!r}")
        if u["faction"] not in factions:
            raise ContentError(f"unit {u['id']}: unknown faction {u['faction']!r}")
        units[u["id"]] = UnitDef(u["id"], u["faction"], u["type"], u.get("parent"), u.get("echelon"),
                                 u["cf"], u["mf"], u["setup"])

    v = d["victory"]
    pack_id = d.get("id") or re.sub(r"[^A-Za-z0-9_]+", "_", d["name"]).strip("_").lower()
    if not ID_RE.match(pack_id) or "/" in pack_id:
        raise ContentError(f"pack id {pack_id!r} must match [A-Za-z0-9_]+")
    for code in d["combat"]["results"]:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", code):
            raise ContentError(f"result code {code!r} must match [A-Za-z0-9_-]+")
    return Content(
        id=pack_id, render=d.get("render", {}),
        name=d["name"], terrain=terrain, unit_types=unit_types, modes=modes, zoc=zoc, combat=combat,
        retreat=retreat, scoring=scoring,
        victory_levels=sorted(((lvl["min"], lvl["label"]) for lvl in v["levels"]), reverse=True),
        draw_label=v.get("draw_label", "Draw"), factions=factions, units=units, turns=d["turns"],
        sequence=[(s["faction"], s["phase"]) for s in d["sequence"]],
        stacking_limit=d.get("stacking_limit", 1), options=dict(d.get("options", {})),
        map_spec=d["map"], raw=raw,
    )
