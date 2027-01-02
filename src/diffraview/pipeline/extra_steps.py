"""
The xia2 steps around the main ones, each a node and Details tab of its own
(README "xia2 steps"). The engine (pipeline_runner._ExtraRunner) and the
Details view (`python -m diffraview.pipeline.extra_steps SPEC`, so Stop
kills it) run them with run_extra. DIALS is imported only as they run.
"""

from __future__ import annotations

import dataclasses
import json
import os
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from .beam_centre import (
    _check_indexing_symmetry,
    _search_beam_position,
    beam_search_summary,
    hkl_offset_summary,
)
from .dials_utils import run_dials_command
from .multi_crystal import (
    _cluster_sweeps,
    _reindex_space_group,
    _two_theta_refine,
    clusters_summary,
    two_theta_summary,
)
from .processing_inputs import ProcessingInputs
from .resolution_step import _estimate_resolution, cutoff_decision
from .step import StepResult
from .sweep_prep import (
    _detect_blanks,
    _estimate_gain,
    _remove_blanks,
    blanks_summary,
)
from .symmetry_step import _run_absences

# Step -> labels of the experiments and reflections it reads and passes on
FILES: dict[str, tuple[str, str | None]] = {
    "estimate_gain": ("imported.expt", None),
    "detect_blanks": ("imported.expt", "strong.refl"),
    "search_beam_position": ("imported.expt", "strong.refl"),
    "check_indexing_symmetry": ("indexed.expt", "indexed.refl"),
    "cluster": ("symmetrized.expt", "symmetrized.refl"),
    "estimate_resolution": ("scaled.expt", "scaled.refl"),
    "space_group": ("scaled.expt", "scaled.refl"),
    "two_theta_refine": ("scaled.expt", "scaled.refl"),
}
EXTRA_STEPS = tuple(FILES)

GAIN_PARAM = "spotfinder.threshold.dispersion.gain"
# Blank Images' own param: slice the blank images off
REMOVE_BLANKS = "remove_blanks"


@dataclass
class ExtraContext:
    work_dir: str
    tag: str
    inputs: ProcessingInputs = field(default_factory=ProcessingInputs)
    small_molecule: bool = False
    # Scales again with this d_min (Resolution Cutoff); None if nothing can
    rescale: Callable[[float], StepResult] | None = None


def _failed(step: str, note: str, log: str = "") -> StepResult:
    return StepResult(step=step, log_text=f"{note}\n\n{log}".rstrip())


def _noted(result: StepResult, note: str, **changes) -> StepResult:
    log = changes.pop("log_text", result.log_text) or ""
    return dataclasses.replace(result, log_text=f"{note}\n\n{log}".rstrip(), **changes)


def _is_true(value: str) -> bool:
    return value.strip().lower() in ("true", "yes", "1", "on")


def _n_experiments(expt: str) -> int:
    try:
        with open(expt) as f:
            return len(json.load(f).get("experiment", []))
    except (OSError, ValueError):
        return 0


def _gain(expt, refl, args, ctx):
    result = _estimate_gain(expt, ctx.work_dir, ctx.tag, tuple(args))
    gain = result.output_metrics.get("estimated_gain")
    if gain is None:
        return _failed("estimate_gain", "[gain] dials.estimate_gain failed", result.log_text)
    return _noted(
        result,
        f"[gain] estimated gain {gain:.2f}",
        output_files={"imported.expt": expt},
        output_descriptors={"params": {"find_spots": {GAIN_PARAM: f"{gain:g}"}}},
    )


def _blanks(expt, refl, args, ctx):
    remove = any(a.startswith(f"{REMOVE_BLANKS}=") and _is_true(a.split("=", 1)[1]) for a in args)
    detected = _detect_blanks(expt, refl)
    if "blanks" not in detected.output_descriptors:
        return _failed("detect_blanks", blanks_summary(detected, None))
    removed = None
    files = {"imported.expt": expt, "strong.refl": refl}
    if remove and detected.output_metrics.get("blank_images"):
        removed = _remove_blanks(
            expt, refl, detected.output_descriptors["blanks"], ctx.work_dir, ctx.tag
        )
        if "blank_images_removed" not in removed.output_metrics:
            return _failed(
                "detect_blanks", blanks_summary(detected, removed), removed.log_text
            )
        files.update(removed.output_files)
    elif remove:
        removed = StepResult(step="blanks", output_metrics={"blank_images_removed": 0.0})
    metrics = {**detected.output_metrics, **(removed.output_metrics if removed else {})}
    descriptors = {**detected.output_descriptors, **(removed.output_descriptors if removed else {})}
    return StepResult(
        step="detect_blanks",
        output_files=files,
        output_metrics=metrics,
        output_descriptors=descriptors,
        log_text=blanks_summary(detected, removed)
        + ("\n\n" + removed.log_text if removed and removed.log_text else ""),
    )


def _beam(expt, refl, args, ctx):
    result = _search_beam_position(expt, refl, ctx.work_dir, ctx.tag, tuple(args))
    note = beam_search_summary(result).replace("indexing with", "index with")
    if "imported.expt" not in result.output_files:
        return _failed("search_beam_position", note.splitlines()[0], result.log_text)
    return _noted(result, note, output_files={**result.output_files, "strong.refl": refl})


def _hkl(expt, refl, args, ctx):
    files = {"indexed.expt": expt, "indexed.refl": refl}
    if _n_experiments(expt) != 1:
        note = "[hkl offset] several experiments indexed together: not checked (as xia2)"
        return StepResult(step="check_indexing_symmetry", output_files=files, log_text=note)
    result = _check_indexing_symmetry(expt, refl, ctx.work_dir, ctx.tag, tuple(args))
    note = hkl_offset_summary(result)
    if "hkl_offset_applied" not in result.output_metrics:
        return _failed("check_indexing_symmetry", note.splitlines()[0], result.log_text)
    return _noted(result, note, output_files={**files, **result.output_files})


def _cluster(expt, refl, args, ctx):
    files = {"symmetrized.expt": expt, "symmetrized.refl": refl}
    if _n_experiments(expt) < 2:
        note = "[clusters] one sweep: nothing to cluster"
        return StepResult(step="cluster", output_files=files, log_text=note)
    result = _cluster_sweeps(expt, refl, ctx.work_dir, ctx.tag, tuple(args))
    note = clusters_summary(result)
    if "sweep_clusters" not in result.output_descriptors:
        return _failed("cluster", note.splitlines()[0], result.log_text)
    return _noted(result, note, output_files={**files, **result.output_files})


def _resolution(expt, refl, args, ctx):
    files = {"scaled.expt": expt, "scaled.refl": refl}
    inputs = ctx.inputs
    if inputs.d_min is not None:
        note = f"[resolution] d_min = {inputs.d_min:g} A given; no automatic cutoff"
        return StepResult(step="estimate_resolution", output_files=files, log_text=note)
    estimate = _estimate_resolution(
        expt, refl, ctx.work_dir, ctx.tag, [*inputs.resolution_args(), *args]
    )
    if not estimate.output_metrics:
        return _failed(
            "estimate_resolution", "[resolution] dials.estimate_resolution failed", estimate.log_text
        )
    d_min, note = cutoff_decision(estimate, inputs.resolution_labels())
    log = estimate.log_text or ""
    descriptors = dict(estimate.output_descriptors)
    if d_min is not None:
        if ctx.rescale is None:
            return _failed("estimate_resolution", f"{note}\nNo scale to run again.", log)
        recut = ctx.rescale(d_min)
        if "scaled.expt" not in recut.output_files:
            return _failed(
                "estimate_resolution",
                f"{note.splitlines()[0]}\n[resolution] the second scale failed",
                recut.log_text,
            )
        files = {"scaled.expt": recut.output_files["scaled.expt"],
                 "scaled.refl": recut.output_files["scaled.refl"]}
        descriptors["resolution_cutoff"] = d_min
        log = f"{log}\n\n{recut.log_text or ''}"
    for suffix in ("html", "json"):
        path = os.path.join(ctx.work_dir, f"{ctx.tag}_estimate_resolution.{suffix}")
        if os.path.isfile(path):
            files[f"estimate_resolution.{suffix}"] = path
    return StepResult(
        step="estimate_resolution",
        output_files=files,
        output_metrics=estimate.output_metrics,
        output_descriptors=descriptors,
        log_text=f"{note}\n\n{log}".rstrip(),
    )


def _space_group(expt, refl, args, ctx):
    given = ctx.inputs.space_group
    if given:
        result = _reindex_space_group(expt, refl, ctx.work_dir, ctx.tag, given, tuple(args))
        found = result.output_descriptors.get("space_group", given)
        note = f"[symmetry] space group given: {found}"
    else:
        result = _run_absences(
            expt, refl, ctx.work_dir, ctx.tag, ctx.small_molecule, tuple(args)
        )
        tested = " (screw axes and glide planes)" if ctx.small_molecule else ""
        found = result.output_descriptors.get("space_group", "")
        note = f"[symmetry] space group from systematic absences{tested}: {found}"
    if "scaled.expt" not in result.output_files:
        what = f"apply the given space group {given}" if given else "check systematic absences"
        return _failed("space_group", f"[symmetry] could not {what}", result.log_text)
    return _noted(result, note)


def _two_theta(expt, refl, args, ctx):
    result = _two_theta_refine(expt, refl, ctx.work_dir, ctx.tag, tuple(args))
    note = two_theta_summary(result)
    if not result.output_files or "unit_cell" not in result.output_descriptors:
        return _failed("two_theta_refine", note.splitlines()[0], result.log_text)
    return _noted(
        result,
        note,
        output_files={"scaled.expt": expt, "scaled.refl": refl, **result.output_files},
        output_descriptors={
            **result.output_descriptors,
            "refined_cell": result.output_descriptors["unit_cell"],
            "refined_cell_sd": result.output_descriptors.get("unit_cell_sd"),
        },
    )


_RUN = {
    "estimate_gain": _gain,
    "detect_blanks": _blanks,
    "search_beam_position": _beam,
    "check_indexing_symmetry": _hkl,
    "cluster": _cluster,
    "estimate_resolution": _resolution,
    "space_group": _space_group,
    "two_theta_refine": _two_theta,
}


def run_extra(
    step: str, expt: str, refl: str | None, args: Sequence[str], context: ExtraContext
) -> StepResult:
    """
    step on expt/refl with args (name=value). output_files has FILES[step]'s
    labels (the inputs, when passed on unchanged) and none when it failed;
    the log starts with a summary line.
    """
    try:
        result = _RUN[step](expt, refl, list(args), context)
    except Exception as exc:  # noqa: BLE001 - a failed step is reported, not raised
        result = _failed(step, f"{type(exc).__name__}: {exc}")
    return dataclasses.replace(result, step=step)


def succeeded(step: str, result: StepResult) -> bool:
    return FILES[step][0] in result.output_files


def summary(result: StepResult) -> str:
    return (result.log_text or "").split("\n\n", 1)[0]


# --- Details view: one step as its own process ------------------------------


def _rescale(spec: dict) -> Callable[[float], StepResult] | None:
    rescale = spec.get("rescale")
    if not rescale:
        return None

    def run(d_min: float) -> StepResult:
        work_dir = spec["work_dir"]
        out = {
            "scaled.expt": os.path.join(work_dir, f"{spec['tag']}_cut_scaled.expt"),
            "scaled.refl": os.path.join(work_dir, f"{spec['tag']}_cut_scaled.refl"),
        }
        argv = [
            *rescale["argv"],
            f"d_min={d_min:g}",
            f"output.experiments={out['scaled.expt']}",
            f"output.reflections={out['scaled.refl']}",
            f"output.log={os.path.join(work_dir, spec['tag'] + '_cut_scale.log')}",
            f"output.html={os.path.join(work_dir, spec['tag'] + '_cut_scale.html')}",
        ]
        ok, stdout, stderr = run_dials_command(argv, work_dir)
        files = {k: v for k, v in out.items() if ok and os.path.isfile(v)}
        return StepResult(step="scaler", output_files=files, log_text=stdout + stderr)

    return run


def main(spec_path: str) -> int:
    """Runs the step a JSON spec names (see processing/backend._run_extra)
    and writes its result and log."""
    with open(spec_path) as f:
        spec = json.load(f)
    context = ExtraContext(
        work_dir=spec["work_dir"],
        tag=spec["tag"],
        inputs=ProcessingInputs.from_wire(spec.get("inputs")),
        small_molecule=bool(spec.get("small_molecule")),
    )
    context.rescale = _rescale(spec)
    result = run_extra(spec["step"], spec["expt"], spec.get("refl"), spec["args"], context)
    with open(spec["log"], "w") as f:
        f.write(result.log_text or "")
    with open(spec["result"], "w") as f:
        json.dump(
            {
                "success": succeeded(spec["step"], result),
                "output_files": result.output_files,
                "metrics": result.output_metrics,
                "descriptors": result.output_descriptors,
                "summary": summary(result),
            },
            f,
        )
    print(result.log_text or "")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
