"""
diffraview_state.json in a processing dir: diffralib's run record. DiffraView
reads and writes its steps' runs (node ids are StepId values) and keeps
everything else (the app that made the folder, other nodes' runs, and runs it
has not redone, as recorded). Steps it runs are added to the pipeline. Its own state is kept in the record's extras: user-edited experiment
descriptions, the run a folder was made from (e.g. xia2) and the mask drawn in
the experiment viewer.
"""

from __future__ import annotations

from diffralib import record as lib_record
from diffralib.dials import legacy
from diffralib.dials.pipelines import add_default_node, default_pipeline
from diffralib.kinds import ArtefactType, DataKind
from diffralib.kinds import ExperimentType as LibExperimentType

from ..app_types import ExperimentType, SoftwareBackend
from .steps import Step, StepId, StepOutputs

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


def _run_from_step(step: Step) -> lib_record.Run:
    kind, expt_stage, refl_stage = lib_record.V1_STEPS[step.id.value]
    artefacts = {}
    if step.outputs.expt:
        artefacts["experiments"] = lib_record.Artefact(
            ArtefactType(DataKind.EXPERIMENTS, expt_stage), step.outputs.expt
        )
    if step.outputs.refl:
        artefacts["reflections"] = lib_record.Artefact(
            ArtefactType(DataKind.REFLECTIONS, refl_stage), step.outputs.refl
        )
    return lib_record.Run(
        node=step.id.value,
        kind=kind,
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
            record.set_run(_run_from_step(step))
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
