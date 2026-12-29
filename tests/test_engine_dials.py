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
