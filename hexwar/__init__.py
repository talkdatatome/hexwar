"""hexwar: a data-driven, graph-based engine for hex-and-counter wargames.

Layers
------
1. Topology  -- graph.Board (nodes, layered edges, virtual sources/sinks)
2. Content   -- content.Content loaded from a JSON pack (all rule data)
3. Engine    -- masks / movement / combat / scoring / game (fixed primitives)
"""
from .combat import CombatOdds, CombatReport, odds, resolve, retreat_paths
from .content import Content, load_pack, load_pack_dict, raw_pack
from .game import end_phase, enforce_stacking
from .graph import Board, StaleBoardError, build_board
from .masks import StaticMasks
from .match import Match, ReplayMismatch
from . import notation
from .movement import Route, can_move, legal_moves, move
from .relations import engaged, zoc_nodes
from .scoring import score, victory
from .state import GameState, IllegalAction

__all__ = [
    "Board", "build_board", "StaleBoardError", "StaticMasks", "Content", "load_pack",
    "load_pack_dict", "raw_pack", "GameState", "IllegalAction", "Route", "legal_moves", "move",
    "can_move", "zoc_nodes", "engaged", "CombatOdds", "CombatReport", "odds", "resolve",
    "retreat_paths", "Match", "ReplayMismatch", "notation", "score", "victory", "end_phase", "enforce_stacking",
]
