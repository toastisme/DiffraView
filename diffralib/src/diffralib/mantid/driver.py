"""
Runs one Mantid step on DIALS files: writes the input peaks, runs
mantid_script.py with Mantid's Python in its folder on every run (one per
experiment) and converts the peaks it writes back to DIALS files (README
"Mantid"). Run with the DIALS Python:

python -m diffralib.mantid.driver <kind> --dir DIR --experiments EXPT
    [--reflections REFL] [--out-experiments EXPT] [--out-reflections REFL]
    [--params JSON] [--log LOG]
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys

from ..kinds import StepKind
from . import params as mantid_params

KINDS = (StepKind.FIND_SPOTS, StepKind.INDEX, StepKind.REFINE, StepKind.INTEGRATE, StepKind.EXPORT)
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mantid_script.py")
# Beside refine's reflections: Mantid's refined peaks, which integrate predicts from
REFINED_SUFFIX = ".mantid.json"


class MantidError(RuntimeError):
    pass


def _has_mantid(python: str) -> bool:
    prefix = os.path.dirname(os.path.dirname(python))
    patterns = (
        os.path.join(prefix, "lib", "python3*", "site-packages", "mantid"),
        os.path.join(prefix, "Lib", "site-packages", "mantid"),
        os.path.join(os.path.dirname(python), "Lib", "site-packages", "mantid"),
    )
    return any(glob.glob(p) for p in patterns)


def mantid_python() -> str | None:
    """A Python with Mantid: $DIFFRALIB_MANTID_PYTHON, or a MantidWorkbench install."""
    override = os.environ.get("DIFFRALIB_MANTID_PYTHON")
    if override:
        return override if os.path.isfile(override) else None
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(home, "mantidworkbench", "bin", "python"),
        *sorted(glob.glob("/opt/mantidworkbench*/bin/python"), reverse=True),
        os.path.join("C:\\", "MantidInstall", "bin", "python.exe"),
        shutil.which("mantidpython") or "",
    ]
    for python in candidates:
        if python and os.path.isfile(python) and _has_mantid(python):
            return python
    return None


def run_mantid(kind, runs, params, folder, peaks_in, peaks_out, log, extra=()) -> None:
    python = mantid_python()
    if python is None:
        raise MantidError("Mantid not found (set DIFFRALIB_MANTID_PYTHON)")
    runs = [os.path.abspath(r) for r in runs]
    argv = [python, SCRIPT, kind.value, "--runs", json.dumps(runs), "--params", json.dumps(params)]
    argv += ["--peaks-out", os.path.abspath(peaks_out), *extra]
    if peaks_in:
        argv += ["--peaks-in", os.path.abspath(peaks_in)]
    env = dict(os.environ)
    for name in ("PYTHONPATH", "PYTHONHOME", "LD_LIBRARY_PATH"):
        env.pop(name, None)
    proc = subprocess.Popen(
        argv,
        cwd=folder,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    tail = []
    for line in proc.stdout:
        log.write(line)
        log.flush()
        tail = (tail + [line.rstrip()])[-20:]
    if proc.wait() != 0 or not os.path.isfile(peaks_out):
        raise MantidError("\n".join(tail) or f"Mantid exited with {proc.returncode}")


def _sha256(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def write_sidecar(out_refl: str, peaks: list[str], calibration: str | None) -> None:
    """Records Mantid's own files for out_refl (refined peaks, detector calibration)."""
    base = os.path.dirname(os.path.abspath(out_refl))
    record = {
        "reflections_sha256": _sha256(out_refl),
        "peaks": [os.path.relpath(os.path.abspath(p), base) for p in peaks],
        "calibration": os.path.relpath(os.path.abspath(calibration), base) if calibration else None,
    }
    with open(out_refl + REFINED_SUFFIX, "w") as f:
        json.dump(record, f)


def read_sidecar(refl: str) -> dict:
    """{peaks, calibration}: Mantid's files for refl, if a Mantid step wrote refl (unchanged)."""
    path = refl + REFINED_SUFFIX
    if not os.path.isfile(path):
        return {"peaks": None, "calibration": None}
    with open(path) as f:
        record = json.load(f)
    if record.get("reflections_sha256") != _sha256(refl):
        return {"peaks": None, "calibration": None}
    base = os.path.dirname(os.path.abspath(refl))
    peaks = [os.path.join(base, p) for p in record.get("peaks", [])]
    calibration = record.get("calibration")
    calibration = os.path.join(base, calibration) if calibration else None
    return {
        "peaks": peaks if peaks and all(os.path.isfile(p) for p in peaks) else None,
        "calibration": calibration if calibration and os.path.isfile(calibration) else None,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="diffralib.mantid.driver")
    parser.add_argument("kind", choices=[k.value for k in KINDS])
    parser.add_argument("--dir", required=True)
    parser.add_argument("--experiments", required=True)
    parser.add_argument("--reflections")
    parser.add_argument("--out-experiments")
    parser.add_argument("--out-reflections")
    parser.add_argument("--params", default="{}")
    parser.add_argument("--log")
    args = parser.parse_args(argv)
    kind = StepKind(args.kind)
    log = open(args.log, "w") if args.log else open(os.devnull, "w")
    try:
        values = mantid_params.with_defaults(kind, json.loads(args.params))
        from dials.array_family import flex

        from . import convert

        experiments = convert.load_experiments(args.experiments)
        runs = convert.run_files(experiments)
        os.makedirs(args.dir, exist_ok=True)
        peaks_in = None
        reflections = None
        extra = []
        if kind != StepKind.FIND_SPOTS:
            if not args.reflections:
                raise ValueError(f"{kind.value} needs reflections")
            reflections = flex.reflection_table.from_file(args.reflections)
            peaks_in = os.path.join(args.dir, "peaks_in.json")
            count = convert.write_peaks(
                reflections,
                experiments,
                peaks_in,
                with_hkl=kind == StepKind.INTEGRATE,
                for_export=kind == StepKind.EXPORT,
            )
            if not count:
                raise ValueError("No reflections to give Mantid")
        sidecar = read_sidecar(args.reflections) if args.reflections else {}
        calibration = values.get("DetectorCalibration") or sidecar.get("calibration")
        if calibration and not values.get("DetectorCalibration"):
            values["DetectorCalibration"] = os.path.abspath(calibration)
            log.write(f"Detector calibration from Mantid index: {calibration}\n")
        if kind == StepKind.INDEX and values["CalibratePanels"]:
            calibration = os.path.join(os.path.abspath(args.dir), "calibration.xml")
            extra = ["--calibration-out", calibration]
        if kind == StepKind.REFINE:
            extra = ["--refined-dir", os.path.abspath(args.dir)]
        elif kind == StepKind.INTEGRATE and sidecar.get("peaks"):
            extra = ["--refined-in", json.dumps([os.path.abspath(p) for p in sidecar["peaks"]])]
            log.write("Predicting from Mantid refine's sample position and orientation\n")
        elif kind == StepKind.EXPORT:
            out_file = os.path.join(args.dir, mantid_params.EXPORT_FILES[values["Format"]])
            extra = ["--out", os.path.abspath(out_file)]
            crystal = experiments[0].crystal
            if crystal is not None:
                extra += ["--cell", json.dumps(list(crystal.get_unit_cell().parameters()))]
        peaks_out = os.path.join(args.dir, "peaks_out.json")
        if os.path.exists(peaks_out):
            os.remove(peaks_out)
        run_mantid(kind, runs, values, args.dir, peaks_in, peaks_out, log, extra)
        if kind == StepKind.FIND_SPOTS:
            summary = f"Found {convert.read_found(peaks_out, experiments, args.out_reflections)} spots"
        elif kind in (StepKind.INDEX, StepKind.REFINE):
            n_indexed, n_spots, cell = convert.read_indexed(
                peaks_out, reflections, experiments, args.out_experiments, args.out_reflections
            )
            summary = f"Indexed {n_indexed} of {n_spots} spots\nUnit cell: {cell}"
            peaks = (
                [os.path.join(args.dir, f"refined_{i}.nxs") for i in range(len(runs))]
                if kind == StepKind.REFINE
                else []
            )
            if peaks or calibration:
                write_sidecar(args.out_reflections, peaks, calibration)
        elif kind == StepKind.INTEGRATE:
            count = convert.read_integrated(
                peaks_out, experiments, args.out_experiments, args.out_reflections
            )
            summary = f"Integrated {count} reflections"
        else:
            if not os.path.isfile(out_file):
                raise MantidError(f"SaveReflections wrote no {os.path.basename(out_file)}")
            summary = f"Exported {count} reflections ({values['Format']})"
        print(summary)
        log.write(summary + "\n")
        return 0
    except (MantidError, ValueError, OSError, RuntimeError) as e:
        print(f"Mantid {kind.value} failed: {e}", file=sys.stderr)
        log.write(f"Mantid {kind.value} failed: {e}\n")
        return 1
    finally:
        log.close()


if __name__ == "__main__":
    sys.exit(main())
