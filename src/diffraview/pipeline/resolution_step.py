"""
High-resolution cutoff after scaling -- xia2's resolution step (see xia2's
Modules/Scaler/CommonScaler.py, `assess_resolution_limits`).

xia2 scales, runs `dials.estimate_resolution` on the scaled data (CC1/2 = 0.3
on a tanh fit, its default criterion), and scales again with `d_min` set to
that limit when it lies inside the data. Without it a pipeline run scales to
the detector edge, and the outer shells are noise.

Deliberate differences from xia2:
- The limit is estimated over everything one `dials.scale` merged (a folder's
  cohort in per-image mode), not per sweep: DiffraProc's sweeps are often 5
  degree wedges, too little data for a fit on their own. xia2 then takes the
  most permissive of its per-sweep limits; on one merged estimate the two
  agree.
- xia2 keeps every reflection in small-molecule mode (`keep_all_reflections`
  defaults to true there). DiffraProc does not know which kind of sample it
  has, so the pipeline's "Apply Resolution Cutoff" switch decides.

Torch-free. Workers are module-level so they pickle under spawn.
"""

from __future__ import annotations

import os
import re

from .dials_utils import run_dials_command
from .step import StepResult

#: dials.estimate_resolution's stdout lines for the criteria xia2 uses: CC1/2
#: always, Mn(I/sigma) and I/sigma when asked for (processing_inputs.py).
_LIMIT_RE = re.compile(r"^Resolution (cc_half|Mn\(I/sig\)|I/sig):\s+([0-9.]+)", re.MULTILINE)

#: A limit within this fraction of the data's own edge is not worth a second
#: dials.scale: CC1/2 stays above 0.3 (near enough) to the edge.
EDGE_TOLERANCE = 0.02


def _data_d_min(scaled_refl: str) -> float | None:
    """Highest resolution among the reflections dials.scale kept."""
    from dials.array_family import flex

    table = flex.reflection_table.from_file(scaled_refl)
    if "d" not in table or len(table) == 0:
        return None
    bad = table.get_flags(table.flags.bad_for_scaling, all=False)
    kept = table.select(~bad)
    if len(kept) == 0:
        return None
    return float(flex.min(kept["d"]))


def _estimate_resolution(
    scaled_expt: str,
    scaled_refl: str,
    work_dir: str,
    tag: str,
    criteria: list[str] | None = None,
) -> StepResult:
    """
    `dials.estimate_resolution` at its defaults (CC1/2 = 0.3, as xia2), or
    with `criteria` (e.g. ["cc_half=0.5", "misigma=1"], xia2's resolution
    inputs). With several criteria the most conservative limit (largest d)
    wins, as in xia2. Metrics: `d_min_estimate` (absent when there is none)
    and `d_min_data`; descriptor `criterion` names the deciding one.
    """
    success, stdout, stderr = run_dials_command(
        [
            "dials.estimate_resolution",
            scaled_expt,
            scaled_refl,
            f"output.log={os.path.join(work_dir, f'{tag}_estimate_resolution.log')}",
            f"output.html={os.path.join(work_dir, f'{tag}_estimate_resolution.html')}",
            f"output.json={os.path.join(work_dir, f'{tag}_estimate_resolution.json')}",
            *(criteria or []),
        ],
        work_dir,
    )
    log = stdout + stderr
    metrics: dict[str, float] = {}
    descriptors: dict[str, str] = {}
    limits = [(float(m.group(2)), m.group(1)) for m in _LIMIT_RE.finditer(stdout)]
    if success and limits:
        d_est, criterion = max(limits)
        metrics["d_min_estimate"] = d_est
        descriptors["criterion"] = criterion
    try:
        d_data = _data_d_min(scaled_refl)
    except Exception as exc:  # noqa: BLE001
        log += f"\ncould not read the scaled data's resolution: {exc}"
        d_data = None
    if d_data is not None:
        metrics["d_min_data"] = d_data
    return StepResult(
        step="resolution", output_metrics=metrics, output_descriptors=descriptors, log_text=log
    )


def cutoff_decision(
    estimate: StepResult, labels: dict[str, str] | None = None
) -> tuple[float | None, str]:
    """(d_min to scale again with, or None to keep everything; a log line).
    `labels` names each criterion in the line (dials' name -> e.g.
    "CC1/2 = 0.5"); the default is xia2's CC1/2 = 0.3."""
    labels = {"cc_half": "CC1/2 = 0.3", **(labels or {})}
    d_est = estimate.output_metrics.get("d_min_estimate")
    d_data = estimate.output_metrics.get("d_min_data")
    if d_est is None:
        tail = "\n".join((estimate.log_text or "").rstrip().splitlines()[-5:])
        return None, f"[resolution] no CC1/2 limit could be estimated; keeping all data\n{tail}"
    label = labels.get(estimate.output_descriptors.get("criterion", "cc_half"), labels["cc_half"])
    if d_data is not None and d_est <= d_data * (1.0 + EDGE_TOLERANCE):
        name, _, value = label.partition(" = ")
        return None, (
            f"[resolution] {name} stays above {value} to the edge of the data "
            f"({d_data:.2f} A); no cutoff"
        )
    edge = f" (data to {d_data:.2f} A)" if d_data is not None else ""
    return d_est, (
        f"[resolution] {label} at {d_est:.2f} A{edge}: scaled again with d_min={d_est:.2f}"
    )
