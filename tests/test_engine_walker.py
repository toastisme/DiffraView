"""pipeline_walker.walk with fake node runners (no DIALS)."""

import unittest

from diffralib.kinds import StepKind
from diffralib.pipeline import Edge, Node, Pipeline

from diffraview.pipeline.pipeline_walker import NodeOutcome, walk
from diffraview.pipeline.run_record import build_pipeline, step_name
from diffraview.pipeline.step import StepResult


class FakeRunner:
    def __init__(self, seen, fail=(), passed_on=None):
        self.seen = seen
        self.fail = set(fail)
        self.passed_on = passed_on or {}

    def run(self, node, inputs):
        self.seen[node.id] = inputs
        files = {} if node.id in self.fail else {f"{node.id}.out": f"/{node.id}"}
        result = StepResult(step=node.id, output_files=files)
        passed = self.passed_on.get(node.id)
        passed_on = StepResult(step=node.id, output_files=passed) if passed else None
        return NodeOutcome(result, passed_on)

    def succeeded(self, result):
        return bool(result.output_files)


def _pipeline(nodes, edges):
    return Pipeline(
        nodes=[Node(n, StepKind.FIND_SPOTS, "dials") for n in nodes],
        edges=[Edge(a, "out", b, "in") for a, b in edges],
    )


class WalkTest(unittest.TestCase):
    def test_chain_stops_after_failure(self):
        pipeline = build_pipeline(["import", "spotfinder", "indexer", "refiner"])
        seen = {}
        walked = walk(pipeline, lambda n: FakeRunner(seen, fail={"index"}))
        self.assertEqual(list(walked.results), ["import", "find_spots", "index"])
        self.assertEqual(walked.failed, ["index"])
        self.assertEqual(step_name("find_spots"), "spotfinder")

    def test_upstream_and_files(self):
        pipeline = _pipeline(["a", "b", "c"], [("a", "b"), ("b", "c"), ("a", "c")])
        seen = {}
        prepared = {"b": {"a.out": "/b-prepared", "b.out": "/b"}}
        walk(pipeline, lambda n: FakeRunner(seen, passed_on=prepared))
        self.assertIsNone(seen["a"].upstream)
        self.assertEqual(seen["c"].upstream.step, "b")
        # A later node's passed-on files take precedence
        self.assertEqual(seen["c"].files, {"a.out": "/b-prepared", "b.out": "/b"})

    def test_fan_out_branch_failure(self):
        pipeline = _pipeline(
            ["a", "side", "after_side", "b"], [("a", "side"), ("side", "after_side"), ("a", "b")]
        )
        seen = {}
        walked = walk(pipeline, lambda n: FakeRunner(seen, fail={"side"}))
        self.assertEqual(set(walked.results), {"a", "side", "b"})
        self.assertNotIn("after_side", seen)
        self.assertEqual(seen["b"].files, {"a.out": "/a"})


if __name__ == "__main__":
    unittest.main()
