"""Backend-neutral processing steps."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from diffralib.dials.pipelines import default_pipeline, input_options, primary_source
from diffralib.kinds import ExperimentType as LibExperimentType
from diffralib.record import Cohort, Run

from ..app_types import SoftwareBackend, Status


class StepId(str, Enum):
    IMPORT = "import"
    ESTIMATE_GAIN = "estimate_gain"
    FIND_SPOTS = "find_spots"
    DETECT_BLANKS = "detect_blanks"
    SEARCH_BEAM_POSITION = "search_beam_position"
    INDEX = "index"
    CHECK_INDEXING_SYMMETRY = "check_indexing_symmetry"
    REFINE_BRAVAIS_SETTINGS = "refine_bravais_settings"
    REINDEX = "reindex"
    REFINE = "refine"
    INTEGRATE = "integrate"
    SYMMETRY = "symmetry"
    APPLY_SYMMETRY = "apply_symmetry"
    CLUSTER = "cluster"
    COSYM = "cosym"
    LAMBDA_NORM = "lambda_norm"
    SCALE = "scale"
    ESTIMATE_RESOLUTION = "estimate_resolution"
    SPACE_GROUP = "space_group"
    TWO_THETA_REFINE = "two_theta_refine"
    EXPORT_SCALED = "export_scaled"
    MERGE = "merge"
    EXPORT = "export"


class WorkflowState(Enum):
    imported = 1
    found_spots = 2
    indexed = 3
    refined = 4
    integrated = 5


# Workflow state reached after each step succeeds
STEP_WORKFLOW_STATE = {
    StepId.IMPORT: WorkflowState.imported,
    StepId.FIND_SPOTS: WorkflowState.found_spots,
    StepId.INDEX: WorkflowState.indexed,
    StepId.REINDEX: WorkflowState.indexed,
    StepId.REFINE: WorkflowState.refined,
    StepId.INTEGRATE: WorkflowState.integrated,
}

# GUI target (tab) that receives each step's log, progress and status
STEP_TARGETS = {
    StepId.IMPORT: "import",
    StepId.FIND_SPOTS: "find_spots",
    StepId.INDEX: "index",
    StepId.REFINE_BRAVAIS_SETTINGS: "index",
    StepId.REINDEX: "index",
    StepId.REFINE: "refine",
    StepId.INTEGRATE: "integrate",
    StepId.SYMMETRY: "symmetry",
    StepId.APPLY_SYMMETRY: "symmetry",
    StepId.COSYM: "cosym",
    StepId.LAMBDA_NORM: "lambda_norm",
    StepId.SCALE: "scale",
    StepId.EXPORT_SCALED: "export_scaled",
    StepId.MERGE: "export_scaled",
    StepId.EXPORT: "integrate",
    StepId.ESTIMATE_GAIN: "estimate_gain",
    StepId.DETECT_BLANKS: "detect_blanks",
    StepId.SEARCH_BEAM_POSITION: "search_beam_position",
    StepId.CHECK_INDEXING_SYMMETRY: "check_indexing_symmetry",
    StepId.CLUSTER: "cluster",
    StepId.ESTIMATE_RESOLUTION: "estimate_resolution",
    StepId.SPACE_GROUP: "space_group",
    StepId.TWO_THETA_REFINE: "two_theta_refine",
}

# The xia2 steps around the main ones (pipeline/extra_steps.py), run by DiffraView
EXTRA_STEP_IDS = frozenset(
    {
        StepId.ESTIMATE_GAIN,
        StepId.DETECT_BLANKS,
        StepId.SEARCH_BEAM_POSITION,
        StepId.CHECK_INDEXING_SYMMETRY,
        StepId.CLUSTER,
        StepId.ESTIMATE_RESOLUTION,
        StepId.SPACE_GROUP,
        StepId.TWO_THETA_REFINE,
    }
)

# DiffraView's workflows (node ids are StepId values): rotation's, and TOF's
# (Laue's is the same), which symmetrizes and scales with other steps
WORKFLOW = default_pipeline(LibExperimentType.ROTATION)
TOF_WORKFLOW = default_pipeline(LibExperimentType.TOF)
_WORKFLOWS = (WORKFLOW, TOF_WORKFLOW)


def _carries_data(edge) -> bool:
    """Not a choice among candidates (e.g. a Bravais lattice to reindex with)."""
    return edge.target_slot != "solutions"


def _merged(values):
    """Each workflow's values in turn, without repeats."""
    return tuple(dict.fromkeys(v for vs in values for v in vs))


_NODE_IDS = _merged([n.id for n in w.nodes] for w in _WORKFLOWS)


def _first(node_id: str):
    return next(
        (w for w in _WORKFLOWS if w.has_node(node_id) and primary_source(w, node_id)), None
    )


# Step whose output files each step reads by default (import reads images)
STEP_INPUT_FROM = {
    StepId(node): StepId(primary_source(_first(node), node))
    for node in _NODE_IDS
    if _first(node) is not None
}

# Steps whose outputs never become the current files
KEEP_CURRENT_FILES = frozenset(
    {
        StepId.SYMMETRY,
        StepId.COSYM,
        StepId.LAMBDA_NORM,
        StepId.SCALE,
        StepId.CLUSTER,
        StepId.ESTIMATE_RESOLUTION,
        StepId.SPACE_GROUP,
        StepId.TWO_THETA_REFINE,
        StepId.EXPORT_SCALED,
        StepId.MERGE,
        StepId.EXPORT,
    }
)


def _input_options(node_id: str) -> tuple:
    """In step order, as the last with results is read (default_input_source)."""
    options = _merged(input_options(w, node_id) for w in _WORKFLOWS if w.has_node(node_id))
    order = [step.value for step in StepId]
    return tuple(sorted(options, key=order.index))


# Steps that can read another step's outputs (input_from in workflow.run)
STEP_INPUT_OPTIONS = {
    StepId(node): tuple(StepId(s) for s in _input_options(node))
    for node in _NODE_IDS
    if len(_input_options(node)) > 1
}


def _downstream(node_id: str) -> tuple:
    return _merged(
        w.downstream(node_id, _carries_data) for w in _WORKFLOWS if w.has_node(node_id)
    )


# Steps whose results are invalidated when a step is run again
SUCCEEDING_STEPS = {
    StepId(node): [StepId(s) for s in _downstream(node)]
    for node in _NODE_IDS
    if _downstream(node)
}


@dataclass
class StepOutputs:
    """DIALS files a step produced, relative to the processing dir."""

    expt: str | None = None
    refl: str | None = None

    def files(self) -> list[str]:
        return [f for f in (self.expt, self.refl) if f is not None]


@dataclass
class StepInputs:
    """Absolute paths a step reads: images for import, DIALS files otherwise."""

    images: list[str] = field(default_factory=list)
    expt: str | None = None
    refl: str | None = None


@dataclass
class Step:
    """A step's last run: which backend ran it and what it produced."""

    id: StepId
    args: dict[str, str] = field(default_factory=dict)
    log: str = ""
    status: Status = Status.Default
    backend: SoftwareBackend | None = None
    outputs: StepOutputs | None = None
    command: list[str] | None = None
    # The recorded run this was loaded from (maybe another app's), until rerun or reset
    run: Run | None = None

    @property
    def cohort(self) -> Cohort | None:
        return self.run.cohort if self.run is not None else None

    def clear_result(self):
        self.backend = None
        self.outputs = None
        self.command = None
        self.run = None


def create_workflow() -> dict[StepId, Step]:
    return {step_id: Step(step_id) for step_id in StepId}


@dataclass
class StepResult:
    success: bool
    # Unformatted log (stdout on success, the error otherwise)
    output: str
    outputs: StepOutputs | None = None
    command: list[str] | None = None
