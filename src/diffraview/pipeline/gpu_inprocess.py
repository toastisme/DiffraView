"""
In-process dials_gpu execution for training: the same work as the
`dials_gpu.find_spots` / `dials_gpu.index` / `dials_gpu.refine` /
`dials_gpu.integrate` / `dials_gpu.scale` command lines, called as Python
functions inside a long-lived ProcessPoolExecutor worker instead of as a fresh
subprocess per job.

Why: a `dials_gpu.*` subprocess pays ~1.5-2 s of interpreter + dxtbx + CUDA
context start-up before doing any work, and on a small sweep the GPU work
itself is tens to hundreds of ms -- so the subprocess path is almost all
overhead. A pool worker is a process that lives for the whole training run,
so start-up is paid once per worker. Measured on the 25-image test sweeps:
find_spots 4.2 s -> 0.05-0.15 s, index 4.8 s -> 0.22-0.28 s (with RL fast
indexing params).

Each function here reproduces its command line's `run()` (PHIL parsing,
loading, the dials_gpu entry point, writing outputs to the same paths) so the
StepResult metric code in spotfinder_step.py/indexer_step.py/refiner_step.py/
integrator_step.py/scaler_step.py reads identical files whichever way the step
ran -- and verified to produce byte-for-byte the same spot/indexed counts and
cells as the CLI. Only the *execution* differs; the metric code is shared, not
duplicated, because the two paths disagreeing about a reward is exactly the
failure that would go unnoticed.

GPU memory is the one place a long-lived worker behaves differently from a
subprocess, and both mechanisms below exist so that it can't leak into the
reward:
  - dials_gpu caches decoded image volumes in VRAM (in native int16/int32,
    ~223-447 MB per 25-image sweep), capped at 8 volumes. A subprocess
    discards it on exit; here `_trim_vram_cache` bounds it to
    `VRAM_CACHE_FRACTION` of the card after every job, evicting volume and
    mask entries in lockstep.
  - A CUDA out-of-memory is retried once with the caches emptied, and if it
    persists raises DialsGpuOutOfMemory, on which the step reruns that job on
    stock CPU DIALS (same results; see the dials_utils docstring). It is
    never reported as a failed step: that would score FAILED_STEP_REWARD for
    parameters that run fine on the CPU, making the reward a function of the
    card's memory rather than of the parameters.

Other trade-offs against the subprocess path:
  - A Python exception is caught and reported as a failed step, like a CLI
    failure. A *native* crash (segfault in a C++/CUDA extension) instead kills
    the pool worker, which breaks the whole pool -- the subprocess path
    isolated that to one failed job. `DIFFRAPROC_DIALS_INPROCESS=0` goes back
    to subprocesses (still dials_gpu) if that becomes a problem.
  - Success is "no exception and the output file exists", not the stderr
    keyword scan run_dials_command needs for programs that exit 0 on failure.

Only imported inside a pool worker (and only when dials_gpu is in use), so
nothing here is needed to import the step modules.
"""

from __future__ import annotations

import contextlib
import gc
import io
import logging
import os
import traceback
from collections import OrderedDict
from collections.abc import Callable, Iterator
from typing import Any

from .dials_utils import DialsGpuOutOfMemory, is_gpu_oom

#: Share of the card's memory dials_gpu's VRAM image cache may keep between
#: jobs. dials_gpu stores raw int16/int32 volumes (~223-447 MB per 25-image
#: sweep), so 0.25 holds ~4-8 sweeps in VRAM on an 8 GB card while leaving
#: 75% headroom for kernel scratch and extreme RL threshold samples; if a
#: rollout ever exceeds that headroom, `_run` clears the caches and retries.
VRAM_CACHE_FRACTION = 0.25

#: dials_gpu.spot_finding.finder's VRAM caches that grow with the number of
#: distinct sweeps seen. Its Triton scratch buffers are keyed by detector
#: shape -- bounded, and allocated by a subprocess too -- so they stay.
_VRAM_IMAGE_CACHES = (
    "_HDF5_GPU_VOLUME_CACHE",
    "_HDF5_GPU_MASK_CACHE",
    "_BASE_STATIC_MASK_GPU_CACHE",
)

#: Host-pinned caches in dials_gpu.spot_finding.finder cleared on OOM retry.
_HOST_PINNED_CACHES = (
    "_PINNED_HOST_VOL_CACHE",
    "_PINNED_HOST_VOL_TAG",
    "_PIPELINE_PINNED_CACHE",
)

#: Per-worker cache of loaded `imported.expt` ExperimentLists (with open
#: FormatNXmx/HDF5 readers) keyed by path -> (mtime, experiments, orig_ids).
#: Avoids paying ~250-300 ms of `ExperimentListFactory.from_json_file(...,
#: check_format=True)` HDF5 format initialization on every rollout when the GPU
#: spotfinding itself takes ~50 ms.
_IMPORTED_EXPT_CACHE: OrderedDict[str, tuple[float, Any, list[str]]] = OrderedDict()
_MAX_IMPORTED_EXPT_CACHE = 32


def _image_caches() -> list:
    from dials_gpu.spot_finding import finder

    # getattr default: these are dials_gpu privates, and a rename there should
    # cost the trimming, not the training run.
    return [getattr(finder, name, {}) for name in _VRAM_IMAGE_CACHES]


def _cache_bytes(cache) -> int:
    total = 0
    for value in cache.values():
        for tensor in value if isinstance(value, list | tuple) else [value]:
            if getattr(tensor, "is_cuda", False):
                total += tensor.element_size() * tensor.nelement()
    return total


def _trim_vram_cache() -> None:
    """Evict dials_gpu's VRAM image caches, oldest first, to VRAM_CACHE_FRACTION."""
    import torch

    if not torch.cuda.is_available():
        return
    budget = VRAM_CACHE_FRACTION * torch.cuda.get_device_properties(0).total_memory
    from dials_gpu.spot_finding import finder

    vol_cache = getattr(finder, "_HDF5_GPU_VOLUME_CACHE", {})
    mask_cache = getattr(finder, "_HDF5_GPU_MASK_CACHE", {})
    static_cache = getattr(finder, "_BASE_STATIC_MASK_GPU_CACHE", {})
    caches = [vol_cache, mask_cache, static_cache]

    while sum(_cache_bytes(c) for c in caches) > budget:
        if vol_cache:
            key, _ = vol_cache.popitem(last=False)
            mask_cache.pop(key, None)
        elif mask_cache:
            mask_cache.popitem(last=False)
        elif static_cache:
            static_cache.popitem(last=False)
        else:
            break

    if torch.cuda.memory_reserved(0) > 2 * budget:
        gc.collect()
        torch.cuda.empty_cache()


def _free_vram() -> None:
    import torch
    from dials_gpu.spot_finding import finder, threshold

    for cache in _image_caches():
        cache.clear()
    for name in _HOST_PINNED_CACHES:
        getattr(finder, name, {}).clear()
    for name in (
        "_TRITON_SCRATCH_CACHE",
        "_TRITON_BATCH_SCRATCH_CACHE",
        "_RADIAL_PANEL_CACHE",
    ):
        getattr(threshold, name, {}).clear()
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def _load_imported_experiments(imported_expt: str):
    """Load `imported_expt` with `check_format=True`, reusing the open reader across epochs."""
    from dxtbx.model.experiment_list import ExperimentListFactory

    try:
        mtime = os.path.getmtime(imported_expt)
    except OSError:
        mtime = -1.0

    cached = _IMPORTED_EXPT_CACHE.get(imported_expt)
    if cached is not None and cached[0] == mtime:
        _IMPORTED_EXPT_CACHE.move_to_end(imported_expt)
        _, experiments, orig_ids = cached
        for exp, orig_id in zip(experiments, orig_ids):
            exp.identifier = orig_id
            iset = exp.imageset
            if iset is not None:
                for idx in range(len(iset)):
                    iset.mark_for_rejection(idx, False)
        return experiments

    experiments = ExperimentListFactory.from_json_file(imported_expt, check_format=True)
    orig_ids = [str(exp.identifier) for exp in experiments]
    _IMPORTED_EXPT_CACHE[imported_expt] = (mtime, experiments, orig_ids)
    while len(_IMPORTED_EXPT_CACHE) > _MAX_IMPORTED_EXPT_CACHE:
        _IMPORTED_EXPT_CACHE.popitem(last=False)
    return experiments


@contextlib.contextmanager
def _capture_logs() -> Iterator[io.StringIO]:
    """Collect DIALS' INFO logging for one job into a string (the StepResult's log_text).

    The CLI gets this from `dials.util.log.config`; in-process nothing has
    configured logging, so without a handler every message (including the one
    explaining a failure) is dropped. Attached to the root logger because the
    loggers involved span `dials.*` and `dials_gpu.*`.
    """
    buffer = io.StringIO()
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(logging.Formatter("%(message)s"))
    root = logging.getLogger()
    previous_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    try:
        yield buffer
    finally:
        root.removeHandler(handler)
        root.setLevel(previous_level)


def _run(job: Callable[[], bool], command: str) -> tuple[bool, str]:
    """Run one job with log capture and the OOM retry. Returns (success, log_text)."""
    for attempt in range(2):
        with _capture_logs() as log:
            try:
                success = job()
            except Exception:  # noqa: BLE001 -- any failure is a failed step, not a dead worker
                log.write(traceback.format_exc())
                if not is_gpu_oom(log.getvalue()):
                    _trim_vram_cache()
                    return False, log.getvalue()
            else:
                _trim_vram_cache()
                return success, log.getvalue()
        _free_vram()
        if attempt == 1:
            raise DialsGpuOutOfMemory(
                f"{command} ran out of GPU memory twice, the second time with dials_gpu's "
                "caches emptied.\n" + "\n".join(log.getvalue().strip().splitlines()[-5:])
            )
    raise AssertionError("unreachable")


def _extract(phil_scope, phil_text: str):
    from libtbx.phil import parse

    # fetch() rather than phil_scope.extract(): it resolves empty scope
    # templates such as spotfinder.filter.untrusted (dials_gpu README, tip 4).
    return phil_scope.fetch(source=parse(phil_text)).extract()


def find_spots(
    imported_expt: str,
    phil_text: str,
    strong_refl: str,
    out_expt: str,
    save_shoeboxes: bool = True,
) -> tuple[bool, str]:
    """`dials_gpu.find_spots imported_expt phil output.reflections=... output.experiments=...`

    Returns (success, log_text); raises DialsGpuOutOfMemory (see module docstring).
    """

    def job() -> bool:
        from dials.command_line.find_spots import phil_scope
        from dials_gpu.command_line.find_spots import do_spotfinding

        if strong_refl and os.path.exists(strong_refl):
            os.unlink(strong_refl)
        params = _extract(phil_scope, phil_text)
        # dials.find_spots saves shoeboxes by default, and dials.integrate
        # refuses reference reflections without them ("shoebox data missing
        # from reflection table") -- they ride through indexed/refined.refl.
        # Only a caller whose output never reaches integration turns them
        # off (SpotFinderStep(save_shoeboxes=False)), for smaller strong.refl.
        params.output.shoeboxes = save_shoeboxes
        params.output.reflections = strong_refl
        experiments = _load_imported_experiments(imported_expt)
        same_expt_file = (
            bool(out_expt)
            and os.path.abspath(out_expt) == os.path.abspath(imported_expt)
            and os.path.exists(out_expt)
        )
        has_ids = all(i != "" for i in experiments.identifiers())
        has_exclude = bool(
            params.spotfinder.exclude_images or params.spotfinder.exclude_images_multiple
        )
        # Skip overwriting imported_expt on every epoch once it already has
        # identifiers and no image exclusions are requested: overwriting it
        # mutates mtime (invalidating _IMPORTED_EXPT_CACHE on 100% of rollouts)
        # and appends a new entry to "history" on every epoch.
        if same_expt_file and has_ids and not has_exclude:
            params.output.experiments = None
        else:
            params.output.experiments = out_expt
        do_spotfinding(experiments, params)
        if same_expt_file and params.output.experiments is not None:
            try:
                new_mtime = os.path.getmtime(imported_expt)
                _IMPORTED_EXPT_CACHE[imported_expt] = (
                    new_mtime,
                    experiments,
                    [str(exp.identifier) for exp in experiments],
                )
            except OSError:
                pass
        # do_spotfinding writes no file at all when it finds zero spots.
        return os.path.exists(strong_refl)

    return _run(job, "dials_gpu.find_spots (in-process)")


def index(
    imported_expt: str, strong_refl: str, phil_text: str, indexed_expt: str, indexed_refl: str
) -> tuple[bool, str]:
    """`dials_gpu.index imported_expt strong_refl phil output.{experiments,reflections}=...`

    Returns (success, log_text); raises DialsGpuOutOfMemory (see module
    docstring). With `indexing.joint_indexing=False` on a multi-imageset input
    dials_gpu indexes imagesets in its own nested process pool; training
    always passes joint_indexing=True (see training_session.indexer_params),
    so that branch isn't reached here.
    """

    def job() -> bool:
        from dials.array_family import flex
        from dials.command_line.index import phil_scope
        from dials.util.multi_dataset_handling import sort_tables_to_experiments_order
        from dials_gpu.command_line.index import index as index_gpu
        from dxtbx.model.experiment_list import ExperimentListFactory

        params = _extract(phil_scope, phil_text)
        experiments = ExperimentListFactory.from_json_file(imported_expt, check_format=False)
        if len(experiments) > 1 and str(params.indexing.joint_indexing) == "Auto":
            params.indexing.joint_indexing = True
        if (
            os.environ.get("DIFFRAPROC_INDEX_FULL_REFINE") != "1"
            and getattr(params.indexing.basis_vector_combinations, "max_refine", 50) == 50
        ):
            params.indexing.basis_vector_combinations.max_refine = 5
        reflections = sort_tables_to_experiments_order(
            [flex.reflection_table.from_file(strong_refl)], experiments
        )
        indexed_experiments, indexed_reflections = index_gpu(experiments, reflections, params)
        history = experiments.consolidate_histories()
        for experiment in indexed_experiments:
            experiment.history = history
        indexed_experiments.as_file(indexed_expt)
        indexed_reflections.as_file(filename=indexed_refl)
        return os.path.exists(indexed_expt)

    return _run(job, "dials_gpu.index (in-process)")


def refine(
    indexed_expt: str, indexed_refl: str, phil_text: str, refined_expt: str, refined_refl: str
) -> tuple[bool, str]:
    """`dials_gpu.refine indexed_expt indexed_refl phil output.{experiments,reflections}=...`

    Returns (success, log_text); raises DialsGpuOutOfMemory.
    """

    def job() -> bool:
        from dials.array_family import flex
        from dials.command_line.refine import working_phil
        from dials.util.multi_dataset_handling import sort_tables_to_experiments_order
        from dials_gpu.command_line.refine import run_dials_refine
        from dxtbx.model.experiment_list import ExperimentListFactory

        params = _extract(working_phil, phil_text)
        params.output.experiments = refined_expt
        params.output.reflections = refined_refl
        experiments = ExperimentListFactory.from_json_file(indexed_expt, check_format=False)
        reflections = sort_tables_to_experiments_order(
            [flex.reflection_table.from_file(indexed_refl)], experiments
        )[0]
        refined_experiments, refined_reflections, _refiner, _history = run_dials_refine(
            experiments, reflections, params
        )
        refined_experiments.as_file(refined_expt)
        if params.output.include_unused_reflections:
            refined_reflections.as_file(refined_refl)
        else:
            sel = refined_reflections.get_flags(refined_reflections.flags.used_in_refinement)
            refined_reflections.select(sel).as_file(refined_refl)
        return os.path.exists(refined_expt) and os.path.exists(refined_refl)

    return _run(job, "dials_gpu.refine (in-process)")


def integrate(
    refined_expt: str, refined_refl: str, phil_text: str, integrated_expt: str, integrated_refl: str
) -> tuple[bool, str]:
    """`dials_gpu.integrate refined_expt refined_refl phil output.{experiments,reflections}=...`

    Returns (success, log_text); raises DialsGpuOutOfMemory.
    """

    def job() -> bool:
        from dials.array_family import flex
        from dials.command_line.integrate import working_phil
        from dials.util.multi_dataset_handling import sort_tables_to_experiments_order
        from dials_gpu.command_line.integrate import run_integration
        from dxtbx.model.experiment_list import ExperimentListFactory

        params = _extract(working_phil, phil_text)
        params.output.experiments = integrated_expt
        params.output.reflections = integrated_refl
        experiments = ExperimentListFactory.from_json_file(refined_expt, check_format=True)
        reference = sort_tables_to_experiments_order(
            [flex.reflection_table.from_file(refined_refl)], experiments
        )[0]
        out_experiments, out_reflections, _report = run_integration(
            params, experiments, reference
        )
        if params.integration.debug.delete_shoeboxes and "shoebox" in out_reflections:
            del out_reflections["shoebox"]
        out_reflections.as_file(integrated_refl)
        out_experiments.as_file(integrated_expt, history_as_integrated=True)
        return os.path.exists(integrated_expt) and os.path.exists(integrated_refl)

    return _run(job, "dials_gpu.integrate (in-process)")


def scale(
    integrated_expt: str | list[str],
    integrated_refl: str | list[str],
    phil_text: str,
    scaled_expt: str,
    scaled_refl: str,
) -> tuple[bool, str]:
    """`dials_gpu.scale integrated_expt(s) integrated_refl(s) phil output.{experiments,reflections}=...`

    Accepts either a single `(expt, refl)` path pair or lists of paths for
    multi-wedge / cohort scaling. Returns (success, log_text); raises
    DialsGpuOutOfMemory.
    """

    def job() -> bool:
        from dials.array_family import flex
        from dials.command_line.scale import phil_scope
        from dials.util.multi_dataset_handling import sort_tables_to_experiments_order
        from dials_gpu.command_line.scale import run_scaling
        from dxtbx.model.experiment_list import ExperimentList, ExperimentListFactory
        from dxtbx.util import ersatz_uuid4

        params = _extract(phil_scope, phil_text)
        params.output.experiments = scaled_expt
        params.output.reflections = scaled_refl
        expt_paths = [integrated_expt] if isinstance(integrated_expt, str) else list(integrated_expt)
        refl_paths = [integrated_refl] if isinstance(integrated_refl, str) else list(integrated_refl)

        experiments = ExperimentList()
        raw_tables = []
        seen_ids: set[str] = set()
        for ep, rp in zip(expt_paths, refl_paths):
            exps_i = ExperimentListFactory.from_json_file(ep, check_format=False)
            tbl_i = flex.reflection_table.from_file(rp)
            if len(expt_paths) > 1:
                id_map = tbl_i.experiment_identifiers()
                old_to_new: dict[str, str] = {}
                for exp in exps_i:
                    old_id = str(exp.identifier or "")
                    if not old_id or old_id in seen_ids:
                        new_id = ersatz_uuid4()
                        old_to_new[old_id] = new_id
                        exp.identifier = new_id
                        seen_ids.add(new_id)
                    else:
                        seen_ids.add(old_id)
                if old_to_new:
                    for k in list(id_map.keys()):
                        cur_val = str(id_map[k])
                        if cur_val in old_to_new:
                            id_map[k] = old_to_new[cur_val]
            experiments.extend(exps_i)
            raw_tables.append(tbl_i)

        reflections = sort_tables_to_experiments_order(raw_tables, experiments)
        scaled_experiments, joint_table = run_scaling(params, experiments, reflections)
        if not scaled_experiments or not joint_table:
            return False
        scaled_experiments.as_file(scaled_expt, history_as_scaled=True)
        joint_table.as_file(scaled_refl)
        return os.path.exists(scaled_expt) and os.path.exists(scaled_refl)

    return _run(job, "dials_gpu.scale (in-process)")
