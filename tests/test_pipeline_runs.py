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
from test_pipeline import connected_client, gui_key, state_seen, step_finished, viewer_got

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
    # A graph from before the Symmetry node gets one before its DIALS scale
    assert [n["id"] for n in pipeline["nodes"]][-3:] == ["integrate", "symmetry", "scale"]
    return pipeline


async def graph_saves_inputs(tmp_path):
    """Pipeline Setup's inputs saved with a pipeline are set again when it is opened."""
    path = str(tmp_path / "chain.json")
    inputs = {"images": [str(tmp_path / "images")], "processingFolder": str(tmp_path), "host": "local"}
    async with connected_client() as c:
        await c.request("pipeline.save_graph", "pipeline", pipeline=graph(CHAIN), inputs=inputs, paths=[path])
        assert json.loads(Path(path).read_text())["ui"]["inputs"] == inputs
        opened = await c.request("pipeline.load_graph", "pipeline", paths=[path])
        assert opened["graphInputs"] == inputs
        assert "inputs" not in opened["graph"]["ui"]
        # Saved again without them
        await c.request("pipeline.save_graph", "pipeline", pipeline=opened["graph"], paths=[path])
        assert "inputs" not in json.loads(Path(path).read_text())["ui"]
        opened = await c.request("pipeline.load_graph", "pipeline", paths=[path])
        assert opened["graphInputs"] is None
        await c.run_until_quiet("file.set_processing_dir", quiet=0.5, path="")


def test_graph_saves_inputs(fresh_server, tmp_path):
    asyncio.run(graph_saves_inputs(tmp_path))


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
        # Its own folder in the processing folder
        run_folder = Path(state["run"]["workDir"])
        assert run_folder.parent == work_dir and run_folder.name.startswith("dv_")
        assert state["activeStep"] is None
        results = {r["node"]: r for r in state["stepResults"]}
        assert results["find_spots"]["output_metrics"]["num_spots"] > 50
        assert results["integrate"]["output_metrics"]["num_integrated"] > 100
        assert "symmetry" in results and "scale" in results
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
        # Loaded once; later steps update it in place
        assert viewer_msgs.count(("experiment_viewer", "experiment.update")) == 1
        assert viewer_msgs.count(("experiment_viewer", "experiment.clear")) == 1
        assert viewer_msgs.count(("experiment_viewer", "reflections.update")) > 1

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

    # A reloaded client gets the run's dataset back
    async with connected_client(restore=True) as c:
        msgs, _ = await c.run_until_quiet(
            "pipeline.list_scripts", until=state_seen("experiment_viewer", status="Default")
        )
        (caps,) = [m for m in msgs if m.get("type") == "session.capabilities"]
        assert caps["experimentType"] == "ROTATION"
        # File > Close All: nothing to restore
        msgs, viewer_msgs = await c.run_until_quiet(
            "file.close_all",
            until=lambda gui, _v: any(m.get("type") == "session.clear_experiment" for m in gui),
        )
        assert ("experiment_viewer", "experiment.clear") in viewer_msgs
    async with connected_client(restore=True) as c:
        msgs, _ = await c.run_until_quiet("pipeline.list_scripts", quiet=2)
        assert not [m for m in msgs if m.get("type") == "session.capabilities"]

    # One folder is processed in the output folder itself
    steps = manifest.load(str(run_folder))
    assert {StepId.IMPORT, StepId.FIND_SPOTS, StepId.SCALE} <= set(steps)
    record = lib_record.load(str(run_folder))
    assert record.origin.app == "diffraview"
    await reopen_run_folder(run_folder)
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
        assert list(by_id)[:7] == [
            "import", "find_spots", "index", "refine", "integrate", "symmetry", "scale"
        ]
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


def test_local_pipeline_run(fresh_server, image_folder, tmp_path):
    asyncio.run(run_local_pipeline(image_folder, tmp_path / "work"))


async def cancel_pipeline_run(image_folder):
    """Also image files, with no processing folder: the run's goes beside them."""
    images = sorted(str(p) for p in image_folder.iterdir())
    async with connected_client() as c:
        msgs, _ = await c.run_until_quiet(
            "pipeline.run",
            timeout=300,
            until=step_running("index"),
            imageDirs=images,
            **graph(CHAIN),
        )
        run = pipeline_state(msgs)["run"]
        run_id, work_dir = run["runId"], Path(run["workDir"])
        assert work_dir.parent == image_folder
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
    asyncio.run(cancel_pipeline_run(image_folder))


async def resume_failed_run(image_folder, work_dir):
    """A run whose indexing fails, resumed from indexing once it is fixed."""
    async with connected_client() as c:
        path = str(work_dir.parent / "short.json")
        await c.request("pipeline.save_graph", "pipeline", pipeline=graph(CHAIN[:3]), paths=[path])
        pipeline = (await c.request("pipeline.load_graph", "pipeline", paths=[path]))["graph"]
        by_id = {n["id"]: n for n in pipeline["nodes"]}
        by_id["find_spots"]["params"] = {"sigma_strong": "4.0"}
        by_id["index"]["params"] = {
            "known_symmetry.space_group": "P1",
            "known_symmetry.unit_cell": "10,11,12,90,90,90",
        }
        run = {"imageDirs": [str(image_folder)], "workDir": str(work_dir), "pipeline": pipeline}
        msgs, _ = await c.run_until_quiet(
            "pipeline.run", timeout=600, until=run_state("finished", "failed"), **run
        )
        first = pipeline_state(msgs)
        assert first["run"]["state"] == "failed"
        ok = {r["node"]: r["ok"] for r in first["stepResults"]}
        assert ok == {"import": True, "find_spots": True, "index": False}
        folder = Path(first["run"]["workDir"])
        strong = next(folder.glob("*strong.refl"))
        found_at = strong.stat().st_mtime_ns

        by_id["index"]["params"] = {}
        msgs, _ = await c.run_until_quiet(
            "pipeline.run",
            timeout=600,
            until=run_state("finished", "failed"),
            resumeRun=first["run"]["runId"],
            **run,
        )
        second = pipeline_state(msgs)
        assert second["run"]["state"] == "finished", second.get("error")
        assert Path(second["run"]["workDir"]) == folder
        assert {r["node"] for r in second["stepResults"] if r["ok"]} >= {"find_spots", "refine"}
        assert strong.stat().st_mtime_ns == found_at
        record = lib_record.load(str(folder))
        assert record.run("find_spots").params == {"spotfinder.threshold.dispersion.sigma_strong": "4"}
        assert record.run("refine").succeeded

        # Different images can't be resumed
        reply = await c.request(
            "pipeline.run",
            "pipeline",
            resumeRun=first["run"]["runId"],
            **{**run, "imageDirs": [str(next(image_folder.iterdir()))]},
        )
        assert "images have changed" in reply["error"]
        await c.run_until_quiet("pipeline.detach", quiet=1)


def test_resume_failed_run(server, image_folder, tmp_path):
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    asyncio.run(resume_failed_run(image_folder, work_dir))


async def run_reuses_import(image_folder, work_dir, find_spots=False):
    """A run over images already imported starts from that import."""
    async with connected_client() as c:
        await c.run_until_quiet(
            "file.import_inputs",
            timeout=300,
            until=state_seen("pipeline", has="imageInputs"),
            paths=[str(image_folder)],
            processingDir=str(work_dir),
            backend="DIALS",
            args={},
        )
        if find_spots:
            await c.run_step(
                "workflow.run",
                "find_spots",
                600,
                step="find_spots",
                after=viewer_got("rlv", "reciprocal_cells.clear"),
                args={},
                backend="DIALS",
            )
        msgs, viewer_msgs = await c.run_until_quiet(
            "pipeline.run",
            timeout=600,
            until=run_state("finished", "failed"),
            imageDirs=[str(image_folder)],
            workDir=str(work_dir),
            **graph(CHAIN[:1]),
        )
        state = pipeline_state(msgs)
        assert state["run"]["state"] == "finished", state.get("error")
        # The imported images stay in the viewer; only the reflections change
        assert ("experiment_viewer", "experiment.clear") not in viewer_msgs
        assert ("experiment_viewer", "experiment.update") not in viewer_msgs
        assert ("experiment_viewer", "reflections.update") in viewer_msgs
        # Spots found before the run are cleared (import has none), not reloaded
        assert ("experiment_viewer", "reflections.clear") in viewer_msgs
        folder = Path(state["run"]["workDir"])
        status = json.loads(Path(status_path(run_dir(str(folder), state["run"]["runId"]))).read_text())
        assert status["steps"]["dataset/import"]["log_text"].startswith("Imported in ")
        assert (folder / "dataset_imported.expt").is_file()
        assert lib_record.load(str(folder)).run("import").succeeded
        await c.run_until_quiet("pipeline.detach", quiet=1)


def test_run_reuses_import(server, image_folder, tmp_path):
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    asyncio.run(run_reuses_import(image_folder, work_dir))


def test_run_after_spots_found(server, image_folder, tmp_path):
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    asyncio.run(run_reuses_import(image_folder, work_dir, find_spots=True))


def offer_or_run(gui_msgs, _viewer_msgs):
    state = pipeline_state(gui_msgs)
    return "detailsResume" in state or (state.get("run") or {}).get("state") in (
        "finished",
        "failed",
    )


async def run_after_details_steps(image_folder, work_dir):
    """Run Pipeline after steps run in the Details view offers to start after
    them; resuming reuses their files and records the params they ran with."""
    async with connected_client() as c:
        await c.run_until_quiet(
            "file.import_inputs",
            timeout=300,
            until=state_seen("pipeline", has="imageInputs"),
            paths=[str(image_folder)],
            processingDir=str(work_dir),
            backend="DIALS",
            args={},
        )
        run = dict(imageDirs=[str(image_folder)], workDir=str(work_dir), **graph(CHAIN[:3]))
        # The import alone is reused without asking
        msgs, _ = await c.run_until_quiet(
            "pipeline.run", timeout=600, until=offer_or_run, detailsSteps="ask", **run
        )
        assert "detailsResume" not in pipeline_state(msgs)
        assert pipeline_state(msgs)["run"]["state"] == "finished"
        await c.run_until_quiet("pipeline.detach", quiet=1)
        for step, args in (("find_spots", {"gain": "1.3"}), ("index", {})):
            await c.run_step(
                "workflow.run", step, 600, step=step, after=step_finished(step), args=args, backend="DIALS"
            )
        msgs, _ = await c.run_until_quiet(
            "pipeline.run", timeout=600, until=offer_or_run, detailsSteps="ask", **run
        )
        assert pipeline_state(msgs)["detailsResume"] == {
            "node": "refine",
            "done": ["import", "find_spots", "index"],
        }
        msgs, _ = await c.run_until_quiet(
            "pipeline.run", timeout=600, until=run_state("finished", "failed"), detailsSteps="reuse", **run
        )
        state = pipeline_state(msgs)
        assert state["run"]["state"] == "finished", state.get("error")
        folder = Path(state["run"]["workDir"])
        status = json.loads(Path(status_path(run_dir(str(folder), state["run"]["runId"]))).read_text())
        for step in ("spotfinder", "indexer"):
            assert status["steps"][f"dataset/{step}"]["log_text"].startswith("Run in ")
        assert not status["steps"]["dataset/refiner"]["log_text"].startswith("Run in ")
        (dataset,) = [p.parent for p in folder.rglob(lib_record.RECORD_FILENAME)]
        assert lib_record.load(str(dataset)).run("find_spots").params["gain"] == "1.3"
        await c.run_until_quiet("pipeline.detach", quiet=1)


def test_run_after_details_steps(server, image_folder, tmp_path):
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    asyncio.run(run_after_details_steps(image_folder, work_dir))


async def run_after_xia2_details_steps(image_folder, work_dir):
    """A run can start after xia2 steps run in the Details view (README "xia2 steps")."""
    async with connected_client() as c:
        await c.run_until_quiet(
            "file.import_inputs",
            timeout=300,
            until=state_seen("pipeline", has="imageInputs"),
            paths=[str(image_folder)],
            processingDir=str(work_dir),
            backend="DIALS",
            args={},
        )
        steps = ("estimate_gain", {}), ("find_spots", {}), ("detect_blanks", {"remove_blanks": "True"})
        for step, args in steps:
            await c.run_step(
                "workflow.run", step, 600, step=step, after=step_finished(step), args=args,
                backend="DIALS", processingInputs={},
            )
        pipeline = manifest.build_pipeline(
            ["import", "estimate_gain", "spotfinder", "detect_blanks", "indexer"]
        ).to_json()
        run = dict(imageDirs=[str(image_folder)], workDir=str(work_dir), pipeline=pipeline)
        msgs, _ = await c.run_until_quiet(
            "pipeline.run", timeout=600, until=offer_or_run, detailsSteps="ask", **run
        )
        assert pipeline_state(msgs)["detailsResume"] == {
            "node": "index",
            "done": ["import", "estimate_gain", "find_spots", "detect_blanks"],
        }
        msgs, _ = await c.run_until_quiet(
            "pipeline.run", timeout=600, until=run_state("finished", "failed"), detailsSteps="reuse", **run
        )
        state = pipeline_state(msgs)
        assert state["run"]["state"] == "finished", state.get("error")
        (dataset,) = [p.parent for p in Path(state["run"]["workDir"]).rglob(lib_record.RECORD_FILENAME)]
        record = lib_record.load(str(dataset))
        assert record.run("detect_blanks").params == {"remove_blanks": "True"}
        assert record.run("index").status == lib_record.RunStatus.SUCCEEDED
        await c.run_until_quiet("pipeline.detach", quiet=1)


def test_run_after_xia2_details_steps(server, image_folder, tmp_path):
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    asyncio.run(run_after_xia2_details_steps(image_folder, work_dir))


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


async def import_sets_pipeline_images(image_folder, tmp_path):
    """Importing a folder (non-images skipped) or images sets what a run
    processes; imports go into the processing folder Pipeline Setup sets."""
    (image_folder / "notes.txt").write_text("not an image")
    root = tmp_path / "processing"
    root.mkdir()
    async with connected_client() as c:
        await c.run_until_quiet("file.set_processing_dir", quiet=0.5, path=str(root))
        msgs, _ = await c.run_until_quiet(
            "file.import_folders",
            timeout=300,
            until=state_seen("pipeline", has="imageInputs"),
            paths=[str(image_folder)],
            backend="DIALS",
            args={},
        )
        assert pipeline_state(msgs)["imageInputs"] == [str(image_folder)]
        assert not any(
            gui_key(m) == "import" and m["params"].get("status") == "Failed" for m in msgs
        )
        (made,) = [p for p in root.iterdir() if p.name.startswith("dv_")]
        assert (made / "imported.expt").is_file()

        images = sorted(str(p) for p in image_folder.glob("*.cbf"))[:3]
        msgs, _ = await c.run_until_quiet(
            "file.import_images",
            timeout=300,
            until=state_seen("pipeline", has="imageInputs"),
            paths=images,
            backend="DIALS",
            args={},
        )
        assert pipeline_state(msgs)["imageInputs"] == images
        await c.run_until_quiet("file.set_processing_dir", quiet=0.5, path="")


def test_import_sets_pipeline_images(server, image_folder, tmp_path):
    asyncio.run(import_sets_pipeline_images(image_folder, tmp_path))


FIND_SPOTS = {
    "schema_version": 1,
    "name": "",
    "nodes": [
        {"id": "import", "kind": "import", "implementation": "dials", "params": {}},
        {"id": "find_spots", "kind": "find_spots", "implementation": "dials", "params": {}},
    ],
    "edges": [
        {
            "source": "import",
            "source_slot": "experiments",
            "target": "find_spots",
            "target_slot": "experiments",
        }
    ],
}


async def mask_kept_in_rerun(image_folder):
    """The mask drawn before a run is shown in, and stored in, the run's dataset."""
    images = sorted(str(p) for p in image_folder.glob("*.cbf"))[:2]
    polygons = [{"panel": 0, "points": [[10, 10], [200, 10], [200, 200]]}]
    async with connected_client() as c:
        await c.run_until_quiet(
            "file.import_images",
            timeout=300,
            until=state_seen("pipeline", has="imageInputs"),
            paths=images,
            backend="DIALS",
            args={},
        )
        await c.run_until_quiet("mask.update", quiet=0.5, polygons=polygons)
        await c.run_until_quiet(
            "mask.store", timeout=120, until=state_seen("experiment_viewer", maskStored=True)
        )
        msgs, viewer_msgs = await c.run_until_quiet(
            "pipeline.run",
            timeout=300,
            until=lambda g, v: run_state("finished", "failed")(g, v)
            and state_seen("experiment_viewer", maskStored=True)(g, v),
            imageDirs=images,
            pipeline=FIND_SPOTS,
        )
        run = pipeline_state(msgs)["run"]
        assert run["state"] == "finished", pipeline_state(msgs).get("error")
        # The same images: the viewer keeps its mask, never cleared
        assert ("experiment_viewer", "experiment.clear") not in viewer_msgs
        assert ("experiment_viewer", "mask.clear") not in viewer_msgs
        folder = Path(run["workDir"])
        assert (folder / "pixels.mask").is_file()
        assert manifest.load_mask(str(folder))["polygons"] == polygons


def test_mask_kept_in_rerun(server, image_folder):
    asyncio.run(mask_kept_in_rerun(image_folder))


async def import_inputs(image_folder, tmp_path):
    """Pipeline Setup's Images: nothing without a processing folder; then one
    file per folder (picked images grouped by theirs), announced once."""
    other = tmp_path / "other"
    other.mkdir()
    (moved,) = sorted(image_folder.glob("*.cbf"))[-1:]
    shutil.move(moved, other / moved.name)
    paths = [str(image_folder), str(other / moved.name)]
    async with connected_client() as c:
        await c.run_until_quiet("file.set_processing_dir", quiet=0.5, path="")
        msgs, _ = await c.run_until_quiet(
            "file.import_inputs",
            until=state_seen("import", status="Failed"),
            paths=paths,
            processingDir="",
            backend="DIALS",
            args={},
        )
        assert "processing folder" in [m for m in msgs if gui_key(m) == "import"][-1]["params"]["log"]

        root = tmp_path / "processing" / "new"
        msgs, _ = await c.run_until_quiet(
            "file.import_inputs",
            timeout=300,
            until=state_seen("pipeline", has="imageInputs"),
            paths=paths,
            processingDir=str(root),
            backend="DIALS",
            args={},
        )
        announced = [m["params"]["imageInputs"] for m in msgs if gui_key(m) == "pipeline"
                     and "imageInputs" in m["params"]]
        assert announced == [paths]
        made = [p for p in root.iterdir() if p.name.startswith("dv_")]
        assert len(made) == 2 and all((p / "imported.expt").is_file() for p in made)
        await c.run_until_quiet("file.set_processing_dir", quiet=0.5, path="")


def test_import_inputs(server, image_folder, tmp_path):
    asyncio.run(import_inputs(image_folder, tmp_path))


async def tof_pipeline_run(nacl, work_dir):
    """A TOF pipeline (tof_dials without lambda_norm and scale) runs, shows its
    dataset and reopens."""
    from diffraview.pipeline.graph_chain import load_template

    pipeline = load_template("tof_dials", False)
    for node in ("lambda_norm", "scale"):
        pipeline.remove(node)
    for slot in ("experiments", "reflections"):
        pipeline.connect("cosym", slot, "export_scaled", slot)
    async with connected_client() as c:
        msgs, _ = await c.run_until_quiet(
            "pipeline.node_types",
            until=state_seen("pipeline", has="nodeTypes"),
            experimentType="TOF",
        )
        types = pipeline_state(msgs)
        assert "cosym" in {t["kind"] for t in types["nodeTypes"]}
        assert any(t["id"] == "tof_dials" and t["available"] for t in types["templates"])
        msgs, viewer_msgs = await c.run_until_quiet(
            "pipeline.run",
            timeout=900,
            until=run_state("finished", "failed"),
            imageDirs=[str(nacl)],
            workDir=str(work_dir),
            pipeline=pipeline.to_json(),
            experimentType="TOF",
            processingInputs={
                "tofCorrections": {"corrections.lorentz": "True"},
                "tofExport": {"format": "shelx", "mtz.min_isigi": "1"},
            },
        )
        state = pipeline_state(msgs)
        assert state["run"]["state"] == "finished", state.get("error")
        results = {r["node"]: r for r in state["stepResults"]}
        assert results["integrate"]["output_metrics"]["num_integrated"] > 50
        assert "cosym" in results
        assert "export_scaled" in results
        assert ("experiment_viewer", "reflections.update") in viewer_msgs
        run_folder = Path(state["run"]["workDir"])
        await c.run_until_quiet("pipeline.detach", quiet=1)
    record = lib_record.load(str(run_folder))
    assert record.experiment_type.value == "TOF"
    assert record.pipeline.node("integrate").params["corrections.lorentz"] == "True"
    assert record.run("export_scaled").artefacts["hkl"].path == "exported.hkl"
    async with connected_client() as c:
        msgs, _ = await c.run_until_quiet(
            "file.open_processing_folder",
            until=state_seen("pipeline", has="recordPipeline"),
            paths=[str(run_folder)],
        )
        reopened = pipeline_state(msgs)["recordPipeline"]
        assert [n["id"] for n in reopened["nodes"]][-3:] == ["integrate", "cosym", "export_scaled"]


def test_tof_pipeline_run(fresh_server, sxd_nacl_nxs, tmp_path):
    asyncio.run(tof_pipeline_run(sxd_nacl_nxs, tmp_path / "work"))
