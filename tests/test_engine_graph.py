"""Pipeline graphs: node types, graph files (Pipeline JSON and the flow
graph's older form) and the checks before a pipeline runs. Nothing runs DIALS."""

import argparse
import json
import unittest

from diffralib.kinds import ExperimentType, StepKind
from diffralib.pipeline import PARAMS_SLOT, Edge, Node, Pipeline
from diffraview.pipeline.graph_chain import (
    add_symmetry_node,
    check_pipeline,
    from_legacy_graph,
    TEMPLATE_TYPES,
    TEMPLATES,
    graph_pipeline,
    graph_type,
    load_template,
    node_phil,
    node_types,
    pipeline_from_record,
    pipeline_steps,
    pipeline_templates,
    read_graph,
)
from diffraview.pipeline.remote.remote_runner import spec_from_args
from diffraview.pipeline.run import by_step_name, phil_overrides
from diffraview.pipeline.run_spec import RunSpec
from diffraview.processing.manifest import build_pipeline

from diffralib import record as rec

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

    def test_plugin_data_kept(self):
        graph = chain("spotfinder", "indexer")
        graph.ui = {"groups": [], "plugins": {"DiffraProc": {"optimised": ["find_spots"]}}}
        saved = read_graph(json.loads(json.dumps(graph.to_json())))
        result = check_pipeline(saved, check_installed=False)
        self.assertEqual(result.ui["plugins"], {"DiffraProc": {"optimised": ["find_spots"]}})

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
        self.assertEqual(keys[:2], [("estimate_gain", "dials"), ("find_spots", "dials")])
        self.assertIn(("space_group", "dials"), keys)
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


def ran(node, kind, implementation="dials", **params):
    return rec.Run(node=node, kind=StepKind(kind), implementation=implementation, params=params)


class NodeParamsTest(unittest.TestCase):
    def test_dials_params_as_phil(self):
        node = Node(
            id="find_spots",
            kind=StepKind.FIND_SPOTS,
            implementation="dials",
            params={"gain": "1.5", "spotfinder.filter.ice_rings.width": "0.01\n0.02"},
        )
        self.assertEqual(
            node_phil(node).splitlines(),
            [
                "spotfinder.threshold.dispersion.gain=1.5",
                "spotfinder.filter.ice_rings.width=0.01",
                "spotfinder.filter.ice_rings.width=0.02",
            ],
        )

    def test_backend_params_as_keywords(self):
        node = Node(id="index", kind=StepKind.INDEX, implementation="xds",
                    params={"SPACE_GROUP_NUMBER": "19"})
        self.assertEqual(node_phil(node), "SPACE_GROUP_NUMBER=19")

    def test_spec_text_wins(self):
        pipeline = chain("spotfinder", "indexer")
        pipeline.node("find_spots").params = {"gain": "1.5"}
        spec = RunSpec(run_id="r", work_dir="w", image_dirs=["i"], pipeline=pipeline.to_json(),
                       phil_overrides={"find_spots": "spotfinder.threshold.dispersion.gain=2"})
        self.assertEqual(
            phil_overrides(spec, pipeline)["find_spots"],
            "spotfinder.threshold.dispersion.gain=1.5\nspotfinder.threshold.dispersion.gain=2",
        )
        self.assertNotIn("index", phil_overrides(spec, pipeline))


class RecordPipelineTest(unittest.TestCase):
    def test_none_without_steps(self):
        self.assertIsNone(pipeline_from_record(None))
        self.assertIsNone(pipeline_from_record(rec.Record(runs={"import": ran("import", "import")})))

    def test_steps_up_to_the_last_run(self):
        record = rec.Record(runs={
            "import": ran("import", "import"),
            "find_spots": ran("find_spots", "find_spots", gain="1.5"),
            "index": ran("index", "index", "xds", SPACE_GROUP_NUMBER="19"),
            "integrate": ran("integrate", "integrate", **{"integration.profile.fitting": ["True"]}),
        })
        pipeline = pipeline_from_record(record)
        self.assertEqual(
            [n.id for n in pipeline.nodes], ["import", "find_spots", "index", "refine", "integrate"]
        )
        self.assertEqual(pipeline.node("find_spots").params, {"gain": "1.5"})
        self.assertEqual(pipeline.node("index").implementation, "xds")
        self.assertEqual(pipeline.node("refine").params, {})
        self.assertEqual(pipeline.node("integrate").params, {"integration.profile.fitting": "True"})
        check_pipeline(pipeline, check_installed=False)


def _edges(pipeline):
    return {(e.source, e.source_slot, e.target, e.target_slot) for e in pipeline.edges}


class TemplateTests(unittest.TestCase):
    def test_templates_run(self):
        steps = [
            "import", "spotfinder", "indexer", "refiner", "integrator", "symmetry", "scaler",
            "exporter",
        ]
        # xia2's default extras as their own nodes (README "xia2 steps")
        dials = check_pipeline(load_template("xia2_dials", False), check_installed=False)
        self.assertEqual(pipeline_steps(dials), [
            "import", "spotfinder", "detect_blanks", "indexer", "refiner", "integrator",
            "symmetry", "scaler", "estimate_resolution", "space_group", "two_theta_refine",
            "exporter",
        ])
        xds = check_pipeline(load_template("xia2_xds", False), check_installed=False)
        self.assertEqual(
            pipeline_steps(xds), [s for s in steps if s not in ("refiner", "symmetry")]
        )
        self.assertEqual(
            [xds.node(n).implementation for n in xds.order()[1:]],
            ["xds", "xds", "xds", "xds", "ccp4"],
        )
        self.assertIn(("integrate", "hkl", "scale", "hkl"), _edges(xds))

    def test_template_fallback(self):
        from unittest import mock

        with mock.patch("diffralib.ccp4.tools.available", return_value=False), mock.patch(
            "diffralib.xds.backend.xds_program", return_value="/usr/bin/xds_par"
        ):
            pipeline = check_pipeline(load_template("xia2_xds"), check_installed=False)
        self.assertEqual(pipeline.node("export_scaled").implementation, "dials")
        self.assertNotIn(("scale", "hkl", "export_scaled", "hkl"), _edges(pipeline))

    def test_symmetry_optional(self):
        graph = load_template("xia2_dials", False)
        graph.remove("symmetry")
        graph.connect("integrate", "experiments", "scale", "experiments")
        graph.connect("integrate", "reflections", "scale", "reflections")
        steps = pipeline_steps(check_pipeline(graph, check_installed=False))
        self.assertEqual(steps[5:8], ["integrator", "scaler", "estimate_resolution"])
        # An older graph file gets the node back, later nodes moved right
        scale_x = graph.node("scale").ui["x"]
        self.assertTrue(add_symmetry_node(graph))
        self.assertEqual(pipeline_steps(check_pipeline(graph, False)), pipeline_steps(
            check_pipeline(load_template("xia2_dials", False), False)
        ))
        self.assertEqual(graph.node("symmetry").ui["x"], scale_x)
        self.assertEqual(graph.node("scale").ui["x"], scale_x + 240)
        self.assertFalse(add_symmetry_node(graph))
        self.assertFalse(add_symmetry_node(load_template("xia2_xds", False)))
        self.assertFalse(add_symmetry_node(load_template("tof_dials", False)))

    def test_xia2_steps(self):
        steps = [
            "estimate_gain", "spotfinder", "detect_blanks", "search_beam_position", "indexer",
            "check_indexing_symmetry", "refiner", "integrator", "symmetry", "cluster", "scaler",
            "estimate_resolution", "space_group", "two_theta_refine", "exporter",
        ]
        pipeline = check_pipeline(chain(*steps), check_installed=False)
        self.assertEqual(pipeline_steps(pipeline), ["import", *steps])
        # Each passes its files on to the next
        self.assertIn(
            ("search_beam_position", "experiments", "index", "experiments"), _edges(pipeline)
        )
        self.assertIn(
            ("two_theta_refine", "reflections", "export_scaled", "reflections"), _edges(pipeline)
        )
        for removed in ("estimate_gain", "cluster", "space_group"):
            with self.subTest(removed):
                rest = [s for s in steps if s != removed]
                self.assertEqual(
                    pipeline_steps(check_pipeline(chain(*rest), False)), ["import", *rest]
                )

    def test_xds_integrate_needs_no_refine(self):
        graph = load_template("xia2_xds", False)
        graph.node("integrate").implementation = "dials"
        with self.assertRaises(ValueError):
            check_pipeline(graph, check_installed=False)

    def test_tof_template(self):
        tof = check_pipeline(load_template("tof_dials", False), False, ExperimentType.TOF)
        self.assertEqual(
            pipeline_steps(tof),
            ["import", "spotfinder", "indexer", "refiner", "integrator", "cosym", "lambda_norm",
             "scaler", "exporter"],
        )
        with self.assertRaisesRegex(ValueError, "ROTATION"):
            check_pipeline(load_template("tof_dials", False), check_installed=False)

    def test_tof_optional_steps(self):
        graph = load_template("tof_dials", False)
        graph.remove("cosym")
        graph.remove("lambda_norm")
        graph.connect("integrate", "experiments", "scale", "experiments")
        graph.connect("integrate", "reflections", "scale", "reflections")
        tof = check_pipeline(graph, False, ExperimentType.TOF)
        self.assertEqual(pipeline_steps(tof)[-3:], ["integrator", "scaler", "exporter"])
        # One run can't be scaled: export straight from integrate
        graph.remove("scale")
        graph.connect("integrate", "experiments", "export_scaled", "experiments")
        graph.connect("integrate", "reflections", "export_scaled", "reflections")
        tof = check_pipeline(graph, False, ExperimentType.TOF)
        self.assertEqual(pipeline_steps(tof)[-2:], ["integrator", "exporter"])

    def test_templates_for_type(self):
        listed = {t["id"]: t for t in pipeline_templates(False, ExperimentType.TOF)}
        self.assertTrue(listed["tof_dials"]["available"])
        self.assertFalse(listed["xia2_dials"]["available"])
        self.assertEqual(listed["tof_dials"]["experimentType"], "TOF")

    def test_templates_listed(self):
        listed = pipeline_templates(check_installed=False)
        self.assertEqual([t["id"] for t in listed], list(TEMPLATES))
        self.assertTrue(all(t["available"] and t["name"] for t in listed))

    def test_unknown_template(self):
        with self.assertRaises(ValueError):
            load_template("../secrets")


def test_graph_type():
    """A graph's data type: its ui's, else TOF if only TOF runs its nodes."""
    for template_id in TEMPLATES:
        pipeline = load_template(template_id, check_installed=False)
        assert graph_type(pipeline) == TEMPLATE_TYPES.get(template_id, ExperimentType.ROTATION)
    pipeline = load_template("xia2_dials", check_installed=False)
    pipeline.ui["experimentType"] = "TOF"
    assert graph_type(pipeline) == ExperimentType.TOF
