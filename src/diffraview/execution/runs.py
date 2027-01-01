"""
Starting pipeline runs and following them (README "Pipelines"). A run is its
own process (diffraview.pipeline.run) on a host; it is followed by reading its
status file, step logs and heartbeat, so it can be followed again after
DiffraView restarts. Started runs are listed in <DiffraView home>/pipeline_runs.json.
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from diffralib.pipeline import Pipeline

from ..pipeline.remote.remote_config import diffraview_home
from .hosts import LOCAL
from ..pipeline.run import HEARTBEAT_INTERVAL_SECONDS, heartbeat_path
from ..pipeline.run_spec import RunSpec, launch_log_path, run_dir, spec_path, status_path
from ..processing.manifest import node_id, pipeline_steps

# DIALS's own log in each dataset folder, per step (others are named by the run)
STEP_LOG_FILENAMES = {
    "import": "dials.import.log",
    "spotfinder": "dials.find_spots.log",
    "indexer": "dials.index.log",
    "refiner": "dials.refine.log",
    "integrator": "dials.integrate.log",
    "scaler": "dials.scale.log",
    "exporter": "dials.export.log",
}
# A run with no status file after this long failed to start
LAUNCH_GRACE_SECONDS = 30
# A running run with an older heartbeat is taken to have died
HEARTBEAT_STALE_SECONDS = 6 * HEARTBEAT_INTERVAL_SECONDS

RUNNING, FINISHED, FAILED, STOPPED = "running", "finished", "failed", "stopped"

_registry_lock = threading.Lock()


def registry_path() -> str:
    return os.path.join(diffraview_home(), "pipeline_runs.json")


def load_runs() -> dict[str, dict]:
    try:
        with open(registry_path()) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def _save_runs(runs: dict[str, dict]) -> None:
    path = registry_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(runs, f, indent=1)
    os.replace(tmp, path)


def update_run(run_id: str, **fields) -> dict | None:
    with _registry_lock:
        runs = load_runs()
        if run_id not in runs:
            return None
        runs[run_id].update(fields)
        _save_runs(runs)
        return runs[run_id]


def forget_run(run_id: str) -> None:
    with _registry_lock:
        runs = load_runs()
        if runs.pop(run_id, None) is not None:
            _save_runs(runs)


def new_run_id() -> str:
    return f"pipeline-{uuid.uuid4().hex[:8]}"


def launch(host, spec: RunSpec, graph: dict | None = None) -> dict:
    """Check the host has what spec needs, start the run there and list it
    (blocking: run in an executor)."""
    host.check()
    for path in spec.image_dirs:
        try:
            host.check_dir(path)
        except RuntimeError:
            host.check_file(path)
    for path in spec.models.values():
        host.check_file(path)
    if spec.inputs and spec.inputs.get("reference"):
        host.check_file(spec.inputs["reference"])
    if host.slurm and spec.step_executor is None:
        spec.step_executor = {"type": "slurm", **host.slurm}
    folder = run_dir(spec.work_dir, spec.run_id, host.paths)
    host.mkdir(folder)
    spec_file = spec_path(folder, host.paths)
    host.write_file(spec_file, json.dumps(spec.to_json()))
    argv = [host.python, "-m", "diffraview.pipeline.run", "--spec", spec_file]
    entry = {
        "runId": spec.run_id,
        "host": host.name,
        "workDir": spec.work_dir,
        "runDir": folder,
        "imageDirs": spec.image_dirs,
        "pipeline": spec.pipeline,
        "graph": graph,
        "startedAt": time.time(),
        "state": RUNNING,
        "finishedAt": None,
    }
    with _registry_lock:
        runs = load_runs()
        runs[spec.run_id] = entry
        _save_runs(runs)
    host.launch(argv, spec.work_dir, launch_log_path(folder, host.paths))
    return entry


def folder_run(folder: str) -> dict | None:
    """The latest local run that made folder (its work dir, or a dataset folder
    in it): its listed entry, else one made from its spec. None if none did."""
    folder = os.path.realpath(folder)
    found = []
    for work_dir in (folder, os.path.dirname(folder)):
        runs_dir = os.path.join(work_dir, ".diffraview")
        if not os.path.isdir(runs_dir):
            continue
        for run_id in os.listdir(runs_dir):
            status_file = status_path(os.path.join(runs_dir, run_id))
            try:
                with open(status_file) as f:
                    status = json.load(f)
            except (OSError, json.JSONDecodeError):
                continue
            dirs = [os.path.realpath(d) for d in (status.get("dataset_dirs") or {}).values()]
            if work_dir == folder or folder in dirs:
                found.append((os.path.getmtime(status_file), run_id, os.path.join(runs_dir, run_id)))
    if not found:
        return None
    _mtime, run_id, folder_of_run = max(found)
    entry = load_runs().get(run_id)
    if entry is not None and entry.get("host") in (None, LOCAL):
        return entry
    try:
        with open(spec_path(folder_of_run)) as f:
            spec = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    return {
        "runId": run_id,
        "host": LOCAL,
        "workDir": spec.get("work_dir") or os.path.dirname(os.path.dirname(folder_of_run)),
        "runDir": folder_of_run,
        "imageDirs": spec.get("image_dirs") or [],
        "pipeline": spec.get("pipeline"),
        "graph": None,
        "startedAt": None,
        "state": RUNNING,
        "finishedAt": None,
    }


def read_status(host, entry: dict) -> dict | None:
    text = host.read_file(status_path(entry["runDir"], host.paths))
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def stop(host, entry: dict) -> bool:
    """Stop a run (blocking). False if it had not written its pid yet."""
    status = read_status(host, entry)
    if not status or not status.get("pid"):
        return False
    host.stop(int(status["pid"]))
    return True


def run_summary(entry: dict) -> dict:
    """A run as listed to the client."""
    return {
        key: entry.get(key)
        for key in ("runId", "host", "workDir", "imageDirs", "startedAt", "state", "finishedAt")
    }


def format_log(step: str, text: str) -> str:
    lines = "<br>".join(line[:60] for line in text.split("\n"))
    return f"<b>{step}</b><br>{lines}"


# Lines of each node's log sent for its Details tab
NODE_LOG_LINES = 2000


def _result_for_client(result: dict) -> dict:
    """A status file's step result, named by node id."""
    entry = {k: v for k, v in result.items() if k not in ("log_text", "step")}
    entry["node"] = result.get("node") or node_id(result["step"])
    return entry


class RunWatcher:
    """
    Follows one run, sending what changed as `pipeline` state updates
    (`send(params)`). `state` holds everything sent, to resend to a client that
    reconnects.
    """

    def __init__(
        self,
        host,
        entry: dict,
        send: Callable[[dict], Awaitable[None]],
        on_step: Callable[[str, str], Awaitable[None]] | None = None,
        focus_dir: str | None = None,
        summary_loading: bool = False,
    ):
        self.host = host
        self.entry = entry
        self.send = send
        # The dataset folder whose node logs are sent (else the active dataset's)
        self.focus_dir = focus_dir
        # Called as (dataset folder, node id) when a step of a dataset succeeds
        self.on_step = on_step
        self._steps_seen: set[str] = set()
        self.state: dict[str, Any] = {
            "run": run_summary(entry),
            "datasets": {"index": 0, "count": 1, "name": None},
            "activeStep": None,
            "stepResults": [],
            "log": "",
            "nodeLogs": {},
            "summary": None,
            # An opened folder's report, until its status has been read
            "summaryLoading": summary_loading,
            "error": None,
        }
        self.stopped = False

    async def _update(self, **params) -> None:
        changed = {k: v for k, v in params.items() if self.state.get(k) != v}
        if changed:
            self.state.update(changed)
            await self.send(changed)

    async def finish(self, state: str, error: str | None = None) -> None:
        # A run that had already ended (e.g. its folder reopened) keeps its record
        if self.entry.get("state") == RUNNING:
            entry = update_run(self.entry["runId"], state=state, finishedAt=time.time())
            if entry is not None:
                self.entry = entry
        else:
            state = self.entry["state"]
        run = {**self.state["run"], "state": state, "finishedAt": self.entry.get("finishedAt")}
        params = {"run": run, "activeStep": None, "summaryLoading": False}
        if error:
            params["error"] = error
        await self._update(**params)

    async def watch(self) -> None:
        loop = asyncio.get_running_loop()
        await self.send(dict(self.state))
        waited = 0.0
        last_heartbeat_check = float("-inf")
        while True:
            status = await loop.run_in_executor(None, read_status, self.host, self.entry)
            if status is None and self.stopped:
                await self.finish(STOPPED)
                return
            if status is None:
                waited += self.host.poll_seconds
                if waited >= LAUNCH_GRACE_SECONDS:
                    log_file = launch_log_path(self.entry["runDir"], self.host.paths)
                    output = await loop.run_in_executor(None, self.host.read_file, log_file)
                    await self.finish(
                        FAILED,
                        "The run did not start. Its output:\n\n" + (output or "(none)"),
                    )
                    return
                await asyncio.sleep(self.host.poll_seconds)
                continue
            await self._show(status)
            if status["status"] != RUNNING:
                await self._show_final(status)
                return
            await self._update(summaryLoading=False)
            if self.stopped:
                # Killed before it could record that (e.g. on Windows)
                await asyncio.sleep(2 * self.host.poll_seconds)
                status = await loop.run_in_executor(None, read_status, self.host, self.entry)
                if status and status["status"] != RUNNING:
                    await self._show_final(status)
                else:
                    await self.finish(STOPPED)
                return
            now = loop.time()
            if now - last_heartbeat_check >= HEARTBEAT_INTERVAL_SECONDS:
                last_heartbeat_check = now
                age = await loop.run_in_executor(
                    None,
                    self.host.file_age,
                    heartbeat_path(status_path(self.entry["runDir"], self.host.paths)),
                )
                if age is not None and age > HEARTBEAT_STALE_SECONDS:
                    await self.finish(
                        FAILED,
                        f"The run stopped responding (no heartbeat for {age / 60:.0f} min); "
                        "its process was probably killed.",
                    )
                    return
            await asyncio.sleep(self.host.poll_seconds)

    async def _show(self, status: dict) -> None:
        loop = asyncio.get_running_loop()
        steps = status.get("steps", {})
        names = list(status.get("dataset_names") or ["dataset"])
        index = int(status.get("dataset_index") or 0)
        count = int(status.get("n_datasets") or 1)
        active = names[index] if index < len(names) else None
        order = self._step_order()
        here = [r for r in steps.values() if r.get("dataset") == active]
        done_here = {r["step"] for r in here}
        step = next((s for s in order if s not in done_here), None)
        active_step = None
        # A failed step ends its dataset: nothing after it runs
        if step is not None and all(r.get("ok", True) for r in here):
            active_step = {"node": node_id(step), "dataset": active}
        params: dict[str, Any] = {
            "datasets": {"index": index, "count": count, "name": active},
            "activeStep": active_step,
            "stepResults": [_result_for_client(r) for r in steps.values()],
        }
        live = status.get("summary")
        if live:
            params["summary"] = {**live, "host": self.entry["host"]}
        await self._update(**params)

        dirs = status.get("dataset_dirs") or {}
        logs = status.get("step_logs") or {}
        visible = names[: index + 1]
        paths = {
            f"{name}/{s}": self.host.paths.join(
                dirs.get(name, self.entry["workDir"]), logs.get(s) or STEP_LOG_FILENAMES.get(s, "")
            )
            for name in visible
            for s in order
            if logs.get(s) or s in STEP_LOG_FILENAMES
        }
        texts = await loop.run_in_executor(None, self.host.read_files, paths)
        blocks: list[str] = []
        for name in visible:
            parts = [
                format_log(node_id(s), texts[f"{name}/{s}"]) for s in order if f"{name}/{s}" in texts
            ]
            if parts and len(names) > 1:
                blocks.append(f"<b>=== {name} ===</b>")
            blocks.extend(parts)
        # The active (or focused) dataset's log of each node, for its Details tab
        shown = active
        if self.focus_dir is not None:
            focus = os.path.realpath(self.focus_dir)
            shown = next((n for n, d in dirs.items() if os.path.realpath(d) == focus), active)
            if shown not in visible:
                extra = {
                    f"{shown}/{s}": self.host.paths.join(
                        dirs[shown], logs.get(s) or STEP_LOG_FILENAMES.get(s, "")
                    )
                    for s in order
                    if logs.get(s) or s in STEP_LOG_FILENAMES
                }
                texts.update(await loop.run_in_executor(None, self.host.read_files, extra))
        node_logs = {
            node_id(s): "\n".join(texts[f"{shown}/{s}"].split("\n")[-NODE_LOG_LINES:])
            for s in order
            if f"{shown}/{s}" in texts
        }
        await self._update(log="<br><br>".join(blocks), nodeLogs=node_logs)

        new = [(key, r) for key, r in steps.items() if key not in self._steps_seen]
        self._steps_seen.update(key for key, _r in new)
        done = [r for _key, r in new if r.get("ok") and r.get("dataset") in dirs]
        if self.on_step is not None and done:
            last = done[-1]
            await self.on_step(dirs[last["dataset"]], last.get("node") or node_id(last["step"]))

    async def _show_final(self, status: dict) -> None:
        state = {"finished": FINISHED, "stopped": STOPPED}.get(status["status"], FAILED)
        if status.get("summary"):
            await self._update(summary={**status["summary"], "host": self.entry["host"]})
        await self.finish(state, status.get("error"))

    def _step_order(self) -> list[str]:
        return pipeline_steps(Pipeline.from_json(self.entry["pipeline"]))
