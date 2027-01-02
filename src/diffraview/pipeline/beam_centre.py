"""
Beam-centre checks for pipeline runs -- xia2's DialsIndexer
(Modules/Indexer/DialsIndexer.py):

- `dials.search_beam_position` between spot finding and indexing. xia2 runs
  it by default (`xia2.settings.trust_beam_centre = False`), indexes with the
  optimised geometry it writes, and carries on with the original when the
  search fails. Over 180 degrees with more than 20000 spots it searches the
  first 180 degrees only. **Off by default here**, the one xia2 default not
  copied: on the i19 301 data (18 sweeps of 5 degrees, 300-700 spots each)
  it moved the beam centre 2-66 px, the right cell came out of indexing for
  8 sweeps instead of 16, cosym dropped 8 sweeps instead of 1, and the
  cohort's CC1/2 = 0.3 limit fell from 0.59 to 1.04 A. xia2's own runs on
  that data moved it as far (up to 59 px). A wide sweep with a poor header
  beam centre is where it should help.
- `dials.check_indexing_symmetry grid=1 symop_threshold=0.7` after indexing,
  off by default (`dials.check_indexing_symmetry = False`, expert level 2),
  and skipped when several sweeps were indexed together. It scores Miller
  index offsets of up to +-1 (an off-by-one indexing, usually from a wrong
  beam centre); xia2 takes the offset with the best CC among those with at
  least half the most-populated offset's reflections and, when that is not
  (0, 0, 0), applies it with `dials.reindex hkl_offset=`.

Torch-free. Workers are module-level so they pickle under spawn.
"""

from __future__ import annotations

import os
import re

from .dials_utils import run_dials_command
from .step import StepResult

#: xia2 limits the beam search to 180 degrees on scans this busy.
SEARCH_MAX_DEG = 180.0
SEARCH_MAX_SPOTS = 20000

_SHIFT_RE = re.compile(r"^Shift:\s+(\S+),\s+(\S+)\s+mm\s+\((\S+),\s+(\S+)\s+px\)", re.MULTILINE)


def _search_image_range(imported_expt: str, strong_refl: str) -> tuple[int, int] | None:
    """xia2's 180-degree limit; None for the whole scan."""
    from dials.array_family import flex
    from dxtbx.model.experiment_list import ExperimentListFactory

    experiments = ExperimentListFactory.from_json_file(imported_expt, check_format=False)
    if len(experiments) != 1 or experiments[0].scan is None:
        return None
    scan = experiments[0].scan
    first, last = scan.get_image_range()
    width = scan.get_oscillation()[1]
    if (last - first) * width <= SEARCH_MAX_DEG:
        return None
    if len(flex.reflection_table.from_file(strong_refl)) <= SEARCH_MAX_SPOTS:
        return None
    return first, first + int(round(SEARCH_MAX_DEG / width)) - 1


def _search_beam_position(
    imported_expt: str,
    strong_refl: str,
    work_dir: str,
    dataset_name: str,
    extra_args: tuple[str, ...] = (),
) -> StepResult:
    """
    `dials.search_beam_position` at its defaults. output_files key
    `imported.expt` (the optimised geometry) on success; metrics
    `beam_shift_px` and `beam_shift_mm` (the largest shift when there are
    several).
    """
    out_expt = os.path.join(work_dir, f"{dataset_name}_optimised.expt")
    args = [
        "dials.search_beam_position",
        imported_expt,
        strong_refl,
        f"output.experiments={out_expt}",
        f"output.log={os.path.join(work_dir, f'{dataset_name}_search_beam_position.log')}",
    ]
    try:
        image_range = _search_image_range(imported_expt, strong_refl)
    except Exception:  # noqa: BLE001 -- the limit is an economy, not a requirement
        image_range = None
    if image_range is not None and not any(a.startswith("image_range=") for a in extra_args):
        args.append(f"image_range={image_range[0]},{image_range[1]}")
    args += extra_args
    success, stdout, stderr = run_dials_command(args, work_dir)
    log = stdout + stderr
    if not success or not os.path.exists(out_expt):
        return StepResult(step="beam_centre", log_text=log)
    shifts = [tuple(float(v) for v in m.groups()) for m in _SHIFT_RE.finditer(stdout)]
    metrics = {}
    if shifts:
        metrics["beam_shift_mm"] = max((dx * dx + dy * dy) ** 0.5 for dx, dy, _, _ in shifts)
        metrics["beam_shift_px"] = max((px * px + py * py) ** 0.5 for _, _, px, py in shifts)
    return StepResult(
        step="beam_centre",
        output_files={"imported.expt": out_expt},
        output_metrics=metrics,
        log_text=log,
    )


def beam_search_summary(result: StepResult) -> str:
    if "imported.expt" not in result.output_files:
        return (
            "[beam centre] dials.search_beam_position failed; indexing with the image header's "
            f"beam centre: {result.log_text.strip()[-300:]}"
        )
    shift = result.output_metrics.get("beam_shift_px")
    if shift is None:
        return "[beam centre] searched; indexing with the optimised geometry"
    return (
        f"[beam centre] moved {shift:.1f} px "
        f"({result.output_metrics['beam_shift_mm']:.2f} mm); indexing with the optimised geometry"
    )


# --- hkl offset ---------------------------------------------------------------


def parse_hkl_offsets(stdout: str) -> dict[tuple[int, int, int], tuple[float, float]]:
    """The `dH dK dL   Nref    CC` table -> {offset: (nref, cc)}."""
    lines = stdout.splitlines()
    table: dict[tuple[int, int, int], tuple[float, float]] = {}
    for i, line in enumerate(lines):
        if not line.strip().startswith("dH dK dL"):
            continue
        for row in lines[i + 1 :]:
            tokens = row.split()
            if len(tokens) != 5:
                break
            try:
                h, k, l_ = (int(t) for t in tokens[:3])
                nref, cc = float(tokens[3]), float(tokens[4])
            except ValueError:
                break
            table[(h, k, l_)] = (nref, cc)
        break
    return table


def best_hkl_offset(
    table: dict[tuple[int, int, int], tuple[float, float]],
) -> tuple[int, int, int] | None:
    """xia2's rule: highest CC among offsets with >= half the largest Nref."""
    if len(table) <= 1:
        return None
    max_nref = max(nref for nref, _ in table.values())
    best, best_cc = (0, 0, 0), 0.0
    for hkl, (nref, cc) in table.items():
        if nref < max_nref // 2:
            continue
        if cc > best_cc:
            best, best_cc = hkl, cc
    return best


def _check_indexing_symmetry(
    indexed_expt: str,
    indexed_refl: str,
    work_dir: str,
    dataset_name: str,
    extra_args: tuple[str, ...] = (),
) -> StepResult:
    """
    The check, and `dials.reindex hkl_offset=` when it finds an offset.
    output_files key `indexed.refl` only when reindexed; descriptor
    `hkl_offset` whenever an offset was chosen.
    """
    success, stdout, stderr = run_dials_command(
        [
            "dials.check_indexing_symmetry",
            indexed_expt,
            indexed_refl,
            "grid=1",
            "symop_threshold=0.7",
            f"output.log={os.path.join(work_dir, f'{dataset_name}_check_indexing_symmetry.log')}",
            *extra_args,
        ],
        work_dir,
    )
    log = stdout + stderr
    if not success:
        return StepResult(step="hkl_offset", log_text=log)
    offset = best_hkl_offset(parse_hkl_offsets(stdout))
    if offset is None:
        return StepResult(step="hkl_offset", output_metrics={"hkl_offset_applied": 0.0})
    if offset == (0, 0, 0):
        return StepResult(
            step="hkl_offset",
            output_metrics={"hkl_offset_applied": 0.0},
            output_descriptors={"hkl_offset": list(offset)},
        )
    out_refl = os.path.join(work_dir, f"{dataset_name}_offset.refl")
    success, stdout, stderr = run_dials_command(
        [
            "dials.reindex",
            indexed_refl,
            "hkl_offset={},{},{}".format(*offset),
            f"output.reflections={out_refl}",
            f"output.log={os.path.join(work_dir, f'{dataset_name}_reindex_offset.log')}",
        ],
        work_dir,
    )
    if not success or not os.path.exists(out_refl):
        return StepResult(
            step="hkl_offset",
            output_descriptors={"hkl_offset": list(offset)},
            log_text=log + stdout + stderr,
        )
    return StepResult(
        step="hkl_offset",
        output_files={"indexed.refl": out_refl},
        output_metrics={"hkl_offset_applied": 1.0},
        output_descriptors={"hkl_offset": list(offset)},
    )


def hkl_offset_summary(result: StepResult) -> str:
    offset = result.output_descriptors.get("hkl_offset")
    if "hkl_offset_applied" not in result.output_metrics and offset is None:
        return f"[hkl offset] check failed: {result.log_text.strip()[-300:]}"
    if offset is None:
        return "[hkl offset] too few offsets scored to decide; indexing kept"
    if tuple(offset) == (0, 0, 0):
        return "[hkl offset] none; indexing kept"
    label = "{:+d},{:+d},{:+d}".format(*offset)
    if "indexed.refl" in result.output_files:
        return f"[hkl offset] {label}; reflections reindexed (dials.reindex)"
    return f"[hkl offset] {label}, but dials.reindex failed; indexing kept"
