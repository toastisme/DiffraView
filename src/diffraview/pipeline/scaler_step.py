"""
Concrete DIALS scaling DataProcessingStep

submit_to_pool resolves its process inputs from the upstream StepResult's
output_files when given (e.g. the live paths from an integrator run earlier
in the same Pipeline step) and falls back to ScaleDataset's own stored paths
otherwise (standalone use, e.g. scaling a prior integrator run already on
disk) — this is plain data plumbing, no ML involved.

Like integrator_step, this step's metrics come from parsing dials.scale's own
stdout ("Summary of merging statistics") rather than from the output
reflection table directly — see dials_utils.parse_scale_summary_table.

"""

from __future__ import annotations

import fcntl
import hashlib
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
    parse_scale_resolution_metrics,
    parse_scale_summary_table,
    run_dials_command,
)
from .indexer_step import _logit
from .result_cache import result_cache_path, run_cached
from .step import DataProcessingStep, StepResult

#: Completeness >= 95% saturates at +4.0 logit; dropping completeness via
#: overly aggressive `partiality_cutoff` or `deltacchalf` filtering smoothly
#: reduces `completeness_logit`.
COMPLETENESS_GRACE_PCT: float = 95.0


def scaler_completeness_logit(completeness_pct: float) -> float:
    """Bounded logit in `[-4.0, +4.0]` from `Completeness (%)`."""
    if completeness_pct <= 0.0:
        return _logit(0.0)
    frac = min(1.0, max(0.0, float(completeness_pct)) / COMPLETENESS_GRACE_PCT)
    return _logit(frac)


#: `d_min_cc_half` (A) reported for a failed scale.
FAILED_D_MIN_CC_HALF: float = 99.0

#: Metrics that are properties of the merged cohort as a whole and that a
#: single wedge has no meaningful share of: every dataset in the cohort gets
#: the cohort's value (as completeness already did).
COHORT_WIDE_SCALER_METRICS: tuple[str, ...] = (
    "completeness_logit",
    "completeness",
    "multiplicity",
    "d_min_cc_half",
    "completeness_high_logit",
    "completeness_high",
)


def _failed_scaler_metrics() -> dict[str, float]:
    return {
        "isigma": 0.0,
        "rmerge": 10.0,
        "rmeas": 10.0,
        "rpim": 10.0,
        "cc_half": -1.0,
        "cc_half_high": -1.0,
        "completeness_logit": _logit(0.0),
        "completeness": 0.0,
        "multiplicity": 0.0,
        # Lower is better; far beyond any real limit so a failure scores as
        # the worst resolution rather than a missing value.
        "d_min_cc_half": FAILED_D_MIN_CC_HALF,
        "completeness_high_logit": _logit(0.0),
        "completeness_high": 0.0,
    }


@dataclass
class ScaleDataset:
    """
    One dataset (or a cohort of narrow wedges) to scale.

    `integrated_expt`/`integrated_refl` are fallback paths used when this step
    runs standalone on a single sweep (`upstream=None`). For multi-wedge cohort
    scaling, `integrated_expts`, `integrated_refls`, and `dataset_names` can
    hold the full list of sweeps, or `ScalerStep.submit_cohort_to_pool` can
    resolve them directly from the list of upstream `StepResult`s.
    """

    name: str
    integrated_expt: str = ""
    integrated_refl: str = ""
    n_images: int = 1
    oscillation_deg: float = 0.0
    wavelength: float = 1.0
    expected_unit_cell: tuple[float, float, float, float, float, float] | None = None
    integrated_expts: list[str] | None = None
    integrated_refls: list[str] | None = None
    dataset_names: list[str] | None = None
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
    from dials.command_line.scale import phil_scope as scale_phil_scope

    return scale_phil_scope


class ScalerStep(DataProcessingStep):
    """DIALS scaling step.

    Unlike upstream per-sweep steps (`spotfinder`, `indexer`, `refiner`,
    `integrator`), `ScalerStep` is an N-to-1 cohort reduction step
    (`is_cohort_step = True`): when run in a multi-dataset `Pipeline` (such as
    dozens of narrow wedges from the same setup), it merges all successfully
    integrated wedges together in a single `dials.scale` pass and computes both:
      1. Global cohort merging statistics (`cc_half`, `cc_half_high`, `rmerge`,
         `rmeas`, `rpim`, `isigma`, `completeness_logit`, `completeness`,
         `multiplicity`) from `dials.scale`'s summary table.
      2. Per-wedge agreement statistics (`StepResult.output_descriptors["per_dataset_metrics"]`)
         comparing each individual wedge's scaled reflections against the
         merged cohort so upstream steps receive per-wedge credit assignment.
    """

    def __init__(
        self,
        work_dir: str,
        phil_scope_factory: Callable[[], Any] | None = None,
        in_process: bool = False,
        reuse_results: bool = False,
        n_cohort_trials: int = 6,
        determine_symmetry: bool = False,
    ):
        """
        phil_scope_factory: no-arg callable returning a libtbx phil scope
            exposing `.extract()` and `.format(python_object=...)`. Defaults
            to DIALS's real dials.scale phil_scope (imported lazily, so this
            module and class can be constructed without DIALS installed);
            override with a stub in environments without DIALS available.
        in_process: run dials_gpu's scale as a function call inside the pool
            worker instead of a subprocess per job -- see SpotFinderStep's
            argument of the same name.
        n_cohort_trials: number of parallel `dials.scale` parameter trials
            sampled per epoch when the scaler policy itself is being trained.
        determine_symmetry: cohort scales run dials.cosym (dials.symmetry for
            a lone sweep with a known group) first and scale its output, as
            pipeline runs do -- see `_run_symmetry_then_scale`. Training sets
            it; `laue_groups` then fixes each cohort's group (from the defaults
            pass) so a trial's reward never moves because the group did.
            Pipeline runs leave it off: `pipeline_runner._symmetry_then_scale`
            does its own, with the absences check.
        """
        self._in_process = in_process
        # Training sets this: return a stored result for an identical job
        # (same worker, arguments and input files) instead of re-running
        # DIALS -- see result_cache.py. Pipeline runs leave it off.
        self._reuse_results = reuse_results
        self._n_cohort_trials = max(1, int(n_cohort_trials))
        self._determine_symmetry = determine_symmetry
        #: cohort label -> Laue group to impose (no entry: let cosym decide).
        self.laue_groups: dict[str | None, str] = {}
        self._phil_scope = (phil_scope_factory or _default_phil_scope)()
        self._work_dir = os.path.abspath(work_dir)

    @property
    def name(self) -> str:
        return "scaler"

    @property
    def is_cohort_step(self) -> bool:
        return True

    @property
    def n_cohort_trials(self) -> int:
        return self._n_cohort_trials

    @property
    def input_files(self) -> set[str]:
        return {"integrated.expt", "integrated.refl"}


    @property
    def output_files(self) -> set[str]:
        return {"scaled.expt", "scaled.refl"}

    @property
    def output_descriptors(self) -> set[str]:
        return {"per_dataset_metrics", "laue_group", "excluded_datasets"}


    def default_params(self) -> Any:
        """Run with DIALS's own dials.scale defaults — no tuning applied."""
        return self._phil_scope.extract()

    def parse_params(self, phil_text: str) -> Any:
        """
        Build a params object from a user-supplied one-off .phil file's text
        (see dials_utils.merge_phil_text), merged on top of this step's own
        defaults rather than replacing them.
        """
        return merge_phil_text(self._phil_scope, phil_text)

    def params_with_d_min(self, params: Any, d_min: float) -> Any:
        """`params` (None = defaults) with dials.scale's `cut_data.d_min` set --
        the second scale of a resolution cutoff (see resolution_step.py)."""
        base = params if params is not None else self.default_params()
        text = self._phil_scope.format(python_object=base).as_str()
        return merge_phil_text(self._phil_scope, f"{text}\ncut_data.d_min = {d_min:.4f}\n")


    def submit_to_pool(
        self,
        pool: ProcessPoolExecutor,
        dataset: ScaleDataset,
        params: Any = None,
        upstream: StepResult | None = None,
    ) -> Future[StepResult]:
        if params is None:
            params = self.default_params()
        dataset_names: list[str] | None = getattr(dataset, "dataset_names", None)
        if upstream is not None:
            integrated_expt: str | list[str] = upstream.output_files.get(
                "integrated.expt", getattr(dataset, "integrated_expt", "")
            )
            integrated_refl: str | list[str] = upstream.output_files.get(
                "integrated.refl", getattr(dataset, "integrated_refl", "")
            )
        elif getattr(dataset, "integrated_expts", None) and getattr(
            dataset, "integrated_refls", None
        ):
            integrated_expt = list(dataset.integrated_expts)  # type: ignore[arg-type]
            integrated_refl = list(dataset.integrated_refls)  # type: ignore[arg-type]
        else:
            integrated_expt = getattr(dataset, "integrated_expt", "")
            integrated_refl = getattr(dataset, "integrated_refl", "")

        if dataset_names is None:
            dataset_names = [getattr(dataset, "name", "cohort")]

        phil_text = self._phil_scope.format(python_object=params).as_str()
        out_dir = dataset_output_dir(self._work_dir, dataset)
        return pool.submit(
            run_cached,
            self._reuse_results,
            result_cache_path(out_dir, getattr(dataset, "name", "cohort") + "_scaler"),
            [integrated_expt, integrated_refl],
            _run_scale,
            integrated_expt,
            integrated_refl,
            phil_text,
            out_dir,
            getattr(dataset, "name", "cohort"),
            self._in_process,
            dataset_names,
        )

    def submit_cohort_to_pool(
        self,
        pool: ProcessPoolExecutor,
        datasets: list[Any],
        params: Any = None,
        upstreams: list[StepResult | None] | None = None,
        trial_tag: str = "",
    ) -> Future[StepResult]:
        """
        Submit a single joint `dials.scale` job merging all valid wedges in
        `datasets` / `upstreams`.
        """
        if params is None:
            params = self.default_params()

        expts: list[str] = []
        refls: list[str] = []
        names: list[str] = []
        for i, ds in enumerate(datasets):
            up = upstreams[i] if upstreams is not None and i < len(upstreams) else None
            e_list, r_list = _resolve_single_or_multi_paths(ds, up)
            for e_p, r_p in zip(e_list, r_list):
                if e_p and r_p:
                    expts.append(e_p)
                    refls.append(r_p)
                    names.append(getattr(ds, "name", f"wedge_{i}"))

        if not expts:
            fut: Future[StepResult] = Future()
            fut.set_result(
                StepResult(
                    step="scaler",
                    output_metrics=_failed_scaler_metrics(),
                    log_text="No successfully integrated wedges available for cohort scaling.",
                )
            )
            return fut

        cohort_name = f"cohort_{trial_tag}" if trial_tag else "cohort"
        phil_text = self._phil_scope.format(python_object=params).as_str()
        # A cohort is one input folder, so its datasets share a folder.
        out_dir = dataset_output_dir(self._work_dir, datasets[0] if datasets else None)
        if self._determine_symmetry:
            laue_group = self.laue_groups.get(getattr(datasets[0], "cohort", None))
            return pool.submit(
                run_cached,
                self._reuse_results,
                result_cache_path(out_dir, f"{cohort_name}_scaler"),
                [expts, refls],
                _run_symmetry_then_scale,
                expts,
                refls,
                names,
                phil_text,
                out_dir,
                cohort_name,
                self._in_process,
                laue_group,
                symmetry_tag(expts, refls, laue_group),
                self._reuse_results,
            )
        return pool.submit(
            run_cached,
            self._reuse_results,
            result_cache_path(out_dir, f"{cohort_name}_scaler"),
            [expts, refls],
            _run_scale,
            expts if len(expts) > 1 else expts[0],
            refls if len(refls) > 1 else refls[0],
            phil_text,
            out_dir,
            cohort_name,
            self._in_process,
            names,
        )


def _resolve_single_or_multi_paths(
    dataset: Any, upstream: StepResult | None = None
) -> tuple[list[str], list[str]]:
    if upstream is not None:
        e_up = upstream.output_files.get("integrated.expt")
        r_up = upstream.output_files.get("integrated.refl")
        if e_up and r_up:
            return (
                [e_up] if isinstance(e_up, str) else list(e_up),
                [r_up] if isinstance(r_up, str) else list(r_up),
            )
    if getattr(dataset, "integrated_expts", None) and getattr(dataset, "integrated_refls", None):
        return list(dataset.integrated_expts), list(dataset.integrated_refls)
    e = getattr(dataset, "integrated_expt", "")
    r = getattr(dataset, "integrated_refl", "")
    if e and r:
        return [e], [r]
    return [], []


def _filter_compatible_space_group(
    expt_list: list[str],
    refl_list: list[str],
    names: list[str],
) -> tuple[list[str], list[str], list[str]]:
    """
    `dials.scale` requires all jointly scaled experiments to share the same
    space group (`create_Ih_table` asserts `space_group == space_group_0`).
    When multiple sweeps have mixed space groups, retain the majority space
    group so cohort scaling succeeds instead of aborting on a single mis-indexed
    sweep.
    """
    if len(expt_list) <= 1:
        return expt_list, refl_list, names
    try:
        from collections import Counter

        from dxtbx.model.experiment_list import ExperimentListFactory

        sg_by_idx: list[str | None] = []
        for ep in expt_list:
            exps = ExperimentListFactory.from_json_file(ep, check_format=False)
            if len(exps) > 0 and exps[0].crystal is not None:
                sg_by_idx.append(str(exps[0].crystal.get_space_group().info()))
            else:
                sg_by_idx.append(None)
        valid_sgs = [s for s in sg_by_idx if s is not None]
        if len(set(valid_sgs)) <= 1:
            return expt_list, refl_list, names
        dominant_sg = Counter(valid_sgs).most_common(1)[0][0]
        keep = [i for i, sg in enumerate(sg_by_idx) if sg == dominant_sg]
        return (
            [expt_list[i] for i in keep],
            [refl_list[i] for i in keep],
            [names[i] for i in keep],
        )
    except Exception:
        return expt_list, refl_list, names


def _compute_per_wedge_scaling_metrics(
    scaled_expt: str,
    scaled_refl: str,
    dataset_names: list[str],
    global_metrics: dict[str, float],
) -> dict[str, dict[str, float]]:
    """
    Compute per-wedge scaling metrics from a joint `dials.scale` output so
    upstream per-wedge steps (`spotfinder`, `indexer`, `refiner`, `integrator`)
    receive individualised credit assignment in multi-wedge cohort training.
    """
    fallback = {name: dict(global_metrics) for name in dataset_names}
    if len(dataset_names) <= 1:
        return fallback
    failed = _failed_scaler_metrics()

    try:
        import numpy as np
        from cctbx import miller
        from dials.array_family import flex
        from dxtbx.model.experiment_list import ExperimentListFactory

        experiments = ExperimentListFactory.from_json_file(scaled_expt, check_format=False)
        table = flex.reflection_table.from_file(scaled_refl)
        if len(table) == 0 or len(experiments) == 0:
            return fallback

        if (
            "intensity.scale.value" not in table
            or "intensity.scale.variance" not in table
            or "inverse_scale_factor" not in table
            or "miller_index" not in table
            or "id" not in table
        ):
            return fallback

        bad_mask = table.get_flags(table.flags.bad_for_scaling) | table.get_flags(
            table.flags.excluded_for_scaling
        )
        valid_sel = ~bad_mask
        if hasattr(table.flags, "scaled"):
            scaled_sel = table.get_flags(table.flags.scaled)
            if scaled_sel.count(True) > 0:
                valid_sel = valid_sel & scaled_sel

        table = table.select(valid_sel)
        if len(table) == 0:
            return fallback

        sg_type = experiments[0].crystal.get_space_group().type()
        hkl_asu = flex.miller_index(table["miller_index"])
        miller.map_to_asu(sg_type, False, hkl_asu)

        wedge_id = table["id"].as_numpy_array()
        g = table["inverse_scale_factor"].as_numpy_array().astype(np.float64)
        raw_i = table["intensity.scale.value"].as_numpy_array().astype(np.float64)
        raw_var = table["intensity.scale.variance"].as_numpy_array().astype(np.float64)
        hkl_np = np.asarray(hkl_asu.as_vec3_double(), dtype=np.int64)

        pos = (g > 1e-9) & (raw_var > 1e-12) & np.any(hkl_np != 0, axis=1)
        if not np.any(pos):
            return fallback

        wedge_id = wedge_id[pos]
        g = g[pos]
        i_corr = raw_i[pos] / g
        var_corr = raw_var[pos] / (g * g)
        hkl_np = hkl_np[pos]

        w = 1.0 / np.maximum(var_corr, 1e-12)
        _, inv, counts = np.unique(hkl_np, axis=0, return_inverse=True, return_counts=True)
        n_unique = int(counts.shape[0])

        w_sum_h = np.bincount(inv, weights=w, minlength=n_unique)
        wi_sum_h = np.bincount(inv, weights=w * i_corr, minlength=n_unique)
        i_bar_h = wi_sum_h / np.maximum(w_sum_h, 1e-12)

        per_wedge: dict[str, dict[str, float]] = {}
        for k, ds_name in enumerate(dataset_names):
            mask_k = wedge_id == k
            if not np.any(mask_k):
                per_wedge[ds_name] = _failed_scaler_metrics()
                continue

            isig_k = float(np.mean(i_corr[mask_k] / np.sqrt(np.maximum(var_corr[mask_k], 1e-12))))
            global_isig = float(global_metrics.get("isigma", isig_k))
            blended_isig = 0.5 * global_isig + 0.5 * isig_k

            inv_k = inv[mask_k]
            n_h_k = counts[inv_k]
            multi_sel = n_h_k >= 2

            rmerge_k = float(global_metrics.get("rmerge", 10.0))
            rmeas_k = float(global_metrics.get("rmeas", 10.0))
            rpim_k = float(global_metrics.get("rpim", 10.0))
            cch_k = float(global_metrics.get("cc_half", -1.0))
            cch_hi_k = float(global_metrics.get("cc_half_high", cch_k))

            if np.count_nonzero(multi_sel) >= 3:
                i_k_m = i_corr[mask_k][multi_sel]
                ibar_m = i_bar_h[inv_k[multi_sel]]
                nh_m = n_h_k[multi_sel].astype(np.float64)
                abs_diff = np.abs(i_k_m - ibar_m)
                denom = float(np.sum(np.abs(ibar_m)))
                if denom > 1e-9:
                    raw_rmerge = float(np.sum(abs_diff) / denom)
                    raw_rmeas = float(np.sum(np.sqrt(nh_m / (nh_m - 1.0)) * abs_diff) / denom)
                    raw_rpim = float(np.sum(np.sqrt(1.0 / (nh_m - 1.0)) * abs_diff) / denom)
                    rmerge_k = 0.5 * rmerge_k + 0.5 * raw_rmerge
                    rmeas_k = 0.5 * rmeas_k + 0.5 * raw_rmeas
                    rpim_k = 0.5 * rpim_k + 0.5 * raw_rpim

                w_k = w[mask_k]
                i_k = i_corr[mask_k]
                wk_sum_h = np.bincount(inv_k, weights=w_k, minlength=n_unique)
                wik_sum_h = np.bincount(inv_k, weights=w_k * i_k, minlength=n_unique)
                w_rest_h = w_sum_h - wk_sum_h
                wi_rest_h = wi_sum_h - wik_sum_h
                shared_h = (wk_sum_h > 1e-12) & (w_rest_h > 1e-12)
                if np.count_nonzero(shared_h) >= 3:
                    mean_k_h = wik_sum_h[shared_h] / wk_sum_h[shared_h]
                    mean_rest_h = wi_rest_h[shared_h] / w_rest_h[shared_h]
                    std_k = float(np.std(mean_k_h))
                    std_rest = float(np.std(mean_rest_h))
                    if std_k > 1e-9 and std_rest > 1e-9:
                        corr = float(np.corrcoef(mean_k_h, mean_rest_h)[0, 1])
                        if np.isfinite(corr):
                            clipped_corr = float(np.clip(corr, -1.0, 1.0))
                            cch_k = 0.5 * cch_k + 0.5 * clipped_corr
                            cch_hi_k = 0.5 * cch_hi_k + 0.5 * clipped_corr

            per_wedge[ds_name] = {
                "isigma": blended_isig,
                "rmerge": rmerge_k,
                "rmeas": rmeas_k,
                "rpim": rpim_k,
                "cc_half": cch_k,
                "cc_half_high": cch_hi_k,
                **{
                    key: float(global_metrics.get(key, failed[key]))
                    for key in COHORT_WIDE_SCALER_METRICS
                },
            }
        return per_wedge
    except Exception:  # noqa: BLE001
        return fallback


def _run_scale(
    integrated_expt: str | list[str],
    integrated_refl: str | list[str],
    phil_text: str,
    work_dir: str,
    dataset_name: str,
    in_process: bool = False,
    dataset_names: list[str] | None = None,
) -> StepResult:
    """
    Module-level so it's picklable under ProcessPoolExecutor(mp_context='spawn').

    Runs dials.scale as a subprocess, or with in_process as a dials_gpu
    function call in this worker (gpu_inprocess.scale).
    """
    os.makedirs(work_dir, exist_ok=True)
    scaled_refl = os.path.join(work_dir, f"{dataset_name}_scaled.refl")
    scaled_expt = os.path.join(work_dir, f"{dataset_name}_scaled.expt")

    expt_list = [integrated_expt] if isinstance(integrated_expt, str) else list(integrated_expt)
    refl_list = [integrated_refl] if isinstance(integrated_refl, str) else list(integrated_refl)
    all_names = list(dataset_names) if dataset_names is not None else [dataset_name]

    expt_list, refl_list, kept_names = _filter_compatible_space_group(
        expt_list, refl_list, all_names
    )
    if not expt_list:
        return StepResult(
            step="scaler",
            output_metrics=_failed_scaler_metrics(),
            log_text="No compatible experiments available for dials.scale.",
        )

    program = dials_program("scale")
    if in_process:
        from . import gpu_inprocess

        try:
            success, stdout = gpu_inprocess.scale(
                expt_list if len(expt_list) > 1 else expt_list[0],
                refl_list if len(refl_list) > 1 else refl_list[0],
                phil_text,
                scaled_expt,
                scaled_refl,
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
                    *expt_list,
                    *refl_list,
                    phil_path,
                    f"output.reflections={scaled_refl}",
                    f"output.experiments={scaled_expt}",
                ],
                work_dir,
            )
        finally:
            os.unlink(phil_path)

    if not success:
        return StepResult(
            step="scaler",
            output_metrics=_failed_scaler_metrics(),
            log_text=stdout + stderr,
        )

    rows = parse_scale_summary_table(stdout)
    cch_ov, _cch_lo, cch_hi = rows.get("CC half", (-1.0, -1.0, -1.0))
    comp_ov = rows.get("Completeness", (0.0, 0.0, 0.0))[0]
    mult_ov = rows.get("Multiplicity", (0.0, 0.0, 0.0))[0]
    output_metrics = {
        "isigma": rows.get("I/sigma", (0.0, 0.0, 0.0))[0],
        "rmerge": rows.get("Rmerge(I)", (10.0, 10.0, 10.0))[0],
        "rmeas": rows.get("Rmeas(I)", (10.0, 10.0, 10.0))[0],
        "rpim": rows.get("Rpim(I)", (10.0, 10.0, 10.0))[0],
        "cc_half": cch_ov,
        "cc_half_high": cch_hi,
        "completeness_logit": scaler_completeness_logit(comp_ov),
        "completeness": comp_ov,
        "multiplicity": mult_ov,
    }
    # Over the uncut data, like cc_half_high: the resolution where CC1/2
    # falls to 0.3, and the outer shell's completeness.
    resolution = parse_scale_resolution_metrics(stdout)
    comp_hi = resolution.get("completeness_high", 0.0)
    output_metrics["d_min_cc_half"] = resolution.get("d_min_cc_half", FAILED_D_MIN_CC_HALF)
    output_metrics["completeness_high"] = comp_hi
    output_metrics["completeness_high_logit"] = scaler_completeness_logit(comp_hi)

    per_dataset_metrics = _compute_per_wedge_scaling_metrics(
        scaled_expt, scaled_refl, kept_names, output_metrics
    )
    # Mark any space-group-excluded sweeps as failed in per_dataset_metrics
    for orig_name in all_names:
        if orig_name not in per_dataset_metrics:
            per_dataset_metrics[orig_name] = _failed_scaler_metrics()

    return StepResult(
        step="scaler",
        output_files={"scaled.expt": scaled_expt, "scaled.refl": scaled_refl},
        output_metrics=output_metrics,
        output_descriptors={"per_dataset_metrics": per_dataset_metrics},
        log_text=stdout,
    )


def symmetry_tag(expts: list[str], refls: list[str], laue_group: str | None) -> str:
    """Output name for one cohort's symmetry job, from its inputs alone.

    Every trial of a cohort in an epoch scales the same integrated files with
    different parameters, so they all need the same symmetry result: naming
    it by the inputs (not the trial) lets them share one dials.cosym run.
    """
    digest = hashlib.sha1(repr((sorted(expts), sorted(refls), laue_group)).encode())
    return f"sym_{digest.hexdigest()[:10]}"


def _run_symmetry_then_scale(
    expts: list[str],
    refls: list[str],
    names: list[str],
    phil_text: str,
    work_dir: str,
    cohort_name: str,
    in_process: bool,
    laue_group: str | None,
    sym_tag: str,
    reuse_results: bool,
) -> StepResult:
    """
    Training's cohort scale with symmetry: dials.cosym (or dials.symmetry for
    a lone sweep with a known group), then dials.scale on its output.

    The symmetry job is shared between the trials of a cohort: the first
    worker to get the lock runs it and stores the result (`run_cached`), and
    the others then read it. It depends only on the integrated files and the
    imposed group, never on the scaler params. When it fails, or a lone sweep
    has no known group, the cohort is scaled in P1 as before -- the same for
    every trial, since they share the outcome.

    Sweeps cosym drops (their cell does not fit the rest) are listed in the
    `excluded_datasets` descriptor and get failed per-dataset metrics, so a
    policy upstream of the scaler is penalised for a wrong indexing solution.
    """
    from .symmetry_step import SymmetryOutcome, _run_symmetry

    os.makedirs(work_dir, exist_ok=True)
    with open(os.path.join(work_dir, f"{sym_tag}.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        sym_result = run_cached(
            reuse_results,
            result_cache_path(work_dir, f"{sym_tag}_symmetry"),
            [expts, refls],
            _run_symmetry,
            expts,
            refls,
            names,
            work_dir,
            sym_tag,
            laue_group,
            False,
        )
    sym = SymmetryOutcome.from_result(sym_result)
    if not sym.ok:
        result = _run_scale(
            expts if len(expts) > 1 else expts[0],
            refls if len(refls) > 1 else refls[0],
            phil_text,
            work_dir,
            cohort_name,
            in_process,
            names,
        )
        reason = (sym_result.log_text or "").strip().splitlines()[-1:] or ["failed"]
        result.log_text = f"[symmetry] not applied ({reason[0]}); scaled in P1\n" + (
            result.log_text or ""
        )
        result.output_descriptors["laue_group"] = ""
        return result

    result = _run_scale(
        sym.expt, sym.refl, phil_text, work_dir, cohort_name, in_process, list(sym.dataset_names)
    )
    result.log_text = sym.summary_line() + "\n" + (result.log_text or "")
    result.output_descriptors["laue_group"] = sym.laue_group
    result.output_descriptors["excluded_datasets"] = list(sym.excluded)
    per_ds = result.output_descriptors.get("per_dataset_metrics")
    if isinstance(per_ds, dict):
        for name in sym.excluded:
            per_ds[name] = _failed_scaler_metrics()
    return result
