"""Hex grid geometry.

Geometry is only used to *generate* the adjacency layer of the board graph
(and to name hexes). Every rule after that works on the graph, so a
non-hex map (point-to-point, square grid, irregular areas) can be plugged
in by producing the same Board structure.
"""
from __future__ import annotations

from dataclasses import dataclass

# Neighbour offsets for flat-topped hexes in vertical columns, keyed by
# column parity (0 = even column, 1 = odd column).
#   even-q: even columns are shoved down half a hex
#   odd-q:  odd columns are shoved down half a hex
_EVEN_Q = {
    0: [(1, 1), (1, 0), (0, -1), (-1, 0), (-1, 1), (0, 1)],
    1: [(1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (0, 1)],
}
_ODD_Q = {
    0: [(1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (0, 1)],
    1: [(1, 1), (1, 0), (0, -1), (-1, 0), (-1, 1), (0, 1)],
}


@dataclass(frozen=True)
class OffsetHexGrid:
    """Rectangular offset-coordinate hex grid with CCRR-style ids."""

    cols: tuple[int, int]
    rows: tuple[int, int]
    parity: str = "even-q"
    id_format: str = "{col:02d}{row:02d}"

    def __post_init__(self):
        if self.parity not in ("even-q", "odd-q"):
            raise ValueError(f"unsupported parity {self.parity!r}")

    def hex_id(self, col: int, row: int) -> str:
        return self.id_format.format(col=col, row=row)

    def in_bounds(self, col: int, row: int) -> bool:
        return self.cols[0] <= col <= self.cols[1] and self.rows[0] <= row <= self.rows[1]

    def cells(self):
        for col in range(self.cols[0], self.cols[1] + 1):
            for row in range(self.rows[0], self.rows[1] + 1):
                yield col, row

    def neighbors(self, col: int, row: int):
        for c, r in self.all_neighbors(col, row):
            if self.in_bounds(c, r):
                yield c, r

    def all_neighbors(self, col: int, row: int):
        """Neighbours ignoring the map bounds (used for the off-map ring)."""
        table = _EVEN_Q if self.parity == "even-q" else _ODD_Q
        for dc, dr in table[col & 1]:
            yield col + dc, row + dr

    def ring(self):
        """The one-hex ring of off-map cells around the grid."""
        for col in range(self.cols[0] - 1, self.cols[1] + 2):
            for row in range(self.rows[0] - 1, self.rows[1] + 2):
                if not self.in_bounds(col, row):
                    yield col, row

    def shifted(self, col: int) -> bool:
        return (col % 2 == 0) if self.parity == "even-q" else (col % 2 == 1)

    def center(self, col: int, row: int, size: float = 1.0) -> tuple[float, float]:
        """Pixel centre of a flat-topped hex (unit size, origin at col 0, row 0)."""
        x = 1.5 * size * col
        y = 3 ** 0.5 * size * (row + (0.5 if self.shifted(col) else 0.0))
        return x, y

    def to_cube(self, col: int, row: int) -> tuple[int, int, int]:
        q = col
        if self.parity == "even-q":
            r = row - (col + (col & 1)) // 2
        else:
            r = row - (col - (col & 1)) // 2
        return q, r, -q - r

    def distance(self, a: tuple[int, int], b: tuple[int, int]) -> int:
        aq, ar, as_ = self.to_cube(*a)
        bq, br, bs = self.to_cube(*b)
        return max(abs(aq - bq), abs(ar - br), abs(as_ - bs))
