"""
Concrete DIALS refinement DataProcessingStep

submit_to_pool resolves its process inputs from the upstream StepResult's
output_files when given (e.g. the live paths from an indexer run earlier in
the same Pipeline step) and falls back to RefineDataset's own stored paths
otherwise (standalone use, e.g. refining an indexer run already on disk) —
this is plain data plumbing, no ML involved.

"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable
from concurrent.futures import Future, ProcessPoolExecutor
from dataclasses import dataclass
from typing import Any

from .dataset_discovery import dataset_output_dir
from .dials_utils import (
    DialsGpuOutOfMemory,
    cpu_fallback,
    dials_program,
    merge_phil_text,
    run_dials_command,
)
from .indexer_step import _logit, _uc_rmsd
from .result_cache import result_cache_path, run_cached
from .step import DataProcessingStep, StepResult

#: Up to 10% outlier rejection (`num_used >= 0.90 * num_indexed`) is treated as
#: normal crystallographic cleanup rather than penalised as data loss; rejecting
#: beyond 10% progressively reduces `inlier_logit` so aggressive `tukey`/`mcd`
#: settings cannot game `rmsd_x`/`rmsd_y`/`rmsd_z` by throwing away reflections.
INLIER_GRACE_FRACTION: float = 0.90


@dataclass
class RefineDataset:
    """
    One dataset to refine. indexed_expt/indexed_refl are fallback paths used
    when this step runs standalone (upstream=None, e.g. refining a prior
    indexer run from disk) — when chained after an indexer step in a
    Pipeline, the live paths from that step's StepResult.output_files take
    precedence.
    """

    name: str
    indexed_expt: str
    indexed_refl: str
    n_images: int
    oscillation_deg: float
    wavelength: float
    expected_unit_cell: tuple[float, float, float, float, float, float] | None = None
    # Training only: this dataset's output subdirectory under the step's
    # work_dir -- its input folder's path below the inputs' shared root
    # (dataset_discovery.output_subdirs), e.g. "A/rotations".
    # None writes to work_dir itself (pipeline runs, which are per dataset).
    output_subdir: str | None = None


def _default_phil_scope() -> Any:
    from dials.command_line.refine import working_phil as refine_phil_scope

    return refine_phil_scope


class RefinerStep(DataProcessingStep):
    """DIALS refinement step. See module docstring."""

    def __init__(
        self,
        work_dir: str,
        phil_scope_factory: Callable[[], Any] | None = None,
        in_process: bool = False,
        reuse_results: bool = False,
    ):
        """
        phil_scope_factory: no-arg callable returning a libtbx phil scope
            exposing `.extract()` and `.format(python_object=...)`. Defaults
            to DIALS's `dials.refine` `working_phil` (imported lazily, so this
            module and class can be constructed without DIALS installed);
            override with a stub in environments without DIALS available.
        in_process: run dials_gpu's refine as a function call inside the pool
            worker instead of a subprocess per job -- see SpotFinderStep's
            argument of the same name.
        """
        self._in_process = in_process
        # Training sets this: return a stored result for an identical job
        # (same worker, arguments and input files) instead of re-running
        # DIALS -- see result_cache.py. Pipeline runs leave it off.
        self._reuse_results = reuse_results
        self._phil_scope = (phil_scope_factory or _default_phil_scope)()
        # Absolute so worker functions' os.path.join(work_dir, ...) output
        # paths stay correct regardless of subprocess cwd (run_dials_command
        # runs with cwd=work_dir; a relative work_dir would otherwise get
        # doubled up against that cwd).
        self._work_dir = os.path.abspath(work_dir)

    @property
    def name(self) -> str:
        return "refiner"

    @property
    def input_files(self) -> set[str]:
        return {"indexed.expt", "indexed.refl"}


    @property
    def output_files(self) -> set[str]:
        return {"refined.expt", "refined.refl"}


    def default_params(self) -> Any:
        """Run with DIALS's own dials.refine CLI defaults — no tuning applied."""
        return self._phil_scope.extract()

    def parse_params(self, phil_text: str) -> Any:
        """
        Build a params object from a user-supplied one-off .phil file's text
        (see dials_utils.merge_phil_text), merged on top of this step's own
        defaults rather than replacing them.
        """
        return merge_phil_text(self._phil_scope, phil_text)


    def submit_to_pool(
        self,
        pool: ProcessPoolExecutor,
        dataset: RefineDataset,
        params: Any = None,
        upstream: StepResult | None = None,
    ) -> Future[StepResult]:
        if params is None:
            params = self.default_params()
        if upstream is not None:
            indexed_expt = upstream.output_files.get(
                "indexed.expt", getattr(dataset, "indexed_expt", "")
            )
            indexed_refl = upstream.output_files.get(
                "indexed.refl", getattr(dataset, "indexed_refl", "")
            )
        else:
            indexed_expt = getattr(dataset, "indexed_expt", "")
            indexed_refl = getattr(dataset, "indexed_refl", "")

        phil_text = self._phil_scope.format(python_object=params).as_str()
        expected_uc = getattr(dataset, "expected_unit_cell", None) or getattr(
            dataset, "unit_cell", None
        )
        out_dir = dataset_output_dir(self._work_dir, dataset)
        return pool.submit(
            run_cached,
            self._reuse_results,
            result_cache_path(out_dir, f"{dataset.name}_refiner"),
            [indexed_expt, indexed_refl],
            _run_refine,
            indexed_expt,
            indexed_refl,
            phil_text,
            out_dir,
            dataset.name,
            self._in_process,
            expected_uc,
        )


def _failed_refine_result(log_text: str) -> StepResult:
    return StepResult(
        step="refiner",
        output_metrics={
            "rmsd_x": 10.0,
            "rmsd_y": 10.0,
            "rmsd_z": 10.0,
            "inlier_logit": -4.5,
            "uc_rmsd": 10.0,
            "num_refined": 0.0,
        },
        log_text=log_text,
    )


def inlier_retention_logit(num_used: int, num_indexed: int) -> float:
    """
    Log-odds of the retained reflection fraction relative to
    `INLIER_GRACE_FRACTION * num_indexed` (clamped to `[-4.0, +4.0]`).

    Rejecting up to `1 - INLIER_GRACE_FRACTION` (10%) of indexed reflections
    receives no penalty (`+4.0` logit), allowing genuine outlier cleanup by
    `mcd`/`tukey`/`sauter_poon`, while over-rejecting reflections incurs a
    steep log-odds penalty that outweighs any fake in-sample RMSD reduction.
    """
    if num_indexed <= 0 or num_used <= 0:
        return _logit(0.0)
    denom = max(INLIER_GRACE_FRACTION * float(num_indexed), 1.0)
    retention = min(float(num_used) / denom, 1.0)
    return _logit(retention)


def _run_refine(
    indexed_expt: str,
    indexed_refl: str,
    phil_text: str,
    work_dir: str,
    dataset_name: str,
    in_process: bool = False,
    expected_unit_cell: tuple[float, ...] | None = None,
) -> StepResult:
    """
    Module-level so it's picklable under ProcessPoolExecutor(mp_context='spawn').

    Runs dials.refine as a subprocess, or with in_process as a dials_gpu
    function call in this worker (gpu_inprocess.refine), same rationale as
    spotfinder_step's _run_find_spots / indexer_step's _run_index: only the
    plain phil_text string crosses the pickle boundary, never a DIALS object.
    """
    os.makedirs(work_dir, exist_ok=True)
    refined_refl = os.path.join(work_dir, f"{dataset_name}_refined.refl")
    refined_expt = os.path.join(work_dir, f"{dataset_name}_refined.expt")

    program = dials_program("refine")
    if in_process:
        from . import gpu_inprocess

        try:
            success, stdout = gpu_inprocess.refine(
                indexed_expt, indexed_refl, phil_text, refined_expt, refined_refl
            )
            stderr = ""
        except DialsGpuOutOfMemory:
            in_process = False
            program = cpu_fallback(program)
    if not in_process:
        fd, phil_path = tempfile.mkstemp(suffix=".phil", dir=work_dir)
        with os.fdopen(fd, "w") as f:
            f.write(phil_text)

        try:
            success, stdout, stderr = run_dials_command(
                [
                    program,
                    indexed_expt,
                    indexed_refl,
                    phil_path,
                    f"output.reflections={refined_refl}",
                    f"output.experiments={refined_expt}",
                ],
                work_dir,
            )
        finally:
            os.unlink(phil_path)

    if not success:
        return _failed_refine_result(stdout + stderr)

    import numpy as np
    from dials.array_family import flex

    refined_table = flex.reflection_table.from_file(refined_refl)
    n_rows = len(refined_table)
    if n_rows > 0:
        indexed_mask = refined_table.get_flags(refined_table.flags.indexed).as_numpy_array()
        used_mask = refined_table.get_flags(
            refined_table.flags.used_in_refinement
        ).as_numpy_array()
    else:
        indexed_mask = np.zeros(0, dtype=bool)
        used_mask = np.zeros(0, dtype=bool)

    num_indexed = int(indexed_mask.sum())
    num_used = int(used_mask.sum())

    output_metrics: dict[str, float] = {
        "inlier_logit": inlier_retention_logit(num_used, num_indexed if num_indexed > 0 else n_rows),
        "num_refined": float(num_used),
    }

    try:
        obs = refined_table["xyzobs.px.value"].as_numpy_array()
        calc = refined_table["xyzcal.px"].as_numpy_array()
        if len(obs) > 0:
            if num_used > 0:
                sel = used_mask
            elif num_indexed > 0:
                sel = indexed_mask
            else:
                sel = np.ones(len(obs), dtype=bool)
            diff = obs[sel, :3] - calc[sel, :3]
            rmsd = (diff * diff).mean(axis=0) ** 0.5
            output_metrics["rmsd_x"] = float(rmsd[0])
            output_metrics["rmsd_y"] = float(rmsd[1])
            output_metrics["rmsd_z"] = float(rmsd[2])
    except KeyError:
        pass

    if expected_unit_cell is not None:
        try:
            from dxtbx.model.experiment_list import ExperimentListFactory

            experiments = ExperimentListFactory.from_json_file(refined_expt, check_format=False)
            if len(experiments) > 0 and experiments[0].crystal is not None:
                refined_cell = experiments[0].crystal.get_unit_cell().parameters()
                output_metrics["uc_rmsd"] = _uc_rmsd(refined_cell, expected_unit_cell)
        except Exception:
            pass

    return StepResult(
        step="refiner",
        output_files={"refined.expt": refined_expt, "refined.refl": refined_refl},
        output_metrics=output_metrics,
        log_text=stdout,
    )
