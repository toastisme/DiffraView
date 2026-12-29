"""Plugin manifests: entries, viewer tabs and params providers."""

import json
import socket

import pytest

from diffraview.plugin_manager import PluginLoadError, PluginManager


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def manager():
    manager = PluginManager(port=free_port())
    yield manager
    manager.unload()


def plugin(tmp_path, manifest, files=("actions.html", "training.html")):
    for name in files:
        (tmp_path / name).write_text("<html></html>")
    (tmp_path / PluginManager.MANIFEST_FILENAME).write_text(json.dumps(manifest))
    return str(tmp_path)


def test_viewer_tabs_without_viewer(manager, tmp_path):
    folder = plugin(
        tmp_path,
        {
            "name": "Trainer",
            "actionsEntry": "actions.html",
            "viewerTabs": [{"id": "training", "label": "Training", "entry": "training.html"}],
            "paramsProviders": "pkg.module:build",
        },
    )
    info = manager.load(folder)
    base = f"http://127.0.0.1:{manager.port}/"
    assert info["viewerUrl"] is None
    assert info["actionsUrl"] == base + "actions.html"
    assert info["viewerTabs"] == [
        {"id": "training", "label": "Training", "url": base + "training.html"}
    ]
    assert manager.params_provider == "pkg.module:build"
    manager.unload()
    assert manager.viewer_tabs == []


@pytest.mark.parametrize(
    "manifest, message",
    [
        ({"name": "P"}, "needs a 'viewerEntry'"),
        ({"name": "P", "viewerTabs": [{"id": "t", "label": "T"}]}, "need an 'id'"),
        (
            {"name": "P", "viewerTabs": [{"id": "t", "label": "T", "entry": "missing.html"}]},
            "not found",
        ),
        (
            {
                "name": "P",
                "viewerTabs": [
                    {"id": "t", "label": "T", "entry": "training.html"},
                    {"id": "t", "label": "U", "entry": "actions.html"},
                ],
            },
            "repeated",
        ),
        ({"name": "P", "actionsEntry": "actions.html", "paramsProviders": "x"}, "module:function"),
    ],
)
def test_invalid_manifests(manager, tmp_path, manifest, message):
    with pytest.raises(PluginLoadError, match=message):
        manager.load(plugin(tmp_path, manifest))
