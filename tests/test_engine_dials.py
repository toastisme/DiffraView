"""The pipeline engine's DIALS chain on centroid_test_data, and DiffraView
reading the folder it writes."""

import shutil

import pytest

from diffraview.pipeline.pipeline_runner import run_import_find_index_chain
from diffraview.processing import manifest
from diffraview.processing.steps import StepId

pytestmark = pytest.mark.skipif(not shutil.which("dials.import"), reason="needs DIALS")


def test_dials_chain_reopened(centroid_images, tmp_path):
    results = {}
    chain = run_import_find_index_chain(
        [str(p) for p in centroid_images],
        str(tmp_path),
        dataset_name="centroid",
        on_step_result=lambda name, result: results.setdefault(name, result),
    )
    assert chain.ok, results
    assert results["spotfinder"].output_metrics["num_spots"] > 50
    assert results["integrator"].output_metrics["num_integrated"] > 100
    assert "scaler" in results

    steps = manifest.load(str(tmp_path))
    for step in (StepId.IMPORT, StepId.FIND_SPOTS, StepId.INDEX, StepId.INTEGRATE, StepId.SCALE):
        assert step in steps, step
    processed_by = manifest.load_processed_by(str(tmp_path))
    assert processed_by["app"] == "diffraproc"
    assert {s["step"] for s in processed_by["steps"] if s["status"] == "succeeded"} >= {
        "import",
        "find_spots",
        "index",
        "integrate",
        "scale",
    }


def test_xia2_steps_as_nodes(centroid_images, tmp_path):
    """The eight xia2 steps as their own nodes (README "xia2 steps")."""
    from diffralib.kinds import ExperimentType
    from diffralib.pipeline import Node, Pipeline
    from diffralib.registry import default_registry
    from diffraview.pipeline.graph_chain import check_pipeline
    from diffraview.pipeline.pipeline_runner import final_scaled

    ids = [
        "import", "estimate_gain", "find_spots", "detect_blanks", "search_beam_position",
        "index", "check_indexing_symmetry", "refine", "integrate", "symmetry", "cluster",
        "scale", "estimate_resolution", "space_group", "two_theta_refine", "export_scaled",
    ]
    nodes = [Node(i, manifest.step_kind(manifest.step_name(i)), "dials") for i in ids]
    nodes[3].params = {"remove_blanks": "True"}
    pipeline = check_pipeline(Pipeline.chain(nodes, default_registry(), ExperimentType.ROTATION))
    results = {}
    chain = run_import_find_index_chain(
        [str(p) for p in centroid_images],
        str(tmp_path),
        dataset_name="centroid",
        pipeline=pipeline,
        on_step_result=lambda name, result: results.setdefault(name, result),
        extras_as_nodes=True,
        run_export=True,
    )
    assert chain.ok, {k: r.log_text[-500:] for k, r in results.items() if not r.output_files}
    assert results["estimate_gain"].output_metrics["estimated_gain"] > 0
    scaled = final_scaled(chain)
    assert scaled.output_descriptors["space_group"]
    assert len(scaled.output_descriptors["unit_cell"]) == 6

    steps = manifest.load(str(tmp_path))
    for step_id in ids[1:-1]:
        assert steps[StepId(step_id)].outputs is not None, step_id
    assert steps[StepId.SEARCH_BEAM_POSITION].outputs.expt == "centroid_optimised.expt"
