"""
Configuration for the hosts pipelines run on, read from
<DiffraView home>/remote_hosts.json (`diffraview_home()`: $DIFFRAVIEW_HOME,
default ~/.diffraview).

No secrets live here beyond an optional path to an already-working SSH
private key -- authentication itself is whatever the user's own SSH setup
(agent, ~/.ssh/config, key file) already provides. The file is
{"hosts": [{"name": ..., "hostname": ..., ...}]}, with RemoteHost's fields.

Every path on a RemoteHost is sent through dials/remote/ssh_executor.py
shell-quoted, which prevents shell tilde-expansion -- so paths here should be
absolute (e.g. "/home/alice/diffraproc"), not "~/diffraproc".
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field



def diffraview_home() -> str:
    """Where DiffraView keeps its own settings and run list."""
    return os.environ.get("DIFFRAVIEW_HOME") or os.path.expanduser("~/.diffraview")


def default_hosts_path() -> str:
    return os.path.join(diffraview_home(), "remote_hosts.json")


@dataclass
class RemoteHost:
    name: str
    hostname: str
    user: str | None = None
    port: int | None = None
    ssh_key_path: str | None = None
    remote_python: str = "python3"
    # Optional shell snippet run (via `&&`) immediately before the
    # remote_runner.py launch command, in the same `bash -c` invocation (see
    # ssh_executor.launch_detached) -- e.g. activating a conda/micromamba
    # env that isn't already active for non-interactive SSH commands.
    # `remote_python` alone often isn't enough: some envs (conda in
    # particular) need their activation script sourced first for `python`
    # to find its own dynamic libraries/site-packages, not just for PATH.
    remote_setup: str | None = None
    # Run on this machine without ssh (e.g. a Slurm submit host DiffraView runs on)
    local: bool = False
    # Submit each processing step to Slurm (execution/slurm.py's SlurmOptions fields)
    slurm: dict | None = None
    # Absolute path to this repo's checkout on the remote host (its parent
    # directory is what needs to be on sys.path for `python -m
    # diffraview.pipeline.remote.remote_runner` to resolve -- see
    # remote_runner.py's docstring).
    remote_diffraproc_path: str = "/home/user/diffraproc"
    # Base directory for staged, non-shared-filesystem runs; a run-specific
    # subdirectory is created under this per run_id.
    #
    # remote_work_dir_base/shared_filesystem/path_prefix_map, and the
    # staging.py rsync path they used to select, are currently unused by
    # graph_server.py's pipeline/training launch: the images/work directory
    # pickers only accept a path already on the chosen host once a remote
    # host is selected (see PipelineTab.tsx), so that path is always used
    # as-is -- no local->remote translation or transfer needed. Left in
    # place (fields + staging.py) in case per-host path mapping or
    # local-to-remote staging is wanted again later.
    remote_work_dir_base: str = "/home/user/.diffraproc_runs"
    # True if this host mounts the same (or a synced) filesystem as the
    # local machine, so paths only need rewriting (path_prefix_map), never
    # transferring.
    shared_filesystem: bool = False
    path_prefix_map: dict[str, str] = field(default_factory=dict)
    # MLflow tracking URI for the *remote* side to log to directly, passed to
    # remote_runner.py as --tracking-uri. Only worth setting when it points at a
    # tracking server both machines can reach (http(s)://...): a file: store
    # here lands on a disk the user's machine can't browse. Left unset (the
    # default), graph_server.py mirrors the polled status file into the local
    # store instead -- see tracking.py's module docstring.
    mlflow_tracking_uri: str | None = None

    @property
    def target(self) -> str:
        return f"{self.user}@{self.hostname}" if self.user else self.hostname

    def to_remote_path(self, local_path: str) -> str:
        """
        Rewrites a local path to its remote equivalent under a shared
        filesystem, via the first matching path_prefix_map entry. Returns
        local_path unchanged if nothing matches (e.g. mount points are
        identical on both sides).
        """
        for local_prefix, remote_prefix in self.path_prefix_map.items():
            if local_path.startswith(local_prefix):
                return remote_prefix + local_path[len(local_prefix) :]
        return local_path


def load_hosts(path: str | None = None) -> dict[str, RemoteHost]:
    """
    Reads the hosts file: {"hosts": [{"name": ..., "hostname": ..., ...}]}.
    Returns {} if the file doesn't exist -- remote execution is simply
    unavailable (no hosts to pick from), not an error.
    """
    path = path or default_hosts_path()
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        data = json.load(f)
    hosts: dict[str, RemoteHost] = {}
    for entry in data.get("hosts", []):
        host = RemoteHost(**entry)
        hosts[host.name] = host
    return hosts


def add_host(host: RemoteHost, path: str | None = None) -> None:
    """
    Appends `host` to the hosts file (created if missing), for the Pipeline
    tab's "Add server" dialog. Only fields that differ from RemoteHost's
    defaults are written, so the file stays as readable as a hand-written one.
    Raises ValueError if a host with the same name already exists -- adding
    is never a silent overwrite of a hand-edited entry.
    """
    path = path or default_hosts_path()
    data: dict = {"hosts": []}
    if os.path.exists(path):
        with open(path) as f:
            data = json.load(f)
        data.setdefault("hosts", [])
    if any(entry.get("name") == host.name for entry in data["hosts"]):
        raise ValueError(f"A server named '{host.name}' already exists.")
    defaults = asdict(RemoteHost(name="", hostname=""))
    entry = {
        key: value
        for key, value in asdict(host).items()
        if key in ("name", "hostname") or value != defaults[key]
    }
    data["hosts"].append(entry)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp_path = path + ".tmp"
    with open(tmp_path, "w") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.replace(tmp_path, path)
