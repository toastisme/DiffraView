"""Running one processing command, directly or as a Slurm job, as configured
by $DIFFRAVIEW_STEP_EXECUTOR (README "Pipelines", "Slurm")."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable

from . import slurm

ENV_VAR = "DIFFRAVIEW_STEP_EXECUTOR"


def step_executor() -> slurm.SlurmOptions | None:
    """Slurm options if steps are submitted to Slurm, else None."""
    text = os.environ.get(ENV_VAR)
    if not text:
        return None
    config = json.loads(text)
    if config.get("type", "direct") == "direct":
        return None
    if config["type"] != "slurm":
        raise ValueError(f"Unknown step executor {config['type']!r}")
    return slurm.SlurmOptions.from_json(config)


def executor_env(config: dict | None) -> dict[str, str]:
    """Environment variables that select config (None: run directly)."""
    return {ENV_VAR: json.dumps(config)} if config else {}


def run_argv(argv: list[str], cwd: str) -> tuple[int, str, str]:
    """Run argv in cwd and wait: (exit code, stdout, stderr)."""
    options = step_executor()
    program = shutil.which(argv[0]) or argv[0]
    if options is not None:
        return slurm.run([program, *argv[1:]], cwd, options)
    result = subprocess.run([program, *argv[1:]], cwd=cwd, capture_output=True, text=True)
    return result.returncode, result.stdout, result.stderr


async def run_argv_async(
    argv: list[str], cwd: str, on_stdout: Callable[[str], None] | None = None
) -> tuple[str, str] | None:
    """(stdout, stderr) of argv run as a Slurm job, or None if steps run directly."""
    options = step_executor()
    if options is None:
        return None
    program = shutil.which(argv[0]) or argv[0]
    _, stdout, stderr = await slurm.run_async([program, *argv[1:]], cwd, options, on_stdout)
    return stdout, stderr
