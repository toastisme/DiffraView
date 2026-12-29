"""
Known reference unit cells for training folders, and the "valid cell" test.

A folder of sweeps of one compound may carry `eigerXia2Process.csv`: the
beamline's xia2 processing of its sweeps (run with the compound's known cell
and space group), one row per sweep with `solved` and the refined cell. The
folder's reference cell is the per-parameter median of the solved rows.

`cells_match` is what `IndexerStep` reports as `valid_cell`. It compares
Niggli-reduced cells with angles folded to <= 90 deg: near 90 deg, reduction
can return 81 deg for a 99 deg cell (all-acute vs all-obtuse), and plain
`unit_cell.is_similar_to` then rejects equal cells. Sub- and supercells fail
on volume, which is the point: they are the common wrong answers.

Torch-free; cctbx is imported only when cells are compared.
"""

from __future__ import annotations

import csv
import os
import statistics
from dataclasses import dataclass, field

XIA2_CSV = "eigerXia2Process.csv"
CELL_KEYS = ("a", "b", "c", "alpha", "beta", "gamma")

#: Relative tolerance on edges and volume, absolute on angles (deg).
LENGTH_TOLERANCE = 0.05
ANGLE_TOLERANCE = 3.0

Cell = tuple[float, float, float, float, float, float]


@dataclass(frozen=True)
class ReferenceCell:
    cell: Cell
    space_group: str
    #: Image file basename -> whether xia2 solved that sweep.
    solved: dict[str, bool] = field(default_factory=dict)


def load_reference_cell(images_dir: str) -> ReferenceCell | None:
    """The folder's reference cell from its xia2 CSV, or None without one."""
    path = os.path.join(images_dir, XIA2_CSV)
    if not os.path.isfile(path):
        return None
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    solved: dict[str, bool] = {}
    cells: list[list[float]] = []
    groups: dict[str, int] = {}
    for row in rows:
        name = os.path.basename((row.get("data location") or "").strip())
        ok = (row.get("solved") or "").strip() == "True"
        if name:
            solved[name] = ok
        if not ok:
            continue
        try:
            cells.append([float(row[k]) for k in CELL_KEYS])
        except (KeyError, TypeError, ValueError):
            continue
        group = (row.get("space group") or "").strip()
        groups[group] = groups.get(group, 0) + 1
    if not cells:
        return None
    median = tuple(statistics.median(c[i] for c in cells) for i in range(6))
    space_group = max(groups, key=groups.get) if groups else ""
    return ReferenceCell(cell=median, space_group=space_group, solved=solved)


def load_reference_cells(images_dirs: list[str]) -> dict[str, ReferenceCell]:
    """Normalised folder path -> its reference cell, for folders that have one."""
    out = {}
    for d in images_dirs:
        ref = load_reference_cell(d)
        if ref is not None:
            out[os.path.normpath(d)] = ref
    return out


def _folded(cell: Cell) -> tuple[list[float], list[float], float]:
    from cctbx import uctbx

    uc = uctbx.unit_cell(tuple(cell)).niggli_cell()
    p = uc.parameters()
    return sorted(p[:3]), sorted(min(a, 180.0 - a) for a in p[3:]), uc.volume()


def cells_match(
    cell: Cell,
    reference: Cell,
    length_tolerance: float = LENGTH_TOLERANCE,
    angle_tolerance: float = ANGLE_TOLERANCE,
) -> bool:
    edges, angles, volume = _folded(cell)
    ref_edges, ref_angles, ref_volume = _folded(reference)
    return (
        all(abs(x - y) <= length_tolerance * y for x, y in zip(edges, ref_edges))
        and all(abs(x - y) <= angle_tolerance for x, y in zip(angles, ref_angles))
        and abs(volume - ref_volume) <= length_tolerance * ref_volume
    )
