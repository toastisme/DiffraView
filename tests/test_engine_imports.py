"""The pipeline engine imports nothing from DiffraProc or torch."""

import pkgutil
import subprocess
import sys

import diffraview.pipeline

PROBE = """
import importlib, sys
sys.modules["torch"] = None
for name in {modules!r}:
    importlib.import_module(name)
print(sorted(m for m in sys.modules if m == "torch" and sys.modules[m] is not None
             or m.split(".")[0] == "diffraproc"))
"""


def test_no_ml_imports():
    prefix = "diffraview.pipeline."
    modules = [m.name for m in pkgutil.walk_packages(diffraview.pipeline.__path__, prefix)]
    result = subprocess.run(
        [sys.executable, "-c", PROBE.format(modules=modules)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    assert result.stdout.strip() == "[]"
