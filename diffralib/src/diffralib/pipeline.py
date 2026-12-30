"""A graph of steps whose inputs and outputs must agree."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from .kinds import IMAGES, ArtefactType, ExperimentType, StepKind
from .spec import SpecRegistry, StepSpec

SCHEMA_VERSION = 1
# An edge between these slots sets params of its target (StepSpec.adjusts);
# no data flows along it, and its target runs whether or not its source succeeds.
PARAMS_SLOT = "params"


def is_data_edge(edge: Edge) -> bool:
    return edge.source_slot != PARAMS_SLOT


@dataclass
class Node:
    id: str
    kind: StepKind
    implementation: str
    # Program parameters as command line assignments (PHIL path -> value)
    params: dict[str, str] = field(default_factory=dict)
    label: str = ""
    # App-specific display state (canvas position, optimised flag, ...)
    ui: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind.value,
            "implementation": self.implementation,
            "params": dict(self.params),
            "label": self.label,
            "ui": dict(self.ui),
        }

    @classmethod
    def from_json(cls, data: dict) -> Node:
        return cls(
            id=data["id"],
            kind=StepKind(data["kind"]),
            implementation=data["implementation"],
            params=dict(data.get("params", {})),
            label=data.get("label", ""),
            ui=dict(data.get("ui", {})),
        )


@dataclass(frozen=True)
class Edge:
    source: str
    source_slot: str
    target: str
    target_slot: str

    def to_json(self) -> dict:
        return {
            "source": self.source,
            "source_slot": self.source_slot,
            "target": self.target,
            "target_slot": self.target_slot,
        }

    @classmethod
    def from_json(cls, data: dict) -> Edge:
        return cls(data["source"], data["source_slot"], data["target"], data["target_slot"])


class PipelineError(ValueError):
    pass


@dataclass
class Pipeline:
    """
    Nodes in display order. Several edges into one input slot are
    alternatives, the first being the default.
    """

    nodes: list[Node] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    # Pipeline-wide inputs (known space group, cell, resolution limits, ...)
    inputs: dict[str, Any] = field(default_factory=dict)
    name: str = ""
    # App-specific display state of the whole graph (node groups, ...)
    ui: dict[str, Any] = field(default_factory=dict)

    def node(self, node_id: str) -> Node:
        for node in self.nodes:
            if node.id == node_id:
                return node
        raise KeyError(node_id)

    def has_node(self, node_id: str) -> bool:
        return any(node.id == node_id for node in self.nodes)

    def add(self, node: Node) -> Node:
        if self.has_node(node.id):
            raise PipelineError(f"Duplicate node id {node.id!r}")
        self.nodes.append(node)
        return node

    def connect(self, source: str, source_slot: str, target: str, target_slot: str) -> Edge:
        edge = Edge(source, source_slot, target, target_slot)
        if edge not in self.edges:
            self.edges.append(edge)
        return edge

    def remove(self, node_id: str) -> None:
        self.nodes = [n for n in self.nodes if n.id != node_id]
        self.edges = [e for e in self.edges if node_id not in (e.source, e.target)]

    def sources(self, node_id: str, slot: str) -> list[Edge]:
        return [e for e in self.edges if e.target == node_id and e.target_slot == slot]

    def inputs_of(self, node_id: str) -> list[Edge]:
        return [e for e in self.edges if e.target == node_id]

    def outputs_of(self, node_id: str) -> list[Edge]:
        return [e for e in self.edges if e.source == node_id]

    def upstream(self, node_id: str, follow: Callable[[Edge], bool] | None = None) -> list[str]:
        """Nodes node_id reads from, directly or not, in pipeline order."""
        return self._reachable(
            node_id,
            lambda n: [e.source for e in self.inputs_of(n) if follow is None or follow(e)],
        )

    def downstream(self, node_id: str, follow: Callable[[Edge], bool] | None = None) -> list[str]:
        """
        Nodes reading node_id's outputs, directly or not, in pipeline order;
        only through edges follow accepts, if given.
        """
        return self._reachable(
            node_id,
            lambda n: [e.target for e in self.outputs_of(n) if follow is None or follow(e)],
        )

    def _reachable(self, start: str, neighbours) -> list[str]:
        seen: set[str] = set()
        todo = [start]
        while todo:
            for other in neighbours(todo.pop()):
                if other not in seen and other != start:
                    seen.add(other)
                    todo.append(other)
        return [node_id for node_id in self.order() if node_id in seen]

    def links(self) -> list[tuple[str, str]]:
        """(source, target) of each pair of connected nodes, once, as a graph
        view draws them."""
        result: list[tuple[str, str]] = []
        for edge in self.edges:
            if (edge.source, edge.target) not in result:
                result.append((edge.source, edge.target))
        return result

    def order(self) -> list[str]:
        """Node ids with every node after the nodes it reads from."""
        position = {node.id: i for i, node in enumerate(self.nodes)}
        pending = {node.id: {e.source for e in self.inputs_of(node.id)} for node in self.nodes}
        result: list[str] = []
        while pending:
            ready = sorted((n for n, deps in pending.items() if not deps), key=position.get)
            if not ready:
                raise PipelineError(f"Cycle between {sorted(pending)}")
            node_id = ready[0]
            result.append(node_id)
            del pending[node_id]
            for deps in pending.values():
                deps.discard(node_id)
        return result

    def specs(
        self, registry: SpecRegistry, experiment_type: ExperimentType | None = None
    ) -> dict[str, StepSpec]:
        return {
            node.id: registry.get(node.kind, node.implementation, experiment_type)
            for node in self.nodes
        }

    def problems(
        self,
        registry: SpecRegistry,
        experiment_type: ExperimentType | None = None,
        provided: Iterable[ArtefactType] = (IMAGES,),
    ) -> list[str]:
        """Why the pipeline cannot run, as sentences; empty if it can."""
        provided = set(provided)
        problems = []
        ids = [node.id for node in self.nodes]
        for node_id in {i for i in ids if ids.count(i) > 1}:
            problems.append(f"Duplicate node id {node_id!r}")
        specs: dict[str, StepSpec] = {}
        for node in self.nodes:
            spec = registry.find(node.kind, node.implementation, experiment_type)
            if spec is None:
                suffix = f" for {experiment_type.value} data" if experiment_type else ""
                problems.append(f"{node.implementation} cannot run {node.kind.value}{suffix}")
            else:
                specs[node.id] = spec
        for edge in self.edges:
            source, target = specs.get(edge.source), specs.get(edge.target)
            if not self.has_node(edge.source) or not self.has_node(edge.target):
                problems.append(f"Edge {edge.source} -> {edge.target} names a missing node")
                continue
            if source is None or target is None:
                continue
            if not is_data_edge(edge):
                if edge.target_slot != PARAMS_SLOT or target.kind not in source.adjusts:
                    problems.append(
                        f"{edge.source} cannot set params of {edge.target} ({target.kind.value})"
                    )
                continue
            output = source.outputs.get(edge.source_slot)
            slot = target.inputs.get(edge.target_slot)
            if output is None:
                problems.append(f"{edge.source} has no output {edge.source_slot!r}")
            elif slot is None:
                problems.append(f"{edge.target} has no input {edge.target_slot!r}")
            elif not slot.accepts_type(output.type):
                problems.append(
                    f"{edge.target} {edge.target_slot} cannot read {output.type} "
                    f"from {edge.source}"
                )
        for node_id, spec in specs.items():
            for name, slot in spec.required_inputs().items():
                if self.sources(node_id, name):
                    continue
                if any(slot.accepts_type(t) for t in provided):
                    continue
                accepts = " or ".join(str(t) for t in slot.accepts)
                problems.append(f"{node_id} needs {accepts} ({name}) from an earlier step")
        try:
            self.order()
        except PipelineError as e:
            problems.append(str(e))
        return problems

    def check(
        self,
        registry: SpecRegistry,
        experiment_type: ExperimentType | None = None,
        provided: Iterable[ArtefactType] = (IMAGES,),
    ) -> None:
        problems = self.problems(registry, experiment_type, provided)
        if problems:
            raise PipelineError("; ".join(problems))

    def auto_connect(
        self,
        node_id: str,
        registry: SpecRegistry,
        experiment_type: ExperimentType | None = None,
        candidates: Iterable[str] | None = None,
    ) -> None:
        """
        Connect each unconnected input of node_id to the latest of candidates
        (default: the nodes before it) with an output it accepts.
        """
        if candidates is None:
            ids = [node.id for node in self.nodes]
            candidates = ids[: ids.index(node_id)]
        candidates = list(candidates)
        spec = registry.get(self.node(node_id).kind, self.node(node_id).implementation, experiment_type)
        for name, slot in spec.inputs.items():
            if self.sources(node_id, name):
                continue
            for source_id in reversed(candidates):
                source = self.node(source_id)
                source_spec = registry.get(source.kind, source.implementation, experiment_type)
                match = next(
                    (o for o, out in source_spec.outputs.items() if slot.accepts_type(out.type)),
                    None,
                )
                if match is not None:
                    self.connect(source_id, match, node_id, name)
                    break

    @classmethod
    def chain(
        cls,
        nodes: Iterable[Node],
        registry: SpecRegistry,
        experiment_type: ExperimentType | None = None,
        **kwargs,
    ) -> Pipeline:
        """Nodes run one after another, each reading the latest matching outputs."""
        pipeline = cls(**kwargs)
        for node in nodes:
            pipeline.add(node)
            pipeline.auto_connect(node.id, registry, experiment_type)
        return pipeline

    def to_json(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "name": self.name,
            "nodes": [node.to_json() for node in self.nodes],
            "edges": [edge.to_json() for edge in self.edges],
            "inputs": dict(self.inputs),
            "ui": dict(self.ui),
        }

    @classmethod
    def from_json(cls, data: dict) -> Pipeline:
        version = data.get("schema_version", SCHEMA_VERSION)
        if version > SCHEMA_VERSION:
            raise PipelineError(f"Pipeline schema {version} is newer than {SCHEMA_VERSION}")
        return cls(
            nodes=[Node.from_json(n) for n in data.get("nodes", [])],
            edges=[Edge.from_json(e) for e in data.get("edges", [])],
            inputs=dict(data.get("inputs", {})),
            name=data.get("name", ""),
            ui=dict(data.get("ui", {})),
        )
