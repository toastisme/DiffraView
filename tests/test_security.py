"""
Parameters from the client are checked before they reach DIALS (the checks
themselves are tested in DiffraLib), and only pages served from this machine
can connect.
"""

import asyncio

import pytest
import websockets
from conftest import SERVER_URI
from test_pipeline import connected_client, last_params, state_seen

from diffraview.static_files import origin_allowed


@pytest.mark.parametrize(
    "origin, allowed",
    [
        (None, True),
        ("http://localhost:50011", True),
        ("http://127.0.0.1:50010", True),
        ("http://[::1]:50010", True),
        ("file://", True),
        ("null", False),
        ("https://example.com", False),
        ("http://localhost.example.com", False),
        ("http://127.0.0.1.example.com:50010", False),
    ],
)
def test_origins(origin, allowed):
    assert origin_allowed(origin) is allowed


def test_other_origins_refused(server):
    async def connect(origin):
        async with websockets.connect(SERVER_URI, origin=origin):
            return True

    with pytest.raises(websockets.InvalidStatus):
        asyncio.run(connect("https://example.com"))
    assert asyncio.run(connect("http://localhost:50011"))


def test_expression_not_run(server, tmp_path):
    marker = tmp_path / "ran"

    async def run_find_spots():
        async with connected_client() as c:
            return await c.run_until_quiet(
                "workflow.run",
                until=state_seen("find_spots", status="Failed"),
                step="find_spots",
                args={"gain": f"__import__('pathlib').Path('{marker}').touch()"},
            )

    gui_msgs, _ = asyncio.run(run_find_spots())
    assert "not allowed" in last_params(gui_msgs, "find_spots")["log"]
    assert not marker.exists()
