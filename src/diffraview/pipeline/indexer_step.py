"""
Concrete DIALS indexer DataProcessingStep

submit_to_pool resolves its process inputs from the upstream StepResult's
output_files when given (e.g. the live paths from a spotfinder run earlier in
the same Pipeline step) and falls back to IndexDataset's own stored paths
otherwise (standalone use, e.g. indexing against a spotfinder run already on
disk) — this is plain data plumbing, no ML involved. The observation for
training is in ml_steps.IndexerMLStep.

"""

from __future__ import annotations

import math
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
from .reference_cells import cells_match
from .result_cache import result_cache_path, run_cached
from .step import DataProcessingStep, StepResult


@dataclass
class IndexDataset:
    """
    One dataset to index. imported_expt/strong_refl are fallback paths used
    when this step runs standalone (upstream=None, e.g. indexing a prior
    spotfinder run from disk) — when chained after a spotfinder step in a
    Pipeline, the live paths from that step's StepResult.output_files take
    precedence.
    """

    name: str
    imported_expt: str
    strong_refl: str
    n_images: int
    oscillation_deg: float
    wavelength: float
    expected_unit_cell: tuple[float, float, float, float, float, float] | None = None
    #: Skip indexing (scored as an index failure) when the upstream spot
    #: finder returned more spots than this. None = no cap. See
    #: IndexerStep.submit_to_pool; training sets it per dataset
    #: (training_session.spot_cap).
    max_spots: int | None = None
    #: Denominator floor on `recall = num_indexed / max(num_strong, min_spots)`
    #: so an upstream spotfinder cannot maximise `recall_logit` by finding
    #: only a handful of bright reflections (`10 / 10 = 100%`).
    min_spots: int | None = None
    #: A trusted cell (reference_cells.py, e.g. from xia2). When set, the run
    #: reports `valid_cell` (1.0 if the indexed cell matches it, else 0.0).
    reference_cell: tuple[float, float, float, float, float, float] | None = None
    # Training only: this dataset's output subdirectory under the step's
    # work_dir -- its input folder's path below the inputs' shared root
    # (dataset_discovery.output_subdirs), e.g. "A/rotations".
    # None writes to work_dir itself (pipeline runs, which are per dataset).
    output_subdir: str | None = None


def _default_phil_scope() -> Any:
    from dials.command_line.index import phil_scope as index_phil_scope

    return index_phil_scope


class IndexerStep(DataProcessingStep):
    """DIALS indexing step. See module docstring."""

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
            to DIALS's real dials.index phil_scope (imported lazily, so this
            module and class can be constructed without DIALS installed);
            override with a stub in environments without DIALS available.
        in_process: run dials_gpu's index as a function call inside the pool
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
        return "indexer"

    @property
    def input_files(self) -> set[str]:
        return {"imported.expt", "strong.refl"}


    @property
    def output_files(self) -> set[str]:
        return {"indexed.expt", "indexed.refl"}


    def default_params(self) -> Any:
        """Run with DIALS's own dials.index defaults — no tuning applied."""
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
        dataset: IndexDataset,
        params: Any = None,
        upstream: StepResult | None = None,
    ) -> Future[StepResult]:
        if params is None:
            params = self.default_params()
        if upstream is not None:
            imported_expt = upstream.output_files.get("imported.expt", dataset.imported_expt)
            strong_refl = upstream.output_files.get("strong.refl", dataset.strong_refl)
        else:
            imported_expt = dataset.imported_expt
            strong_refl = dataset.strong_refl

        # getattr: Pipeline hands this step whatever dataset type the chain
        # shares (training_session.JointDataset), not only IndexDataset.
        max_spots = getattr(dataset, "max_spots", None)
        num_spots = upstream.output_metrics.get("num_spots") if upstream is not None else None
        if max_spots is not None and num_spots is not None and num_spots > max_spots:
            # Decided here in the main process, from the count the spot finder
            # already reported, so a capped job costs nothing -- not even a
            # trip to the pool. Indexing a spot list this far beyond anything
            # a real pattern produces is minutes of CPU (dials_gpu's index
            # needs several GB of VRAM past ~50k spots and falls back) to
            # learn what's already known: it isn't a lattice.
            message = (
                f"[spot-cap] index skipped for {dataset.name}: {int(num_spots)} spots "
                f"exceeds the cap of {max_spots} -- scored as an index failure."
            )
            print(message, flush=True)
            done: Future[StepResult] = Future()
            done.set_result(_failed_index_result(message + "\n"))
            return done

        phil_text = self._phil_scope.format(python_object=params).as_str()
        min_spots = getattr(dataset, "min_spots", None)
        reference_cell = getattr(dataset, "reference_cell", None)
        out_dir = dataset_output_dir(self._work_dir, dataset)
        return pool.submit(
            run_cached,
            self._reuse_results,
            result_cache_path(out_dir, f"{dataset.name}_indexer"),
            [imported_expt, strong_refl],
            _run_index,
            imported_expt,
            strong_refl,
            phil_text,
            out_dir,
            dataset.name,
            dataset.expected_unit_cell,
            self._in_process,
            min_spots,
            reference_cell,
        )


#: Logit clamp margin matching spotfinder_step.py's LOGIT_EPS: bounds
#: `recall_logit` to [-4.0, +4.0], strictly above `FAILED_STEP_REWARD`
#: (-4.5) and without a +13.82 singularity at recall == 1.0.
LOGIT_EPS: float = 1.0 / (1.0 + math.exp(4.0))


def _failed_index_result(log_text: str) -> StepResult:
    # num_indexed must be emitted explicitly, not left out: weighted_sum
    # scores a *missing* metric as 0.0, which is also what a successful
    # run that indexed nothing scores -- so an upstream agent rewarded on
    # num_indexed could not tell "dials.index crashed" from "dials.index
    # ran fine and found no lattice". index_failed is the separate,
    # opt-in handle for ranking the two apart: give it a negative weight
    # in the reward terms if you want a crash to cost something beyond
    # the zero reflections it already scores. It is deliberately a flag
    # rather than a penalty baked into num_indexed, since the right
    # magnitude depends entirely on the scale of the other terms.
    return StepResult(
        step="indexer",
        output_metrics={
            "recall_logit": -4.5,
            "num_indexed": 0.0,
            "uc_rmsd": 10.0,
            "index_failed": 1.0,
            "valid_cell": 0.0,
        },
        log_text=log_text,
    )


def _logit(p: float) -> float:
    p = min(max(p, LOGIT_EPS), 1.0 - LOGIT_EPS)
    return math.log(p / (1.0 - p))


def _uc_rmsd(cell: tuple[float, ...], expected: tuple[float, ...]) -> float:
    """
    Sorted edge-length and angle RMSD between refined and expected unit cells.
    Sorting edge lengths (a <= b <= c) and angles avoids penalising basis-axis
    permutations in orthorhombic/monoclinic settings; angle differences are
    weighted at 0.05 A/deg so a 20 deg cell distortion is comparable to a 1 A
    edge error.
    """
    edges = sorted(float(x) for x in cell[:3])
    exp_edges = sorted(float(x) for x in expected[:3])
    edge_mse = sum((a - a0) ** 2 for a, a0 in zip(edges, exp_edges)) / 3.0
    if len(cell) >= 6 and len(expected) >= 6:
        angles = sorted(float(x) for x in cell[3:6])
        exp_angles = sorted(float(x) for x in expected[3:6])
        angle_mse = (
            sum((0.05 * (ang - ang0)) ** 2 for ang, ang0 in zip(angles, exp_angles)) / 3.0
        )
        return math.sqrt(edge_mse + angle_mse)
    return math.sqrt(edge_mse)


def _run_index(
    imported_expt: str,
    strong_refl: str,
    phil_text: str,
    work_dir: str,
    dataset_name: str,
    expected_unit_cell: tuple[float, ...] | None,
    in_process: bool = False,
    min_spots: int | None = None,
    reference_cell: tuple[float, ...] | None = None,
) -> StepResult:
    """
    Module-level so it's picklable under ProcessPoolExecutor(mp_context='spawn').

    Runs dials.index as a subprocess, or with in_process as a dials_gpu
    function call in this worker (gpu_inprocess.index) -- same rationale as
    spotfinder_step's _run_find_spots: only the plain phil_text string
    crosses the pickle boundary, never a DIALS object.
    """
    os.makedirs(work_dir, exist_ok=True)
    indexed_refl = os.path.join(work_dir, f"{dataset_name}_indexed.refl")
    indexed_expt = os.path.join(work_dir, f"{dataset_name}_indexed.expt")

    program = dials_program("index")
    if in_process:
        from . import gpu_inprocess

        try:
            success, stdout = gpu_inprocess.index(
                imported_expt, strong_refl, phil_text, indexed_expt, indexed_refl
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
                    strong_refl,
                    phil_path,
                    f"output.reflections={indexed_refl}",
                    f"output.experiments={indexed_expt}",
                ],
                work_dir,
            )
        finally:
            os.unlink(phil_path)

    if not success:
        return _failed_index_result(stdout + stderr)

    from dials.array_family import flex

    strong_table = flex.reflection_table.from_file(strong_refl)
    indexed_table = flex.reflection_table.from_file(indexed_refl)
    num_strong = len(strong_table)
    num_indexed = indexed_table.get_flags(indexed_table.flags.indexed).count(True)
    denom = max(num_strong, int(min_spots) if min_spots is not None else 0, 1)
    recall = num_indexed / denom if num_strong > 0 else 0.0

    output_metrics: dict[str, float] = {
        "recall_logit": _logit(recall),
        "num_indexed": float(num_indexed),
        "index_failed": 0.0,
    }

    if expected_unit_cell is not None or reference_cell is not None:
        from dxtbx.model.experiment_list import ExperimentListFactory

        experiments = ExperimentListFactory.from_json_file(indexed_expt, check_format=False)
        refined_cell = experiments[0].crystal.get_unit_cell().parameters()
        if expected_unit_cell is not None:
            output_metrics["uc_rmsd"] = _uc_rmsd(refined_cell, expected_unit_cell)
        if reference_cell is not None:
            output_metrics["valid_cell"] = float(cells_match(refined_cell, reference_cell))

    return StepResult(
        step="indexer",
        output_files={"indexed.expt": indexed_expt, "indexed.refl": indexed_refl},
        output_metrics=output_metrics,
        log_text=stdout,
    )
