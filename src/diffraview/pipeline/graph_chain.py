"""
Flow-graph node types and the chains DiffraProc can run from a graph.

A node type is a step (DiffraProc step name) and the program that runs it;
the graph becomes a DiffraLib Pipeline, checked before anything runs. A
"custom" node runs a script from custom_scripts/ on a chain node's outputs
and may set params of later chain nodes it connects to (README "Custom
scripts"). Torch- and DIALS-free.
"""

from __future__ import annotations

import os
from typing import Any

from diffralib import scripts
from diffralib.kinds import StepKind
from diffralib.pipeline import PARAMS_SLOT, Node, Pipeline, PipelineError
from diffralib.registry import default_registry

from .run_record import (
    DIALS,
    EXPERIMENT_TYPE,
    build_pipeline,
    node_id,
    pipeline_implementations,
    pipeline_scripts,
    pipeline_steps,
    step_kind,
)

# Scripts custom nodes can run: only those in the source tree
SCRIPTS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "custom_scripts"
)
CUSTOM = "custom"

# Node type -> (step name, implementation). Keep in sync with
# diffraction_flow_graph/src/types/graph.ts (IMPLEMENTED_NODE_TYPES, NODE_STEP_NAMES).
NODE_TYPES: dict[str, tuple[str, str]] = {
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

IMPLEMENTED_NODE_TYPES = set(NODE_TYPES)

NODE_STEP_NAMES = {node_type: step for node_type, (step, _impl) in NODE_TYPES.items()}

# The runnable shapes: spot finding, then any prefix of the later steps
CHAIN_STEPS = ["spotfinder", "indexer", "refiner", "integrator", "scaler", "exporter"]

_LABELS = {
    "spotfinder": "Spot Finding",
    "indexer": "Indexing",
    "refiner": "Refinement",
    "integrator": "Integration",
    "scaler": "Scaling",
    "exporter": "Export",
}


def get_backend(implementation: str) -> Any:
    """The DiffraLib backend for a program other than DIALS."""
    if implementation == "xds":
        from diffralib.xds.backend import XDSBackend

        return XDSBackend()
    raise ValueError(f"No backend for {implementation!r}")


def list_scripts() -> list[dict]:
    """The scripts custom nodes can run, as their declarations."""
    return [d.to_json() for d in scripts.find_scripts(SCRIPTS_DIR).values()]


def _ordered_nodes(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> list[dict]:
    """The graph's nodes in chain order; ValueError unless it is one chain."""
    if not nodes:
        raise ValueError("Graph is empty — add a Spot Finding node to run a pipeline.")
    unimplemented = sorted({n["type"] for n in nodes if n["type"] not in NODE_TYPES})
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
    """
    The pipeline a graph runs, import first. ValueError, meant for the user,
    if the graph isn't a runnable chain or (check_installed) a program isn't
    here.
    """
    custom_ids = {n["id"] for n in nodes if n["type"] == CUSTOM}
    chain_nodes = [n for n in nodes if n["id"] not in custom_ids]
    chain_edges = [
        e for e in edges if e["fromNodeId"] not in custom_ids and e["toNodeId"] not in custom_ids
    ]
    ordered = _ordered_nodes(chain_nodes, chain_edges)
    steps = [NODE_TYPES[n["type"]][0] for n in ordered]
    implementations = {
        NODE_TYPES[n["type"]][0]: NODE_TYPES[n["type"]][1]
        for n in ordered
        if NODE_TYPES[n["type"]][1] != DIALS
    }
    if steps != CHAIN_STEPS[: len(steps)]:
        raise ValueError(
            f"Unsupported pipeline shape {[n['type'] for n in ordered]!r} — only Spot "
            "Finding, optionally followed in order by any prefix of Indexing -> "
            "Refinement -> Integration -> Scaling -> Export, is runnable today."
        )
    for step, implementation in implementations.items():
        backend = get_backend(implementation)
        if check_installed and not backend.supports(step_kind(step), EXPERIMENT_TYPE):
            raise ValueError(
                f"{implementation.upper()} {_LABELS[step]} can't run here: is "
                f"{implementation.upper()} installed and on the PATH?"
            )
    pipeline = build_pipeline(["import", *steps], implementations=implementations)
    pipeline_ids = {n["id"]: node_id(NODE_TYPES[n["type"]][0]) for n in ordered}
    for node in nodes:
        if node["id"] in custom_ids:
            _add_script_node(pipeline, node, edges, custom_ids, pipeline_ids)
    try:
        pipeline.check(default_registry(), EXPERIMENT_TYPE)
    except PipelineError as e:
        raise ValueError(f"Pipeline can't run: {e}") from e
    return pipeline


def _add_script_node(
    pipeline: Pipeline,
    node: dict[str, Any],
    edges: list[dict[str, Any]],
    custom_ids: set[str],
    pipeline_ids: dict[str, str],
) -> None:
    label = node.get("customLabel") or "Custom"
    if not node.get("script"):
        raise ValueError(f"Choose a script for the {label} node, or remove it.")
    try:
        declaration = scripts.find_script(SCRIPTS_DIR, node["script"])
        params = scripts.check_params(declaration, node.get("scriptParams"))
    except scripts.ScriptError as e:
        raise ValueError(f"{label}: {e}") from e
    label = node.get("customLabel") or declaration.label
    registry = default_registry()
    scripts.register(registry, declaration)
    if node["id"] in pipeline.order():
        raise ValueError(f"{label}: node id {node['id']!r} is taken")
    incoming = [e["fromNodeId"] for e in edges if e["toNodeId"] == node["id"]]
    if len(incoming) != 1 or incoming[0] in custom_ids:
        raise ValueError(f"{label} must read from exactly one processing node.")
    source = pipeline_ids[incoming[0]]
    pipeline.add(
        Node(
            node["id"],
            StepKind.ANALYSIS,
            declaration.implementation,
            {k: str(v) for k, v in params.items() if v is not None},
            label=label,
        )
    )
    pipeline.auto_connect(
        node["id"], registry, EXPERIMENT_TYPE, candidates=[*pipeline.upstream(source), source]
    )
    order = pipeline.order()
    for edge in edges:
        if edge["fromNodeId"] != node["id"]:
            continue
        if edge["toNodeId"] in custom_ids:
            raise ValueError(f"{label} can only connect to processing nodes.")
        target = pipeline.node(pipeline_ids[edge["toNodeId"]])
        allowed = sorted(k.value for k in declaration.adjusts)
        if target.kind not in declaration.adjusts:
            raise ValueError(
                f"{label} can't set params of {target.kind.value}"
                + (f" (it may set: {', '.join(allowed)})." if allowed else "; it sets none.")
            )
        if order.index(target.id) <= order.index(source):
            raise ValueError(f"{label} can only set params of a step after the one it reads.")
        pipeline.connect(node["id"], PARAMS_SLOT, target.id, PARAMS_SLOT)


def step_logs(pipeline: Pipeline) -> dict[str, str]:
    """Step name -> the log it writes in the dataset's folder, for steps
    not run by DIALS (programs and scripts)."""
    implementations = pipeline_implementations(pipeline)
    logs = {
        step: name
        for step in pipeline_steps(pipeline)
        if step in implementations and (name := log_filename(step, implementations))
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


def log_filename(step_name: str, implementations: dict[str, str] | None = None) -> str | None:
    """The log a non-DIALS step writes in the dataset's folder, else None."""
    implementation = (implementations or {}).get(step_name, DIALS)
    if implementation == DIALS:
        return None
    return get_backend(implementation).log_file(step_kind(step_name), EXPERIMENT_TYPE)
