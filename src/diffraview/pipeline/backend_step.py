"""
A chain step run by a DiffraLib backend other than DIALS (e.g. XDS). It has
the step name and file labels of the DIALS step it replaces, so the chain,
the UI and the run record treat both the same. Its params are the
backend's keywords ({keyword: value}); a node's one-off params file holds
`KEYWORD= value` lines.

Torch-free.
"""

from __future__ import annotations

import os
import subprocess
from concurrent.futures import Future, ProcessPoolExecutor
from typing import Any

from diffralib.backend import StepInputs, run
from diffralib.kinds import StepKind

from .dataset_discovery import dataset_output_dir
from .graph_chain import get_backend
from .run_record import EXPERIMENT_TYPE
from .step import DataProcessingStep, StepResult

# step name -> (kind, {input slot: label}, {output slot: label})
STEPS: dict[str, tuple[StepKind, dict[str, str], dict[str, str]]] = {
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
        {"experiments": "refined.expt", "reflections": "refined.refl"},
        {"experiments": "integrated.expt", "reflections": "integrated.refl"},
    ),
}


def _execute(argv: list[str], cwd: str) -> tuple[str, str]:
    proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True)
    return proc.stdout, proc.stderr


def _run_backend_step(
    implementation: str,
    step_name: str,
    files: dict[str, str],
    params: dict[str, str],
    out_dir: str,
    notes: list[str],
) -> StepResult:
    """Worker: build, run and collect the step; DIALS files keyed by label."""
    kind, _inputs, outputs = STEPS[step_name]
    backend = get_backend(implementation)
    try:
        backend.check_params(kind, params, EXPERIMENT_TYPE)
        invocation = backend.build(kind, StepInputs(files), params, out_dir, EXPERIMENT_TYPE)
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
    metrics: dict[str, float] = {}
    if implementation == "xds":
        from diffralib.xds.backend import output_metrics

        metrics = output_metrics(kind, result.output)
    return StepResult(
        step=step_name, output_files=output_files, output_metrics=metrics, log_text=log
    )


class BackendStep(DataProcessingStep):
    def __init__(self, step_name: str, implementation: str, work_dir: str):
        if step_name not in STEPS:
            raise ValueError(f"{implementation} can't run {step_name}")
        self._step_name = step_name
        self.implementation = implementation
        self._kind, self._inputs, self._outputs = STEPS[step_name]
        self._work_dir = os.path.abspath(work_dir)
        self.notes: list[str] = []

    @property
    def name(self) -> str:
        return self._step_name

    @property
    def input_files(self) -> set[str]:
        return set(self._inputs.values())

    @property
    def output_files(self) -> set[str]:
        return set(self._outputs.values())

    def default_params(self) -> dict[str, str]:
        return {}

    def parse_params(self, text: str) -> dict[str, str]:
        if self.implementation == "xds":
            from diffralib.xds.inp import parse_keywords

            return parse_keywords(text)
        raise ValueError(f"No params file format for {self.implementation}")

    def resolve_params(self, inputs: Any, text: str | None) -> dict[str, str]:
        """The user inputs' keywords, then the node's params file (it wins)."""
        params, self.notes = self._params_from_inputs(inputs)
        if text:
            params.update(self.parse_params(text))
        return params

    def _params_from_inputs(self, inputs: Any) -> tuple[dict[str, str], list[str]]:
        """Known symmetry (ProcessingInputs) as keywords, and notes for the log."""
        if self.implementation != "xds" or self._kind != StepKind.INDEX:
            return {}, []
        space_group = getattr(inputs, "space_group", None)
        unit_cell = getattr(inputs, "unit_cell", None)
        if not space_group and not unit_cell:
            return {}, []
        if not (space_group and unit_cell):
            return {}, ["[inputs] XDS needs both a space group and a cell; neither used"]
        from cctbx import sgtbx

        number = sgtbx.space_group_info(space_group).type().number()
        cell = " ".join(f"{v:g}" for v in unit_cell)
        return {"SPACE_GROUP_NUMBER": str(number), "UNIT_CELL_CONSTANTS": cell}, []

    def submit_to_pool(
        self,
        pool: ProcessPoolExecutor,
        dataset: Any,
        params: Any = None,
        upstream: StepResult | None = None,
    ) -> Future[StepResult]:
        files = {}
        for slot, label in self._inputs.items():
            path = upstream.output_files.get(label) if upstream is not None else None
            path = path or getattr(dataset, label.replace(".", "_"), None)
            if path:
                files[slot] = os.path.abspath(path)
        return pool.submit(
            _run_backend_step,
            self.implementation,
            self._step_name,
            files,
            dict(params or {}),
            dataset_output_dir(self._work_dir, dataset),
            list(self.notes),
        )
