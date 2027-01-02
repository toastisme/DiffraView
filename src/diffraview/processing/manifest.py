"""
diffraview_state.json in a processing dir: diffralib's run record. Two writers:

- The interactive steps: DiffraView reads and writes its steps' runs (node ids
  are StepId values) and keeps everything else (the app that made the folder,
  other nodes' runs, and runs it has not redone, as recorded). Steps it runs
  are added to the pipeline. Its own state is kept in the record's extras:
  user-edited experiment descriptions, the run a folder was made from (e.g.
  xia2) and the mask drawn in the experiment viewer.
- The pipeline engine (write_record, add_cohort_runs): the pipeline that ran
  in a dataset's folder, and each step's files, params and metrics. A
  per-image cohort's joint scale is in the folder above, so its run records
  the cohort and points at the joint files. The engine and DiffraProc's
  training name steps by DiffraProc's step names (spotfinder, ...), mapped
  to node ids here.

Torch- and DIALS-free.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

from diffralib.dials import legacy
from diffralib.dials.pipelines import add_default_node, default_pipeline
from diffralib.kinds import ArtefactType, DataKind, Stage, StepKind
from diffralib.kinds import ExperimentType as LibExperimentType
from diffralib.pipeline import Node, Pipeline
from diffralib.registry import default_registry

from diffralib import record as lib_record
from diffralib.scripts import script_name

from ..app_types import ExperimentType, SoftwareBackend
from .steps import Step, StepId, StepOutputs

if TYPE_CHECKING:
    from ..pipeline.step import StepResult

MANIFEST_FILENAME = lib_record.RECORD_FILENAME

_STEP_IDS = {step_id.value for step_id in StepId}
_BACKENDS = {backend.value.lower(): backend for backend in SoftwareBackend}
_EXTRAS = ("descriptions", "source", "mask")


def _step_from_run(step_id: StepId, run: lib_record.Run) -> Step:
    """The step with run's results, or only its params if it failed or has no files."""
    step = Step(step_id, args=dict(run.params), run=run)
    backend = _BACKENDS.get(run.implementation)
    expt = run.artefact(DataKind.EXPERIMENTS)
    refl = run.artefact(DataKind.REFLECTIONS)
    if backend is None or not run.succeeded or (expt is None and refl is None):
        return step
    step.backend = backend
    step.outputs = StepOutputs(expt.path if expt else None, refl.path if refl else None)
    step.command = run.command
    return step


def _artefact(node: str, slot: str, path: str) -> lib_record.Artefact:
    """An experiments or reflections file of node's kind of step."""
    _kind, expt_stage, refl_stage = lib_record.V1_STEPS[node]
    if slot == "experiments":
        return lib_record.Artefact(ArtefactType(DataKind.EXPERIMENTS, expt_stage), path)
    return lib_record.Artefact(ArtefactType(DataKind.REFLECTIONS, refl_stage), path)


def run_from_step(step: Step) -> lib_record.Run:
    node = step.id.value
    artefacts = {}
    if step.outputs.expt:
        artefacts["experiments"] = _artefact(node, "experiments", step.outputs.expt)
    if step.outputs.refl:
        artefacts["reflections"] = _artefact(node, "reflections", step.outputs.refl)
    return lib_record.Run(
        node=node,
        kind=lib_record.V1_STEPS[node][0],
        implementation=step.backend.value.lower(),
        params=dict(step.args),
        command=step.command,
        artefacts=artefacts,
    )


def save(
    processing_dir: str,
    steps: dict[StepId, Step],
    descriptions: dict[str, dict[str, str]] | None = None,
    source: dict | None = None,
    mask: dict | None = None,
    experiment_type: ExperimentType | None = None,
):
    record = lib_record.load(processing_dir) or lib_record.Record()
    record.clear([node for node in list(record.runs) if node in _STEP_IDS])
    ran = []
    for step in steps.values():
        if step.run is not None:
            record.set_run(step.run)
        elif step.outputs is not None:
            record.set_run(run_from_step(step))
            ran.append(step)
    for key, value in zip(_EXTRAS, (descriptions, source, mask)):
        if value:
            record.extras[key] = value
        else:
            record.extras.pop(key, None)
    if experiment_type is not None:
        record.experiment_type = LibExperimentType(experiment_type.value)
        if record.pipeline is None:
            record.pipeline = default_pipeline(record.experiment_type)
    if record.pipeline is not None:
        _add_to_pipeline(record.pipeline, ran)
    if record.origin is None:
        record.origin = lib_record.Origin("diffraview")
    lib_record.save(processing_dir, record)


def _add_to_pipeline(pipeline, steps: list[Step]) -> None:
    """Steps DiffraView ran (or found by file name) as pipeline nodes, with what they ran with."""
    for step in steps:
        node = add_default_node(pipeline, step.id.value, step.backend.value.lower())
        if step.command is not None:
            node.implementation = step.backend.value.lower()
            node.params = dict(step.args)


def load(processing_dir: str) -> dict[StepId, Step] | None:
    """Recorded steps, or None if there is no manifest."""
    record = lib_record.load(processing_dir)
    if record is None:
        return None
    steps = {}
    for node, run in record.runs.items():
        if node not in _STEP_IDS:
            continue
        steps[StepId(node)] = _step_from_run(StepId(node), run)
    return steps


def recover_legacy(processing_dir: str) -> dict[StepId, StepOutputs] | None:
    """Step outputs found from DIALS file names, for folders with no manifest."""
    record = legacy.recover(processing_dir)
    if record is None:
        return None
    return {StepId(node): _step_from_run(StepId(node), run).outputs for node, run in record.runs.items()}


def load_processed_by(processing_dir: str) -> dict | None:
    """
    The app that made the folder, if not DiffraView, and its pipeline:
    {app, dataset, steps: [{step, status ("succeeded", "failed", "not_run"), cohort}]}.
    """
    record = lib_record.load(processing_dir)
    if record is None or record.origin is None or record.origin.app == "diffraview":
        return None
    steps = []
    nodes = record.pipeline.nodes if record.pipeline is not None else []
    for node in nodes:
        run = record.run(node.id)
        steps.append(
            {
                "step": node.id,
                "implementation": node.implementation,
                "status": run.status.value if run is not None else "not_run",
                "cohort": run.cohort.name if run is not None and run.cohort else None,
            }
        )
    return {"app": record.origin.app, "dataset": record.origin.dataset, "steps": steps}


def load_pipeline_backends(processing_dir: str) -> dict[StepId, SoftwareBackend]:
    """The backend of each pipeline node DiffraView has a step and backend for."""
    record = lib_record.load(processing_dir)
    if record is None or record.pipeline is None:
        return {}
    return {
        StepId(node.id): _BACKENDS[node.implementation]
        for node in record.pipeline.nodes
        if node.id in _STEP_IDS and node.implementation in _BACKENDS
    }


def _extra(processing_dir: str, key: str):
    record = lib_record.load(processing_dir)
    return None if record is None else record.extras.get(key)


def load_descriptions(processing_dir: str) -> dict[str, dict[str, str]]:
    """User-edited descriptions by experiment index ({"instrument", "experiment"})."""
    return _extra(processing_dir, "descriptions") or {}


def load_source(processing_dir: str) -> dict | None:
    """The run the folder was made from, if any."""
    return _extra(processing_dir, "source")


def load_mask(processing_dir: str) -> dict | None:
    """Stored mask ({"file", "polygons"}), if any."""
    return _extra(processing_dir, "mask")


# The pipeline engine's records

DIALS = "dials"
# XDS' files the XDS scale and CCP4 export read
XDS_ASCII_HKL = "xds_ascii.hkl"
XSCALE_HKL = "xscale.hkl"
_HKL_STAGES = {XDS_ASCII_HKL: Stage.INTEGRATED, XSCALE_HKL: Stage.SCALED}
# A run's experiment type unless given (DiffraProc processes rotation data)
EXPERIMENT_TYPE = LibExperimentType.ROTATION
# TOF steps' output files (written by the DIALS programs)
LAMBDA_NORM_EXPT = "lambda_norm.expt"
LAMBDA_NORM_REFL = "lambda_norm.refl"
# A TOF export's file (SHELX or MTZ)
TOF_EXPORT_HKL = "exported.hkl"
TOF_EXPORT_MTZ = "exported.mtz"

# DiffraProc step name -> (node id, {output label: slot}); kinds and
# artefact types from lib_record.V1_STEPS
_STEPS: dict[str, tuple[str, dict[str, str]]] = {
    "import": ("import", {"imported.expt": "experiments"}),
    "spotfinder": (
        "find_spots",
        {"imported.expt": "experiments", "strong.refl": "reflections"},
    ),
    "indexer": ("index", {"indexed.expt": "experiments", "indexed.refl": "reflections"}),
    "refiner": ("refine", {"refined.expt": "experiments", "refined.refl": "reflections"}),
    "integrator": (
        "integrate",
        {"integrated.expt": "experiments", "integrated.refl": "reflections"},
    ),
    "cosym": ("cosym", {"symmetrized.expt": "experiments", "symmetrized.refl": "reflections"}),
    "lambda_norm": (
        "lambda_norm",
        {LAMBDA_NORM_EXPT: "experiments", LAMBDA_NORM_REFL: "reflections"},
    ),
    "symmetry": (
        "symmetry",
        {"symmetrized.expt": "experiments", "symmetrized.refl": "reflections"},
    ),
    "scaler": ("scale", {"scaled.expt": "experiments", "scaled.refl": "reflections"}),
    # DiffraView's export_scaled; files recorded by name (see _artefacts)
    "exporter": ("export_scaled", {}),
    # The xia2 steps around the main ones, named by their node ids
    "estimate_gain": ("estimate_gain", {"imported.expt": "experiments"}),
    "detect_blanks": (
        "detect_blanks",
        {"imported.expt": "experiments", "strong.refl": "reflections"},
    ),
    "search_beam_position": (
        "search_beam_position",
        {"imported.expt": "experiments", "strong.refl": "reflections"},
    ),
    "check_indexing_symmetry": (
        "check_indexing_symmetry",
        {"indexed.expt": "experiments", "indexed.refl": "reflections"},
    ),
    "cluster": ("cluster", {"symmetrized.expt": "experiments", "symmetrized.refl": "reflections"}),
    "estimate_resolution": (
        "estimate_resolution",
        {"scaled.expt": "experiments", "scaled.refl": "reflections"},
    ),
    "space_group": ("space_group", {"scaled.expt": "experiments", "scaled.refl": "reflections"}),
    "two_theta_refine": (
        "two_theta_refine",
        {"scaled.expt": "experiments", "scaled.refl": "reflections"},
    ),
}

# The xia2 steps' nodes, whose other files are recorded as reports
_EXTRA_REPORTS = frozenset(
    {"cluster", "estimate_resolution", "space_group", "two_theta_refine"}
)

# Order of a ChainResult's steps, with its attribute
CHAIN_STEPS = (
    ("import", "import_result"),
    ("estimate_gain", "estimate_gain_result"),
    ("spotfinder", "spotfinder_result"),
    ("detect_blanks", "detect_blanks_result"),
    ("search_beam_position", "search_beam_position_result"),
    ("indexer", "indexer_result"),
    ("check_indexing_symmetry", "check_indexing_symmetry_result"),
    ("refiner", "refiner_result"),
    ("integrator", "integrator_result"),
    ("cosym", "cosym_result"),
    ("lambda_norm", "lambda_norm_result"),
    ("symmetry", "symmetry_result"),
    ("cluster", "cluster_result"),
    ("scaler", "scaler_result"),
    ("estimate_resolution", "estimate_resolution_result"),
    ("space_group", "space_group_result"),
    ("two_theta_refine", "two_theta_refine_result"),
    ("exporter", "exporter_result"),
)


def node_id(step_name: str) -> str:
    """The node id of a DiffraProc step; a script node's node id is its step name."""
    return _STEPS[step_name][0] if step_name in _STEPS else step_name


def step_name(node_id: str) -> str:
    """The DiffraProc step a node id of build_pipeline runs; a script node's
    step name is its node id."""
    return next((name for name, (nid, _o) in _STEPS.items() if nid == node_id), node_id)


def output_label(step: str, slot: str) -> str | None:
    """The file label of a step's output slot, e.g. strong.refl."""
    return next((label for label, s in _STEPS[step][1].items() if s == slot), None)


def step_kind(step_name: str) -> StepKind:
    return lib_record.V1_STEPS[node_id(step_name)][0]


def build_pipeline(
    step_names: list[str],
    params: dict[str, dict[str, str]] | None = None,
    implementations: dict[str, str] | None = None,
    experiment_type: LibExperimentType = EXPERIMENT_TYPE,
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
    return Pipeline.chain(nodes, default_registry(), experiment_type)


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


def _script_run(node: Node, result: StepResult, folder: str) -> lib_record.Run:
    artefacts = {
        "report": lib_record.Artefact(ArtefactType(DataKind.REPORT), lib_record.relative_path(path, folder))
        for path in result.output_files.values()
        if isinstance(path, str) and os.path.isfile(path)
    }
    return lib_record.Run(
        node=node.id,
        kind=node.kind,
        implementation=node.implementation,
        status=lib_record.RunStatus.SUCCEEDED if artefacts else lib_record.RunStatus.FAILED,
        params=dict(node.params),
        artefacts=artefacts,
        metrics=_metrics(result),
    )


def _artefacts(step_name: str, result: StepResult, folder: str) -> dict[str, lib_record.Artefact]:
    node, labels = _STEPS[step_name]
    artefacts = {}
    for label, path in result.output_files.items():
        if not isinstance(path, str) or not os.path.isfile(path):
            continue
        relative = lib_record.relative_path(path, folder)
        if label in labels:
            artefacts[labels[label]] = _artefact(node, labels[label], relative)
        elif label in _HKL_STAGES:
            artefacts["hkl"] = lib_record.Artefact(
                ArtefactType(DataKind.HKL, _HKL_STAGES[label]), relative
            )
        elif step_name in _EXTRA_REPORTS:
            # e.g. refined_cell.cif, correlation_matrix.html
            artefacts[label] = lib_record.Artefact(ArtefactType(DataKind.REPORT), relative)
        elif step_name == "exporter":
            # merged.mtz is the step's hkl output; the other formats by name
            slot = "hkl" if label in ("merged.mtz", TOF_EXPORT_HKL, TOF_EXPORT_MTZ) else label
            type_ = ArtefactType(DataKind.HKL, Stage.MERGED if "merged" in label else Stage.SCALED)
            artefacts[slot] = lib_record.Artefact(type_, relative)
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
    cohort: lib_record.Cohort | None = None,
    implementation: str = DIALS,
) -> lib_record.Run:
    artefacts = _artefacts(step_name, result, folder)
    succeeded = bool(result.output_files) and bool(artefacts)
    return lib_record.Run(
        node=node_id(step_name),
        kind=step_kind(step_name),
        implementation=implementation,
        status=lib_record.RunStatus.SUCCEEDED if succeeded else lib_record.RunStatus.FAILED,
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
    experiment_type: LibExperimentType = EXPERIMENT_TYPE,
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
    record = lib_record.Record(
        pipeline=build_pipeline(step_names, params, implementations, experiment_type),
        experiment_type=experiment_type,
        origin=lib_record.Origin(origin, dataset, work_dir),
    )
    if pipeline is not None:
        add_script_nodes(record.pipeline, pipeline)
    for run in runs:
        record.set_run(run)
    for node_id_, result in (getattr(chain, "script_results", None) or {}).items():
        if pipeline is not None and record.pipeline.has_node(node_id_):
            record.set_run(_script_run(record.pipeline.node(node_id_), result, folder))
    try:
        return lib_record.save(folder, record)
    except OSError as exc:
        print(f"[run record] could not write {folder}: {exc}")
        return None


def add_cohort_runs(
    folder: str,
    cohort: lib_record.Cohort,
    results: dict[str, StepResult | None],
    params: dict[str, dict[str, str]] | None = None,
) -> str | None:
    """
    Adds a cohort's joint runs (symmetry, scaler, exporter: step name ->
    result) to the record already in a member's folder, and their nodes to
    its pipeline. None if the folder has no record.
    """
    record = lib_record.load(folder)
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
        return lib_record.save(folder, record)
    except OSError as exc:
        print(f"[run record] could not write {folder}: {exc}")
        return None
