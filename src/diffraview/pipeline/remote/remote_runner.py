"""
Runs a pipeline on the host it was launched on (ssh_executor.launch_detached
on a remote host, or locally), independently of the process that launched
it: it keeps going after the connection closes and can be reattached to
later. Progress goes to a polled JSON status file (graph_server.py's
_stream_remote_pipeline) and a heartbeat file, not a websocket.

Run as `python -m diffraview.pipeline.remote.remote_runner run-pipeline ...`
in an environment with DiffraView installed. DiffraProc's training and
per-image runs (its remote_ml.py) reuse this module's status and heartbeat
files.
"""

from __future__ import annotations

import argparse
import json
import os
import threading
import time
import traceback
from collections.abc import Callable
from typing import Any

from diffralib.pipeline import Pipeline

from diffraview.pipeline.graph_chain import step_logs
from diffraview.pipeline.pipeline_runner import (
    pipeline_from_switches,
    plan_datasets,
    run_pipeline_datasets,
)
from diffraview.pipeline.pipeline_summary import (
    summarize_live_row,
    summarize_run,
    write_summary,
)
from diffraview.pipeline.processing_inputs import ProcessingInputs
from diffraview.pipeline.run_record import pipeline_steps
from diffraview.pipeline.step import StepResult
from diffraview.pipeline.sweep_prep import SweepPrepOptions

# How often a running job touches its heartbeat file. The status file alone
# can't tell a dead run from a slow one: it only changes on a step/epoch
# boundary (which can be many minutes apart) and a process killed by its
# scheduler, the OOM killer or a node reboot never gets to write a final
# status, so it reads "running" forever. graph_server.py's poll loops treat
# a heartbeat older than several intervals as a dead run. A file's mtime
# rather than a PID check, because on a cluster the configured hostname is
# often a round-robin login alias -- the next ssh may land on a node where
# that PID means nothing -- while the work dir is on a shared filesystem.
HEARTBEAT_INTERVAL_SECONDS = 30


def heartbeat_path(status_path: str) -> str:
    return status_path + ".heartbeat"


def start_heartbeat(status_path: str) -> None:
    """
    Touches the heartbeat file now, then every HEARTBEAT_INTERVAL_SECONDS
    from a daemon thread (so it dies with the process, which is the point).
    The first touch is synchronous so the heartbeat exists before the first
    status file does -- a status file *without* one then reliably means a
    run launched before heartbeats existed, which the poller can't judge.
    """
    path = heartbeat_path(status_path)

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
                # A transient shared-filesystem hiccup must not kill the
                # thread; a persistent one will show up as a stale heartbeat.
                pass

    touch()
    threading.Thread(target=beat, daemon=True).start()


def write_status(status_path: str, status: dict) -> None:
    """Atomic write (tmp file + rename) so a concurrent poller never reads a half-written file."""
    tmp_path = status_path + ".tmp"
    with open(tmp_path, "w") as f:
        json.dump(status, f)
    os.replace(tmp_path, status_path)


def _step_result_to_dict(result: StepResult) -> dict:
    return {
        "output_files": result.output_files,
        "output_metrics": result.output_metrics,
        "log_text": result.log_text,
        "ok": bool(result.output_files),
    }


def run_pipeline(
    args: argparse.Namespace,
    plan: Callable[[list[str], str], list[Any]] = plan_datasets,
    run: Callable[..., Any] = run_pipeline_datasets,
    per_image: bool = False,
    params_providers: Callable[[], dict[str, Any]] | None = None,
) -> None:
    """
    The pipeline run of `args` (see add_pipeline_arguments). DiffraProc
    passes its per-image `plan` and `run` and a `params_providers` factory
    (model predictions), called once the first status file is written.
    """
    status_path = args.status_file
    status: dict = {
        "run_id": args.run_id,
        "kind": "pipeline",
        "pid": os.getpid(),
        "status": "running",
        # Keyed "<dataset>/<step>", never the bare step name: per-image mode
        # runs the same step once per dataset. Single-dataset mode uses the
        # literal "dataset" so both modes have one uniform key shape and
        # _stream_remote_pipeline needs no branch.
        "steps": {},
        "n_datasets": 1,
        "dataset_index": 0,
        "dataset_names": ["dataset"],
        "error": None,
    }
    start_heartbeat(status_path)
    write_status(status_path, status)

    # --image-dirs-file: one entry per input folder (each a group of related
    # images). --image-paths-file is the older launch shape, a single
    # `<dir>/*` glob, accepted so a host with a newer checkout can still be
    # driven by an older graph_server.
    if args.image_dirs_file:
        with open(args.image_dirs_file) as f:
            image_dirs = json.load(f)
    else:
        with open(args.image_paths_file) as f:
            image_dirs = [os.path.dirname(p) for p in json.load(f)]
    phil_overrides = {}
    if args.phil_overrides_file and os.path.exists(args.phil_overrides_file):
        with open(args.phil_overrides_file) as f:
            phil_overrides = json.load(f)

    def on_step_result(step_name: str, result: StepResult, dataset: str = "dataset") -> None:
        status["steps"][f"{dataset}/{step_name}"] = {
            **_step_result_to_dict(result),
            "step": step_name,
            "dataset": dataset,
        }
        write_status(status_path, status)

    def on_dataset_start(index: int, n_datasets: int, name: str, _dir: str) -> None:
        status["n_datasets"] = n_datasets
        status["dataset_index"] = index
        names = status["dataset_names"]
        if index == 0:
            names = status["dataset_names"] = []
        if name not in names:
            names.append(name)
        write_status(status_path, status)

    def on_dataset_done(index: int, plan, chain) -> None:
        # Live Pipeline Output row; _stream_remote_pipeline forwards rows it
        # hasn't sent yet as pipeline_summary_row.
        row = summarize_live_row(index, plan, chain, per_image, per_image and run_scaling)
        summary = status.setdefault("summary", {"rows": [], "csvPath": None})
        summary["rows"].append(row)
        summary["csvPath"] = write_summary(summary["rows"], args.work_dir)
        write_status(status_path, status)

    if args.pipeline_file:
        with open(args.pipeline_file) as f:
            pipeline = Pipeline.from_json(json.load(f))
    else:
        pipeline = pipeline_from_switches(
            args.run_spotfinding,
            args.run_indexing,
            args.run_refining,
            args.run_integrating,
            args.run_scaling,
            getattr(args, "run_export", False),
            json.loads(getattr(args, "implementations_json", None) or "{}"),
        )
    run_scaling = "scaler" in pipeline_steps(pipeline)

    chain_kwargs = dict(
        pipeline=pipeline,
        phil_overrides=phil_overrides,
        determine_symmetry=not getattr(args, "no_symmetry", False),
        resolution_cutoff=not getattr(args, "no_resolution_cutoff", False),
        small_molecule=getattr(args, "small_molecule", False),
        sweep_prep=SweepPrepOptions(
            detect_blanks=not getattr(args, "no_detect_blanks", False),
            remove_blanks=getattr(args, "remove_blanks", False),
            estimate_gain=getattr(args, "estimate_gain", False),
            search_beam_centre=getattr(args, "beam_search", False),
            check_indexing_symmetry=getattr(args, "check_indexing_symmetry", False),
        ),
    )

    try:
        # xia2's user inputs (processing_inputs.py), validated here too: this
        # is where cctbx is guaranteed, and where the reference file lives.
        inputs, problems = ProcessingInputs.from_wire(
            json.loads(args.inputs_json) if getattr(args, "inputs_json", None) else None
        ).validate()
        if problems:
            raise ValueError("\n".join(problems))
        chain_kwargs["inputs"] = inputs
        chain_kwargs["params_providers"] = params_providers() if params_providers else {}
        # Logs of steps not run by DIALS, which the launcher can't name
        status["step_logs"] = step_logs(pipeline)
        plans = plan(image_dirs, args.work_dir)
        status["dataset_names"] = [plan.name for plan in plans]
        # Where each dataset's fixed-name DIALS logs are written, so the
        # launcher's log tail doesn't have to re-derive the folder layout.
        status["dataset_dirs"] = {plan.name: plan.output_dir for plan in plans}
        status["n_datasets"] = len(plans)
        write_status(status_path, status)
        result = run(
            plans,
            on_step_result=lambda dataset, step, result: on_step_result(step, result, dataset),
            on_dataset_start=on_dataset_start,
            on_dataset_done=on_dataset_done,
            **chain_kwargs,
        )
        status["status"] = "finished" if result.ok else "failed"
        status["summary"] = summarize_run(args.work_dir, per_image_result=result)
    except Exception:
        status["status"] = "error"
        status["error"] = traceback.format_exc()
    write_status(status_path, status)


def add_pipeline_arguments(parser: argparse.ArgumentParser) -> None:
    """run-pipeline's arguments (DiffraProc's runner adds its own)."""
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--work-dir", required=True)
    parser.add_argument(
        "--image-dirs-file",
        default=None,
        help="JSON list of image folders on this host; each folder is a group of related "
        "images (scaled together).",
    )
    parser.add_argument(
        "--image-paths-file",
        default=None,
        help="Older form: JSON list holding one '<dir>/*' glob. Ignored if --image-dirs-file "
        "is given.",
    )
    parser.add_argument("--status-file", required=True)
    parser.add_argument("--phil-overrides-file", default=None)
    # Pipeline.to_json() of the graph (graph_chain.graph_pipeline). Without it
    # (an older launcher) the --run-* switches and --implementations-json say
    # what runs.
    parser.add_argument("--pipeline-file", default=None)
    parser.add_argument("--run-spotfinding", action="store_true")
    parser.add_argument("--run-indexing", action="store_true")
    parser.add_argument("--run-refining", action="store_true")
    parser.add_argument("--run-integrating", action="store_true")
    parser.add_argument("--run-scaling", action="store_true")
    parser.add_argument("--run-export", action="store_true")
    parser.add_argument("--small-molecule", action="store_true")
    # Symmetry determination (dials.symmetry/dials.cosym + absences) before
    # and after scaling is on by default; see pipeline_runner._symmetry_then_scale.
    parser.add_argument("--no-symmetry", action="store_true")
    # Second dials.scale at the CC1/2 = 0.3 limit (resolution_step.py), on by default.
    parser.add_argument("--no-resolution-cutoff", action="store_true")
    # Sweep preparation (sweep_prep.py), xia2's defaults: blanks detected, not
    # removed; gain not estimated.
    parser.add_argument("--no-detect-blanks", action="store_true")
    parser.add_argument("--remove-blanks", action="store_true")
    parser.add_argument("--estimate-gain", action="store_true")
    # beam_centre.py: both off by default (the search against xia2's default,
    # see that module).
    parser.add_argument("--beam-search", action="store_true")
    parser.add_argument("--check-indexing-symmetry", action="store_true")
    # processing_inputs.ProcessingInputs.to_wire() as JSON; absent = xia2's defaults.
    parser.add_argument("--inputs-json", default=None)
    # Step name -> program, for steps not run by DIALS (older launchers)
    parser.add_argument("--implementations-json", default=None)


def main() -> None:
    parser = argparse.ArgumentParser(description="Remote runner for pipelines")
    sub = parser.add_subparsers(dest="command", required=True)
    pipeline_parser = sub.add_parser("run-pipeline")
    add_pipeline_arguments(pipeline_parser)
    pipeline_parser.set_defaults(func=run_pipeline)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
