"""pipeline_walker.walk with fake node runners (no DIALS)."""

import unittest

from diffralib.kinds import StepKind
from diffralib.pipeline import Edge, Node, Pipeline
from diffraview.pipeline.pipeline_walker import FAILED, PASSED_ON_FILES, NodeOutcome, walk
from diffraview.pipeline.run import step_result_from_json, step_result_json
from diffraview.pipeline.run_spec import RunSpec, resume_entries
from diffraview.pipeline.step import StepResult
from diffraview.processing.manifest import build_pipeline, step_name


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


class ResumeTest(unittest.TestCase):
    def test_done_nodes_not_run(self):
        pipeline = _pipeline(["a", "b", "c"], [("a", "b"), ("b", "c")])
        seen, reported = {}, []
        done = {
            "a": StepResult("a", {"a.out": "/old-a"}),
            "b": StepResult("b", {"b.out": "/old-b"}, {}, {PASSED_ON_FILES: {"b.out": "/prep-b"}}),
        }
        walk(pipeline, lambda n: FakeRunner(seen), lambda n, r: reported.append(n.id), done)
        self.assertEqual(list(seen), ["c"])
        self.assertEqual(reported, ["a", "b", "c"])
        self.assertEqual(seen["c"].files, {"a.out": "/old-a", "b.out": "/prep-b"})

    def test_status_entries_round_trip(self):
        pipeline = _pipeline(["a", "b", "c"], [("a", "b"), ("b", "c")])
        statuses = []
        prepared = {"a": {"a.out": "/a-prepared"}}
        walk(
            pipeline,
            lambda n: FakeRunner({}, fail={"c"}, passed_on=prepared),
            lambda n, r: statuses.append(step_result_json(n.id, r, "ds")),
        )
        self.assertEqual([e["ok"] for e in statuses], [True, True, False])
        self.assertEqual(statuses[0][PASSED_ON_FILES], {"a.out": "/a-prepared"})
        result = step_result_from_json(statuses[0])
        self.assertEqual(result.output_descriptors[PASSED_ON_FILES], {"a.out": "/a-prepared"})

    def test_failed_with_files_not_ok(self):
        result = StepResult("a", {"a.out": "/a"}, {}, {FAILED: True})
        self.assertFalse(step_result_json("a", result, "ds")["ok"])

    def test_resume_entries(self):
        before = _pipeline(["a", "b", "c", "d"], [("a", "b"), ("b", "c"), ("a", "d")])
        old = RunSpec("r1", "/w/dv_1", ["/images"], before.to_json())
        status = {
            "dataset_names": ["ds"],
            "steps": {
                f"ds/{n}": {"node": n, "dataset": "ds", "ok": n != "c", "output_files": {}}
                for n in "abcd"
            },
        }
        # c failed; unchanged a, b and d are kept
        self.assertEqual(set(resume_entries(old, status, before, {})["ds"]), {"a", "b", "d"})
        # b's params changed: b and everything after it runs again
        changed = Pipeline.from_json(before.to_json())
        changed.node("b").params["x"] = "1"
        self.assertEqual(set(resume_entries(old, status, changed, {})["ds"]), {"a", "d"})
        # So does a new .phil for a
        self.assertEqual(resume_entries(old, status, before, {"a": "x=1"}), {})


if __name__ == "__main__":
    unittest.main()
