"""
The older command line for a pipeline run: `python -m
diffraview.pipeline.remote.remote_runner run-pipeline ...`, with one argument
per option. DiffraProc's remote_ml.py adds its own options to it. New runs use
diffraview.pipeline.run with a RunSpec file; both run run.execute.
"""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Callable
from typing import Any

from diffraview.pipeline.pipeline_runner import (
    pipeline_from_switches,
    plan_datasets,
    run_pipeline_datasets,
)
from diffraview.pipeline.run import (  # noqa: F401 (DiffraProc imports these from here)
    HEARTBEAT_INTERVAL_SECONDS,
    execute,
    heartbeat_path,
    start_heartbeat,
    write_status,
)
from diffraview.pipeline.run_spec import RunSpec
from diffraview.processing.manifest import node_id


def spec_from_args(args: argparse.Namespace) -> RunSpec:
    """The RunSpec of run-pipeline's arguments (see add_pipeline_arguments)."""
    if args.image_dirs_file:
        with open(args.image_dirs_file) as f:
            image_dirs = json.load(f)
    else:
        with open(args.image_paths_file) as f:
            image_dirs = [os.path.dirname(p) for p in json.load(f)]
    phil_overrides = {}
    if args.phil_overrides_file and os.path.exists(args.phil_overrides_file):
        with open(args.phil_overrides_file) as f:
            phil_overrides = {node_id(step): text for step, text in json.load(f).items()}
    if args.pipeline_file:
        with open(args.pipeline_file) as f:
            pipeline = json.load(f)
    else:
        pipeline = pipeline_from_switches(
            args.run_spotfinding,
            args.run_indexing,
            args.run_refining,
            args.run_integrating,
            args.run_scaling,
            args.run_export,
            json.loads(args.implementations_json or "{}"),
            not args.no_symmetry,
        ).to_json()
    return RunSpec(
        run_id=args.run_id,
        work_dir=args.work_dir,
        image_dirs=image_dirs,
        pipeline=pipeline,
        phil_overrides=phil_overrides,
        determine_symmetry=not args.no_symmetry,
        resolution_cutoff=not args.no_resolution_cutoff,
        small_molecule=args.small_molecule,
        sweep_prep={
            "detect_blanks": not args.no_detect_blanks,
            "remove_blanks": args.remove_blanks,
            "estimate_gain": args.estimate_gain,
            "search_beam_centre": args.beam_search,
            "check_indexing_symmetry": args.check_indexing_symmetry,
        },
        inputs=json.loads(args.inputs_json) if args.inputs_json else None,
        origin="diffraproc",
    )


def run_pipeline(
    args: argparse.Namespace,
    plan: Callable[[list[str], str], list[Any]] = plan_datasets,
    run: Callable[..., Any] = run_pipeline_datasets,
    per_image: bool = False,
    params_providers: Callable[[], dict[str, Any]] | None = None,
) -> None:
    """The run of `args`; DiffraProc passes its per-image `plan` and `run` and
    a `params_providers` factory."""
    execute(spec_from_args(args), args.status_file, plan, run, per_image, params_providers)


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
    # Symmetry determination (the symmetry node, and absences after scaling)
    # is on by default; see pipeline_runner._symmetry_then_scale.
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
