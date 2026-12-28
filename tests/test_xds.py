"""
Steps run by XDS (DiffraLib's XDS backend) between DIALS ones on the
centroid_test_data X-ray images, and the Software menu's per-step backends
when the folder is reopened. Skipped if XDS is not installed.
"""

import asyncio

import pytest

from diffralib.xds.driver import xds_program
from test_pipeline import connected_client, last_params, state_seen, viewer_got
from test_rotation import capabilities

pytestmark = pytest.mark.skipif(xds_program() is None, reason="XDS is not installed")


async def run_mixed_pipeline(images, work_dir):
    processing_root = work_dir / "processing"
    processing_root.mkdir()
    async with connected_client() as c:
        await c.run_until_quiet("file.set_processing_root", paths=[str(processing_root)])
        gui_msgs, _ = await c.run_step(
            "workflow.run",
            "import",
            120,
            step="import",
            after=viewer_got("rlv", "experiment.new"),
            filenames=[str(i) for i in images],
            backend="DIALS",
        )
        caps = capabilities(gui_msgs)
        assert caps["backends"]["XDS"] == ["find_spots", "index", "integrate"]
        paths = [d["path"] for d in caps["backendParams"]["XDS"]["find_spots"]]
        assert "SIGNAL_PIXEL" in paths and "LIB" not in paths

        # Only plain values of XDS' own keywords (LIB= would load a library)
        gui_msgs, _ = await c.run_until_quiet(
            "workflow.run",
            until=state_seen("find_spots", status="Failed"),
            step="find_spots",
            backend="XDS",
            args={"LIB": "/tmp/plugin.so"},
        )
        assert "not an XDS parameter" in last_params(gui_msgs, "find_spots")["log"]

        gui_msgs, _ = await c.run_step(
            "workflow.run",
            "find_spots",
            300,
            step="find_spots",
            after=viewer_got("rlv", "reciprocal_cells.clear"),
            backend="XDS",
            args={"MINIMUM_NUMBER_OF_PIXELS_IN_A_SPOT": "4"},
        )
        assert last_params(gui_msgs, "find_spots")["status"] == "Default"
        reflections = last_params(gui_msgs, "root")["reflectionTable"]
        assert sum(len(panel) for panel in reflections.values()) > 50
        (processing_dir,) = processing_root.iterdir()
        assert "MINIMUM_NUMBER_OF_PIXELS_IN_A_SPOT= 4" in (processing_dir / "xds_find_spots" / "XDS.INP").read_text()

        for step, backend, after in (
            ("index", "XDS", viewer_got("rlv", "reflections.update")),
            ("refine", "DIALS", viewer_got("rlv", "reflections.update")),
            ("integrate", "XDS", state_seen("integrate", status="Default")),
        ):
            gui_msgs, _ = await c.run_step(
                "workflow.run", step, 300, step=step, after=after, backend=backend, args={}
            )
            assert last_params(gui_msgs, step)["status"] == "Default", step
        assert (processing_dir / "xds_integrated.refl").exists()

        gui_msgs, _ = await c.run_until_quiet(
            "file.open_processing_folder",
            until=state_seen("experiment_viewer", status="Default"),
            paths=[str(processing_dir)],
        )
        backends = capabilities(gui_msgs)["stepBackends"]
        assert {s: backends[s] for s in ("find_spots", "index", "refine", "integrate")} == {
            "find_spots": "XDS",
            "index": "XDS",
            "refine": "DIALS",
            "integrate": "XDS",
        }
        assert last_params(gui_msgs, "root")["backendArgs"] == {
            "find_spots": {"MINIMUM_NUMBER_OF_PIXELS_IN_A_SPOT": "4"}
        }
        # XDS' keywords are not put in the DIALS tab's options
        assert "advancedOptions" not in last_params(gui_msgs, "find_spots")


def test_mixed_pipeline(server, centroid_images, tmp_path):
    asyncio.run(run_mixed_pipeline(centroid_images, tmp_path))
