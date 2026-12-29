"""
Pipeline runs through the server (`pipeline.*`): a DIALS pipeline on
centroid_test_data saved, opened, run as its own process and followed to
the end, and cancelling a run.
"""

import asyncio
import json
import shutil
from pathlib import Path

import pytest
from diffralib import record as lib_record
from test_pipeline import connected_client, gui_key, state_seen

from diffraview.execution.hosts import LocalHost
from diffraview.pipeline.run_spec import run_dir, status_path
from diffraview.processing import manifest
from diffraview.processing.steps import StepId

pytestmark = pytest.mark.skipif(not shutil.which("dials.import"), reason="needs DIALS")

CHAIN = [
    "dials-spot-finding",
    "dials-indexing",
    "dials-refinement",
    "dials-integration",
    "dials-scaling",
]


def graph(types):
    nodes = [{"id": f"n{i}", "type": t, "x": 100 * i, "y": 0} for i, t in enumerate(types)]
    edges = [{"fromNodeId": f"n{i}", "toNodeId": f"n{i + 1}"} for i in range(len(types) - 1)]
    return {"nodes": nodes, "edges": edges}


def pipeline_state(gui_msgs):
    """The `pipeline` state after these updates."""
    state = {}
    for msg in gui_msgs:
        if gui_key(msg) == "pipeline":
            state.update(msg["params"])
    return state


def run_state(*states):
    def check(gui_msgs, _viewer_msgs):
        run = pipeline_state(gui_msgs).get("run") or {}
        return run.get("state") in states

    return check


def step_running(step):
    def check(gui_msgs, _viewer_msgs):
        active = pipeline_state(gui_msgs).get("activeStep") or {}
        return active.get("node") == step

    return check


@pytest.fixture
def image_folder(centroid_images, tmp_path):
    folder = tmp_path / "images"
    folder.mkdir()
    for image in centroid_images:
        shutil.copy(image, folder)
    return folder


async def save_and_open_graph(c, folder):
    """CHAIN saved as a pipeline file (from the flow graph's older form) and opened."""
    path = str(folder / "chain.json")
    saved = await c.request("pipeline.save_graph", "pipeline", pipeline=graph(CHAIN), paths=[path])
    assert saved["graphPath"] == path
    assert json.loads(Path(path).read_text())["nodes"][0]["id"] == "import"
    opened = await c.request("pipeline.load_graph", "pipeline", paths=[path])
    pipeline = opened["graph"]
    by_id = {n["id"]: n for n in pipeline["nodes"]}
    assert by_id["index"]["ui"] == {"x": 100, "y": 0}
    return pipeline


async def run_local_pipeline(image_folder, work_dir):
    async with connected_client() as c:
        pipeline = await save_and_open_graph(c, work_dir.parent)
        by_id = {n["id"]: n for n in pipeline["nodes"]}
        by_id["find_spots"]["params"] = {"sigma_strong": "4.0"}
        msgs, viewer_msgs = await c.run_until_quiet(
            "pipeline.run",
            timeout=900,
            until=run_state("finished", "failed"),
            imageDirs=[str(image_folder)],
            workDir=str(work_dir),
            pipeline=pipeline,
        )
        state = pipeline_state(msgs)
        assert state["run"]["state"] == "finished", state.get("error")
        assert state["activeStep"] is None
        results = {r["node"]: r for r in state["stepResults"]}
        assert results["find_spots"]["output_metrics"]["num_spots"] > 50
        assert results["integrate"]["output_metrics"]["num_integrated"] > 100
        assert "scale" in results
        assert "log_text" not in results["find_spots"]
        assert "<b>find_spots</b>" in state["log"]
        assert len(state["summary"]["rows"]) == 1
        assert state["summary"]["host"] == "local"
        assert Path(state["summary"]["csvPath"]).is_file()

        # The dataset is shown as its steps finish, keeping the pipeline being edited
        assert ("experiment_viewer", "experiment.update") in viewer_msgs
        assert ("experiment_viewer", "reflections.update") in viewer_msgs
        assert ("rlv", "reflections.update") in viewer_msgs
        assert "recordPipeline" not in state

        listed = (await c.request("pipeline.list_runs", "pipeline"))["runs"]
        (run,) = [r for r in listed if r["runId"] == state["run"]["runId"]]
        assert run["state"] == "finished" and run["followed"]

        # A reconnecting client is sent the run again
    async with connected_client() as c:
        msgs, _ = await c.run_until_quiet("pipeline.list_scripts", quiet=1)
        again = pipeline_state(msgs)
        assert again["run"]["runId"] == state["run"]["runId"]
        assert again["scripts"][0]["name"] == "radiation_damage"
        assert again["scripts"][0]["spec"]["kind"] == "analysis"
        types = (await c.request("pipeline.node_types", "pipeline"))["nodeTypes"]
        dials = {t["kind"]: t for t in types if t["implementation"] == "dials"}
        assert dials["find_spots"]["nodeId"] == "find_spots" and dials["find_spots"]["available"]
        assert dials["export"]["nodeId"] == "export_scaled"
        await c.run_until_quiet("pipeline.detach", quiet=1)

    # One folder is processed in the output folder itself
    steps = manifest.load(str(work_dir))
    assert {StepId.IMPORT, StepId.FIND_SPOTS, StepId.SCALE} <= set(steps)
    record = lib_record.load(str(work_dir))
    assert record.origin.app == "diffraview"
    await reopen_run_folder(work_dir)
    return state["run"]["runId"]


async def reopen_run_folder(work_dir):
    """The folder reopens with its pipeline, whose node params fill the step tabs."""
    async with connected_client() as c:
        msgs, _ = await c.run_until_quiet(
            "file.open_processing_folder",
            until=state_seen("pipeline", has="recordPipeline"),
            paths=[str(work_dir)],
        )
        pipeline = pipeline_state(msgs)["recordPipeline"]
        by_id = {n["id"]: n for n in pipeline["nodes"]}
        assert list(by_id)[:6] == ["import", "find_spots", "index", "refine", "integrate", "scale"]
        assert by_id["find_spots"]["params"] == {"spotfinder.threshold.dispersion.sigma_strong": "4"}

        by_id["find_spots"]["params"] = {"sigma_strong": "5.0"}
        by_id["index"] = {**by_id["index"], "implementation": "xds", "params": {"MINIMUM_FRACTION_OF_INDEXED_SPOTS": "0.3"}}
        pipeline["nodes"] = list(by_id.values())
        msgs, _ = await c.run_until_quiet(
            "pipeline.apply_params",
            until=state_seen("pipeline", paramsApplied=7),
            pipeline=pipeline,
            seq=7,
        )
        find_spots = {}
        root = {}
        for msg in msgs:
            if gui_key(msg) == "find_spots":
                find_spots.update(msg["params"])
            if gui_key(msg) == "root":
                root.update(msg["params"])
        assert find_spots["sigmaStrong"] == "5.0"
        assert root["backendArgs"]["index"] == {"MINIMUM_FRACTION_OF_INDEXED_SPOTS": "0.3"}


def test_local_pipeline_run(server, image_folder, tmp_path):
    asyncio.run(run_local_pipeline(image_folder, tmp_path / "work"))


async def cancel_pipeline_run(image_folder, work_dir):
    async with connected_client() as c:
        msgs, _ = await c.run_until_quiet(
            "pipeline.run",
            timeout=300,
            until=step_running("index"),
            imageDirs=[str(image_folder)],
            workDir=str(work_dir),
            **graph(CHAIN),
        )
        run_id = pipeline_state(msgs)["run"]["runId"]
        msgs, _ = await c.run_until_quiet(
            "pipeline.cancel", timeout=60, until=run_state("stopped", "failed")
        )
        assert pipeline_state(msgs)["run"]["state"] == "stopped"
        await c.run_until_quiet("pipeline.detach", quiet=1)
    status = json.loads(Path(status_path(run_dir(str(work_dir), run_id))).read_text())
    assert status["status"] == "stopped"
    host = LocalHost()
    for _ in range(20):
        if not host.is_running(status["pid"]):
            break
        await asyncio.sleep(0.5)
    assert not host.is_running(status["pid"])


def test_cancel_pipeline_run(server, image_folder, tmp_path):
    asyncio.run(cancel_pipeline_run(image_folder, tmp_path / "work"))


async def bad_run_reported(tmp_path):
    async with connected_client() as c:
        reply = await c.request(
            "pipeline.run",
            "pipeline",
            imageDirs=[str(tmp_path / "missing")],
            workDir=str(tmp_path / "work"),
            **graph(CHAIN),
        )
        assert "does not exist" in reply["error"]


def test_bad_run_reported(server, tmp_path):
    asyncio.run(bad_run_reported(tmp_path))
