"""
XDS nodes in the flow graph (graph_chain) and the chain
(backend_step), and the run record keeping each node's program.
The chain test runs on centroid_test_data and is skipped without XDS.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

import pytest
from diffralib.xds.driver import xds_program
from diffraview.pipeline.backend_step import BackendStep
from diffraview.pipeline.graph_chain import chain_steps, log_filename
from diffraview.pipeline.step import StepResult
from diffraview.processing.manifest import write_record

from diffralib import record as rec


def _graph(*types):
    nodes = [{"id": f"n{i}", "type": t} for i, t in enumerate(types)]
    edges = [{"fromNodeId": f"n{i}", "toNodeId": f"n{i + 1}"} for i in range(len(types) - 1)]
    return nodes, edges


class GraphChainTest(unittest.TestCase):
    def test_mixed_chain(self):
        steps, implementations = chain_steps(
            *_graph("xds-spot-finding", "xds-indexing", "dials-refinement", "xds-integration"),
            check_installed=False,
        )
        self.assertEqual(steps, ["spotfinder", "indexer", "refiner", "integrator"])
        self.assertEqual(
            implementations, {"spotfinder": "xds", "indexer": "xds", "integrator": "xds"}
        )

    def test_dials_chain_has_no_implementations(self):
        steps, implementations = chain_steps(*_graph("dials-spot-finding", "dials-indexing"))
        self.assertEqual(steps, ["spotfinder", "indexer"])
        self.assertEqual(implementations, {})

    def test_skipped_step_refused(self):
        with self.assertRaises(ValueError):
            chain_steps(*_graph("xds-spot-finding", "xds-integration"), check_installed=False)

    def test_missing_program_refused(self):
        if xds_program():
            self.skipTest("XDS is installed")
        with self.assertRaisesRegex(ValueError, "XDS"):
            chain_steps(*_graph("xds-spot-finding"))

    def test_log_filename(self):
        self.assertEqual(log_filename("spotfinder", {"spotfinder": "xds"}), "xds.find_spots.log")
        self.assertIsNone(log_filename("spotfinder", {}))


class BackendStepTest(unittest.TestCase):
    def test_params(self):
        step = BackendStep("spotfinder", "xds", tempfile.gettempdir())
        params = step.resolve_params(SimpleNamespace(), "SIGNAL_PIXEL= 5 ! more spots\n")
        self.assertEqual(params, {"SIGNAL_PIXEL": "5"})
        self.assertEqual(step.input_files, {"imported.expt"})
        self.assertEqual(step.output_files, {"imported.expt", "strong.refl"})

    def test_known_symmetry(self):
        try:
            import cctbx  # noqa: F401
        except ImportError:
            self.skipTest("needs cctbx")
        step = BackendStep("indexer", "xds", tempfile.gettempdir())
        inputs = SimpleNamespace(space_group="P 21 21 21", unit_cell=(10, 20, 30, 90, 90, 90))
        params = step.resolve_params(inputs, "UNIT_CELL_CONSTANTS= 11 20 30 90 90 90\n")
        self.assertEqual(
            params, {"SPACE_GROUP_NUMBER": "19", "UNIT_CELL_CONSTANTS": "11 20 30 90 90 90"}
        )
        step.resolve_params(SimpleNamespace(space_group="P 21 21 21", unit_cell=None), None)
        self.assertTrue(step.notes)


class RecordTest(unittest.TestCase):
    def test_implementations_recorded(self):
        with tempfile.TemporaryDirectory() as folder:
            files = {}
            for name in ("imported.expt", "strong.refl"):
                files[name] = os.path.join(folder, name)
                open(files[name], "w").close()
            chain = SimpleNamespace(
                import_result=StepResult(output_files={"imported.expt": files["imported.expt"]}),
                spotfinder_result=StepResult(output_files=dict(files)),
            )
            for attr in ("indexer", "refiner", "integrator", "symmetry", "scaler", "exporter"):
                setattr(chain, f"{attr}_result", None)
            write_record(
                folder,
                chain,
                ["import", "spotfinder"],
                {"spotfinder": {"SIGNAL_PIXEL": "5"}},
                implementations={"spotfinder": "xds"},
            )
            record = rec.load(folder)
            node = record.pipeline.node("find_spots")
            self.assertEqual((node.implementation, node.params), ("xds", {"SIGNAL_PIXEL": "5"}))
            self.assertEqual(record.runs["find_spots"].implementation, "xds")
            self.assertEqual(record.pipeline.node("import").implementation, "dials")


@pytest.mark.skipif(
    not (xds_program() and shutil.which("dials.import")), reason="needs XDS and DIALS"
)
def test_xds_chain(centroid_images, tmp_path):
    from diffraview.pipeline.pipeline_runner import run_import_find_index_chain

    work = str(tmp_path)
    results = {}
    chain = run_import_find_index_chain(
        [str(p) for p in centroid_images],
        work,
        dataset_name="centroid",
        run_scaling=False,
        implementations={"spotfinder": "xds", "indexer": "xds", "integrator": "xds"},
        phil_overrides={"spotfinder": "MINIMUM_NUMBER_OF_PIXELS_IN_A_SPOT= 4\n"},
        on_step_result=lambda name, result: results.setdefault(name, result),
    )
    assert chain.ok, results
    assert results["spotfinder"].output_metrics["num_spots"] > 50
    assert results["integrator"].output_metrics["num_integrated"] > 100
    assert os.path.isfile(os.path.join(work, "xds.find_spots.log"))
    with open(os.path.join(work, "xds_find_spots", "XDS.INP")) as f:
        assert "MINIMUM_NUMBER_OF_PIXELS_IN_A_SPOT= 4" in f.read()
    with open(os.path.join(work, "diffraview_state.json")) as f:
        nodes = {n["id"]: n["implementation"] for n in json.load(f)["pipeline"]["nodes"]}
    assert nodes == {
        "import": "dials",
        "find_spots": "xds",
        "index": "xds",
        "refine": "dials",
        "integrate": "xds",
    }



@pytest.mark.skipif(
    not (xds_program() and shutil.which("dials.import")), reason="needs XDS and DIALS"
)
def test_xds_template_chain(centroid_images, tmp_path):
    """xia2 3dii: XDS to XSCALE, then the CCP4 export (DIALS export without CCP4)."""
    from diffralib.ccp4 import tools
    from diffraview.pipeline.graph_chain import check_pipeline, load_template
    from diffraview.pipeline.pipeline_runner import run_import_find_index_chain

    work = str(tmp_path)
    results = {}
    chain = run_import_find_index_chain(
        [str(p) for p in centroid_images],
        work,
        dataset_name="centroid",
        pipeline=check_pipeline(load_template("xia2_xds")),
        phil_overrides={"spotfinder": "MINIMUM_NUMBER_OF_PIXELS_IN_A_SPOT= 4\n"},
        on_step_result=lambda name, result: results.setdefault(name, result),
    )
    assert chain.ok, results
    assert "refiner" not in results and "symmetry" not in results
    scaled = results["scaler"]
    assert os.path.isfile(scaled.output_files["xscale.hkl"])
    # 9 images: too few repeats for a meaningful CC1/2
    assert "cc_half" in scaled.output_metrics and scaled.output_metrics["isigma"] > 0
    assert "pointless" in scaled.log_text or not tools.available()
    with open(os.path.join(work, "diffraview_state.json")) as f:
        record = json.load(f)
    nodes = {n["id"]: n["implementation"] for n in record["pipeline"]["nodes"]}
    exporter = "ccp4" if tools.available() else "dials"
    assert nodes == {
        "import": "dials",
        "find_spots": "xds",
        "index": "xds",
        "integrate": "xds",
        "scale": "xds",
        "export_scaled": exporter,
    }
    assert record["runs"]["integrate"]["artefacts"]["hkl"]["type"]["stage"] == "integrated"
    if exporter == "ccp4":
        assert results["exporter"].output_files["merged.mtz"].endswith("merged.mtz")
        assert results["exporter"].output_metrics["isigma"] > 0


if __name__ == "__main__":
    unittest.main()
