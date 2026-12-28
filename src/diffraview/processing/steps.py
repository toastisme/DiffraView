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
    FIND_SPOTS = "find_spots"
    INDEX = "index"
    REFINE_BRAVAIS_SETTINGS = "refine_bravais_settings"
    REINDEX = "reindex"
    REFINE = "refine"
    INTEGRATE = "integrate"
    SYMMETRY = "symmetry"
    APPLY_SYMMETRY = "apply_symmetry"
    SCALE = "scale"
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
    StepId.SYMMETRY: "integrate",
    StepId.APPLY_SYMMETRY: "integrate",
    StepId.SCALE: "scale",
    StepId.EXPORT_SCALED: "scale",
    StepId.MERGE: "scale",
    StepId.EXPORT: "integrate",
}

# DiffraView's workflow (node ids are StepId values); TOF and Laue use a subset
WORKFLOW = default_pipeline(LibExperimentType.ROTATION)


def _carries_data(edge) -> bool:
    """Not a choice among candidates (e.g. a Bravais lattice to reindex with)."""
    return edge.target_slot != "solutions"


# Step whose output files each step reads by default (import reads images)
STEP_INPUT_FROM = {
    StepId(node.id): StepId(primary_source(WORKFLOW, node.id))
    for node in WORKFLOW.nodes
    if primary_source(WORKFLOW, node.id) is not None
}

# Steps whose outputs never become the current files
KEEP_CURRENT_FILES = frozenset(
    {StepId.SYMMETRY, StepId.SCALE, StepId.EXPORT_SCALED, StepId.MERGE, StepId.EXPORT}
)

# Steps that can read another step's outputs (input_from in workflow.run)
STEP_INPUT_OPTIONS = {
    StepId(node.id): tuple(StepId(s) for s in input_options(WORKFLOW, node.id))
    for node in WORKFLOW.nodes
    if len(input_options(WORKFLOW, node.id)) > 1
}

# Steps whose results are invalidated when a step is run again
SUCCEEDING_STEPS = {
    StepId(node.id): [StepId(s) for s in WORKFLOW.downstream(node.id, _carries_data)]
    for node in WORKFLOW.nodes
    if WORKFLOW.downstream(node.id, _carries_data)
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
