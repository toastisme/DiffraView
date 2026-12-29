"""
Runs a DiffraLib Pipeline node by node, in pipeline order.

A node runs once every node it reads data from has succeeded; it is skipped
when one failed or was skipped. Each node gets its upstream (the result of
the last node it reads from, as passed on), the files of every node it
depends on (later ones taking precedence) and the results of the nodes that
may set its params (PARAMS_SLOT edges), which do not stop it running. What a node does is its
NodeRunner's: the walker knows nothing about the steps.

Torch- and DIALS-free.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from diffralib.pipeline import Node, Pipeline, is_data_edge

from .step import StepResult


@dataclass
class NodeOutcome:
    """A node's reported result, what later nodes see as its result
    (passed_on, default the result) and results of steps it ran as part of
    it (e.g. symmetry before a scale), by step name."""

    result: StepResult
    passed_on: StepResult | None = None
    extra: dict[str, StepResult] = field(default_factory=dict)


@dataclass
class NodeInputs:
    upstream: StepResult | None
    # Output label -> path, over every node this one depends on
    files: dict[str, str]
    # Node id -> passed-on result, of the nodes it reads data from
    sources: dict[str, StepResult] = field(default_factory=dict)
    # (node id, result or None if it did not run) of nodes setting its params
    adjustments: list[tuple[str, StepResult | None]] = field(default_factory=list)


class NodeRunner(Protocol):
    def run(self, node: Node, inputs: NodeInputs) -> NodeOutcome: ...

    def succeeded(self, result: StepResult) -> bool: ...


@dataclass
class WalkResult:
    # Node id -> reported result, for the nodes that ran, in order
    results: dict[str, StepResult] = field(default_factory=dict)
    # Step name -> result, for steps run as part of a node
    extra: dict[str, StepResult] = field(default_factory=dict)
    failed: list[str] = field(default_factory=list)


def walk(
    pipeline: Pipeline,
    runner_for: Callable[[Node], NodeRunner],
    on_result: Callable[[Node, StepResult], None] | None = None,
) -> WalkResult:
    walked = WalkResult()
    passed: dict[str, StepResult] = {}
    order = pipeline.order()
    for node_id in order:
        node = pipeline.node(node_id)
        edges = pipeline.inputs_of(node_id)
        sources = {e.source for e in edges if is_data_edge(e)}
        if any(source not in passed for source in sources):
            continue
        last_source = next((n for n in reversed(order) if n in sources), None)
        files: dict[str, str] = {}
        for dependency in pipeline.upstream(node_id, follow=is_data_edge):
            files.update(passed[dependency].output_files)
        adjustments = [(e.source, passed.get(e.source)) for e in edges if not is_data_edge(e)]
        inputs = NodeInputs(
            passed[last_source] if last_source else None,
            files,
            {source: passed[source] for source in sources},
            adjustments,
        )
        runner = runner_for(node)
        outcome = runner.run(node, inputs)
        walked.results[node_id] = outcome.result
        walked.extra.update(outcome.extra)
        if on_result is not None:
            on_result(node, outcome.result)
        if runner.succeeded(outcome.result):
            passed[node_id] = outcome.passed_on or outcome.result
        else:
            walked.failed.append(node_id)
    return walked
