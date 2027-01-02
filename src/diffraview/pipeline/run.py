"""
The pipeline run process: `python -m diffraview.pipeline.run --spec spec.json
[--status-file status.json]` (README "Pipelines"). It runs on the host it was
started on, independently of whoever started it, and reports through a status
file (written atomically after each step) and a heartbeat file.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import signal
import sys
import threading
import time
import traceback
from collections.abc import Callable
from typing import Any

from ..execution import slurm
from ..execution.steps import executor_env
from ..processing.manifest import CHAIN_STEPS, node_id, step_name
from .graph_chain import node_phil, step_logs
from .pipeline_runner import ChainResult, plan_datasets, run_pipeline_datasets
from .pipeline_summary import summarize_live_rows, summarize_run, write_summary
from .pipeline_walker import FAILED, PASSED_ON_FILES, RECORDED_PARAMS
from .run_spec import RunSpec, run_dir, status_path
from .step import StepResult

CHAIN_ATTRS = dict(CHAIN_STEPS)
# symmetry_step.SymmetryStep.output_descriptors
SYMMETRY_DESCRIPTORS = (
    "program",
    "space_group",
    "laue_group",
    "unit_cell",
    "dataset_names",
    "excluded",
)

# How often a running job touches its heartbeat file. The status file only
# changes between steps, and a process killed by a scheduler, the OOM killer
# or a reboot never writes a final status, so a watcher takes a heartbeat
# older than several intervals to mean the run died. A file's mtime rather
# than a PID check, as a cluster's hostname may be a round-robin alias.
HEARTBEAT_INTERVAL_SECONDS = 30


def heartbeat_path(status_file: str) -> str:
    return status_file + ".heartbeat"


def start_heartbeat(status_file: str) -> None:
    """Touch the heartbeat file now, then every HEARTBEAT_INTERVAL_SECONDS."""
    path = heartbeat_path(status_file)

    def touch() -> None:
        with open(path, "a"):
            pass
        os.utime(path)

    def beat() -> None:
        while True:
            time.sleep(HEARTBEAT_INTERVAL_SECONDS)
            try:
                touch()
            except OSError:
                pass

    touch()
    threading.Thread(target=beat, daemon=True).start()


def write_status(status_file: str, status: dict) -> None:
    """Atomic write, so a watcher never reads half a file."""
    tmp_path = status_file + ".tmp"
    with open(tmp_path, "w") as f:
        json.dump(status, f)
    os.replace(tmp_path, status_file)


def step_result_json(step: str, result: StepResult, dataset: str) -> dict[str, Any]:
    descriptors = result.output_descriptors or {}
    entry = {
        "step": step,
        "node": node_id(step),
        "dataset": dataset,
        "output_files": result.output_files,
        "output_metrics": result.output_metrics,
        "log_text": result.log_text,
        "ok": bool(result.output_files) and not descriptors.get(FAILED),
    }
    if "series" in descriptors:
        entry["series"] = descriptors["series"]
        entry["adjusted"] = descriptors.get("params", {})
    if PASSED_ON_FILES in descriptors:
        entry[PASSED_ON_FILES] = descriptors[PASSED_ON_FILES]
    if step == "symmetry":
        # What the scale reads of it when resumed
        entry["descriptors"] = {k: v for k, v in descriptors.items() if k in SYMMETRY_DESCRIPTORS}
    return entry


def step_result_from_json(entry: dict[str, Any]) -> StepResult:
    """A status entry (step_result_json) as the result a resumed run passes on."""
    descriptors: dict[str, Any] = {}
    if "series" in entry:
        descriptors.update(series=entry["series"], params=entry.get("adjusted", {}))
    if entry.get(PASSED_ON_FILES):
        descriptors[PASSED_ON_FILES] = entry[PASSED_ON_FILES]
    if entry.get(RECORDED_PARAMS) is not None:
        descriptors[RECORDED_PARAMS] = entry[RECORDED_PARAMS]
    descriptors.update(entry.get("descriptors") or {})
    return StepResult(
        entry.get("step", ""),
        dict(entry.get("output_files") or {}),
        dict(entry.get("output_metrics") or {}),
        descriptors,
        entry.get("log_text"),
    )


def resume_results(spec: RunSpec) -> dict[str, dict[str, StepResult]]:
    return {
        dataset: {node: step_result_from_json(e) for node, e in nodes.items()}
        for dataset, nodes in spec.resume.items()
    }


def load_params_provider(spec: RunSpec) -> Callable[[], dict[str, Any]] | None:
    """The plugin's params providers for spec.models, built on first call."""
    if not spec.models:
        return None
    if not spec.params_provider:
        raise ValueError("Model predictions need a plugin that provides them")
    module_name, _, attr = spec.params_provider.partition(":")
    factory = getattr(importlib.import_module(module_name), attr)
    return lambda: factory(by_step_name(spec.models), spec.work_dir, spec.predict_samples)


def by_step_name(by_node: dict[str, Any]) -> dict[str, Any]:
    """Node id keys as the engine's step names."""
    return {step_name(node): value for node, value in by_node.items()}


def phil_overrides(spec: RunSpec, pipeline) -> dict[str, str]:
    """Each node's .phil: its params, then the spec's text for it (which wins)."""
    result = dict(spec.phil_overrides)
    for node in pipeline.nodes:
        if node.params and not node.implementation.startswith("script:"):
            text = node_phil(node, spec.data_type())
            result[node.id] = "\n".join(t for t in (text, result.get(node.id)) if t)
    return result


def execute(
    spec: RunSpec,
    status_file: str,
    plan: Callable[[list[str], str], list[Any]] = plan_datasets,
    run: Callable[..., Any] = run_pipeline_datasets,
    per_image: bool = False,
    params_providers: Callable[[], dict[str, Any]] | None = None,
) -> dict:
    """
    Run spec, keeping status_file up to date. DiffraProc passes its per-image
    `plan` and `run`. params_providers (default: spec's plugin entry point) is
    called after the first status write, as loading models can fail.
    """
    status: dict = {
        "run_id": spec.run_id,
        "kind": "pipeline",
        "pid": os.getpid(),
        "status": "running",
        # "<dataset>/<step>": a step runs once per dataset
        "steps": {},
        "n_datasets": 1,
        "dataset_index": 0,
        "dataset_names": ["dataset"],
        "error": None,
    }
    start_heartbeat(status_file)
    write_status(status_file, status)
    _stop_on_sigterm(status_file, status)
    os.environ.update(executor_env(spec.step_executor))

    # unitCellGiven: Pipeline Report shows the cell's errors only then
    def new_summary() -> dict:
        return {"rows": [], "csvPath": None, "unitCellGiven": bool(spec.processing_inputs().unit_cell)}

    plans_by_name: dict[str, tuple[int, Any]] = {}
    chain_so_far: dict[str, dict[str, StepResult]] = {}

    def set_row(index: int, plan_entry, chain) -> None:
        rows = summarize_live_rows(index, plan_entry, chain, per_image)
        summary = status.setdefault("summary", new_summary())
        summary["rows"] = [r for r in summary["rows"] if r.get("index") != index] + rows
        summary["rows"].sort(key=lambda r: (r.get("index", 0), r.get("imageset") or 0))
        summary["csvPath"] = write_summary(summary["rows"], spec.work_dir)

    def on_step_result(dataset: str, step: str, result: StepResult) -> None:
        status["steps"][f"{dataset}/{step}"] = step_result_json(step, result, dataset)
        # The dataset's row so far, so Pipeline Report fills in step by step
        done = chain_so_far.setdefault(dataset, {})
        if step in CHAIN_ATTRS:
            done[step] = result
        if dataset in plans_by_name and "import" in done:
            index, plan_entry = plans_by_name[dataset]
            chain = ChainResult(
                import_result=done["import"],
                **{CHAIN_ATTRS[n]: r for n, r in done.items() if n != "import"},
            )
            set_row(index, plan_entry, chain)
        write_status(status_file, status)

    def on_dataset_start(index: int, n_datasets: int, name: str, _dir: str) -> None:
        status["n_datasets"] = n_datasets
        status["dataset_index"] = index
        if name not in status["dataset_names"]:
            status["dataset_names"].append(name)
        write_status(status_file, status)

    def on_dataset_done(index: int, plan_entry, chain) -> None:
        set_row(index, plan_entry, chain)
        write_status(status_file, status)

    pipeline = spec.load_pipeline()
    try:
        inputs, problems = spec.processing_inputs().validate()
        if problems:
            raise ValueError("\n".join(problems))
        providers = params_providers or load_params_provider(spec)
        status["step_logs"] = step_logs(pipeline, spec.data_type())
        plans = plan(spec.image_dirs, spec.work_dir)
        status["dataset_names"] = [p.name for p in plans]
        plans_by_name.update({p.name: (i, p) for i, p in enumerate(plans)})
        status["dataset_dirs"] = {p.name: p.output_dir for p in plans}
        status["n_datasets"] = len(plans)
        write_status(status_file, status)
        resume = {"resume": resume_results(spec)} if spec.resume else {}
        result = run(
            plans,
            on_step_result=on_step_result,
            on_dataset_start=on_dataset_start,
            on_dataset_done=on_dataset_done,
            pipeline=pipeline,
            phil_overrides=by_step_name(phil_overrides(spec, pipeline)),
            params_providers=providers() if providers else {},
            determine_symmetry=spec.determine_symmetry,
            resolution_cutoff=spec.resolution_cutoff,
            small_molecule=spec.small_molecule,
            sweep_prep=spec.sweep_prep_options(),
            inputs=inputs,
            origin=spec.origin,
            experiment_type=spec.data_type(),
            **({"extras_as_nodes": True} if spec.extras_as_nodes else {}),
            **resume,
        )
        status["status"] = "finished" if result.ok else "failed"
        status["summary"] = summarize_run(spec.work_dir, per_image_result=result)
        status["summary"]["unitCellGiven"] = new_summary()["unitCellGiven"]
    except Exception:
        status["status"] = "error"
        status["error"] = traceback.format_exc()
    write_status(status_file, status)
    return status


def _stop_on_sigterm(status_file: str, status: dict) -> None:
    """Cancelling a run (SIGTERM) cancels its Slurm jobs and records it as stopped."""
    if threading.current_thread() is not threading.main_thread():
        return

    def handler(signum, frame):
        slurm.cancel_active_jobs()
        status["status"] = "stopped"
        try:
            write_status(status_file, status)
        finally:
            os._exit(128 + signum)

    signal.signal(signal.SIGTERM, handler)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run a DiffraView pipeline")
    parser.add_argument("--spec", required=True, help="RunSpec JSON")
    parser.add_argument("--status-file", help="default: status.json in the run's folder")
    args = parser.parse_args(argv)
    spec = RunSpec.read(args.spec)
    status_file = args.status_file or status_path(run_dir(spec.work_dir, spec.run_id))
    os.makedirs(os.path.dirname(os.path.abspath(status_file)), exist_ok=True)
    status = execute(spec, status_file)
    sys.exit(0 if status["status"] == "finished" else 1)


if __name__ == "__main__":
    main()
