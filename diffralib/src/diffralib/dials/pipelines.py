"""
DiffraView's step-by-step workflow as a pipeline. Node ids are DiffraView's
step ids. Any node can be given another implementation (e.g. XDS spot
finding) whose spec has the same inputs and outputs.
"""

from __future__ import annotations

from ..pipeline import Node, Pipeline
from ..registry import default_registry
from ..spec import SpecRegistry
from ..kinds import ExperimentType, StepKind
from .specs import DIALS

IMPORT = "import"
FIND_SPOTS = "find_spots"
INDEX = "index"
REFINE_BRAVAIS_SETTINGS = "refine_bravais_settings"
REINDEX = "reindex"
REFINE = "refine"
INTEGRATE = "integrate"
SYMMETRY = "symmetry"
APPLY_SYMMETRY = "apply_symmetry"
COSYM = "cosym"
LAMBDA_NORM = "lambda_norm"
SCALE = "scale"
EXPORT_SCALED = "export_scaled"
MERGE = "merge"
EXPORT = "export"
ESTIMATE_GAIN = "estimate_gain"
DETECT_BLANKS = "detect_blanks"
SEARCH_BEAM_POSITION = "search_beam_position"
CHECK_INDEXING_SYMMETRY = "check_indexing_symmetry"
CLUSTER = "cluster"
ESTIMATE_RESOLUTION = "estimate_resolution"
SPACE_GROUP = "space_group"
TWO_THETA_REFINE = "two_theta_refine"

_NODES = [
    (IMPORT, StepKind.IMPORT),
    (ESTIMATE_GAIN, StepKind.ESTIMATE_GAIN),
    (FIND_SPOTS, StepKind.FIND_SPOTS),
    (DETECT_BLANKS, StepKind.DETECT_BLANKS),
    (SEARCH_BEAM_POSITION, StepKind.SEARCH_BEAM_POSITION),
    (INDEX, StepKind.INDEX),
    (CHECK_INDEXING_SYMMETRY, StepKind.CHECK_INDEXING_SYMMETRY),
    (REFINE_BRAVAIS_SETTINGS, StepKind.REFINE_BRAVAIS_SETTINGS),
    (REINDEX, StepKind.REINDEX),
    (REFINE, StepKind.REFINE),
    (INTEGRATE, StepKind.INTEGRATE),
    (SYMMETRY, StepKind.SYMMETRY),
    (APPLY_SYMMETRY, StepKind.APPLY_SYMMETRY),
    (CLUSTER, StepKind.CLUSTER),
    (COSYM, StepKind.COSYM),
    (LAMBDA_NORM, StepKind.LAMBDA_NORM),
    (SCALE, StepKind.SCALE),
    (ESTIMATE_RESOLUTION, StepKind.ESTIMATE_RESOLUTION),
    (SPACE_GROUP, StepKind.SPACE_GROUP),
    (TWO_THETA_REFINE, StepKind.TWO_THETA_REFINE),
    (EXPORT_SCALED, StepKind.EXPORT),
    (MERGE, StepKind.MERGE),
    (EXPORT, StepKind.EXPORT),
]

_PAIR = ("experiments", "reflections")

# Steps the step-by-step TOF/Laue workflow leaves out (cosym, lambda_norm,
# scale and export_scaled take their place)
_NOT_STEP_BY_STEP = {
    ExperimentType.TOF: {SYMMETRY, APPLY_SYMMETRY, EXPORT},
    ExperimentType.LAUE: {SYMMETRY, APPLY_SYMMETRY, EXPORT},
}

# Steps whose outputs are the scaled data, scale's first
_SCALED = (SCALE, ESTIMATE_RESOLUTION, SPACE_GROUP, TWO_THETA_REFINE)

# (source, target, slots); several sources of one slot are alternatives, first is the default
_EDGES = [
    (IMPORT, FIND_SPOTS, ("experiments",)),
    (ESTIMATE_GAIN, FIND_SPOTS, ("experiments",)),
    (IMPORT, ESTIMATE_GAIN, ("experiments",)),
    (FIND_SPOTS, DETECT_BLANKS, _PAIR),
    (FIND_SPOTS, SEARCH_BEAM_POSITION, _PAIR),
    (DETECT_BLANKS, SEARCH_BEAM_POSITION, _PAIR),
    (FIND_SPOTS, INDEX, _PAIR),
    (DETECT_BLANKS, INDEX, _PAIR),
    (SEARCH_BEAM_POSITION, INDEX, _PAIR),
    (INDEX, CHECK_INDEXING_SYMMETRY, _PAIR),
    (INDEX, REFINE_BRAVAIS_SETTINGS, _PAIR),
    (INDEX, REINDEX, _PAIR),
    (REFINE_BRAVAIS_SETTINGS, REINDEX, ("solutions",)),
    (INDEX, REFINE, _PAIR),
    (REINDEX, REFINE, _PAIR),
    (CHECK_INDEXING_SYMMETRY, REFINE, _PAIR),
    (REFINE, INTEGRATE, _PAIR),
    (INTEGRATE, SYMMETRY, _PAIR),
    (INTEGRATE, APPLY_SYMMETRY, _PAIR),
    (SYMMETRY, APPLY_SYMMETRY, ("solutions",)),
    (APPLY_SYMMETRY, CLUSTER, _PAIR),
    (INTEGRATE, COSYM, _PAIR),
    (INTEGRATE, LAMBDA_NORM, _PAIR),
    (COSYM, LAMBDA_NORM, _PAIR),
    (INTEGRATE, SCALE, _PAIR),
    (APPLY_SYMMETRY, SCALE, _PAIR),
    (CLUSTER, SCALE, _PAIR),
    (COSYM, SCALE, _PAIR),
    (LAMBDA_NORM, SCALE, _PAIR),
    (SCALE, ESTIMATE_RESOLUTION, _PAIR),
    (SCALE, SPACE_GROUP, _PAIR),
    (ESTIMATE_RESOLUTION, SPACE_GROUP, _PAIR),
    (SCALE, TWO_THETA_REFINE, _PAIR),
    (ESTIMATE_RESOLUTION, TWO_THETA_REFINE, _PAIR),
    (SPACE_GROUP, TWO_THETA_REFINE, _PAIR),
    *((source, target, _PAIR) for target in (EXPORT_SCALED, MERGE) for source in _SCALED),
    (INTEGRATE, EXPORT, _PAIR),
    (APPLY_SYMMETRY, EXPORT, _PAIR),
]


def default_pipeline(
    experiment_type: ExperimentType,
    implementations: dict[str, str] | None = None,
    registry: SpecRegistry | None = None,
) -> Pipeline:
    """
    The workflow for experiment_type, without nodes no implementation can
    run for it. implementations: {node id: implementation} replacing DIALS.
    """
    registry = registry or default_registry()
    implementations = implementations or {}
    pipeline = Pipeline(name=f"DiffraView {experiment_type.value.lower()}")
    for node_id, kind in _NODES:
        if node_id in _NOT_STEP_BY_STEP.get(experiment_type, ()):
            continue
        if node_id in implementations:
            registry.get(kind, implementations[node_id], experiment_type)
            pipeline.add(Node(node_id, kind, implementations[node_id]))
        elif registry.find(kind, DIALS, experiment_type) is not None:
            pipeline.add(Node(node_id, kind, DIALS))
    for source, target, slots in _edges(experiment_type):
        if pipeline.has_node(source) and pipeline.has_node(target):
            for slot in slots:
                pipeline.connect(source, slot, target, slot)
    _drop_unfed(pipeline, registry, experiment_type)
    pipeline.check(registry, experiment_type)
    return pipeline


def _edges(experiment_type: ExperimentType) -> list:
    """_EDGES; TOF/Laue export what is there, one run being unscalable."""
    if experiment_type not in _NOT_STEP_BY_STEP:
        return _EDGES
    scaled = _EDGES.index((SCALE, EXPORT_SCALED, _PAIR))
    earlier = [(source, EXPORT_SCALED, _PAIR) for source in (INTEGRATE, COSYM, LAMBDA_NORM)]
    return [*_EDGES[:scaled], *earlier, *_EDGES[scaled:]]


def _drop_unfed(pipeline: Pipeline, registry: SpecRegistry, experiment_type) -> None:
    """Remove nodes whose only sources were removed (e.g. export_scaled without scale)."""
    while True:
        unfed = [
            node.id
            for node in pipeline.nodes
            if node.id != IMPORT
            and any(
                not pipeline.sources(node.id, slot)
                for slot in registry.get(node.kind, node.implementation, experiment_type)
                .required_inputs()
            )
        ]
        if not unfed:
            return
        for node_id in unfed:
            pipeline.remove(node_id)


def primary_source(pipeline: Pipeline, node_id: str) -> str | None:
    """Node whose outputs node_id reads by default (its first input's first source)."""
    for edge in pipeline.inputs_of(node_id):
        return edge.source
    return None


def input_options(pipeline: Pipeline, node_id: str) -> list[str]:
    """Nodes node_id can read its experiments and reflections from, default first."""
    return [edge.source for edge in pipeline.sources(node_id, "reflections")] or [
        edge.source for edge in pipeline.sources(node_id, "experiments")
    ]


def add_default_node(pipeline: Pipeline, node_id: str, implementation: str = DIALS) -> Node:
    """
    Add one of the workflow's nodes to pipeline (e.g. one made by another
    app), after the workflow nodes before it, connected as in the workflow.
    """
    if pipeline.has_node(node_id):
        return pipeline.node(node_id)
    ids = [n for n, _kind in _NODES]
    kind = dict(_NODES)[node_id]
    before = set(ids[: ids.index(node_id)])
    position = max(
        (i + 1 for i, node in enumerate(pipeline.nodes) if node.id in before), default=0
    )
    node = Node(node_id, kind, implementation)
    pipeline.nodes.insert(position, node)
    for source, target, slots in _EDGES:
        if node_id in (source, target) and pipeline.has_node(source) and pipeline.has_node(target):
            for slot in slots:
                pipeline.connect(source, slot, target, slot)
    return node
