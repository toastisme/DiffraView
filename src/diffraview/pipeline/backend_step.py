"""
A chain step run by a DiffraLib backend other than DIALS (XDS, CCP4), or
by DiffraLib's DIALS backend for TOF data (tof_steps.py). It has the step
name and file labels of the DIALS step it replaces, so the chain, the UI and
the run record treat both the same. Its params are the backend's keywords
({keyword: value}); a node's one-off params file holds `KEYWORD= value`
lines (XDS) or `name=value` (CCP4, DIALS).

Torch-free.
"""

from __future__ import annotations

import os
from concurrent.futures import Future, ProcessPoolExecutor
from typing import Any

from diffralib.backend import StepInputs, run
from diffralib.kinds import ExperimentType, StepKind

from ..execution.steps import run_argv
from ..processing.manifest import EXPERIMENT_TYPE, XDS_ASCII_HKL, XSCALE_HKL
from .dataset_discovery import dataset_output_dir
from .graph_chain import get_backend
from .step import DataProcessingStep, StepResult
from .tof_steps import (
    TOF_RANGE_PARAM,
    TOF_STEPS,
    dials_metrics,
    run_export,
    run_symmetry,
    tof_scan_range,
)
from .tof_steps import params_from_inputs as tof_params

# step name -> (kind, {input slot: label(s), first found used}, {output slot: label})
STEPS: dict[str, tuple[StepKind, dict[str, str | tuple[str, ...]], dict[str, str]]] = {
    "spotfinder": (
        StepKind.FIND_SPOTS,
        {"experiments": "imported.expt"},
        {"experiments": "imported.expt", "reflections": "strong.refl"},
    ),
    "indexer": (
        StepKind.INDEX,
        {"experiments": "imported.expt", "reflections": "strong.refl"},
        {"experiments": "indexed.expt", "reflections": "indexed.refl"},
    ),
    "integrator": (
        StepKind.INTEGRATE,
        {
            "experiments": ("refined.expt", "indexed.expt"),
            "reflections": ("refined.refl", "indexed.refl"),
        },
        {
            "experiments": "integrated.expt",
            "reflections": "integrated.refl",
            "hkl": XDS_ASCII_HKL,
        },
    ),
    "scaler": (
        StepKind.SCALE,
        {
            "experiments": "integrated.expt",
            "reflections": "integrated.refl",
            "hkl": XDS_ASCII_HKL,
        },
        {"experiments": "scaled.expt", "reflections": "scaled.refl", "hkl": XSCALE_HKL},
    ),
    "exporter": (
        StepKind.EXPORT,
        {"experiments": "scaled.expt", "reflections": "scaled.refl", "hkl": XSCALE_HKL},
        {"hkl": "merged.mtz"},
    ),
}
# Inputs a step runs without
_OPTIONAL_INPUTS = {("exporter", "hkl")}


def _labels(label: str | tuple[str, ...]) -> tuple[str, ...]:
    return (label,) if isinstance(label, str) else label


def _execute(argv: list[str], cwd: str) -> tuple[str, str]:
    _, stdout, stderr = run_argv(argv, cwd)
    return stdout, stderr


def _steps(experiment_type: ExperimentType) -> dict:
    return STEPS if experiment_type == EXPERIMENT_TYPE else TOF_STEPS


def _run_backend_step(
    implementation: str,
    step_name: str,
    files: dict[str, str],
    params: dict[str, str],
    out_dir: str,
    notes: list[str],
    experiment_type: ExperimentType = EXPERIMENT_TYPE,
    space_group: str = "",
) -> StepResult:
    """Worker: build, run and collect the step; DIALS files keyed by label."""
    kind, _inputs, outputs = _steps(experiment_type)[step_name]
    backend = get_backend(implementation)
    try:
        params = dict(params)
        tof_range = params.pop(TOF_RANGE_PARAM, None)
        if tof_range and "scan_range" not in params:
            params["scan_range"] = tof_scan_range(files["experiments"], tof_range)
            notes = [*notes, f"[inputs] TOF range {tof_range} µs: images {params['scan_range']}"]
        backend.check_params(kind, params, experiment_type)
        if kind == StepKind.COSYM:
            return run_symmetry(files, params, out_dir, space_group, notes)
        tof = experiment_type != EXPERIMENT_TYPE
        if kind == StepKind.EXPORT and tof and implementation == "dials":
            return run_export(files, params, out_dir, notes)
        invocation = backend.build(kind, StepInputs(files), params, out_dir, experiment_type)
        result = run(backend, invocation, _execute)
    except (ValueError, OSError) as e:
        return StepResult(step=step_name, log_text="\n".join([*notes, f"{type(e).__name__}: {e}"]))
    log = "\n".join([*notes, result.output])
    if not result.success:
        return StepResult(step=step_name, log_text=log)
    output_files = {
        outputs[slot]: os.path.join(out_dir, artefact.path)
        for slot, artefact in result.artefacts.items()
        if slot in outputs
    }
    if kind == StepKind.FIND_SPOTS and outputs["reflections"] not in output_files:
        missing = "No reflections found"
        return StepResult(step=step_name, log_text=log if missing in log else f"{log}\n{missing}")
    from diffralib.driver_backend import output_metrics

    metrics = output_metrics(kind, result.output)
    if implementation == "dials":
        metrics = dials_metrics(kind, result.output)
    return StepResult(
        step=step_name, output_files=output_files, output_metrics=metrics, log_text=log
    )


class BackendStep(DataProcessingStep):
    def __init__(
        self,
        step_name: str,
        implementation: str,
        work_dir: str,
        options: dict[str, str] | None = None,
        experiment_type: ExperimentType = EXPERIMENT_TYPE,
    ):
        steps = _steps(experiment_type)
        if step_name not in steps:
            raise ValueError(f"{implementation} can't run {step_name}")
        self._step_name = step_name
        self.implementation = implementation
        self.experiment_type = experiment_type
        self._kind, self._inputs, self._outputs = steps[step_name]
        self._space_group = ""
        self._work_dir = os.path.abspath(work_dir)
        # Params set by the chain's options (e.g. determine_symmetry); params win
        self.options = dict(options or {})
        self.notes: list[str] = []

    @property
    def name(self) -> str:
        return self._step_name

    @property
    def input_files(self) -> set[str]:
        # The last alternative is the one always there, as validate_chain checks
        return {
            _labels(label)[-1]
            for slot, label in self._inputs.items()
            if (self._step_name, slot) not in _OPTIONAL_INPUTS
        }

    @property
    def output_files(self) -> set[str]:
        return set(self._outputs.values())

    def default_params(self) -> dict[str, str]:
        return {}

    def parse_params(self, text: str) -> dict[str, str]:
        if self.implementation == "xds":
            from diffralib.xds.inp import parse_keywords

            return parse_keywords(text)
        if self.implementation in ("ccp4", "dials", "mantid"):
            from diffralib.params import phil_to_params

            return phil_to_params(text)
        raise ValueError(f"No params file format for {self.implementation}")

    def resolve_params(self, inputs: Any, text: str | None) -> dict[str, str]:
        """The user inputs' keywords, then the node's params file (it wins)."""
        params, self.notes = self._params_from_inputs(inputs)
        params.update(self.options)
        if text:
            params.update(self.parse_params(text))
        return params

    def _params_from_inputs(self, inputs: Any) -> tuple[dict[str, str], list[str]]:
        """Known symmetry (ProcessingInputs) as keywords, and notes for the log."""
        if self.experiment_type != EXPERIMENT_TYPE:
            self._space_group = getattr(inputs, "space_group", "") or ""
            return tof_params(self._step_name, inputs, self.implementation)
        if self.implementation != "xds" or self._kind not in (StepKind.INDEX, StepKind.SCALE):
            return {}, []
        params: dict[str, str] = {}
        if self._kind == StepKind.SCALE:
            d_min = getattr(inputs, "d_min", None)
            d_max = getattr(inputs, "d_max", None)
            if d_min or d_max:
                params["INCLUDE_RESOLUTION_RANGE"] = f"{d_max or 999:g} {d_min or 0:g}"
            if getattr(inputs, "anomalous", False):
                params["FRIEDEL'S_LAW"] = "FALSE"
        space_group = getattr(inputs, "space_group", None)
        unit_cell = getattr(inputs, "unit_cell", None)
        if not space_group and not unit_cell:
            return params, []
        if not (space_group and unit_cell):
            return params, ["[inputs] XDS needs both a space group and a cell; neither used"]
        from cctbx import sgtbx

        number = sgtbx.space_group_info(space_group).type().number()
        cell = " ".join(f"{v:g}" for v in unit_cell)
        return {**params, "SPACE_GROUP_NUMBER": str(number), "UNIT_CELL_CONSTANTS": cell}, []

    def submit_to_pool(
        self,
        pool: ProcessPoolExecutor,
        dataset: Any,
        params: Any = None,
        upstream: StepResult | None = None,
    ) -> Future[StepResult]:
        files = {}
        for slot, labels in self._inputs.items():
            for label in _labels(labels):
                path = upstream.output_files.get(label) if upstream is not None else None
                path = path or getattr(dataset, label.replace(".", "_"), None)
                if path:
                    files[slot] = os.path.abspath(path)
                    break
        return pool.submit(
            _run_backend_step,
            self.implementation,
            self._step_name,
            files,
            dict(params or {}),
            dataset_output_dir(self._work_dir, dataset),
            list(self.notes),
            self.experiment_type,
            self._space_group,
        )
