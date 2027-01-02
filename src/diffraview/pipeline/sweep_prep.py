"""
Sweep preparation for pipeline runs -- what xia2's DialsIndexer does around
spot finding (xia2 Modules/Indexer/DialsIndexer.py, `_index_prepare`), plus
the overload part of its per-image integration report
(Schema/Interfaces/Integrater.py).

xia2's defaults, which these switches copy:
- Blank detection: on. `dials.detect_blanks` on each sweep's strong spots
  (2 degree bins, a bin with <= 10% of the busiest bin's spots is blank), and
  a warning per blank region.
- Blank removal: off (`xia2.settings.remove_blanks = False`).
- Gain estimation: off. xia2 runs `dials.estimate_gain` only when
  `xia2.settings.input.gain = Auto`; the default is None, i.e. the format's
  gain.
- Overloads: xia2's spot-finding saturation check is off by default
  (`general.check_for_saturated_pixels = False`), but its integration report
  always marks an image "O" when more than 1% of its reflections are
  overloaded. That report is what this module reproduces, from DIALS's own
  `overloaded` flag on the integrated reflections. It never changes the data.
- Masking: xia2 always runs `dials.generate_mask`, but with its default
  masking parameters that mask is empty. Nothing is done here; a user mask is
  part of user inputs (xia2_additions.md item 9).

Deliberate differences from xia2:
- Blank detection runs per experiment in this worker with
  `dials.util.detect_blanks.blank_counts_analysis` (the function
  `dials.detect_blanks` calls), because `dials.detect_blanks` asserts a single
  imageset and a folder-mode dataset can hold several sweeps.
- Blank regions come from the per-bin `blank` flags of
  `blank_counts_analysis`, not its `blank_regions`: DIALS's
  `blank_regions_from_sel` drops a blank final bin unless the bin before it
  is blank too (its end-of-sweep test reads `blank_sel[i - 1]`), and a blank
  tail is the commonest case. See `regions_from_bins`.
- Removal keeps each sweep's longest non-blank stretch (`dials.slice_sequence`).
  xia2 also keeps the other stretches of >= `min_images` as new sweeps; a
  DiffraProc dataset cannot grow sweeps mid-chain.

Torch-free. Workers are module-level so they pickle under spawn.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass

from .dials_utils import run_dials_command
from .step import StepResult

#: xia2's dials.detect_blanks settings (Handlers/Phil.py, `detect_blanks`).
PHI_STEP_DEG = 2.0
COUNTS_FRACTIONAL_LOSS = 0.1

#: xia2's `min_images`: a stretch shorter than this is not kept on its own.
MIN_IMAGES = 10

#: xia2's integration report marks an image overloaded above this fraction.
OVERLOAD_IMAGE_FRACTION = 0.01

_GAIN_RE = re.compile(r"Estimated gain:\s*([0-9.]+)")


@dataclass(frozen=True)
class SweepPrepOptions:
    """The Pipeline Setup switches. Defaults are xia2's, except the beam search."""

    detect_blanks: bool = True
    remove_blanks: bool = False
    estimate_gain: bool = False
    # beam_centre.py: dials.search_beam_position before indexing and
    # dials.check_indexing_symmetry after it. The search is xia2's one default
    # not copied: on the i19 5-degree wedges it moved the beam 2-66 px and
    # halved the sweeps indexed with the right cell (16 -> 8 of 18).
    search_beam_centre: bool = False
    check_indexing_symmetry: bool = False

    @classmethod
    def from_wire(cls, msg: dict) -> SweepPrepOptions:
        """Absent fields take the defaults above."""
        return cls(
            detect_blanks=msg.get("detectBlanks") is not False,
            remove_blanks=bool(msg.get("removeBlanks")),
            estimate_gain=bool(msg.get("estimateGain")),
            search_beam_centre=bool(msg.get("searchBeamCentre")),
            check_indexing_symmetry=bool(msg.get("checkIndexingSymmetry")),
        )


# --- gain -------------------------------------------------------------------


def _estimate_gain(
    imported_expt: str, work_dir: str, tag: str, extra_args: tuple[str, ...] = ()
) -> StepResult:
    """`dials.estimate_gain` (at its defaults, or with extra_args). Metric
    `estimated_gain` on success."""
    success, stdout, stderr = run_dials_command(
        ["dials.estimate_gain", imported_expt, *extra_args], work_dir
    )
    # It has no output.log parameter.
    with open(os.path.join(work_dir, f"{tag}_estimate_gain.log"), "w") as fh:
        fh.write(stdout + stderr)
    metrics: dict[str, float] = {}
    match = _GAIN_RE.search(stdout)
    if success and match:
        metrics["estimated_gain"] = float(match.group(1))
    return StepResult(step="gain", output_metrics=metrics, log_text=stdout + stderr)


def gain_summary(result: StepResult) -> str:
    gain = result.output_metrics.get("estimated_gain")
    if gain is None:
        return "[gain] dials.estimate_gain failed; spot finding uses the format's gain"
    return f"[gain] estimated gain {gain:.2f}, used for spot finding"


def phil_sets_gain(phil_text: str | None) -> bool:
    """True when a one-off spot-finding .phil sets the gain itself."""
    if not phil_text:
        return False
    return any(
        re.match(r"\s*(\S*\.)?gain\s*=", line.split("#", 1)[0]) for line in phil_text.splitlines()
    )


def set_spotfinder_gain(params, gain: float):
    params.spotfinder.threshold.dispersion.gain = gain
    return params


# --- blanks -----------------------------------------------------------------


def _non_blank_stretches(
    blank_regions: list[tuple[int, int]], array_range: tuple[int, int]
) -> list[tuple[int, int]]:
    """
    The complement of `blank_regions` within `array_range`, as half-open
    array-index ranges (xia2's arithmetic, without its off-by-one at the end).
    """
    start, end = array_range
    stretches = []
    cursor = start
    for b_start, b_end in sorted(blank_regions):
        b_start, b_end = max(b_start, start), min(b_end, end)
        if b_start > cursor:
            stretches.append((cursor, b_start))
        cursor = max(cursor, b_end)
    if cursor < end:
        stretches.append((cursor, end))
    return stretches


def keep_range(
    blank_regions: list[tuple[int, int]], array_range: tuple[int, int]
) -> tuple[int, int] | None:
    """
    The longest non-blank stretch, or None when nothing should be cut: no
    blanks, nothing left, or what is left is shorter than MIN_IMAGES (cutting
    a sweep down to a few images loses more than the blanks cost).
    """
    if not blank_regions:
        return None
    stretches = _non_blank_stretches(blank_regions, array_range)
    if not stretches:
        return None
    best = max(stretches, key=lambda r: r[1] - r[0])
    if best == tuple(array_range) or best[1] - best[0] < MIN_IMAGES:
        return None
    return best


def regions_from_bins(
    blank: list[bool], xlow: list[float], xhigh: list[float]
) -> list[tuple[int, int]]:
    """Runs of blank bins -> half-open array-index ranges, ends rounded outwards."""
    regions: list[tuple[int, int]] = []
    start = None
    for i, is_blank in enumerate(blank):
        if is_blank and start is None:
            start = math.floor(xlow[i])
        if start is not None and (not is_blank or i == len(blank) - 1):
            end = xhigh[i] if is_blank else xlow[i]
            regions.append((start, math.ceil(end)))
            start = None
    return regions


def _image_label(region: tuple[int, int]) -> str:
    """Array-index half-open range -> 1-based inclusive image numbers."""
    return f"{region[0] + 1}-{region[1]}"


def _detect_blanks(imported_expt: str, strong_refl: str) -> StepResult:
    """
    Blank regions per experiment, xia2's settings. Descriptor `blanks`: one
    entry per experiment, `{"array_range": [a, b], "blank_regions": [[s, e],
    ...]}` (array indices, half-open). Metric `blank_images`.
    """
    from dials.array_family import flex
    from dials.util import detect_blanks
    from dxtbx.model.experiment_list import ExperimentListFactory

    experiments = ExperimentListFactory.from_json_file(imported_expt, check_format=False)
    table = flex.reflection_table.from_file(strong_refl)
    entries = []
    n_blank = 0
    lines = []
    for i_expt, expt in enumerate(experiments):
        scan = expt.scan
        if scan is None or expt.is_still():
            entries.append(None)
            continue
        array_range = tuple(int(v) for v in scan.get_array_range())
        refl = table.select(table["id"] == i_expt)
        if len(refl) == 0:
            regions = [array_range]
        else:
            result = detect_blanks.blank_counts_analysis(
                refl, scan, phi_step=PHI_STEP_DEG, fractional_loss=COUNTS_FRACTIONAL_LOSS
            )
            bins = result["data"][0]
            regions = regions_from_bins(bins["blank"], bins["xlow"], bins["xhigh"])
        entries.append({"array_range": list(array_range), "blank_regions": regions})
        for region in regions:
            n_blank += region[1] - region[0]
            lines.append(f"sweep {i_expt}: potential blank images {_image_label(region)}")
    return StepResult(
        step="blanks",
        output_metrics={"blank_images": float(n_blank)},
        output_descriptors={"blanks": entries},
        log_text="\n".join(lines),
    )


def _remove_blanks(
    imported_expt: str,
    strong_refl: str,
    entries: list[dict | None],
    work_dir: str,
    dataset_name: str,
) -> StepResult:
    """
    `dials.slice_sequence` each sweep to its keep_range (whole sweep when
    there is none). Writes `<name>_trimmed.expt/.refl`; output_files keys
    `imported.expt`/`strong.refl` so the indexer can take them as they are.
    Metric `blank_images_removed`.
    """
    ranges = []
    removed = 0
    for entry in entries:
        if entry is None:
            return StepResult(step="blanks", log_text="cannot slice a still")
        array_range = tuple(entry["array_range"])
        kept = keep_range([tuple(r) for r in entry["blank_regions"]], array_range) or array_range
        removed += (array_range[1] - array_range[0]) - (kept[1] - kept[0])
        ranges.append(kept)
    if removed == 0:
        return StepResult(step="blanks", output_metrics={"blank_images_removed": 0.0})
    out_expt = os.path.join(work_dir, f"{dataset_name}_trimmed.expt")
    out_refl = os.path.join(work_dir, f"{dataset_name}_trimmed.refl")
    args = ["dials.slice_sequence", imported_expt, strong_refl]
    args += [f"image_range={a + 1},{b}" for a, b in ranges]
    args += [
        f"output.experiments={out_expt}",
        f"output.reflections={out_refl}",
    ]
    success, stdout, stderr = run_dials_command(args, work_dir)
    if not success or not (os.path.exists(out_expt) and os.path.exists(out_refl)):
        return StepResult(step="blanks", log_text=stdout + stderr)
    return StepResult(
        step="blanks",
        output_files={"imported.expt": out_expt, "strong.refl": out_refl},
        output_metrics={"blank_images_removed": float(removed)},
        output_descriptors={"kept_ranges": [list(r) for r in ranges]},
        log_text=stdout + stderr,
    )


def blanks_summary(detected: StepResult, removed: StepResult | None) -> str:
    if "blanks" not in detected.output_descriptors:
        return f"[blanks] detection failed: {detected.log_text.strip()[-300:]}"
    n_blank = int(detected.output_metrics.get("blank_images", 0))
    if n_blank == 0:
        return "[blanks] no blank images"
    line = f"[blanks] {n_blank} potentially blank image(s): " + "; ".join(
        detected.log_text.splitlines()
    )
    if removed is None:
        return line + " (not removed)"
    if "blank_images_removed" not in removed.output_metrics:
        return line + f"; removal failed: {removed.log_text.strip()[-300:]}"
    n_removed = int(removed.output_metrics["blank_images_removed"])
    if n_removed == 0:
        return line + f" (not removed: under {MIN_IMAGES} images would be left)"
    kept = "; ".join(_image_label(tuple(r)) for r in removed.output_descriptors["kept_ranges"])
    return line + f"; removed {n_removed}, indexing images {kept}"


# --- overloads --------------------------------------------------------------


def _overload_report(integrated_expt: str, integrated_refl: str) -> StepResult:
    """
    Metrics `overloaded_fraction` (of integrated reflections) and
    `overloaded_images` (images with more than OVERLOAD_IMAGE_FRACTION of
    their reflections overloaded, xia2's "O").
    """
    from dials.array_family import flex

    table = flex.reflection_table.from_file(integrated_refl)
    table = table.select(table.get_flags(table.flags.integrated, all=False))
    n = len(table)
    if n == 0:
        return StepResult(step="overloads", log_text="no integrated reflections")
    over = table.get_flags(table.flags.overloaded)
    frames = flex.floor(table["xyzcal.px"].parts()[2]).iround()
    keys = table["id"] * 1_000_000 + frames
    totals: dict[int, int] = {}
    overs: dict[int, int] = {}
    for key, is_over in zip(keys, over):
        totals[key] = totals.get(key, 0) + 1
        if is_over:
            overs[key] = overs.get(key, 0) + 1
    bad_images = sum(1 for k, c in overs.items() if c > OVERLOAD_IMAGE_FRACTION * totals[k])
    n_over = over.count(True)
    return StepResult(
        step="overloads",
        output_metrics={
            "overloaded_fraction": n_over / n,
            "overloaded_images": float(bad_images),
        },
        log_text=f"{n_over} of {n} integrated reflections overloaded",
    )


def overloads_summary(result: StepResult) -> str:
    if "overloaded_fraction" not in result.output_metrics:
        return f"[overloads] not checked: {result.log_text.strip()[-300:]}"
    m = result.output_metrics
    line = f"[overloads] {result.log_text}"
    n_images = int(m["overloaded_images"])
    if n_images:
        line += (
            f"; WARNING: {n_images} image(s) with over "
            f"{OVERLOAD_IMAGE_FRACTION:.0%} overloaded (xia2's 'O')"
        )
    return line
