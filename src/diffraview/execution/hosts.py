"""The machine a pipeline run is started and watched on: this one, or another
over SSH (pipeline/remote/ssh_executor.py)."""

from __future__ import annotations

import contextlib
import os
import posixpath
import shlex
import signal
import subprocess
import sys
import threading
import time

from ..pipeline.remote import ssh_executor
from ..pipeline.remote.remote_config import RemoteHost, load_hosts

LOCAL = "local"


class LocalHost:
    name = LOCAL
    paths = os.path
    poll_seconds = 0.5

    def __init__(self, slurm: dict | None = None, name: str = LOCAL):
        self.name = name
        self.slurm = slurm

    @property
    def python(self) -> str:
        return sys.executable

    def check(self) -> None:
        pass

    def check_dir(self, path: str) -> None:
        if not os.path.isdir(path):
            raise RuntimeError(f"Folder '{path}' does not exist.")

    def check_file(self, path: str) -> None:
        if not os.path.isfile(path):
            raise RuntimeError(f"File '{path}' does not exist.")

    def mkdir(self, path: str) -> None:
        os.makedirs(path, exist_ok=True)

    def write_file(self, path: str, text: str) -> None:
        with open(path, "w") as f:
            f.write(text)

    def read_file(self, path: str) -> str | None:
        try:
            with open(path, errors="replace") as f:
                return f.read() or None
        except OSError:
            return None

    def read_files(self, paths: dict[str, str]) -> dict[str, str]:
        found = {}
        for name, path in paths.items():
            text = self.read_file(path)
            if text is not None:
                found[name] = text
        return found

    def file_age(self, path: str) -> float | None:
        try:
            return time.time() - os.path.getmtime(path)
        except OSError:
            return None

    def launch(self, argv: list[str], cwd: str, log_file: str) -> None:
        """Start argv detached: it keeps running if DiffraView closes."""
        if sys.platform == "win32":
            flags = (
                subprocess.CREATE_NEW_PROCESS_GROUP
                | subprocess.DETACHED_PROCESS
                | subprocess.CREATE_NO_WINDOW
            )
            kwargs = {"creationflags": flags}
        else:
            kwargs = {"start_new_session": True}
        with open(log_file, "w") as log:
            process = subprocess.Popen(
                argv,
                cwd=cwd,
                stdout=log,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                env={**os.environ, "PYTHONUNBUFFERED": "1"},
                **kwargs,
            )
        # Reaped when it ends, if DiffraView is still running
        threading.Thread(target=process.wait, daemon=True).start()

    def stop(self, pid: int) -> None:
        """Stop a run process and everything it started."""
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            return
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(os.getpgid(pid), signal.SIGTERM)

    def is_running(self, pid: int) -> bool:
        if sys.platform == "win32":
            result = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                capture_output=True,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            return str(pid) in result.stdout
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True


class SSHHost:
    paths = posixpath
    poll_seconds = 3

    def __init__(self, host: RemoteHost):
        self.host = host
        self.name = host.name
        self.slurm = host.slurm

    @property
    def python(self) -> str:
        return self.host.remote_python

    def check(self) -> None:
        ssh_executor.check_connection(self.host)

    def check_dir(self, path: str) -> None:
        ssh_executor.check_dir_exists(self.host, path)

    def check_file(self, path: str) -> None:
        ssh_executor.check_file_exists(self.host, path)

    def mkdir(self, path: str) -> None:
        ssh_executor.mkdir_p(self.host, path)

    def write_file(self, path: str, text: str) -> None:
        ssh_executor.write_file(self.host, path, text)

    def read_file(self, path: str) -> str | None:
        return ssh_executor.read_file(self.host, path)

    def read_files(self, paths: dict[str, str]) -> dict[str, str]:
        return ssh_executor.read_step_logs(self.host, paths)

    def file_age(self, path: str) -> float | None:
        return ssh_executor.file_age_seconds(self.host, path)

    def launch(self, argv: list[str], cwd: str, log_file: str) -> None:
        parts = [self.host.remote_setup] if self.host.remote_setup else []
        parts.append(f"cd {shlex.quote(cwd)}")
        parts.append(f"PYTHONUNBUFFERED=1 exec {shlex.join(argv)}")
        ssh_executor.launch_detached(self.host, " && ".join(parts), log_file=log_file)

    def stop(self, pid: int) -> None:
        # launch_detached's setsid makes the run's process group
        pid = int(pid)
        ssh_executor.run(
            self.host,
            f"kill -TERM -- -$(ps -o pgid= -p {pid} | tr -d ' ') 2>/dev/null || kill {pid}",
        )

    def is_running(self, pid: int) -> bool:
        return ssh_executor.is_process_alive(self.host, int(pid))


def get_host(name: str | None, hosts_path: str | None = None):
    """The host called name (None or "local": this machine)."""
    if not name or name == LOCAL:
        return LocalHost()
    host = load_hosts(hosts_path).get(name)
    if host is None:
        raise ValueError(f"Unknown host '{name}'.")
    if host.local:
        return LocalHost(slurm=host.slurm, name=host.name)
    return SSHHost(host)
