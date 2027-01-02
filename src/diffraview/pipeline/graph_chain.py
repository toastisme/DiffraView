"""
Pipeline graphs: the node types the engine runs, saved graphs (DiffraLib
Pipeline JSON, or the flow graph's older {nodes, edges, groups}) and the
check that a graph is a pipeline the engine can run. Processing nodes have
DiffraView's step ids (find_spots, ...); a script node runs a script from
custom_scripts/ on earlier outputs and may set params of later steps
(README "Pipelines"). Torch- and DIALS-free.
"""

from __future__ import annotations

import json
import os
from itertools import pairwise
from typing import Any

from diffralib.kinds import ExperimentType, StepKind
from diffralib.pipeline import PARAMS_SLOT, Node, Pipeline, PipelineError, is_data_edge
from diffralib.registry import default_registry

from diffralib import catalogue, scripts
from diffralib import record as rec

from ..processing.manifest import (
    DIALS,
    EXPERIMENT_TYPE,
    add_script_nodes,
    build_pipeline,
    node_id,
    pipeline_implementations,
    pipeline_scripts,
    pipeline_steps,
    step_kind,
)
from .extra_steps import EXTRA_STEPS

# Scripts custom nodes can run: only those in the source tree
SCRIPTS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "custom_scripts"
)
CUSTOM = "custom"
IMPORT = "import"

# The steps the engine runs: spot finding, then any prefix of the later steps
# (symmetry may be left out: the P1 data is scaled)
CHAIN_STEPS = [
    "estimate_gain",
    "spotfinder",
    "detect_blanks",
    "search_beam_position",
    "indexer",
    "check_indexing_symmetry",
    "refiner",
    "integrator",
    "symmetry",
    "cluster",
    "scaler",
    "estimate_resolution",
    "space_group",
    "two_theta_refine",
    "exporter",
]
_ROTATION_OPTIONAL = {"symmetry", *EXTRA_STEPS}
# TOF data's (README "TOF pipelines"); cosym, lambda_norm and scale may be left out
TOF_CHAIN_STEPS = [
    "spotfinder",
    "indexer",
    "refiner",
    "integrator",
    "cosym",
    "lambda_norm",
    "scaler",
    "exporter",
]
_TOF_OPTIONAL = {"cosym", "lambda_norm", "scaler"}
ROTATION = ExperimentType.ROTATION


def chain_steps_for(experiment_type: ExperimentType) -> list[str]:
    return TOF_CHAIN_STEPS if experiment_type == ExperimentType.TOF else CHAIN_STEPS


def optional_steps(experiment_type: ExperimentType) -> set[str]:
    return set(_TOF_OPTIONAL if experiment_type == ExperimentType.TOF else _ROTATION_OPTIONAL)

_LABELS = {
    "spotfinder": "Spot Finding",
    "indexer": "Indexing",
    "refiner": "Refinement",
    "integrator": "Integration",
    "symmetry": "Symmetry",
    "cosym": "Symmetry (cosym)",
    "lambda_norm": "Wavelength Normalisation",
    "scaler": "Scaling",
    "exporter": "Export",
    "estimate_gain": "Estimate Gain",
    "detect_blanks": "Blank Images",
    "search_beam_position": "Search Beam Position",
    "check_indexing_symmetry": "Check Indexing Symmetry",
    "cluster": "Cluster Sweeps",
    "estimate_resolution": "Resolution Cutoff",
    "space_group": "Space Group",
    "two_theta_refine": "Refine Cell (2θ)",
}

# The flow graph's node types, as saved in older graph files -> (step name, program)
LEGACY_NODE_TYPES: dict[str, tuple[str, str]] = {
    "dials-spot-finding": ("spotfinder", DIALS),
    "xds-spot-finding": ("spotfinder", "xds"),
    "dials-indexing": ("indexer", DIALS),
    "xds-indexing": ("indexer", "xds"),
    "dials-refinement": ("refiner", DIALS),
    "dials-integration": ("integrator", DIALS),
    "xds-integration": ("integrator", "xds"),
    "dials-scaling": ("scaler", DIALS),
    "dials-export": ("exporter", DIALS),
}
# DiffraProc's graph_server (until it uses node ids)
NODE_STEP_NAMES = {node_type: step for node_type, (step, _impl) in LEGACY_NODE_TYPES.items()}

# A legacy node's display fields, kept in Node.ui
_LEGACY_UI = ("x", "y", "optimised", "modelOffsetY")


def get_backend(implementation: str) -> Any:
    """The DiffraLib backend for a program other than DIALS."""
    if implementation == "xds":
        from diffralib.xds.backend import XDSBackend

        return XDSBackend()
    if implementation == "ccp4":
        from diffralib.ccp4.backend import CCP4Backend

        return CCP4Backend()
    if implementation == "mantid":
        from diffralib.mantid.backend import MantidBackend

        return MantidBackend()
    if implementation == DIALS:
        # Only for TOF steps; rotation's DIALS steps have their own classes
        from diffralib.dials.backend import DIALSBackend

        return DIALSBackend()
    raise ValueError(f"No backend for {implementation!r}")


def list_scripts() -> list[dict]:
    """The scripts custom nodes can run: their declarations, with their spec."""
    return [
        {**d.to_json(), "spec": scripts.spec(d).to_json()}
        for d in scripts.find_scripts(SCRIPTS_DIR).values()
    ]


def node_kinds(experiment_type: ExperimentType) -> set[tuple[str, str]]:
    """(kind, program) of each node the engine runs for experiment_type's data,
    installed or not."""
    steps = {step_kind(step): step for step in chain_steps_for(experiment_type)}
    return {
        (spec.kind.value, spec.implementation)
        for spec in catalogue.node_types(default_registry(), experiment_type, steps)
    }


# A graph's data type, in its ui (templates and saved graph files)
GRAPH_TYPE_KEY = "experimentType"
GRAPH_TYPES = (ExperimentType.ROTATION, ExperimentType.TOF)


def graph_type(pipeline: Pipeline) -> ExperimentType:
    """The data a graph is for: its ui's, else TOF if it has nodes only TOF
    runs (older files), else rotation."""
    value = pipeline.ui.get(GRAPH_TYPE_KEY)
    for experiment_type in GRAPH_TYPES:
        if value == experiment_type.value:
            return experiment_type
    rotation = node_kinds(ROTATION)
    tof = node_kinds(ExperimentType.TOF)
    for node in pipeline.nodes:
        key = (node.kind.value, node.implementation)
        if node.kind != StepKind.IMPORT and not _is_script(node) and key not in rotation and key in tof:
            return ExperimentType.TOF
    return ROTATION


def node_types(
    check_installed: bool = True, experiment_type: ExperimentType = ROTATION
) -> list[dict]:
    """
    What a pipeline node can be: StepSpec JSON of each (kind, program) the
    engine runs, with its node id (`nodeId`) and whether its program is here
    (`available`).
    """
    steps = {step_kind(step): step for step in chain_steps_for(experiment_type)}
    result = []
    for spec in catalogue.node_types(default_registry(), experiment_type, steps):
        available = True
        if spec.implementation != DIALS:
            try:
                backend = get_backend(spec.implementation)
            except ValueError:
                continue
            available = not check_installed or backend.supports(spec.kind, experiment_type)
        result.append(
            {**spec.to_json(), "nodeId": node_id(steps[spec.kind]), "available": available}
        )
    return result


def _is_script(node: Node) -> bool:
    return node.implementation.startswith(scripts.PREFIX)


def check_pipeline(
    pipeline: Pipeline,
    check_installed: bool = True,
    experiment_type: ExperimentType = ROTATION,
) -> Pipeline:
    """
    The pipeline the engine runs for a graph on experiment_type data: its
    processing nodes chained from import, then its script nodes. ValueError,
    meant for the user, if it can't run or (check_installed) a program isn't here.
    """
    chain = chain_steps_for(experiment_type)
    by_kind = {step_kind(step): step for step in chain}
    processing = [n for n in pipeline.nodes if not _is_script(n) and n.kind != StepKind.IMPORT]
    if not processing:
        raise ValueError("Graph is empty — add a Spot Finding node to run a pipeline.")
    data = experiment_type.value
    for node in processing:
        step = by_kind.get(node.kind)
        if step is None:
            if node.kind in {step_kind(s) for s in (*CHAIN_STEPS, *TOF_CHAIN_STEPS)}:
                raise ValueError(f"{node.label or node.kind.value} can't run on {data} data.")
            raise ValueError(f"{node.label or node.kind.value} can't run in a pipeline yet.")
        if node.id != node_id(step):
            raise ValueError(
                f"Only one {_LABELS[step]} node can run in a pipeline (id {node_id(step)!r})."
            )
    steps = sorted((by_kind[n.kind] for n in processing), key=chain.index)
    optional = optional_steps(experiment_type)
    integrate = next((n for n in processing if n.kind == StepKind.INTEGRATE), None)
    if integrate is not None and integrate.implementation != DIALS:
        # XDS refines as it integrates
        optional.add("refiner")
    chain = [s for s in chain if s in steps or s not in optional]
    if steps != chain[: len(steps)]:
        main = chain_steps_for(experiment_type)
        later = " -> ".join(_LABELS[s] for s in main[main.index("spotfinder") + 1 :])
        raise ValueError(
            f"Unsupported pipeline shape {[_LABELS[s] for s in steps]!r} — only Spot "
            f"Finding, optionally followed in order by any prefix of {later}, is "
            "runnable today ("
            + (
                "Symmetry, Wavelength Normalisation and Scaling may be left out)."
                if experiment_type == ExperimentType.TOF
                else "Symmetry and the xia2 steps around the main ones may be left out; "
                "XDS integration needs no Refinement)."
            )
        )
    ids = [node_id(step) for step in steps]
    links = {(e.source, e.target) for e in pipeline.edges if e.source in ids and e.target in ids}
    expected = set(pairwise(ids))
    if links != expected:
        raise ValueError(
            "Each step must read from the one before it, with no branches: "
            + " -> ".join(_LABELS[s] for s in steps)
        )
    nodes = {n.id: n for n in processing}
    implementations = {
        step: nodes[node_id(step)].implementation
        for step in steps
        if nodes[node_id(step)].implementation != DIALS
    }
    for step, implementation in implementations.items():
        try:
            backend = get_backend(implementation)
        except ValueError:
            raise ValueError(f"{implementation} can't run in a pipeline yet.") from None
        if check_installed and not backend.supports(step_kind(step), experiment_type):
            where = (
                "in ~/mantidworkbench (or DIFFRALIB_MANTID_PYTHON set)"
                if implementation == "mantid"
                else "on the PATH"
            )
            raise ValueError(
                f"{backend.label} {_LABELS[step]} can't run here: is "
                f"{backend.label} installed {where}?"
            )
    if "symmetry" in steps and "scaler" in implementations:
        label = get_backend(implementations["scaler"]).label
        raise ValueError(f"{label} Scaling finds the symmetry itself: remove the Symmetry node.")
    result = build_pipeline(
        [IMPORT, *steps],
        {step: dict(nodes[node_id(step)].params) for step in steps},
        implementations,
        experiment_type,
    )
    result.name, result.inputs, result.ui = pipeline.name, dict(pipeline.inputs), dict(pipeline.ui)
    for node in result.nodes:
        if pipeline.has_node(node.id):
            node.label = pipeline.node(node.id).label
            node.ui = dict(pipeline.node(node.id).ui)
    registry = default_registry()
    for node in pipeline.nodes:
        if _is_script(node):
            _add_script_node(result, pipeline, node, registry)
    try:
        result.check(registry, experiment_type)
    except PipelineError as e:
        raise ValueError(f"Pipeline can't run: {e}") from e
    return result


def add_symmetry_node(pipeline: Pipeline) -> bool:
    """
    Puts a Symmetry node between a rotation graph's integrate and DIALS scale
    nodes, if it has none (graphs from before the node, when the scale found
    the symmetry itself). Later nodes move right to make room.
    """
    kinds = {n.kind for n in pipeline.nodes}
    if kinds & {StepKind.SYMMETRY, StepKind.COSYM, StepKind.LAMBDA_NORM}:
        return False
    integrate = next((n for n in pipeline.nodes if n.kind == StepKind.INTEGRATE), None)
    scale = next((n for n in pipeline.nodes if n.kind == StepKind.SCALE), None)
    if integrate is None or scale is None or scale.implementation != DIALS:
        return False
    reads = [e for e in pipeline.inputs_of(scale.id) if e.source == integrate.id]
    if not reads:
        return False
    symmetry = Node(node_id("symmetry"), StepKind.SYMMETRY, DIALS)
    if pipeline.has_node(symmetry.id):
        return False
    if "x" in scale.ui:
        symmetry.ui = {"x": scale.ui["x"], "y": scale.ui.get("y", 0)}
        for node in pipeline.nodes:
            if node.ui.get("x", -1) >= scale.ui["x"] and node.id != integrate.id:
                node.ui = {**node.ui, "x": node.ui["x"] + 240}
    pipeline.nodes.insert(pipeline.nodes.index(scale), symmetry)
    for edge in reads:
        pipeline.edges.remove(edge)
        pipeline.connect(integrate.id, edge.source_slot, symmetry.id, edge.target_slot)
        pipeline.connect(symmetry.id, edge.source_slot, scale.id, edge.target_slot)
    return True


def _add_script_node(result: Pipeline, graph: Pipeline, node: Node, registry) -> None:
    """Adds graph's script node and its edges to result, the pipeline being built."""
    label = node.label or "Custom"
    name = scripts.script_name(node.implementation)
    if not name:
        raise ValueError(f"Choose a script for the {label} node, or remove it.")
    try:
        declaration = scripts.find_script(SCRIPTS_DIR, name)
        params = scripts.check_params(declaration, node.params)
    except scripts.ScriptError as e:
        raise ValueError(f"{label}: {e}") from e
    label = node.label or declaration.label
    scripts.register(registry, declaration)
    if result.has_node(node.id):
        raise ValueError(f"{label}: node id {node.id!r} is taken")
    reads = [e for e in graph.inputs_of(node.id) if is_data_edge(e)]
    if not reads:
        raise ValueError(f"{label} must read from a processing node.")
    if any(not result.has_node(e.source) for e in reads):
        raise ValueError(f"{label} can only read from processing nodes.")
    result.add(
        Node(
            node.id,
            StepKind.ANALYSIS,
            declaration.implementation,
            {k: str(v) for k, v in params.items() if v is not None},
            label=label,
            ui=dict(node.ui),
        )
    )
    for edge in reads:
        result.connect(edge.source, edge.source_slot, edge.target, edge.target_slot)
    order = result.order()
    source = max((e.source for e in reads), key=order.index)
    for edge in graph.outputs_of(node.id):
        target = graph.node(edge.target) if graph.has_node(edge.target) else None
        if target is None or _is_script(target) or not result.has_node(target.id):
            raise ValueError(f"{label} can only connect to processing nodes.")
        allowed = sorted(k.value for k in declaration.adjusts)
        if target.kind not in declaration.adjusts:
            raise ValueError(
                f"{label} can't set params of {target.kind.value}"
                + (f" (it may set: {', '.join(allowed)})." if allowed else "; it sets none.")
            )
        if order.index(target.id) <= order.index(source):
            raise ValueError(f"{label} can only set params of a step after the one it reads.")
        result.connect(node.id, PARAMS_SLOT, target.id, PARAMS_SLOT)


def _param_value(value: Any) -> str:
    return "\n".join(str(v) for v in value) if isinstance(value, list) else str(value)


def pipeline_from_record(record: rec.Record | None) -> Pipeline | None:
    """
    The pipeline of a processing folder for the graph: the engine's steps up
    to the last one that ran, each with the params and program it ran with,
    and the record's script nodes. None if no step after import ran.
    """
    if record is None:
        return None
    experiment_type = record.experiment_type or ROTATION
    chain = chain_steps_for(experiment_type)
    ran = [step for step in chain if record.run(node_id(step)) is not None]
    if not ran:
        return None
    steps = chain[: chain.index(ran[-1]) + 1]
    steps = [s for s in steps if s in ran or s not in optional_steps(experiment_type)]
    params, implementations = {}, {}
    for step in steps:
        run = record.run(node_id(step))
        if run is None:
            continue
        params[step] = {k: _param_value(v) for k, v in run.params.items()}
        if run.implementation != DIALS:
            implementations[step] = run.implementation
    pipeline = build_pipeline([IMPORT, *steps], params, implementations, experiment_type)
    if record.pipeline is not None:
        add_script_nodes(pipeline, record.pipeline)
    return pipeline


def node_phil(node: Node, experiment_type: ExperimentType = ROTATION) -> str:
    """A processing node's params as .phil lines (full DIALS paths for
    DIALS nodes; a value with several lines is repeated)."""
    program = None
    if node.implementation == DIALS:
        spec = default_registry().find(node.kind, DIALS, experiment_type)
        program = spec.program if spec is not None else None
    lines = []
    for key, value in node.params.items():
        path = key
        if program:
            from diffralib.dials.params import full_path

            path = full_path(program, key) or key
        lines += [f"{path}={item}" for item in str(value).split("\n")]
    return "\n".join(lines)


def is_legacy_graph(data: dict) -> bool:
    return any("type" in n and "kind" not in n for n in data.get("nodes") or [])


def read_graph(data: dict) -> Pipeline:
    """A saved graph as a Pipeline (not checked: see check_pipeline)."""
    if is_legacy_graph(data):
        return from_legacy_graph(data)
    try:
        return Pipeline.from_json(data)
    except (KeyError, ValueError, TypeError) as e:
        raise ValueError(f"Not a pipeline file: {e}") from e


def _unique_id(pipeline: Pipeline, base: str) -> str:
    node_id_, n = base, 1
    while pipeline.has_node(node_id_):
        n += 1
        node_id_ = f"{base}_{n}"
    return node_id_


def from_legacy_graph(data: dict) -> Pipeline:
    """
    The Pipeline of a flow graph saved as {nodes, edges, groups}: an import
    node, nodes with step ids, data edges to the latest matching outputs
    before each node's source, and custom nodes' edges as params edges.
    """
    nodes = data.get("nodes") or []
    edges = [
        e
        for e in data.get("edges") or []
        if {e.get("fromNodeId"), e.get("toNodeId")} <= {n["id"] for n in nodes}
    ]
    unknown = sorted(
        {n["type"] for n in nodes if n["type"] != CUSTOM and n["type"] not in LEGACY_NODE_TYPES}
    )
    if unknown:
        raise ValueError(f"Node type(s) {unknown} can't run in a pipeline; remove them first.")
    registry = default_registry()
    pipeline = Pipeline(name=data.get("name") or "")
    pipeline.add(Node(IMPORT, StepKind.IMPORT, DIALS))
    ids: dict[str, str] = {}
    custom = {n["id"] for n in nodes if n["type"] == CUSTOM}
    for n in nodes:
        ui = {k: n[k] for k in _LEGACY_UI if k in n}
        if n["id"] in custom:
            script = n.get("script") or ""
            if script:
                try:
                    scripts.register(registry, scripts.find_script(SCRIPTS_DIR, script))
                except scripts.ScriptError:
                    pass
            params = {k: str(v) for k, v in (n.get("scriptParams") or {}).items() if v is not None}
            node = Node(
                _unique_id(pipeline, n["id"]),
                StepKind.ANALYSIS,
                scripts.PREFIX + script,
                params,
                label=n.get("customLabel") or "",
                ui=ui,
            )
        else:
            step, implementation = LEGACY_NODE_TYPES[n["type"]]
            node = Node(_unique_id(pipeline, node_id(step)), step_kind(step), implementation, ui=ui)
        ids[n["id"]] = pipeline.add(node).id
    incoming: dict[str, list[str]] = {n["id"]: [] for n in nodes}
    for e in edges:
        incoming[e["toNodeId"]].append(e["fromNodeId"])
    for legacy_id in _topological(incoming):
        target = pipeline.node(ids[legacy_id])
        sources = [s for s in incoming[legacy_id] if s not in custom]
        for s in incoming[legacy_id]:
            if s in custom and legacy_id not in custom:
                pipeline.connect(ids[s], PARAMS_SLOT, target.id, PARAMS_SLOT)
        if registry.find(target.kind, target.implementation, EXPERIMENT_TYPE) is None:
            continue
        if not sources and legacy_id not in custom:
            pipeline.auto_connect(target.id, registry, EXPERIMENT_TYPE, candidates=[IMPORT])
        for s in sources:
            source = ids[s]
            candidates = [*pipeline.upstream(source, is_data_edge), source]
            pipeline.auto_connect(target.id, registry, EXPERIMENT_TYPE, candidates=candidates)
    groups = data.get("groups") or []
    if groups:
        pipeline.ui["groups"] = [
            {**g, "nodeIds": [ids[i] for i in g.get("nodeIds", []) if i in ids]} for g in groups
        ]
    return pipeline


def _topological(incoming: dict[str, list[str]]) -> list[str]:
    pending = {k: set(v) for k, v in incoming.items()}
    order: list[str] = []
    while pending:
        ready = [k for k, deps in pending.items() if not deps]
        if not ready:
            raise ValueError("Graph contains a cycle.")
        for k in ready:
            order.append(k)
            del pending[k]
        for deps in pending.values():
            deps.difference_update(ready)
    return order


def _check_legacy_graph(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> None:
    """The flow graph's own rules for a graph it runs: one chain, and each
    custom node reading from one processing node."""
    custom = {n["id"] for n in nodes if n["type"] == CUSTOM}
    chain_nodes = [n for n in nodes if n["id"] not in custom]
    chain_edges = [e for e in edges if not {e["fromNodeId"], e["toNodeId"]} & custom]
    position = {n["id"]: i for i, n in enumerate(_ordered_nodes(chain_nodes, chain_edges))}
    for n in nodes:
        if n["id"] not in custom:
            continue
        label = n.get("customLabel") or n.get("script") or "Custom"
        reads = [e["fromNodeId"] for e in edges if e["toNodeId"] == n["id"]]
        if len(reads) != 1 or reads[0] in custom:
            raise ValueError(f"{label} must read from exactly one processing node.")
        for e in edges:
            if e["fromNodeId"] != n["id"]:
                continue
            if e["toNodeId"] in custom:
                raise ValueError(f"{label} can only connect to processing nodes.")
            if position[e["toNodeId"]] <= position[reads[0]]:
                raise ValueError(f"{label} can only set params of a step after the one it reads.")


def _ordered_nodes(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> list[dict]:
    """The graph's nodes in chain order; ValueError unless it is one chain."""
    if not nodes:
        raise ValueError("Graph is empty — add a Spot Finding node to run a pipeline.")
    unimplemented = sorted({n["type"] for n in nodes if n["type"] not in LEGACY_NODE_TYPES})
    if unimplemented:
        raise ValueError(
            f"Node type(s) {unimplemented} have no concrete DataProcessingStep "
            "implementation yet — remove them to run this pipeline."
        )
    outgoing: dict[str, list[str]] = {}
    incoming: dict[str, list[str]] = {}
    for edge in edges:
        outgoing.setdefault(edge["fromNodeId"], []).append(edge["toNodeId"])
        incoming.setdefault(edge["toNodeId"], []).append(edge["fromNodeId"])
    if any(len(targets) > 1 for targets in outgoing.values()):
        raise ValueError(
            "Branching pipelines aren't supported yet — each node may have "
            "at most one outgoing connection."
        )
    if any(len(sources) > 1 for sources in incoming.values()):
        raise ValueError(
            "Merging pipelines aren't supported yet — each node may have at "
            "most one incoming connection."
        )
    roots = [n["id"] for n in nodes if n["id"] not in incoming]
    if len(roots) != 1:
        raise ValueError(
            "Graph must be a single connected chain starting from one Spot Finding node."
        )
    by_id = {n["id"]: n for n in nodes}
    order: list[dict] = []
    seen: set[str] = set()
    current: str | None = roots[0]
    while current is not None:
        if current in seen:
            raise ValueError("Graph contains a cycle.")
        seen.add(current)
        order.append(by_id[current])
        nxt = outgoing.get(current, [])
        current = nxt[0] if nxt else None
    if len(seen) != len(nodes):
        raise ValueError("Graph must be a single connected chain — found disconnected nodes.")
    return order


def graph_pipeline(
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]], check_installed: bool = True
) -> Pipeline:
    """The pipeline a flow graph in the older {nodes, edges} form runs (see
    check_pipeline)."""
    _check_legacy_graph(nodes, edges)
    return check_pipeline(from_legacy_graph({"nodes": nodes, "edges": edges}), check_installed)


def step_logs(pipeline: Pipeline, experiment_type: ExperimentType = ROTATION) -> dict[str, str]:
    """Step name -> the log it writes in the dataset's folder, for steps
    not run by DIALS step classes (programs, TOF steps and scripts)."""
    implementations = pipeline_implementations(pipeline)
    tof = experiment_type != ROTATION
    logs = {
        step: name
        for step in pipeline_steps(pipeline)
        if (step in implementations or (tof and step != IMPORT))
        and step not in pipeline_scripts(pipeline)
        and (name := log_filename(step, implementations, experiment_type))
    }
    logs.update({node: f"{node}.log" for node in pipeline_scripts(pipeline)})
    return logs


def chain_steps(
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]], check_installed: bool = True
) -> tuple[list[str], dict[str, str]]:
    """The graph's steps in order (without import) and the program of each
    step not run by DIALS (see graph_pipeline)."""
    pipeline = graph_pipeline(nodes, edges, check_installed)
    scripts_ = pipeline_scripts(pipeline)
    steps = [s for s in pipeline_steps(pipeline)[1:] if s not in scripts_]
    return steps, pipeline_implementations(pipeline)


def log_filename(
    step_name: str,
    implementations: dict[str, str] | None = None,
    experiment_type: ExperimentType = ROTATION,
) -> str | None:
    """The log a non-DIALS (or TOF) step writes in the dataset's folder, else None."""
    implementation = (implementations or {}).get(step_name, DIALS)
    if implementation == DIALS and experiment_type == ROTATION:
        return None
    from ..processing.manifest import node_id

    backend = get_backend(implementation)
    return backend.log_file(step_kind(step_name), experiment_type, node_id(step_name))


TEMPLATES_DIR = os.path.join(os.path.dirname(__file__), "templates")

# Template id -> description; the pipeline is templates/<id>.json
TEMPLATES = {
    "xia2_dials": "xia2's dials pipeline: DIALS from spot finding to export",
    "xia2_xds": (
        "xia2's 3dii pipeline: XDS from spot finding to scaling (pointless, CORRECT, "
        "XSCALE), then CCP4's aimless, ctruncate and freerflag (DIALS export "
        "without CCP4)"
    ),
    "tof_dials": (
        "TOF data with DIALS: dials.tof_integrate (Pipeline Setup's corrections), "
        "dials.cosym, dials.lambda_norm, dials.scale and dials.export (Pipeline "
        "Setup's format)"
    ),
    "tof_mantid": (
        "TOF data with Mantid's spot finding, indexing, refinement and integration "
        "(Pipeline Setup's corrections, applied to whole runs), then dials.cosym, "
        "dials.lambda_norm, dials.scale and dials.export"
    ),
    "tof_mantid_only": (
        "TOF data with Mantid only: spot finding, indexing, refinement, integration "
        "and SaveReflections (SHELX, Jana, GSAS or Fullprof; no scaling)"
    ),
}
# The data each template is for
TEMPLATE_TYPES = {
    "tof_dials": ExperimentType.TOF,
    "tof_mantid": ExperimentType.TOF,
    "tof_mantid_only": ExperimentType.TOF,
}


def load_template(template_id: str, check_installed: bool = True) -> Pipeline:
    """A template; a node whose program isn't here runs its `ui.fallback` program."""
    if template_id not in TEMPLATES:
        raise ValueError(f"No pipeline template {template_id!r}")
    with open(os.path.join(TEMPLATES_DIR, f"{template_id}.json")) as f:
        pipeline = read_graph(json.load(f))
    if check_installed:
        _use_fallbacks(pipeline)
    return pipeline


def _use_fallbacks(pipeline: Pipeline) -> None:
    registry = default_registry()
    for node in pipeline.nodes:
        fallback = node.ui.get("fallback")
        if not fallback or node.implementation == DIALS:
            continue
        if get_backend(node.implementation).supports(node.kind, ROTATION):
            continue
        node.implementation = fallback
        slots = registry.get(node.kind, fallback, ROTATION).inputs
        for edge in list(pipeline.inputs_of(node.id)):
            if is_data_edge(edge) and edge.target_slot not in slots:
                pipeline.edges.remove(edge)


def pipeline_templates(
    check_installed: bool = True, experiment_type: ExperimentType | None = None
) -> list[dict]:
    """
    [{id, name, description, experimentType, available, reason}]: available
    if its programs are here and it is for experiment_type's data (any before import).
    """
    result = []
    for template_id, description in TEMPLATES.items():
        pipeline = load_template(template_id, check_installed)
        template_type = TEMPLATE_TYPES.get(template_id, ROTATION)
        reason = None
        try:
            check_pipeline(pipeline, check_installed, template_type)
        except ValueError as e:
            reason = str(e)
        if reason is None and experiment_type not in (None, template_type):
            reason = f"For {template_type.value.lower()} data"
        result.append(
            {
                "id": template_id,
                "name": pipeline.name,
                "description": description,
                "experimentType": template_type.value,
                "available": reason is None,
                "reason": reason,
            }
        )
    return result
