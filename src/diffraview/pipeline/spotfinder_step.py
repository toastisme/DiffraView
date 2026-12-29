"""
Concrete DIALS spotfinder DataProcessingStep: imported.expt -> (imported.expt,
strong.refl) via `dials.find_spots`, optionally tuned by an attached
optimizer's recommended threshold/filter parameters.

Reference implementation exercising the full generic interface end to end:
input_files/output_files/output_metrics/output_descriptors contracts, a
default_params() that lets the step run with zero optimization attached, and
a picklable module-level submit_to_pool worker that shells out to
dials.find_spots.

SpotFinderStep is plain Python + DIALS. Its action space and observation
for training are in ml_steps.SpotFinderMLStep.

"""

from __future__ import annotations

import contextlib
import math
import os
import tempfile
from collections.abc import Callable
from concurrent.futures import Future, ProcessPoolExecutor
from dataclasses import dataclass
from typing import Any

import numpy as np

from .dataset_discovery import dataset_output_dir
from .dials_utils import (
    DialsGpuOutOfMemory,
    cpu_fallback,
    dials_program,
    merge_phil_text,
    run_dials_command,
)
from .result_cache import result_cache_path, run_cached
from .step import DataProcessingStep, StepResult


@dataclass
class ExptDataset:
    """One imported DIALS experiment to run spotfinding on."""

    name: str
    imported_expt: str  # path to the imported.expt file
    n_images: int
    oscillation_deg: float
    wavelength: float
    unit_cell: tuple[float, float, float, float, float, float] | None = None
    expected_spots: float | None = None
    # Which group of related images (one input folder) this belongs to --
    # read only by cohort steps, which scale each group separately. None =
    # everything is one group. See dataset_discovery.cohort_labels.
    cohort: str | None = None
    # Training only: this dataset's output subdirectory under the step's
    # work_dir -- its input folder's path below the inputs' shared root
    # (dataset_discovery.output_subdirs), e.g. "A/rotations".
    # None writes to work_dir itself (pipeline runs, which are per dataset).
    output_subdir: str | None = None


def _default_phil_scope() -> Any:
    from dials.command_line.find_spots import phil_scope as find_spots_phil_scope

    return find_spots_phil_scope


class SpotFinderStep(DataProcessingStep):
    """DIALS spotfinding step. See module docstring."""

    def __init__(
        self,
        work_dir: str,
        phil_scope_factory: Callable[[], Any] | None = None,
        in_process: bool = False,
        reuse_results: bool = False,
        save_shoeboxes: bool = True,
    ):
        """
        phil_scope_factory: no-arg callable returning a libtbx phil scope
            exposing `.extract()` and `.format(python_object=...)`. Defaults
            to DIALS's real find_spots phil_scope (imported lazily, so this
            module and class can be constructed without DIALS installed);
            override with a stub in environments without DIALS available.
        in_process: run dials_gpu's find_spots as a function call inside the
            pool worker instead of a subprocess per job (see gpu_inprocess.py).
            Set by training when dials_gpu is in use; the pipeline path leaves
            it off because the UI reads each step's dials.find_spots.log, which
            only the command line writes.
        """
        self._in_process = in_process
        # Training sets this: return a stored result for an identical job
        # (same worker, arguments and input files) instead of re-running
        # DIALS -- see result_cache.py. Pipeline runs leave it off.
        self._reuse_results = reuse_results
        # Shoeboxes are what dials.integrate needs from these reflections
        # (they ride through indexed.refl and refined.refl), so they are kept
        # by default, as dials.find_spots itself does. Only a caller whose
        # output never reaches integration -- spot-finder-only training's own
        # rollouts -- turns them off, for a much smaller strong.refl.
        self.save_shoeboxes = save_shoeboxes
        self._phil_scope = (phil_scope_factory or _default_phil_scope)()
        # Absolute so worker functions' os.path.join(work_dir, ...) output
        # paths stay correct regardless of subprocess cwd (run_dials_command
        # runs with cwd=work_dir; a relative work_dir would otherwise get
        # doubled up against that cwd).
        self._work_dir = os.path.abspath(work_dir)

    @property
    def name(self) -> str:
        return "spotfinder"

    @property
    def input_files(self) -> set[str]:
        return {"imported.expt"}


    @property
    def output_files(self) -> set[str]:
        return {"imported.expt", "strong.refl"}

    @property
    def output_descriptors(self) -> set[str]:
        return {"reflection_pointcloud"}


    def default_params(self) -> Any:
        """Run with DIALS's own find_spots defaults — no tuning applied."""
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
        dataset: ExptDataset,
        params: Any = None,
        upstream: StepResult | None = None,
    ) -> Future[StepResult]:
        if params is None:
            params = self.default_params()
        imported_expt = (
            upstream.output_files.get("imported.expt", dataset.imported_expt)
            if upstream is not None
            else dataset.imported_expt
        )
        # Serialize to phil text in the main process so only a plain string
        # (not the params object) needs to be picklable for the spawn worker.
        phil_text = self._phil_scope.format(python_object=params).as_str()
        expected_spots = getattr(dataset, "expected_spots", None)
        out_dir = dataset_output_dir(self._work_dir, dataset)
        return pool.submit(
            run_cached,
            self._reuse_results,
            result_cache_path(out_dir, f"{dataset.name}_spotfinder"),
            [imported_expt],
            _run_find_spots,
            imported_expt,
            phil_text,
            out_dir,
            dataset.name,
            dataset.unit_cell,
            self._in_process,
            expected_spots,
            self.save_shoeboxes,
        )


#: Logit clamp margin (`1 / (1 + exp(4.0)) ~= 0.018`) so every working run
#: scores in `[-4.0, +4.0]`, strictly above `FAILED_STEP_REWARD` (-4.5) and
#: without a +13.82 spike at ratio == 1.
LOGIT_EPS: float = 1.0 / (1.0 + math.exp(4.0))


def f1_logit(num_spots: int, num_expected: float | None) -> float:
    """Public: training_session.py recomputes a *baseline* f1_logit with this.

    The defaults-baseline find_spots necessarily runs before the reference unit
    cell exists (the cell comes out of the index run that follows it). Uses a
    symmetric count-matching ratio against `num_expected` (defaulting to 500.0
    when no cell or baseline anchor is available) so both under-picking (0
    spots) and runaway over-picking (millions of noise spots) are penalised,
    clamped to `[LOGIT_EPS, 1 - LOGIT_EPS]` (`[-4.0, +4.0]`).
    """
    if num_spots <= 0:
        ratio = LOGIT_EPS
    else:
        target = float(num_expected) if (num_expected is not None and num_expected > 0) else 500.0
        ratio = 1.0 - abs(float(num_spots) - target) / max(float(num_spots), target, 1.0)
    ratio = min(max(ratio, LOGIT_EPS), 1.0 - LOGIT_EPS)
    return math.log(ratio / (1.0 - ratio))


#: Back-compat alias for the module-private name this used to have.
_f1_logit = f1_logit


def unit_cell_volume(unit_cell: tuple[float, ...]) -> float:
    """True triclinic unit-cell volume in A^3 from (a, b, c[, alpha, beta, gamma])."""
    a, b, c = float(unit_cell[0]), float(unit_cell[1]), float(unit_cell[2])
    if len(unit_cell) >= 6:
        ca = math.cos(math.radians(float(unit_cell[3])))
        cb = math.cos(math.radians(float(unit_cell[4])))
        cg = math.cos(math.radians(float(unit_cell[5])))
        radicand = max(1.0 - ca * ca - cb * cb - cg * cg + 2.0 * ca * cb * cg, 1e-4)
        return max(a * b * c * math.sqrt(radicand), 1.0)
    return max(a * b * c, 1.0)


def expected_spot_count(unit_cell: tuple[float, ...]) -> float:
    """
    Expected spot count estimate from the triclinic unit-cell volume.
    """
    return max(unit_cell_volume(unit_cell) / 50.0, 1.0)


def _run_find_spots(
    imported_expt: str,
    phil_text: str,
    work_dir: str,
    dataset_name: str,
    unit_cell: tuple[float, ...] | None,
    in_process: bool = False,
    expected_spots: float | None = None,
    save_shoeboxes: bool = True,
) -> StepResult:
    """
    Module-level so it's picklable under ProcessPoolExecutor(mp_context='spawn').

    Runs dials.find_spots as a subprocess, or with in_process as a dials_gpu
    function call in this worker (gpu_inprocess.find_spots). Either way only
    the plain phil_text string crosses the process-pool pickle boundary, never
    a DIALS object, and both write the same files the metrics below read.
    """
    os.makedirs(work_dir, exist_ok=True)
    strong_refl = os.path.join(work_dir, f"{dataset_name}_strong.refl")
    out_expt = os.path.join(work_dir, f"{dataset_name}_imported.expt")
    # dials.find_spots that finds zero spots exits successfully ("WARN: No
    # reflections found") without writing strong.refl. Remove any previous one
    # first: training reruns the same dataset name every epoch with new params,
    # so a stale file would otherwise be read and scored as this run's spots.
    with contextlib.suppress(FileNotFoundError):
        os.unlink(strong_refl)

    program = dials_program("find_spots")
    if in_process:
        from . import gpu_inprocess

        try:
            success, stdout = gpu_inprocess.find_spots(
                imported_expt, phil_text, strong_refl, out_expt, save_shoeboxes
            )
            stderr = ""
        except DialsGpuOutOfMemory:
            # Rerun on CPU rather than score it -- see DialsGpuOutOfMemory.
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
                    imported_expt,
                    phil_path,
                    f"output.reflections={strong_refl}",
                    f"output.experiments={out_expt}",
                    f"output.shoeboxes={save_shoeboxes}",
                ],
                work_dir,
            )
        finally:
            os.unlink(phil_path)

    if not success or not os.path.exists(strong_refl):
        return StepResult(
            step="spotfinder",
            output_metrics={"num_spots": 0.0, "f1_logit": -10.0},
            log_text=stdout + stderr,
        )

    from dials.array_family import flex

    table = flex.reflection_table.from_file(strong_refl)
    num_spots = len(table)
    if expected_spots is not None and expected_spots > 0:
        num_expected: float | None = float(expected_spots)
    elif unit_cell:
        num_expected = expected_spot_count(unit_cell)
    else:
        num_expected = None

    output_metrics = {
        "num_spots": float(num_spots),
        "f1_logit": f1_logit(num_spots, num_expected),
    }
    if num_expected is not None:
        output_metrics["num_expected"] = num_expected

    output_descriptors: dict[str, Any] = {}
    try:
        # Via numpy, not a per-point Python loop: 0.03 s vs 2.7 s on a
        # 1.9M-spot table -- which a policy sampling a near-zero threshold
        # produces, on every such rollout. Capped at 65,536 points.
        #
        # Returned as a plain float32 *numpy* array, deliberately not a torch
        # tensor: this result crosses the process pool, and torch ships a
        # tensor between processes as an open file descriptor to shared
        # memory that stays open in the receiver for as long as the tensor
        # lives. A defaults pass holds thousands of these results at once and
        # hit the cluster's 1024 open-file limit ("received 0 items of
        # ancdata", then BrokenProcessPool). numpy pickles by value. Consumers
        # convert with torch.as_tensor (IndexerMLStep.build_observation,
        # indexer_training._reflection_points).
        xyz = table["xyzobs.px.value"].as_numpy_array()
        if xyz.shape[0] > 65536:
            xyz = xyz[:: max(1, xyz.shape[0] // 65536)]
        output_descriptors["reflection_pointcloud"] = np.ascontiguousarray(xyz, dtype=np.float32)
    except KeyError:
        pass

    return StepResult(
        step="spotfinder",
        output_files={"imported.expt": out_expt, "strong.refl": strong_refl},
        output_metrics=output_metrics,
        output_descriptors=output_descriptors,
        log_text=stdout,
    )
