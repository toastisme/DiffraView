"""
Steps run by Mantid (DiffraLib's Mantid backend) between DIALS ones on the
SXD NaCl run, and the per-step backends when the folder is reopened.
Skipped if Mantid is not installed.
"""

import asyncio

import pytest
from test_pipeline import connected_client, last_params, state_seen, viewer_got
from test_rotation import capabilities

from diffralib.mantid.driver import mantid_python

pytestmark = pytest.mark.skipif(mantid_python() is None, reason="Mantid is not installed")


async def run_mixed_pipeline(nxs_path, work_dir):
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
            filenames=[str(nxs_path)],
            backend="DIALS",
        )
        caps = capabilities(gui_msgs)
        assert caps["backends"]["MANTID"] == ["find_spots", "index", "refine", "integrate"]
        paths = [d["path"] for d in caps["backendParams"]["MANTID"]["find_spots"]]
        assert "NStd" in paths

        gui_msgs, _ = await c.run_until_quiet(
            "workflow.run",
            until=state_seen("find_spots", status="Failed"),
            step="find_spots",
            backend="MANTID",
            args={"NStd": "__import__('os')"},
        )
        assert "NStd" in last_params(gui_msgs, "find_spots")["log"]

        gui_msgs, _ = await c.run_step(
            "workflow.run",
            "find_spots",
            300,
            step="find_spots",
            after=viewer_got("rlv", "reciprocal_cells.clear"),
            backend="MANTID",
            args={"NStd": "8"},
        )
        assert last_params(gui_msgs, "find_spots")["status"] == "Default"
        reflections = last_params(gui_msgs, "root")["reflectionTable"]
        assert sum(len(panel) for panel in reflections.values()) > 100
        (processing_dir,) = processing_root.iterdir()

        for step, backend in (("index", "MANTID"), ("refine", "DIALS"), ("integrate", "MANTID")):
            gui_msgs, _ = await c.run_step(
                "workflow.run",
                step,
                600,
                step=step,
                after=viewer_got("rlv", "reflections.update"),
                backend=backend,
                args={},
            )
            assert last_params(gui_msgs, step)["status"] == "Default", step
        assert (processing_dir / "mantid_integrated.refl").exists()

        gui_msgs, _ = await c.run_until_quiet(
            "file.open_processing_folder",
            until=state_seen("experiment_viewer", status="Default"),
            paths=[str(processing_dir)],
        )
        backends = capabilities(gui_msgs)["stepBackends"]
        assert {s: backends[s] for s in ("find_spots", "index", "refine", "integrate")} == {
            "find_spots": "MANTID",
            "index": "MANTID",
            "refine": "DIALS",
            "integrate": "MANTID",
        }
        assert last_params(gui_msgs, "root")["backendArgs"] == {"find_spots": {"NStd": "8"}}
        assert "advancedOptions" not in last_params(gui_msgs, "find_spots")


def test_mixed_pipeline(server, sxd_nacl_nxs, tmp_path):
    asyncio.run(run_mixed_pipeline(sxd_nacl_nxs, tmp_path))
