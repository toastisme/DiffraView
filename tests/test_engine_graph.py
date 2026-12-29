"""Pipeline graphs: node types, graph files (Pipeline JSON and the flow
graph's older form) and the checks before a pipeline runs. Nothing runs DIALS."""

import argparse
import json
import unittest

from diffralib.kinds import StepKind
from diffralib.pipeline import PARAMS_SLOT, Edge, Node, Pipeline

from diffraview.pipeline.graph_chain import (
    check_pipeline,
    from_legacy_graph,
    graph_pipeline,
    node_types,
    read_graph,
)
from diffraview.pipeline.remote.remote_runner import spec_from_args
from diffraview.pipeline.run import by_step_name
from diffraview.pipeline.run_record import build_pipeline

LEGACY = {
    "nodes": [
        {"id": "node-1", "type": "dials-spot-finding", "x": 1, "y": 2},
        {"id": "node-2", "type": "xds-indexing", "x": 3, "y": 4, "optimised": True},
        {"id": "node-3", "type": "dials-refinement", "x": 5, "y": 6},
        {"id": "node-4", "type": "dials-integration"},
        {"id": "node-5", "type": "dials-scaling"},
        {"id": "rd", "type": "custom", "script": "radiation_damage", "customLabel": "Damage"},
    ],
    "edges": [
        {"id": "e1", "fromNodeId": "node-1", "toNodeId": "node-2"},
        {"id": "e2", "fromNodeId": "node-2", "toNodeId": "node-3"},
        {"id": "e3", "fromNodeId": "node-3", "toNodeId": "node-4"},
        {"id": "e4", "fromNodeId": "node-4", "toNodeId": "node-5"},
        {"id": "e5", "fromNodeId": "node-1", "toNodeId": "rd"},
        {"id": "e6", "fromNodeId": "rd", "toNodeId": "node-5"},
    ],
    "groups": [{"id": "g1", "nodeIds": ["node-1", "node-2"], "optimised": False}],
}


def chain(*steps, **implementations):
    return build_pipeline(["import", *steps], implementations=implementations)


class LegacyGraphTest(unittest.TestCase):
    def test_converted(self):
        pipeline = read_graph(json.loads(json.dumps(LEGACY)))
        self.assertEqual(
            [n.id for n in pipeline.nodes],
            ["import", "find_spots", "index", "refine", "integrate", "scale", "rd"],
        )
        self.assertEqual(pipeline.node("index").implementation, "xds")
        self.assertEqual(pipeline.node("index").ui, {"x": 3, "y": 4, "optimised": True})
        self.assertEqual(pipeline.node("rd").label, "Damage")
        self.assertEqual(pipeline.ui["groups"][0]["nodeIds"], ["find_spots", "index"])
        self.assertEqual(
            set(pipeline.links()),
            {
                ("import", "find_spots"),
                ("find_spots", "index"),
                ("index", "refine"),
                ("refine", "integrate"),
                ("integrate", "scale"),
                ("find_spots", "rd"),
                ("rd", "scale"),
            },
        )
        self.assertIn(Edge("rd", PARAMS_SLOT, "scale", PARAMS_SLOT), pipeline.edges)

    def test_runs_as_before(self):
        legacy = graph_pipeline(LEGACY["nodes"], LEGACY["edges"], check_installed=False)
        saved = check_pipeline(read_graph(from_legacy_graph(LEGACY).to_json()), False)
        self.assertEqual(saved.nodes, legacy.nodes)
        self.assertEqual(set(saved.edges), set(legacy.edges))
        self.assertEqual(saved.ui["groups"][0]["nodeIds"], ["find_spots", "index"])
        self.assertEqual(legacy.node("index").ui["optimised"], True)

    def test_unknown_type_refused(self):
        with self.assertRaisesRegex(ValueError, "resnet"):
            read_graph({"nodes": [{"id": "n", "type": "resnet"}], "edges": []})

    def test_placeholder_custom_node_loads(self):
        pipeline = read_graph({"nodes": [{"id": "c", "type": "custom"}], "edges": []})
        self.assertEqual(pipeline.node("c").implementation, "script:")


class CheckPipelineTest(unittest.TestCase):
    def test_canonical_edges_and_ui_kept(self):
        graph = chain("spotfinder", "indexer")
        graph.ui = {"groups": []}
        graph.node("index").ui = {"x": 7}
        graph.node("index").params = {"indexing.method": "fft1d"}
        graph.edges = [e for e in graph.edges if e.target_slot != "reflections"]
        result = check_pipeline(graph, check_installed=False)
        self.assertEqual(result.node("index").ui, {"x": 7})
        self.assertEqual(result.node("index").params, {"indexing.method": "fft1d"})
        self.assertEqual(result.ui, {"groups": []})
        self.assertIn(Edge("find_spots", "reflections", "index", "reflections"), result.edges)

    def test_import_added(self):
        graph = chain("spotfinder")
        graph.remove("import")
        self.assertEqual(check_pipeline(graph).order(), ["import", "find_spots"])

    def test_errors(self):
        renamed = chain("spotfinder")
        renamed.node("find_spots").id = "spots"
        bravais = chain("spotfinder")
        bravais.add(Node("refine_bravais_settings", StepKind.REFINE_BRAVAIS_SETTINGS, "dials"))
        skipped = chain("spotfinder", "indexer", "refiner")
        skipped.connect("find_spots", "experiments", "refine", "experiments")
        placeholder = chain("spotfinder")
        placeholder.add(Node("c", StepKind.ANALYSIS, "script:"))
        unread = chain("spotfinder")
        unread.add(Node("rd", StepKind.ANALYSIS, "script:radiation_damage"))
        cases = {
            "Graph is empty": Pipeline(),
            "Only one Spot Finding": renamed,
            "can't run in a pipeline": bravais,
            "Unsupported pipeline shape": chain("indexer"),
            "Each step must read from the one before": skipped,
            "Choose a script": placeholder,
            "must read from a processing node": unread,
        }
        for message, graph in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                check_pipeline(graph, check_installed=False)


class NodeTypesTest(unittest.TestCase):
    def test_engine_node_types(self):
        types = node_types(check_installed=False)
        keys = [(t["kind"], t["implementation"]) for t in types]
        self.assertEqual(keys[0], ("find_spots", "dials"))
        self.assertIn(("integrate", "xds"), keys)
        self.assertNotIn("mantid", {t["implementation"] for t in types})
        self.assertNotIn("refine_bravais_settings", {t["kind"] for t in types})
        by_key = {(t["kind"], t["implementation"]): t for t in types}
        self.assertEqual(by_key[("export", "dials")]["nodeId"], "export_scaled")
        self.assertTrue(all(t["available"] for t in types))


class NodeIdKeysTest(unittest.TestCase):
    def test_engine_step_names(self):
        self.assertEqual(
            by_step_name({"find_spots": "a", "rd": "b"}), {"spotfinder": "a", "rd": "b"}
        )

    def test_older_command_line_phil_overrides(self):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            phil = f"{folder}/phil.json"
            dirs = f"{folder}/dirs.json"
            with open(phil, "w") as f:
                json.dump({"spotfinder": "x=1", "rd": "y=2"}, f)
            with open(dirs, "w") as f:
                json.dump([folder], f)
            args = argparse.Namespace(
                image_dirs_file=dirs,
                phil_overrides_file=phil,
                pipeline_file=None,
                run_spotfinding=True,
                run_indexing=False,
                run_refining=False,
                run_integrating=False,
                run_scaling=False,
                run_export=False,
                implementations_json=None,
                run_id="r",
                work_dir=folder,
                no_symmetry=False,
                no_resolution_cutoff=False,
                small_molecule=False,
                no_detect_blanks=False,
                remove_blanks=False,
                estimate_gain=False,
                beam_search=False,
                check_indexing_symmetry=False,
                inputs_json=None,
            )
            spec = spec_from_args(args)
        self.assertEqual(spec.phil_overrides, {"find_spots": "x=1", "rd": "y=2"})
