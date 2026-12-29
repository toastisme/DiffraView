"""
Writes the DiffraLib run record (`diffraview_state.json`) into each dataset's
processing folder: the pipeline that ran, and each step's files, params and
metrics. DiffraView opens the folder from it (Pipeline Output > right-click >
Open in DiffraView). A per-image cohort's joint scale is in the folder above,
so its run records the cohort and points at the joint files.

Torch- and DIALS-free.
"""

from __future__ import annotations

import os
from typing import Any

from diffralib import record as rec
from diffralib.kinds import (
    ArtefactType,
    DataKind,
    ExperimentType,
    Stage,
    StepKind,
    experiments,
    reflections,
)
from diffralib.pipeline import Node, Pipeline
from diffralib.registry import default_registry
from diffralib.scripts import script_name

from .step import StepResult

DIALS = "dials"
# DiffraProc processes rotation data
EXPERIMENT_TYPE = ExperimentType.ROTATION

# DiffraProc step name -> (node id, kind, {output label: (slot, type)})
_STEPS: dict[str, tuple[str, StepKind, dict[str, tuple[str, ArtefactType]]]] = {
    "import": (
        "import",
        StepKind.IMPORT,
        {"imported.expt": ("experiments", experiments(Stage.IMPORTED))},
    ),
    "spotfinder": (
        "find_spots",
        StepKind.FIND_SPOTS,
        {
            "imported.expt": ("experiments", experiments(Stage.IMPORTED)),
            "strong.refl": ("reflections", reflections(Stage.STRONG)),
        },
    ),
    "indexer": (
        "index",
        StepKind.INDEX,
        {
            "indexed.expt": ("experiments", experiments(Stage.INDEXED)),
            "indexed.refl": ("reflections", reflections(Stage.INDEXED)),
        },
    ),
    "refiner": (
        "refine",
        StepKind.REFINE,
        {
            "refined.expt": ("experiments", experiments(Stage.REFINED)),
            "refined.refl": ("reflections", reflections(Stage.REFINED)),
        },
    ),
    "integrator": (
        "integrate",
        StepKind.INTEGRATE,
        {
            "integrated.expt": ("experiments", experiments(Stage.INTEGRATED)),
            "integrated.refl": ("reflections", reflections(Stage.INTEGRATED)),
        },
    ),
    "symmetry": (
        "symmetry",
        StepKind.SYMMETRY,
        {
            "symmetrized.expt": ("experiments", experiments(Stage.SYMMETRISED)),
            "symmetrized.refl": ("reflections", reflections(Stage.SYMMETRISED)),
        },
    ),
    "scaler": (
        "scale",
        StepKind.SCALE,
        {
            "scaled.expt": ("experiments", experiments(Stage.SCALED)),
            "scaled.refl": ("reflections", reflections(Stage.SCALED)),
        },
    ),
    # DiffraView's export_scaled; files recorded by name (see _artefacts)
    "exporter": ("export_scaled", StepKind.EXPORT, {}),
}

# Order of a ChainResult's steps, with its attribute
CHAIN_STEPS = (
    ("import", "import_result"),
    ("spotfinder", "spotfinder_result"),
    ("indexer", "indexer_result"),
    ("refiner", "refiner_result"),
    ("integrator", "integrator_result"),
    ("symmetry", "symmetry_result"),
    ("scaler", "scaler_result"),
    ("exporter", "exporter_result"),
)


def node_id(step_name: str) -> str:
    """The node id of a DiffraProc step; a script node's node id is its step name."""
    return _STEPS[step_name][0] if step_name in _STEPS else step_name


def step_name(node_id: str) -> str:
    """The DiffraProc step a node id of build_pipeline runs; a script node's
    step name is its node id."""
    return next((name for name, (nid, _k, _o) in _STEPS.items() if nid == node_id), node_id)


def output_label(step: str, slot: str) -> str | None:
    """The file label of a step's output slot, e.g. strong.refl."""
    return next((label for label, (s, _t) in _STEPS[step][2].items() if s == slot), None)


def step_kind(step_name: str) -> StepKind:
    return _STEPS[step_name][1]


def build_pipeline(
    step_names: list[str],
    params: dict[str, dict[str, str]] | None = None,
    implementations: dict[str, str] | None = None,
) -> Pipeline:
    """The linear pipeline of step_names (in order), each reading the latest
    matching outputs, with each step's params and program (default DIALS)."""
    params = params or {}
    implementations = implementations or {}
    nodes = [
        Node(
            node_id(name),
            step_kind(name),
            implementations.get(name, DIALS),
            dict(params.get(name, {})),
        )
        for name in step_names
    ]
    return Pipeline.chain(nodes, default_registry(), EXPERIMENT_TYPE)


def pipeline_steps(pipeline: Pipeline) -> list[str]:
    """DiffraProc step names of a build_pipeline pipeline, in order."""
    return [step_name(node_id) for node_id in pipeline.order()]


def pipeline_implementations(pipeline: Pipeline) -> dict[str, str]:
    """Step name -> program, for steps not run by DIALS."""
    return {
        step_name(node.id): node.implementation
        for node in pipeline.nodes
        if node.implementation != DIALS and script_name(node.implementation) is None
    }


def pipeline_scripts(pipeline: Pipeline) -> dict[str, str]:
    """Script node id -> script name."""
    return {node.id: name for node in pipeline.nodes if (name := script_name(node.implementation))}


def without_steps(pipeline: Pipeline, step_names: set[str]) -> Pipeline:
    """A copy of pipeline without step_names' nodes."""
    result = Pipeline.from_json(pipeline.to_json())
    for node_id in pipeline.order():
        if step_name(node_id) in step_names:
            result.remove(node_id)
    return result


def add_script_nodes(target: Pipeline, source: Pipeline) -> None:
    """Copies source's script nodes, and their edges to target's nodes, into target."""
    for node in source.nodes:
        if script_name(node.implementation) and not target.has_node(node.id):
            target.add(Node.from_json(node.to_json()))
    for edge in source.edges:
        if target.has_node(edge.source) and target.has_node(edge.target):
            if pipeline_scripts(target).keys() & {edge.source, edge.target}:
                target.connect(edge.source, edge.source_slot, edge.target, edge.target_slot)


def _script_run(node: Node, result: StepResult, folder: str) -> rec.Run:
    artefacts = {
        "report": rec.Artefact(ArtefactType(DataKind.REPORT), rec.relative_path(path, folder))
        for path in result.output_files.values()
        if isinstance(path, str) and os.path.isfile(path)
    }
    return rec.Run(
        node=node.id,
        kind=node.kind,
        implementation=node.implementation,
        status=rec.RunStatus.SUCCEEDED if artefacts else rec.RunStatus.FAILED,
        params=dict(node.params),
        artefacts=artefacts,
        metrics=_metrics(result),
    )


def _artefacts(step_name: str, result: StepResult, folder: str) -> dict[str, rec.Artefact]:
    labels = _STEPS[step_name][2]
    artefacts = {}
    for label, path in result.output_files.items():
        if not isinstance(path, str) or not os.path.isfile(path):
            continue
        if label in labels:
            slot, type_ = labels[label]
        elif step_name == "exporter":
            # merged.mtz is the step's hkl output; the other formats by name
            slot = "hkl" if label == "merged.mtz" else label
            type_ = ArtefactType(DataKind.HKL, Stage.MERGED if "merged" in label else Stage.SCALED)
        else:
            continue
        artefacts[slot] = rec.Artefact(type_, rec.relative_path(path, folder))
    return artefacts


def _metrics(result: StepResult) -> dict[str, float]:
    return {
        k: float(v)
        for k, v in result.output_metrics.items()
        if isinstance(v, (int, float)) and not isinstance(v, bool)
    }


def make_run(
    step_name: str,
    result: StepResult,
    folder: str,
    params: dict[str, str] | None = None,
    cohort: rec.Cohort | None = None,
    implementation: str = DIALS,
) -> rec.Run:
    artefacts = _artefacts(step_name, result, folder)
    succeeded = bool(result.output_files) and bool(artefacts)
    return rec.Run(
        node=node_id(step_name),
        kind=step_kind(step_name),
        implementation=implementation,
        status=rec.RunStatus.SUCCEEDED if succeeded else rec.RunStatus.FAILED,
        params=dict(params or {}),
        artefacts=artefacts,
        metrics=_metrics(result),
        cohort=cohort,
    )


def write_record(
    folder: str,
    chain: Any,
    step_names: list[str],
    params: dict[str, dict[str, str]] | None = None,
    dataset: str | None = None,
    work_dir: str | None = None,
    implementations: dict[str, str] | None = None,
    pipeline: Pipeline | None = None,
    origin: str = "diffraproc",
) -> str | None:
    """
    Writes `<folder>/diffraview_state.json` for a ChainResult whose outputs
    are in folder: the pipeline of step_names and a run for each step that
    ran (failed ones too), plus pipeline's script nodes and their runs.
    Returns its path, or None if import did not run or the file cannot be
    written.
    """
    params = params or {}
    implementations = implementations or {}
    runs = []
    for step_name, attr in CHAIN_STEPS:
        result = getattr(chain, attr, None)
        if result is not None:
            runs.append(
                make_run(
                    step_name,
                    result,
                    folder,
                    params.get(step_name),
                    implementation=implementations.get(step_name, DIALS),
                )
            )
    if not runs or not runs[0].succeeded:
        return None
    record = rec.Record(
        pipeline=build_pipeline(step_names, params, implementations),
        experiment_type=EXPERIMENT_TYPE,
        origin=rec.Origin(origin, dataset, work_dir),
    )
    if pipeline is not None:
        add_script_nodes(record.pipeline, pipeline)
    for run in runs:
        record.set_run(run)
    for node_id_, result in (getattr(chain, "script_results", None) or {}).items():
        if pipeline is not None and record.pipeline.has_node(node_id_):
            record.set_run(_script_run(record.pipeline.node(node_id_), result, folder))
    try:
        return rec.save(folder, record)
    except OSError as exc:
        print(f"[run record] could not write {folder}: {exc}")
        return None


def add_cohort_runs(
    folder: str,
    cohort: rec.Cohort,
    results: dict[str, StepResult | None],
    params: dict[str, dict[str, str]] | None = None,
) -> str | None:
    """
    Adds a cohort's joint runs (symmetry, scaler, exporter: step name ->
    result) to the record already in a member's folder, and their nodes to
    its pipeline. None if the folder has no record.
    """
    record = rec.load(folder)
    if record is None or record.pipeline is None:
        return None
    params = params or {}
    names = [name for name, _attr in CHAIN_STEPS if name in results and results[name] is not None]
    existing = [name for name, _attr in CHAIN_STEPS if record.pipeline.has_node(node_id(name))]
    order = [name for name, _attr in CHAIN_STEPS if name in existing or name in names]
    node_params = {name: record.pipeline.node(node_id(name)).params for name in existing}
    programs = {name: record.pipeline.node(node_id(name)).implementation for name in existing}
    previous = record.pipeline
    record.pipeline = build_pipeline(order, {**node_params, **params}, programs)
    add_script_nodes(record.pipeline, previous)
    for name in names:
        record.set_run(make_run(name, results[name], folder, params.get(name), cohort))
    try:
        return rec.save(folder, record)
    except OSError as exc:
        print(f"[run record] could not write {folder}: {exc}")
        return None
