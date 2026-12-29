"""
Thin wrapper around the system ssh binary for launching and polling detached
remote DIALS pipeline/training runs.

Shells out to `ssh` rather than a Python SSH library (paramiko/fabric) --
this repo has no dependency manifest at all yet, and shelling out reuses
whatever SSH key/agent/~/.ssh/config setup already works for the user, for
free. Mirrors the existing pattern in dials/dials_utils.py::run_dials_command
of shelling out to a CLI tool rather than binding to a library.

Host-key verification is always left to ssh's own default behavior against
~/.ssh/known_hosts -- never disabled here (no StrictHostKeyChecking=no, no
UserKnownHostsFile=/dev/null). A host-key mismatch fails the subprocess with
a nonzero exit code, which callers surface as a pipeline/training error.

Every function here builds its local `ssh`/`subprocess.run` argv as a list
(shell=False) -- the *remote* command is unavoidably a single string (ssh
always execs one via the remote shell), so every interpolated value inside
it must be shlex.quote()-d by the caller before it reaches these functions,
the same discipline run_dials_command already applies for its own (local)
command string.
"""

from __future__ import annotations

import shlex
import subprocess
from dataclasses import dataclass

from .remote_config import RemoteHost

# Applied to every launch-time ssh call (connectivity/directory preflight,
# mkdir_p, write_file, launch_detached) so an unreachable host or a stalled
# connection fails fast with a clear error instead of hanging the pipeline/
# training launch indefinitely -- run()'s own default of no timeout is kept
# for the polling loop (read_file/read_step_logs), which is expected to be
# called repeatedly for as long as a run is in flight.
DEFAULT_TIMEOUT_SECONDS = 20.0


@dataclass
class SshResult:
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


def _base_args(host: RemoteHost) -> list[str]:
    # ControlMaster/ControlPersist multiplex repeated polling connections
    # over one already-authenticated TCP connection instead of paying a
    # fresh SSH handshake every few seconds -- a standard OpenSSH feature,
    # not a security downgrade.
    args = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ControlMaster=auto",
        "-o",
        "ControlPersist=60s",
        "-o",
        f"ControlPath=~/.ssh/diffraproc-{host.name}-%r@%h:%p",
    ]
    if host.ssh_key_path:
        args += ["-i", host.ssh_key_path]
    if host.port:
        args += ["-p", str(host.port)]
    args.append(host.target)
    return args


def run(host: RemoteHost, remote_command: str, timeout: float | None = None) -> SshResult:
    """Runs `remote_command` on `host` over ssh, returning (returncode, stdout, stderr)."""
    result = subprocess.run(
        [*_base_args(host), remote_command],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return SshResult(result.returncode, result.stdout, result.stderr)


def launch_detached(host: RemoteHost, remote_command: str, log_file: str | None = None) -> None:
    """
    Launches `remote_command` on `host` fully detached from this ssh
    session: `setsid` starts a new session (immune to SIGHUP when the ssh
    channel closes) and stdio is redirected away from the closed channel, so
    the process keeps running after this ssh connection closes or
    DiffraProc itself exits.

    `remote_command` is itself typically a shell compound (e.g. "cd X &&
    python -m ..."), so it's run via `bash -c` rather than passed to `nohup`
    directly -- `nohup` execs its argument as a single program, and a shell
    builtin like `cd` isn't one, so `nohup cd X && Y` fails immediately with
    "nohup: failed to run command 'cd'" *before* Y (and the redirection
    below, which only scoped over Y) ever ran. Worse, that failure was
    invisible: the trailing `&` backgrounds the whole list, so the ssh call
    itself still returned success. Routing the compound through `bash -c`
    gives `nohup` one real executable to run, so the redirection below
    reliably captures everything, including a `bash -c` parse/exec failure.

    `log_file`, if given, captures stdout+stderr instead of discarding them
    to /dev/null -- needed because `remote_runner.py` only writes its own
    status file *after* its top-level imports succeed, so a bad
    `remote_python`/`remote_diffraproc_path` (module not found, DIALS env
    not activated, ...) previously crashed silently before any status file
    existed, leaving the caller polling forever with nothing to show the
    user. Callers should surface this file's contents if the status file
    never appears.
    """
    sink = shlex.quote(log_file) if log_file else "/dev/null"
    detached_command = (
        f"setsid nohup bash -c {shlex.quote(remote_command)} > {sink} 2>&1 < /dev/null &"
    )
    result = run(host, detached_command, timeout=DEFAULT_TIMEOUT_SECONDS)
    if not result.ok:
        raise RuntimeError(f"Failed to launch remote run on {host.name}: {result.stderr}")


def read_file(host: RemoteHost, remote_path: str) -> str | None:
    """Returns remote_path's contents, or None if it doesn't exist (yet)."""
    result = run(host, f"cat {shlex.quote(remote_path)} 2>/dev/null")
    return result.stdout if result.ok and result.stdout else None


def read_tail(host: RemoteHost, remote_path: str, n_lines: int = 400) -> str | None:
    """The last `n_lines` lines of remote_path, or None if it doesn't exist (yet)."""
    result = run(host, f"tail -n {int(n_lines)} {shlex.quote(remote_path)} 2>/dev/null")
    return result.stdout if result.ok and result.stdout else None


def read_step_logs(host: RemoteHost, log_paths: dict[str, str]) -> dict[str, str]:
    """
    Returns {name: file_contents} for each path in log_paths that exists on
    `host`, in a single ssh round trip -- each file's content is preceded by
    a delimiter marker so per-file boundaries survive being concatenated
    into one stdout stream.
    """
    parts = [
        f'echo "___LOG___{name}"; cat {shlex.quote(path)} 2>/dev/null'
        for name, path in log_paths.items()
    ]
    result = run(host, "; ".join(parts))
    contents: dict[str, str] = {}
    for section in result.stdout.split("___LOG___")[1:]:
        name, _, text = section.partition("\n")
        contents[name.strip()] = text
    return contents


def file_age_seconds(host: RemoteHost, remote_path: str) -> float | None:
    """
    Seconds since remote_path was last modified, or None if it doesn't
    exist. Computed entirely on the remote side (its own `date` against its
    own `stat`) so clock skew between this machine and the host can't make
    a live run look stale or a dead one look fresh.
    """
    quoted = shlex.quote(remote_path)
    result = run(host, f"test -e {quoted} && echo $(( $(date +%s) - $(stat -c %Y {quoted}) ))")
    if not result.ok:
        return None
    try:
        return float(result.stdout.strip())
    except ValueError:
        return None


def is_process_alive(host: RemoteHost, pid: int) -> bool:
    return run(host, f"kill -0 {int(pid)} 2>/dev/null").ok


def stop_process(host: RemoteHost, pid: int) -> None:
    run(host, f"kill {int(pid)} 2>/dev/null")


def mkdir_p(host: RemoteHost, remote_dir: str) -> None:
    result = run(host, f"mkdir -p {shlex.quote(remote_dir)}", timeout=DEFAULT_TIMEOUT_SECONDS)
    if not result.ok:
        raise RuntimeError(f"Failed to create remote directory {remote_dir}: {result.stderr}")


def write_file(host: RemoteHost, remote_path: str, content: str) -> None:
    """Writes content to remote_path on host, overwriting anything already there."""
    result = subprocess.run(
        [*_base_args(host), f"cat > {shlex.quote(remote_path)}"],
        input=content,
        capture_output=True,
        text=True,
        timeout=DEFAULT_TIMEOUT_SECONDS,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Failed to write remote file {remote_path}: {result.stderr}")


def check_connection(host: RemoteHost, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> None:
    """
    Raises RuntimeError if `host` can't be reached and authenticated to over
    ssh within `timeout` seconds -- run first, before any other remote call,
    so an unreachable host or a stuck connection (e.g. a host that silently
    drops packets rather than refusing the connection) fails fast with a
    clear message instead of hanging the launch step indefinitely.
    """
    try:
        result = run(host, "true", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            f"Could not reach remote host '{host.name}' ({host.target}) within "
            f"{timeout:.0f}s -- check the hostname/network, and that passwordless "
            "SSH (an already-loaded key/agent, or ~/.ssh/config) is set up for it."
        ) from None
    if not result.ok:
        raise RuntimeError(
            f"SSH connection to remote host '{host.name}' ({host.target}) failed: "
            f"{result.stderr.strip()}"
        )


def check_remote_env(host: RemoteHost, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> None:
    """
    Raises RuntimeError unless `host.remote_python` (after `host.remote_setup`,
    exactly as a launch runs it) can import DIALS -- what every pipeline run
    there needs. Used when a server is added, so a wrong interpreter path or
    a missing env activation is reported then, not on the first run.
    """
    parts = [host.remote_setup] if host.remote_setup else []
    parts.append(f"{shlex.quote(host.remote_python)} -c 'import dials'")
    try:
        result = run(host, " && ".join(parts), timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            f"Checking the Python environment on '{host.name}' took longer than {timeout:.0f}s."
        ) from None
    if not result.ok:
        raise RuntimeError(
            f"'{host.remote_python}' on '{host.name}' could not import DIALS"
            f"{' after the setup command' if host.remote_setup else ''}: "
            f"{(result.stderr or result.stdout).strip()[-500:]}"
        )


def check_dir_exists(
    host: RemoteHost, remote_dir: str, timeout: float = DEFAULT_TIMEOUT_SECONDS
) -> None:
    """Raises RuntimeError if remote_dir doesn't exist (or isn't accessible) on `host`."""
    try:
        result = run(host, f"test -d {shlex.quote(remote_dir)}", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            f"Timed out checking directory '{remote_dir}' on remote host '{host.name}'."
        ) from None
    if not result.ok:
        raise RuntimeError(
            f"Directory '{remote_dir}' does not exist or is not accessible on "
            f"remote host '{host.name}'."
        )


def check_file_exists(
    host: RemoteHost, remote_file: str, timeout: float = DEFAULT_TIMEOUT_SECONDS
) -> None:
    """Raises RuntimeError if remote_file doesn't exist (or isn't readable) on `host`."""
    try:
        result = run(host, f"test -r {shlex.quote(remote_file)}", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            f"Timed out checking file '{remote_file}' on remote host '{host.name}'."
        ) from None
    if not result.ok:
        raise RuntimeError(
            f"File '{remote_file}' does not exist or is not readable on "
            f"remote host '{host.name}'. Nothing is uploaded to get it there -- "
            f"a pretrained model picked locally must already be on that host at "
            f"the same path."
        )
