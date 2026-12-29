"""
Concrete DIALS integration DataProcessingStep

submit_to_pool resolves its process inputs from the upstream StepResult's
output_files when given (e.g. the live paths from a refiner run earlier in
the same Pipeline step) and falls back to IntegrateDataset's own stored paths
otherwise (standalone use, e.g. integrating a prior refiner run already on
disk) — this is plain data plumbing, no ML involved.

Unlike spotfinder_step/indexer_step/refiner_step, this step's metrics come
from parsing dials.integrate's own stdout summary tables (see
dials_utils.parse_integrate_summary_tables) rather than from the output
reflection table directly — dials.integrate already reports summation and
profile-fitted i/sigi, profile correlation, and processed/failed counts per
resolution bin.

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
    parse_integrate_summary_tables,
    run_dials_command,
)
from .indexer_step import _logit
from .result_cache import result_cache_path, run_cached
from .step import DataProcessingStep, StepResult

#: Up to 10% unintegrated predictions (panel-edge partials, spindle blind zone,
#: overloaded pixels) is treated as normal geometry filtering; dropping more
#: than 10% progressively reduces `integration_retention_logit` so aggressive
#: `min_zeta` or `valid_foreground_threshold` values cannot game mean `I/sigI`
#: by discarding weak reflections.
INTEGRATION_GRACE_FRACTION: float = 0.90


def integration_retention_logit(num_integrated: float, num_predicted: float) -> float:
    """
    Bounded logit in `[-4.0, +4.0]` measuring fraction of predicted reflections
    successfully integrated, reaching saturation once `num_integrated >= 0.90 * num_predicted`.
    """
    if num_predicted <= 0.0:
        return _logit(0.0)
    effective_fraction = min(
        1.0, max(0.0, float(num_integrated)) / (INTEGRATION_GRACE_FRACTION * float(num_predicted))
    )
    return _logit(effective_fraction)


@dataclass
class IntegrateDataset:
    """
    One dataset to integrate. refined_expt/refined_refl are fallback paths
    used when this step runs standalone (upstream=None, e.g. integrating a
    prior refiner run from disk) — when chained after a refiner step in a
    Pipeline, the live paths from that step's StepResult.output_files take
    precedence.
    """

    name: str
    refined_expt: str
    refined_refl: str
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
    from dials.command_line.integrate import working_phil as integrate_phil_scope

    return integrate_phil_scope


class IntegratorStep(DataProcessingStep):
    """DIALS integration step. See module docstring."""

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
            to DIALS's `dials.integrate` `working_phil` (imported lazily, so
            this module and class can be constructed without DIALS installed);
            override with a stub in environments without DIALS available.
        in_process: run dials_gpu's integrate as a function call inside the
            pool worker instead of a subprocess per job -- see SpotFinderStep's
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
        return "integrator"

    @property
    def input_files(self) -> set[str]:
        return {"refined.expt", "refined.refl"}


    @property
    def output_files(self) -> set[str]:
        return {"integrated.expt", "integrated.refl"}


    def default_params(self) -> Any:
        """Run with DIALS's own dials.integrate CLI defaults — no tuning applied."""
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
        dataset: IntegrateDataset,
        params: Any = None,
        upstream: StepResult | None = None,
    ) -> Future[StepResult]:
        if params is None:
            params = self.default_params()
        if upstream is not None:
            refined_expt = upstream.output_files.get(
                "refined.expt", getattr(dataset, "refined_expt", "")
            )
            refined_refl = upstream.output_files.get(
                "refined.refl", getattr(dataset, "refined_refl", "")
            )
        else:
            refined_expt = getattr(dataset, "refined_expt", "")
            refined_refl = getattr(dataset, "refined_refl", "")

        phil_text = self._phil_scope.format(python_object=params).as_str()
        out_dir = dataset_output_dir(self._work_dir, dataset)
        return pool.submit(
            run_cached,
            self._reuse_results,
            result_cache_path(out_dir, f"{dataset.name}_integrator"),
            [refined_expt, refined_refl],
            _run_integrate,
            refined_expt,
            refined_refl,
            phil_text,
            out_dir,
            dataset.name,
            self._in_process,
        )


def _average_summary_metrics(
    summaries: list[dict[str, tuple[float, float, float]]],
) -> dict[str, float]:
    """
    Reduce `parse_integrate_summary_tables`'s per-experiment tables to this
    step's declared `output_metrics`, averaging across experiments when more
    than one summary table is present.

    `isigi_profile_overall` and `isigi_profile_high` report profile-fitted
    `I/sigI` when profile fitting produced reflections (`n_fitted > 0`) and
    fall back to summation `I/sigI` when `profile.fitting=False` (`n_fitted == 0`),
    mirroring `dials.scale`'s `intensity_choice=profile sum` selection so
    both modes compete on the same downstream intensity scale.
    """
    if not summaries:
        return {}

    isigi_sum_ov, isigi_sum_low, isigi_sum_high = [], [], []
    isigi_prf_ov, isigi_prf_high, cc_prf_list = [], [], []
    pct_processed, retention_logits = [], []
    total_integrated = 0.0

    for rows in summaries:
        s_ov, s_low, s_high = rows.get("i/sigi (summation)", (0.0, 0.0, 0.0))
        p_ov, _p_low, p_high = rows.get("i/sigi (profile fitting)", (0.0, 0.0, 0.0))
        cc_ov, _, _ = rows.get("cc prf", (0.0, 0.0, 0.0))

        n_sum, _, _ = rows.get("number processed with summation", (0.0, 0.0, 0.0))
        n_prf, _, _ = rows.get("number processed with profile fitting", (0.0, 0.0, 0.0))
        f_bg, _, _ = rows.get("number failed in background modelling", (0.0, 0.0, 0.0))
        f_sum, _, _ = rows.get("number failed in summation", (0.0, 0.0, 0.0))
        f_prf, _, _ = rows.get("number failed in profile fitting", (0.0, 0.0, 0.0))
        n_full, _, _ = rows.get("number fully recorded", (0.0, 0.0, 0.0))
        n_part, _, _ = rows.get("number partially recorded", (0.0, 0.0, 0.0))

        isigi_sum_ov.append(s_ov)
        isigi_sum_low.append(s_low)
        isigi_sum_high.append(s_high)

        prf_active = (n_prf + f_prf) > 0.0
        if n_prf > 0.0:
            isigi_prf_ov.append(p_ov)
            isigi_prf_high.append(p_high)
            cc_prf_list.append(max(0.0, cc_ov))
        elif prf_active:
            # Profile fitting was requested (`f_prf > 0`) but every reflection failed fit
            isigi_prf_ov.append(0.0)
            isigi_prf_high.append(0.0)
            cc_prf_list.append(0.0)
        else:
            # Pure summation mode (`profile.fitting=False`)
            isigi_prf_ov.append(s_ov)
            isigi_prf_high.append(s_high)
            cc_prf_list.append(0.0)

        sum_total = n_sum + f_sum
        pct_processed.append(100.0 * n_sum / sum_total if sum_total > 0.0 else 0.0)

        n_pred = n_full + n_part
        if n_pred <= 0.0:
            n_pred = n_sum + f_sum + f_bg
        n_eff = n_prf if prf_active else n_sum
        total_integrated += max(n_prf, n_sum)
        retention_logits.append(integration_retention_logit(n_eff, n_pred))

    n = len(summaries)
    return {
        "isigi_profile_overall": sum(isigi_prf_ov) / n,
        "isigi_profile_high": sum(isigi_prf_high) / n,
        "isigi_summation_overall": sum(isigi_sum_ov) / n,
        "isigi_summation_low": sum(isigi_sum_low) / n,
        "isigi_summation_high": sum(isigi_sum_high) / n,
        "cc_prf": sum(cc_prf_list) / n,
        "integration_retention_logit": sum(retention_logits) / n,
        "pct_reflections_processed": sum(pct_processed) / n,
        "num_integrated": total_integrated,
    }


def _run_integrate(
    refined_expt: str,
    refined_refl: str,
    phil_text: str,
    work_dir: str,
    dataset_name: str,
    in_process: bool = False,
) -> StepResult:
    """
    Module-level so it's picklable under ProcessPoolExecutor(mp_context='spawn').

    Runs dials.integrate as a subprocess, or with in_process as a dials_gpu
    function call in this worker (gpu_inprocess.integrate).
    """
    os.makedirs(work_dir, exist_ok=True)
    integrated_refl = os.path.join(work_dir, f"{dataset_name}_integrated.refl")
    integrated_expt = os.path.join(work_dir, f"{dataset_name}_integrated.expt")

    program = dials_program("integrate")
    if in_process:
        from . import gpu_inprocess

        try:
            success, stdout = gpu_inprocess.integrate(
                refined_expt, refined_refl, phil_text, integrated_expt, integrated_refl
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
                    refined_expt,
                    refined_refl,
                    phil_path,
                    f"output.reflections={integrated_refl}",
                    f"output.experiments={integrated_expt}",
                ],
                work_dir,
            )
        finally:
            os.unlink(phil_path)

    if not success:
        return StepResult(
            step="integrator",
            output_metrics={
                "isigi_profile_overall": 0.0,
                "isigi_profile_high": 0.0,
                "isigi_summation_overall": 0.0,
                "isigi_summation_low": 0.0,
                "isigi_summation_high": 0.0,
                "cc_prf": 0.0,
                "integration_retention_logit": _logit(0.0),
                "pct_reflections_processed": 0.0,
                "num_integrated": 0.0,
            },
            log_text=stdout + stderr,
        )

    summaries = parse_integrate_summary_tables(stdout)
    output_metrics = _average_summary_metrics(summaries)

    return StepResult(
        step="integrator",
        output_files={"integrated.expt": integrated_expt, "integrated.refl": integrated_refl},
        output_metrics=output_metrics,
        log_text=stdout,
    )
