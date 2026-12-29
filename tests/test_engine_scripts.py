"""Script nodes: graph checks, the walker's params edges, which script values
a step uses, and radiation_damage's analysis. Nothing runs DIALS."""

import importlib.util
import os
import unittest

from diffralib.kinds import StepKind
from diffralib.pipeline import PARAMS_SLOT, Edge, Node, Pipeline

from diffraview.pipeline.graph_chain import SCRIPTS_DIR, graph_pipeline, list_scripts
from diffraview.pipeline.pipeline_runner import _ChainContext
from diffraview.pipeline.pipeline_walker import NodeOutcome, walk
from diffraview.pipeline.step import StepResult

CHAIN = [
    "dials-spot-finding",
    "dials-indexing",
    "dials-refinement",
    "dials-integration",
    "dials-scaling",
]


def _graph(custom_edges, script="radiation_damage", params=None, extra=()):
    nodes = [{"id": f"n{i}", "type": t} for i, t in enumerate(CHAIN)]
    edges = [{"fromNodeId": f"n{i}", "toNodeId": f"n{i + 1}"} for i in range(len(CHAIN) - 1)]
    nodes.append({"id": "rd", "type": "custom", "script": script, "scriptParams": params or {}})
    nodes += [{"id": e, "type": "custom", "script": "radiation_damage"} for e in extra]
    edges += [{"fromNodeId": a, "toNodeId": b} for a, b in custom_edges]
    return nodes, edges


class GraphPipelineTest(unittest.TestCase):
    def test_script_node(self):
        nodes, edges = _graph([("n3", "rd"), ("rd", "n4")], params={"threshold": "0.6"})
        pipeline = graph_pipeline(nodes, edges, check_installed=False)
        node = pipeline.node("rd")
        self.assertEqual(node.kind, StepKind.ANALYSIS)
        self.assertEqual(node.implementation, "script:radiation_damage")
        self.assertEqual(node.params["threshold"], "0.6")
        into = {(e.source, e.source_slot) for e in pipeline.edges if e.target == "rd"}
        self.assertEqual(into, {("find_spots", "experiments"), ("find_spots", "reflections")})
        self.assertIn(Edge("rd", PARAMS_SLOT, "scale", PARAMS_SLOT), pipeline.edges)

    def test_errors(self):
        cases = {
            "Choose a script": _graph([("n3", "rd")], script=""),
            "no parameter": _graph([("n3", "rd")], params={"bogus": "1"}),
            "exactly one": _graph([("rd", "n4")]),
            "can't set params of integrate": _graph([("n2", "rd"), ("rd", "n3")]),
            "after the one it reads": _graph([("n4", "rd"), ("rd", "n4")]),
            "only connect to processing": _graph([("n3", "rd"), ("rd", "other")], extra=["other"]),
        }
        for message, (nodes, edges) in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                graph_pipeline(nodes, edges, check_installed=False)

    def test_list_scripts(self):
        names = [s["name"] for s in list_scripts()]
        self.assertIn("radiation_damage", names)


class _Runner:
    def __init__(self, seen, fail=()):
        self.seen, self.fail = seen, set(fail)

    def run(self, node, inputs):
        self.seen[node.id] = inputs
        files = {} if node.id in self.fail else {f"{node.id}.out": f"/{node.id}"}
        return NodeOutcome(StepResult(step=node.id, output_files=files))

    def succeeded(self, result):
        return bool(result.output_files)


class ParamsEdgeTest(unittest.TestCase):
    def test_failed_script_does_not_block(self):
        pipeline = Pipeline(
            nodes=[
                Node("a", StepKind.FIND_SPOTS, "dials"),
                Node("s", StepKind.ANALYSIS, "script:x"),
                Node("b", StepKind.SCALE, "dials"),
            ],
            edges=[
                Edge("a", "out", "s", "in"),
                Edge("a", "out", "b", "in"),
                Edge("s", PARAMS_SLOT, "b", PARAMS_SLOT),
            ],
        )
        seen = {}
        walked = walk(pipeline, lambda n: _Runner(seen, fail={"s"}))
        self.assertIn("b", walked.results)
        self.assertEqual(seen["b"].adjustments, [("s", None)])
        self.assertEqual(seen["b"].files, {"a.out": "/a"})


def _context(phil="", providers=None):
    context = _ChainContext.__new__(_ChainContext)
    context.phil_overrides = {"scaler": phil}
    context.params_providers = providers or {}
    context.notes = {}
    return context


def _script_result(values):
    return StepResult(
        step="rd",
        output_files={"script_result.json": "/r"},
        output_descriptors={"label": "Radiation Damage", "params": {"scale": values}},
    )


class ScriptPhilTest(unittest.TestCase):
    def test_precedence_notes(self):
        adjust = [("rd", _script_result({"exclude_images": ["0:7:25"]}))]
        context = _context()
        self.assertEqual(context._script_phil("scaler", object(), adjust), "exclude_images=0:7:25")
        self.assertEqual(
            context.take_notes("scaler"), ["[Radiation Damage] set exclude_images=0:7:25"]
        )

        context = _context(phil="exclude_images=0:3:25")
        self.assertEqual(context._script_phil("scaler", object(), adjust), "")
        self.assertIn("the node's .phil sets it", context.take_notes("scaler")[0])

        context = _context(providers={"scaler": lambda *a: None})
        self.assertEqual(context._script_phil("scaler", object(), adjust), "")
        self.assertIn("model predictions", context.take_notes("scaler")[0])

        context = _context()
        self.assertEqual(context._script_phil("scaler", object(), [("rd", None)]), "")
        self.assertEqual(context.take_notes("scaler"), ["[rd] did not finish; params unchanged"])


def _radiation_damage():
    path = os.path.join(SCRIPTS_DIR, "radiation_damage.py")
    spec = importlib.util.spec_from_file_location("radiation_damage", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RadiationDamageTest(unittest.TestCase):
    def test_analyse(self):
        rd = _radiation_damage()
        steady = [100.0] * 50
        relative, decay, cutoff = rd.analyse(steady, 5, 0.7, 0.5)
        self.assertAlmostEqual(decay, 0.0)
        self.assertIsNone(cutoff)

        decaying = [100.0 * (1 - i / 50) for i in range(50)]
        relative, decay, cutoff = rd.analyse(decaying, 5, 0.7, 0.3)
        self.assertGreater(decay, 0.8)
        self.assertTrue(15 <= cutoff <= 20)
        self.assertLess(relative[cutoff], 0.7)
        self.assertGreaterEqual(relative[cutoff - 1], 0.7)

        # Too few images would be kept
        self.assertIsNone(rd.analyse(decaying, 5, 0.7, 0.5)[2])


if __name__ == "__main__":
    unittest.main()
