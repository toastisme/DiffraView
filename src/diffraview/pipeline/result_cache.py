"""
Reuse a DIALS step's earlier result instead of re-running it.

Training re-runs a lot of identical work across runs in the same output
directory: the DIALS-defaults pass, and every fixed-parameter step that
precedes the node being optimised (e.g. find_spots -> index -> refine ->
integrate before a scaling optimisation). With `reuse_results` on, a step's
worker first looks for `<dataset>_<step>.result.json` beside its outputs and
returns that instead of running DIALS when it still describes this exact job.

"This exact job" is a key over the worker function, *all* of its arguments
(input paths, the full PHIL text, the dataset name, the unit cell passed in,
in-process vs subprocess...) and each input file's size and mtime. Filenames
alone would be wrong: during training the same dataset name is re-run every
epoch with new parameters, and a fixed-parameter step can follow a policy step
that just rewrote its input file in place. A hit also requires every recorded
output file to still exist.

Only successful results (non-empty `output_files`) are stored -- a failure can
be transient (OOM, a broken environment) and must not be replayed forever.
Descriptors that aren't JSON (the spot finder's numpy point cloud) are
dropped; consumers fall back to the files (`strong.refl`) they point at.

Runs inside the pool worker, so the check costs a JSON read there, not a
DIALS start-up. Torch-free.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable, Sequence
from typing import Any

from .step import StepResult

#: Bumped if the stored shape changes; a different version is a miss.
CACHE_VERSION = 1

#: The tail of log_text kept in a stored result -- enough for a failure
#: message's context, without copying whole DIALS logs into every JSON.
_LOG_TAIL_CHARS = 20000


def result_cache_path(output_dir: str, name: str) -> str:
    """Where a job's stored result lives: beside its outputs."""
    return os.path.join(output_dir, f"{name}.result.json")


def _flatten(paths: Sequence[Any]) -> list[str]:
    out: list[str] = []
    for p in paths:
        if isinstance(p, (list, tuple)):
            out.extend(_flatten(p))
        elif p:
            out.append(str(p))
    return out


def job_key(fn: Callable[..., Any], args: Sequence[Any], input_files: Sequence[Any]) -> str:
    """Stable hash of the worker, its arguments and its inputs' (size, mtime)."""
    h = hashlib.sha1()
    h.update(f"v{CACHE_VERSION}|{fn.__module__}.{fn.__qualname__}|{args!r}".encode())
    for path in _flatten(input_files):
        try:
            st = os.stat(path)
            h.update(f"|{path}:{st.st_size}:{st.st_mtime_ns}".encode())
        except OSError:
            h.update(f"|{path}:missing".encode())
    return h.hexdigest()


def _outputs_exist(output_files: dict[str, Any]) -> bool:
    return all(os.path.exists(p) for p in _flatten(list(output_files.values())))


def load_result(cache_path: str, key: str) -> StepResult | None:
    try:
        with open(cache_path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if data.get("key") != key or not data.get("output_files"):
        return None
    if not _outputs_exist(data["output_files"]):
        return None
    return StepResult(
        step=data.get("step", ""),
        output_files=data["output_files"],
        output_metrics={k: float(v) for k, v in data.get("output_metrics", {}).items()},
        output_descriptors=data.get("output_descriptors", {}),
        log_text=data.get("log_text"),
    )


def _jsonable(value: Any) -> bool:
    try:
        json.dumps(value)
        return True
    except (TypeError, ValueError):
        return False


def save_result(cache_path: str, key: str, result: StepResult) -> None:
    data = {
        "version": CACHE_VERSION,
        "key": key,
        "step": result.step,
        "output_files": result.output_files,
        "output_metrics": {k: float(v) for k, v in result.output_metrics.items()},
        "output_descriptors": {
            k: v for k, v in result.output_descriptors.items() if _jsonable(v)
        },
        "log_text": (result.log_text or "")[-_LOG_TAIL_CHARS:],
    }
    tmp = cache_path + ".tmp"
    try:
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, cache_path)
    except (OSError, TypeError, ValueError) as exc:
        print(f"[result-cache] could not store {cache_path}: {exc}")


def run_cached(
    enabled: bool,
    cache_path: str,
    input_files: Sequence[Any],
    fn: Callable[..., StepResult],
    *args: Any,
) -> StepResult:
    """`fn(*args)`, or its stored result for this exact job when `enabled`.

    Module-level (picklable) so steps submit it to the pool in place of their
    worker function.
    """
    if not enabled:
        return fn(*args)
    key = job_key(fn, args, input_files)
    cached = load_result(cache_path, key)
    if cached is not None:
        return cached
    result = fn(*args)
    if result.output_files:
        save_result(cache_path, key, result)
    return result
