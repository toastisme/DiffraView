"""Running a processing command as a Slurm job (README "Pipelines", "Slurm")."""

from __future__ import annotations

import asyncio
import contextlib
import os
import shlex
import signal
import subprocess
import threading
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

# Job ids this process has submitted and not seen finish
_ACTIVE_JOBS: set[str] = set()
_LOCK = threading.Lock()
_CLEANUP_INSTALLED = False


@dataclass
class SlurmOptions:
    partition: str | None = None
    account: str | None = None
    time: str | None = None  # e.g. "01:00:00"
    cpus_per_task: int | None = None
    mem: str | None = None  # e.g. "8G"
    extra_args: list[str] = field(default_factory=list)

    @classmethod
    def from_json(cls, data: dict | None) -> SlurmOptions:
        data = dict(data or {})
        data.pop("type", None)
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)

    def to_json(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in (None, [])}


def sbatch_argv(
    argv: list[str], cwd: str, options: SlurmOptions, out_path: str, err_path: str
) -> list[str]:
    """sbatch, waiting for the job, running argv in cwd."""
    name = os.path.basename(argv[0]) or "diffraview"
    args = [
        "sbatch",
        "--parsable",
        "--wait",
        f"--job-name={name}",
        f"--chdir={cwd}",
        f"--output={out_path}",
        f"--error={err_path}",
    ]
    if options.partition:
        args.append(f"--partition={options.partition}")
    if options.account:
        args.append(f"--account={options.account}")
    if options.time:
        args.append(f"--time={options.time}")
    if options.cpus_per_task:
        args.append(f"--cpus-per-task={int(options.cpus_per_task)}")
    if options.mem:
        args.append(f"--mem={options.mem}")
    args += list(options.extra_args)
    args += ["--wrap", shlex.join(argv)]
    return args


def _output_paths(cwd: str) -> tuple[str, str]:
    stem = os.path.join(cwd, f".slurm_{uuid.uuid4().hex[:12]}")
    return stem + ".out", stem + ".err"


def _read_and_remove(path: str) -> str:
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return ""
    finally:
        with contextlib.suppress(OSError):
            os.remove(path)


def _job_id(line: str) -> str | None:
    job = line.strip().split(";")[0]
    return job if job.isdigit() else None


def cancel_jobs(job_ids) -> None:
    ids = [j for j in job_ids if j]
    if ids:
        subprocess.run(["scancel", *ids], capture_output=True, check=False)


def cancel_active_jobs() -> None:
    with _LOCK:
        jobs = list(_ACTIVE_JOBS)
        _ACTIVE_JOBS.clear()
    cancel_jobs(jobs)


def install_cleanup() -> None:
    """On SIGTERM, cancel this process's jobs before exiting (main thread only)."""
    global _CLEANUP_INSTALLED
    if _CLEANUP_INSTALLED or threading.current_thread() is not threading.main_thread():
        return
    previous = signal.getsignal(signal.SIGTERM)

    def handler(signum, frame):
        cancel_active_jobs()
        if callable(previous):
            previous(signum, frame)
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, handler)
    _CLEANUP_INSTALLED = True


def run(argv: list[str], cwd: str, options: SlurmOptions) -> tuple[int, str, str]:
    """Run argv as a Slurm job and wait for it: (exit code, stdout, stderr)."""
    install_cleanup()
    out_path, err_path = _output_paths(cwd)
    process = subprocess.Popen(
        sbatch_argv(argv, cwd, options, out_path, err_path),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    job = _job_id(process.stdout.readline())
    if job:
        with _LOCK:
            _ACTIVE_JOBS.add(job)
    try:
        rest, sbatch_err = process.communicate()
    finally:
        with _LOCK:
            _ACTIVE_JOBS.discard(job)
    stdout, stderr = _read_and_remove(out_path), _read_and_remove(err_path)
    if job is None:
        stderr = sbatch_err + stderr
    return process.returncode, stdout, stderr


async def run_async(
    argv: list[str],
    cwd: str,
    options: SlurmOptions,
    on_stdout: Callable[[str], None] | None = None,
) -> tuple[int, str, str]:
    """As run(), for the server: cancelling the task cancels the job."""
    out_path, err_path = _output_paths(cwd)
    process = await asyncio.create_subprocess_exec(
        *sbatch_argv(argv, cwd, options, out_path, err_path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    job = _job_id((await process.stdout.readline()).decode())
    sent = 0
    try:
        waiter = asyncio.ensure_future(process.communicate())
        while not waiter.done():
            await asyncio.wait({waiter}, timeout=1)
            if on_stdout is not None:
                sent = _send_new_output(out_path, sent, on_stdout)
        _, sbatch_err = waiter.result()
    except asyncio.CancelledError:
        cancel_jobs([job])
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        raise
    if on_stdout is not None:
        _send_new_output(out_path, sent, on_stdout)
    stdout, stderr = _read_and_remove(out_path), _read_and_remove(err_path)
    if job is None:
        stderr = sbatch_err.decode(errors="replace") + stderr
    return process.returncode, stdout, stderr


def _send_new_output(path: str, sent: int, on_text: Callable[[str], None]) -> int:
    try:
        with open(path, "rb") as f:
            f.seek(sent)
            data = f.read()
    except OSError:
        return sent
    if data:
        on_text(data.decode(errors="replace"))
    return sent + len(data)
