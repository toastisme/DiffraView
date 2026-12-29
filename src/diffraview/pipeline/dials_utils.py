"""
Running DIALS commands and reading their output, for the DIALS steps.
Rewards are in rewards.py, action constraints in action_constraints.py.
"""

from __future__ import annotations

import functools
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from typing import Any

# DIALS command-line programs often exit 0 even on failure (e.g. a "Sorry: "
# or "No suitable lattice could be found" message on stderr), so success
# can't be determined from the return code alone.
_FAILURE_MESSAGES = (
    "error",
    "No suitable lattice could be found",
    "Sorry: ",
    "Unable to set joint_indexing automatically",
)


#: DIALS programs with a drop-in replacement in dials_gpu
_GPU_PROGRAMS = frozenset({"find_spots", "index", "refine", "integrate", "scale"})


@functools.cache
def _dials_gpu_installed() -> bool:
    # find_spec locates the package without importing it (and so without
    # pulling in CUDA).
    spec = importlib.util.find_spec("dials_gpu")
    if spec is None:
        return False
    # A real install has an __init__.py. A spec with no origin is a bare
    # *namespace* package: some directory called dials_gpu on sys.path, most
    # often the dials_gpu git checkout itself (a src/ layout, so its root has
    # no __init__.py) sitting next to diffraproc -- every entry point puts the
    # checkout's parent on sys.path, and remote launches cd there. Taking that
    # for an install crashes the first job with "No module named
    # 'dials_gpu.spot_finding'", so fall back to CPU DIALS and say why.
    if spec.origin is None:
        locations = ", ".join(spec.submodule_search_locations or [])
        print(
            f"[dials_gpu] '{locations}' is a directory named dials_gpu, not an installed "
            "package -- dials_gpu is not installed in this Python environment "
            f"({sys.executable}). Running stock DIALS on the CPU. Install dials_gpu into "
            "this environment, or point the host at the environment that has it."
        )
        return False
    return True


def use_dials_gpu() -> bool:
    """
    Whether DIALS steps run on dials_gpu: installed, and not switched off by
    `DIFFRAPROC_DIALS_CPU=1`
    """
    return os.environ.get("DIFFRAPROC_DIALS_CPU") != "1" and _dials_gpu_installed()


def use_inprocess_dials_gpu() -> bool:
    """
    Whether training calls dials_gpu as Python functions inside its pool
    workers (see gpu_inprocess.py) rather than as one subprocess per job.
    """
    return use_dials_gpu() and os.environ.get("DIFFRAPROC_DIALS_INPROCESS") != "0"


def gpu_max_workers(requested: int, n_datasets: int) -> int:
    """
    Pool size for DIALS jobs that run on the GPU. 0 => auto, which is
    `DIFFRAPROC_GPU_WORKERS` (default 1)
    """
    if requested > 0:
        return requested
    try:
        auto = int(os.environ.get("DIFFRAPROC_GPU_WORKERS", "1"))
    except ValueError:
        auto = 1
    return min(max(n_datasets, 1), max(auto, 1))


_GPU_OOM_MESSAGES = ("CUDA out of memory", "OutOfMemoryError", "CUDA error: out of memory")


def is_gpu_oom(log_text: str) -> bool:
    return any(msg in log_text for msg in _GPU_OOM_MESSAGES)


class DialsGpuOutOfMemory(RuntimeError):
    """
    A dials_gpu job ran out of GPU memory and the caller reruns it on CPU.
    Avoids this being recorded as a failed step.
    """


def cpu_fallback(program: str) -> str:
    cpu = "dials." + program.removeprefix("dials_gpu.")
    print(
        f"[dials_gpu] {program} ran out of GPU memory; rerunning this job with {cpu}",
        flush=True,
    )
    return cpu


def dials_program(name: str) -> str:
    """
    Executable name for DIALS program name (e.g. "find_spots"):
    `dials_gpu.<name>` when one exists and use_dials_gpu(), else `dials.<name>`.
    """
    if name in _GPU_PROGRAMS and use_dials_gpu():
        return f"dials_gpu.{name}"
    return f"dials.{name}"


def merge_phil_text(phil_scope: Any, phil_text: str) -> Any:
    """
    Merge a plain single-value .phil file's text on top of phil_scope's own
    defaults, returning the extracted params object.

    This is for user-supplied fixed params for a given data processing step.
    """
    from libtbx.phil import parse

    return phil_scope.fetch(sources=[parse(phil_text)]).extract()


def params_used(step: Any, params: Any, phil_text: str | None = None) -> dict[str, str]:
    """
    What a step ran with, as flat PHIL assignments that differ from its
    defaults (for the run record). params None means the defaults, or
    phil_text for a step without a PHIL scope (the exporter).
    """
    from diffralib.params import phil_to_params

    scope = getattr(step, "_phil_scope", None)
    try:
        if params is not None and scope is not None:
            diff = scope.fetch_diff(source=scope.format(python_object=params))
            return phil_to_params(diff.as_str())
        return phil_to_params(phil_text) if phil_text else {}
    except Exception as exc:  # noqa: BLE001 - the record must not stop a run
        print(f"[run record] could not read {getattr(step, 'name', 'step')} params: {exc}")
        return {}


def run_dials_command(args: list[str], cwd: str) -> tuple[bool, str, str]:
    """
    Run a DIALS command-line program and determine success from its output.

    args: full argv, e.g. ["dials.find_spots", imported_expt, phil_path, ...].
    cwd: working directory the command runs in.

    Returns (success, stdout, stderr).
    """
    program = shutil.which(args[0]) or args[0]
    result = subprocess.run([program, *args[1:]], cwd=cwd, capture_output=True, text=True)
    stdout, stderr = result.stdout, result.stderr

    if args[0].startswith("dials_gpu.") and is_gpu_oom(stderr + stdout):
        return run_dials_command([cpu_fallback(args[0]), *args[1:]], cwd)
    if result.returncode != 0 or any(msg in stderr for msg in _FAILURE_MESSAGES):
        return False, stdout, stderr
    return True, stdout, stderr


#: Value a failed DIALS step contributes to a reward term.
FAILED_STEP_REWARD = -4.5


_EXPERIMENT_SUMMARY_RE = re.compile(r"Summary for experiment \d+")


def parse_integrate_summary_tables(log_text: str) -> list[dict[str, tuple[float, float, float]]]:
    """
    Parse dials.integrate's "Summary for experiment N" ASCII tables from its
    stdout, one dict per experiment: {item_name: (overall, low, high)}, e.g.
    {"i/sigi (summation)": (9.55, 27.66, 0.77), ...}.

    A single dials.integrate run emits one such table per experiment in the
    input .expt file (more for a joint multi-sweep run)
    """
    blocks = _EXPERIMENT_SUMMARY_RE.split(log_text)[1:]
    summaries: list[dict[str, tuple[float, float, float]]] = []
    for block in blocks:
        rows: dict[str, tuple[float, float, float]] = {}
        for line in block.splitlines():
            line = line.strip()
            if not line.startswith("|") or set(line) <= {"|", "-", "+"}:
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) != 4 or cells[0] == "Item":
                continue
            try:
                rows[cells[0]] = (float(cells[1]), float(cells[2]), float(cells[3]))
            except ValueError:
                continue
        if rows:
            summaries.append(rows)
    return summaries


_SCALE_SUMMARY_HEADER_RE = re.compile(r"-+\s*Summary of merging statistics\s*-+")
_SCALE_BIN_HEADER_RE = re.compile(r"(?:-+\s*)?Merging statistics by resolution bin\s*(?:-+|:)?")
# Label (starting with letters, no embedded column numbers) followed by 3 or 4
# numeric columns:
#   - 3 columns: `Overall    Low     High`
#   - 4 columns: `Suggested   Low    High  Overall` (emitted when dials.scale
#     suggests a CC1/2=0.3 resolution limit; column 4 is the uncut Overall).
_SCALE_ROW_RE = re.compile(
    r"^([A-Za-z][^\n]*?)\s+(-?\d+\.?\d*)\s+(-?\d+\.?\d*)\s+(-?\d+\.?\d*)(?:\s+(-?\d+\.?\d*))?\s*$"
)


def _parse_scale_bin_rows(log_text: str) -> list[list[str]]:
    """
    Token rows of dials.scale's `Merging statistics by resolution bin` table,
    low resolution first, the last row being the overall summary. Columns:
    d_max d_min #obs #uniq mult. %comp <I> <I/sI> r_mrg r_meas r_pim [r_splt]
    r_anom cc1/2 cc_ano -- so `%comp` is index 5 and `cc1/2` is index -2 either
    way. Values may carry a `*` significance marker.
    """
    m = _SCALE_BIN_HEADER_RE.search(log_text)
    if not m:
        return []
    data_rows: list[list[str]] = []
    for line in log_text[m.end() :].splitlines():
        s = line.strip()
        if not s:
            if data_rows:
                break
            continue
        if s.startswith("d_max") or s.startswith("-"):
            continue
        toks = s.split()
        if len(toks) >= 14:
            try:
                float(toks[0].rstrip("*"))
                data_rows.append(toks)
            except ValueError:
                if data_rows:
                    break
    return data_rows


def _bin_value(row: list[str], index: int) -> float | None:
    try:
        return float(row[index].rstrip("*"))
    except (IndexError, ValueError):
        return None


def _parse_uncut_outer_shell_cchalf(log_text: str) -> float | None:
    """
    Extract the uncut outer resolution shell `cc1/2` from dials.scale's
    `Merging statistics by resolution bin` table (second-to-last data row,
    second-to-last column with optional `*` significance marker stripped).
    """
    data_rows = _parse_scale_bin_rows(log_text)
    # Last row is the overall summary; second-to-last row is the outer high-res bin
    if len(data_rows) >= 2:
        return _bin_value(data_rows[-2], -2)
    return None


#: dials.scale's CC1/2 resolution estimate (dials.algorithms.scaling.observers).
#: The "1/2" is a unicode half in the log; matched loosely so an encoding
#: difference in captured stdout can't hide it.
_CC_HALF_LIMIT_RE = re.compile(
    r"Resolution limit suggested from CC\S*\s+fit \(limit CC\S*=0\.3\):\s*([0-9]*\.?[0-9]+)"
)

#: The CC1/2 threshold dials.scale's resolution estimate uses.
CC_HALF_RESOLUTION_LIMIT: float = 0.3


def parse_scale_resolution_metrics(log_text: str) -> dict[str, float]:
    """
    Resolution-quality metrics from a dials.scale log, over the *uncut* data:

    - `d_min_cc_half`: resolution (A) at which CC1/2 falls to 0.3 -- the
      closest single proxy for the resolution of the resulting map. dials.scale
      prints its own estimate (a fit over the bins) only when that limit is
      *lower* than the data's high-resolution edge; when it prints nothing and
      the outer shell's CC1/2 is still >= 0.3, the data are good to their edge,
      so that edge is the answer. When it prints nothing and the outer shell is
      below 0.3, its fit failed, and the crossing is interpolated in 1/d^2
      between the two bins that straddle it.
    - `completeness_high`: completeness (%) of the uncut outer shell. Overall
      completeness is dominated by the many low-resolution reflections; the
      outer shell is where a map's resolution is actually decided.

    A key is absent when the log doesn't support it (no bin table).
    """
    out: dict[str, float] = {}
    rows = _parse_scale_bin_rows(log_text)
    bins = rows[:-1]  # last row is the overall summary
    if bins:
        comp = _bin_value(bins[-1], 5)
        if comp is not None:
            out["completeness_high"] = comp

    match = _CC_HALF_LIMIT_RE.search(log_text)
    if match:
        out["d_min_cc_half"] = float(match.group(1))
        return out
    shells = [
        (d, cc)
        for d, cc in ((_bin_value(r, 1), _bin_value(r, -2)) for r in bins)
        if d is not None and cc is not None and d > 0.0
    ]
    if not shells:
        return out
    if shells[-1][1] >= CC_HALF_RESOLUTION_LIMIT:
        out["d_min_cc_half"] = shells[-1][0]
        return out
    for (d_prev, cc_prev), (d_next, cc_next) in zip(shells, shells[1:]):
        if cc_prev >= CC_HALF_RESOLUTION_LIMIT > cc_next:
            s_prev, s_next = 1.0 / d_prev**2, 1.0 / d_next**2
            frac = (cc_prev - CC_HALF_RESOLUTION_LIMIT) / (cc_prev - cc_next)
            out["d_min_cc_half"] = (s_prev + frac * (s_next - s_prev)) ** -0.5
            return out
    # Below 0.3 from the first shell: no usable signal anywhere, so the
    # lowest-resolution shell's limit is the (poor) best that can be claimed.
    out["d_min_cc_half"] = shells[0][0]
    return out


def parse_scale_summary_table(log_text: str) -> dict[str, tuple[float, float, float]]:
    """
    Parse dials.scale's "Summary of merging statistics" table from its
    stdout into `{item_name: (uncut_overall, low, high)}`, handling both DIALS's
    3-column (`Overall, Low, High`) and 4-column (`Suggested, Low, High, Overall`)
    formats consistently on the uncut resolution range.
    """
    match = _SCALE_SUMMARY_HEADER_RE.search(log_text)
    if not match:
        return {}
    rows: dict[str, tuple[float, float, float]] = {}
    had_four_col = False
    for line in log_text[match.end() :].splitlines():
        if not line.strip():
            if rows:
                break
            continue
        row_match = _SCALE_ROW_RE.match(line.strip())
        if not row_match:
            continue
        label, c0, c1, c2, c3 = row_match.groups()
        clean_label = label.strip()
        if c3 is not None:
            had_four_col = True
            rows[clean_label] = (float(c3), float(c1), float(c2))
        else:
            rows[clean_label] = (float(c0), float(c1), float(c2))

    if had_four_col and "CC half" in rows:
        uncut_high = _parse_uncut_outer_shell_cchalf(log_text)
        if uncut_high is not None:
            ov, lo, _ = rows["CC half"]
            rows["CC half"] = (ov, lo, uncut_high)
    return rows


