"""Dynamic game state: unit positions, control, phase, per-turn bookkeeping."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from types import SimpleNamespace

from .graph import build_board
from .masks import StaticMasks


class IllegalAction(Exception):
    pass


@dataclass
class Unit:
    id: str
    faction: str
    type: str
    parent: str | None
    echelon: str | None
    cf: int
    mf: int
    available_turn: int = 1
    loc: str | None = None
    status: str = "off"  # "off" | "box" | "map" | "exited" | "eliminated" | "unused"


@dataclass
class ExitRecord:
    unit_id: str
    faction: str
    sink: str
    turn: int


class GameState:
    def __init__(self, content, options=None):
        self.content = content
        if options is None:
            options = [k for k, on in content.options.items() if on]
        unknown = set(options) - set(content.options)
        if unknown:
            raise ValueError(f"unknown optional rules: {sorted(unknown)}")
        self.options = set(options)
        terrain_tags = {n: t.tags for n, t in content.terrain.items()}
        self.board = build_board(content.map_spec, terrain_tags)
        self.masks = StaticMasks(self.board, content)
        clash = set(content.units) & set(self.board.nodes)
        if clash:
            raise ValueError(f"unit ids clash with node ids: {sorted(clash)}")
        self.turn = 1
        self.step = 0
        self.over = False
        self.units: dict[str, Unit] = {
            d.id: Unit(d.id, d.faction, d.type, d.parent, d.echelon, d.cf, d.mf,
                       d.setup.get("turn", 1))
            for d in content.units.values()
        }
        self.occupants: dict[str, list[str]] = defaultdict(list)
        self.control: dict[str, str] = {}
        self.exits: list[ExitRecord] = []
        self.streaks: dict[tuple[int, str], int] = {}
        self.latched: set[tuple[int, str]] = set()
        self.moved: set[str] = set()
        self.attacked: set[str] = set()
        self.defended: set[str] = set()
        self.mode_uses: Counter = Counter()
        self.log: list[tuple] = []

    # ---------------------------------------------------------- construction
    @classmethod
    def new_game(cls, content, options=None) -> "GameState":
        s = cls(content, options)
        for d in content.units.values():
            setup = d.setup
            if "option" in setup and setup["option"] not in s.options:
                s.units[d.id].status = "unused"
                continue
            s.place(d.id, setup["hex"] if "hex" in setup else setup["box"])
        return s

    @classmethod
    def blank(cls, content, options=None) -> "GameState":
        """Empty board; place units by hand (scenario editors, tests, RL resets)."""
        return cls(content, options)

    def recompute(self):
        """Call after changing the board (terrain, edges, tags)."""
        self.masks.recompute()

    # ------------------------------------------------------------- phases
    @property
    def faction(self) -> str:
        return self.content.sequence[self.step][0]

    @property
    def phase(self) -> str:
        return self.content.sequence[self.step][1]

    def set_phase(self, turn: int, faction: str, phase: str):
        self.turn = turn
        self.step = self.content.sequence.index((faction, phase))

    def enemy_of(self, faction: str) -> str:
        return self.content.other_faction(faction)

    # -------------------------------------------------------------- units
    def utype(self, unit: Unit):
        return self.content.unit_types[unit.type]

    def unit_ctx(self, unit: Unit) -> SimpleNamespace:
        return SimpleNamespace(unit=unit, unit_tags=self.utype(unit).tags)

    def units_at(self, node: str) -> list[Unit]:
        return [self.units[u] for u in self.occupants.get(node, [])]

    def faction_at(self, node: str) -> str | None:
        ids = self.occupants.get(node)
        return self.units[ids[0]].faction if ids else None

    def _lift(self, unit: Unit):
        if unit.loc is not None and unit.id in self.occupants.get(unit.loc, []):
            self.occupants[unit.loc].remove(unit.id)
            if not self.occupants[unit.loc]:
                del self.occupants[unit.loc]

    def place(self, uid: str, node: str):
        unit = self.units[uid]
        kind = self.board.nodes[node].kind
        if kind == "sink":
            raise IllegalAction("use movement to exit the map")
        self._lift(unit)
        unit.loc = node
        if kind == "hex":
            unit.status = "map"
            self.occupants[node].append(uid)
            self.control[node] = unit.faction
        else:
            unit.status = "box"

    def remove(self, uid: str, status: str):
        unit = self.units[uid]
        self._lift(unit)
        unit.loc = None
        unit.status = status
        self.log.append((self.turn, status, uid))

    def eliminate(self, uid: str):
        self.remove(uid, "eliminated")
