"""
The steps of a TOF pipeline (README "Pipelines"): each the DIALS program
DiffraLib's DIALS backend builds for TOF data, run as a BackendStep, with
Pipeline Setup's inputs as its params. The symmetry step (cosym) runs
several programs, as the SXD benchmark does: dials.cosym refuses one run.
Export runs dials.export in Pipeline Setup's format (SHELX .hkl or MTZ).

Torch-free; DIALS is imported inside the worker functions.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

from diffralib.kinds import StepKind

from ..execution.steps import run_argv
from ..processing.manifest import (
    LAMBDA_NORM_EXPT,
    LAMBDA_NORM_REFL,
    TOF_EXPORT_HKL,
    TOF_EXPORT_MTZ,
)
from .step import StepResult

# step name -> (kind, {input slot: label(s), first found used}, {output slot: label})
TOF_STEPS: dict[str, tuple[StepKind, dict[str, str | tuple[str, ...]], dict[str, str]]] = {
    "spotfinder": (
        StepKind.FIND_SPOTS,
        {"experiments": "imported.expt"},
        {"experiments": "imported.expt", "reflections": "strong.refl"},
    ),
    "indexer": (
        StepKind.INDEX,
        {"experiments": "imported.expt", "reflections": "strong.refl"},
        {"experiments": "indexed.expt", "reflections": "indexed.refl"},
    ),
    "refiner": (
        StepKind.REFINE,
        {"experiments": "indexed.expt", "reflections": "indexed.refl"},
        {"experiments": "refined.expt", "reflections": "refined.refl"},
    ),
    "integrator": (
        StepKind.INTEGRATE,
        {
            "experiments": ("refined.expt", "indexed.expt"),
            "reflections": ("refined.refl", "indexed.refl"),
        },
        {"experiments": "integrated.expt", "reflections": "integrated.refl"},
    ),
    "cosym": (
        StepKind.COSYM,
        {"experiments": "integrated.expt", "reflections": "integrated.refl"},
        {"experiments": "symmetrized.expt", "reflections": "symmetrized.refl"},
    ),
    "lambda_norm": (
        StepKind.LAMBDA_NORM,
        {
            "experiments": ("symmetrized.expt", "integrated.expt"),
            "reflections": ("symmetrized.refl", "integrated.refl"),
        },
        {"experiments": LAMBDA_NORM_EXPT, "reflections": LAMBDA_NORM_REFL},
    ),
    "scaler": (
        StepKind.SCALE,
        {
            "experiments": (LAMBDA_NORM_EXPT, "symmetrized.expt", "integrated.expt"),
            "reflections": (LAMBDA_NORM_REFL, "symmetrized.refl", "integrated.refl"),
        },
        {"experiments": "scaled.expt", "reflections": "scaled.refl"},
    ),
    "exporter": (
        StepKind.EXPORT,
        {
            "experiments": ("scaled.expt", LAMBDA_NORM_EXPT, "symmetrized.expt", "integrated.expt"),
            "reflections": ("scaled.refl", LAMBDA_NORM_REFL, "symmetrized.refl", "integrated.refl"),
        },
        {"hkl": TOF_EXPORT_HKL},
    ),
}

# The symmetry step's log: every program it ran (dials.cosym, .reindex or .symmetry)
SYMMETRY_LOG = "cosym.log"

# The export step's log (DiffraLib's for the export_scaled node)
EXPORT_LOG = "dials.export_scaled.log"

# dials.export format -> the file the export step writes
EXPORT_FILES = {"shelx": TOF_EXPORT_HKL, "mtz": TOF_EXPORT_MTZ}

# Pipeline Setup's export format -> Mantid SaveReflections'
MANTID_FORMATS = {"shelx": "SHELX", "jana": "Jana", "gsas": "GSAS", "fullprof": "Fullprof"}

# dials.tof_integrate correction -> Mantid integrate param
MANTID_CORRECTIONS = {
    "corrections.lorentz": "LorentzCorrection",
    "corrections.incident_run": "VanadiumRun",
    "corrections.empty_run": "EmptyRun",
    **{
        f"corrections.absorption.{spectrum}.{dials}": who + mantid
        for spectrum, who in (("incident_spectrum", "Vanadium"), ("target_spectrum", "Sample"))
        for dials, mantid in (
            ("sample_radius", "Radius"),
            ("sample_number_density", "NumberDensity"),
            ("scattering_x_section", "ScatteringXSection"),
            ("absorption_x_section", "AbsorptionXSection"),
        )
    },
}

# Space group centring -> PredictPeaks' ReflectionCondition
_CENTRING = {
    "P": "Primitive",
    "C": "C-face centred",
    "A": "A-face centred",
    "B": "B-face centred",
    "I": "Body centred",
    "F": "All-face centred",
    "R": "Rhombohedrally centred, obverse",
}

def reflection_condition(space_group: str) -> str:
    from cctbx import sgtbx

    symbol = sgtbx.space_group_info(space_group).type().lookup_symbol()
    if symbol.endswith(":R"):
        return "Primitive"
    return _CENTRING.get(symbol[0], "Primitive")


# Pipeline Setup's TOF range ("min,max" µs), made dials.find_spots' scan_range
# from each dataset's experiments (tof_scan_range)
TOF_RANGE_PARAM = "_tof_range"


def tof_scan_range(expt_path: str, tof_range: str) -> str:
    """dials.find_spots' scan_range ("first,last" image) for a TOF range."""
    low, high = (float(v) for v in tof_range.split(","))
    with open(expt_path) as f:
        scan = json.load(f)["scan"][0]
    tofs = scan["properties"]["time_of_flight"]
    inside = [i for i, tof in enumerate(tofs) if low <= tof <= high]
    if not inside:
        raise ValueError(
            f"The TOF range {low:g}-{high:g} µs is outside the data's "
            f"({min(tofs):g}-{max(tofs):g} µs)"
        )
    first = scan["image_range"][0]
    return f"{first + inside[0]},{first + inside[-1]}"


def mantid_params_from_inputs(step_name: str, inputs: Any) -> tuple[dict[str, str], list[str]]:
    """A Mantid TOF step's params from Pipeline Setup's inputs, and log notes."""
    mantid = dict(getattr(inputs, "tof_mantid", ()) or ())
    params: dict[str, str] = {}
    notes: list[str] = []
    tof_range = getattr(inputs, "tof_range", None)
    if tof_range:
        params["TofMin"], params["TofMax"] = (f"{v:g}" for v in tof_range)
    if mantid.get("detector_calibration"):
        params["DetectorCalibration"] = mantid["detector_calibration"]
    if step_name == "indexer":
        if getattr(inputs, "unit_cell", None):
            params.update(
                zip(("a", "b", "c", "alpha", "beta", "gamma"), (f"{v:g}" for v in inputs.unit_cell))
            )
        if mantid.get("index_runs") == "global":
            params["GlobalB"] = "True"
        if mantid.get("calibrate_panels", "").lower() == "true":
            params["CalibratePanels"] = "True"
    elif step_name == "integrator":
        for key, value in getattr(inputs, "tof_corrections", ()) or ():
            params[MANTID_CORRECTIONS[key]] = value
        for key, name in (
            ("vanadium_rebunch", "VanadiumRebunch"),
            ("vanadium_smooth_points", "VanadiumSmoothPoints"),
        ):
            if mantid.get(key):
                params[name] = mantid[key]
        if getattr(inputs, "space_group", ""):
            params["ReflectionCondition"] = reflection_condition(inputs.space_group)
    elif step_name == "exporter":
        export = dict(getattr(inputs, "tof_export", ()) or ())
        fmt = export.get("format", "shelx")
        if fmt not in MANTID_FORMATS:
            notes.append(f"[inputs] Mantid can't export {fmt}: use shelx, jana, gsas or fullprof")
        params["Format"] = MANTID_FORMATS.get(fmt, fmt)
        if export.get("mtz.min_isigi"):
            params["MinIntensOverSigma"] = export["mtz.min_isigi"]
    elif step_name == "scaler":
        notes.append("[inputs] Mantid has no scaling step")
    return params, notes


def params_from_inputs(
    step_name: str, inputs: Any, implementation: str = "dials"
) -> tuple[dict[str, str], list[str]]:
    """A TOF step's params from Pipeline Setup's inputs (ProcessingInputs), and log notes."""
    if implementation == "mantid":
        return mantid_params_from_inputs(step_name, inputs)
    params: dict[str, str] = {}
    tof_range = getattr(inputs, "tof_range", None)
    if step_name == "spotfinder" and tof_range:
        params[TOF_RANGE_PARAM] = ",".join(f"{v:g}" for v in tof_range)
    if step_name == "indexer":
        # Several runs are indexed one by one (dials.index can't decide for
        # TOF); the TOF Index tab's default, and its key so the node's wins
        params["joint_indexing"] = "False"
        if getattr(inputs, "unit_cell", None):
            params["indexing.known_symmetry.unit_cell"] = ",".join(
                f"{v:g}" for v in inputs.unit_cell
            )
        if getattr(inputs, "space_group", ""):
            params["indexing.known_symmetry.space_group"] = inputs.space_group
    elif step_name == "integrator":
        params.update(dict(getattr(inputs, "tof_corrections", ()) or ()))
    elif step_name == "exporter":
        params.update(dict(getattr(inputs, "tof_export", ()) or ()))
    elif step_name == "scaler":
        if getattr(inputs, "anomalous", False):
            params["anomalous"] = "True"
        if getattr(inputs, "d_min", None) is not None:
            params["cut_data.d_min"] = f"{inputs.d_min:g}"
        if getattr(inputs, "d_max", None) is not None:
            params["cut_data.d_max"] = f"{inputs.d_max:g}"
    return params, []


def n_experiments(expt_path: str) -> int:
    with open(expt_path) as f:
        return len(json.load(f).get("experiment", []))


def laue_acentric(space_group: str) -> str:
    """The acentric group of space_group's Laue class (what cosym can apply)."""
    from cctbx import sgtbx

    group = sgtbx.space_group_info(space_group).group()
    acentric = group.build_derived_patterson_group().build_derived_acentric_group()
    return str(acentric.info()).replace(" ", "")


def _min_d(refl_path: str) -> float:
    from dials.array_family import flex

    d = flex.reflection_table.from_file(refl_path)["d"]
    return round(flex.min(d.select(d > 0)), 3)


SYMMETRIZED = ("symmetrized.expt", "symmetrized.refl")
_FINAL = [f"output.experiments={SYMMETRIZED[0]}", f"output.reflections={SYMMETRIZED[1]}"]


def symmetry_commands(
    expt: str, refl: str, params: dict[str, str], space_group: str, cwd: str = ""
) -> tuple[list[list[str]], list[str]]:
    """
    The symmetry step's commands (before absences_command, if needs_absences)
    and notes; the first logs to SYMMETRY_LOG, which the step's whole output
    replaces (write_symmetry_log). Several runs: dials.cosym (with the known space group's
    acentric Laue group), then dials.reindex to the known space group. One
    run: dials.reindex or dials.symmetry. params are dials.cosym's. Relative
    paths are in cwd.
    """
    from diffralib.params import command_line

    log = f"output.log={SYMMETRY_LOG}"
    if n_experiments(os.path.join(cwd, expt)) == 1:
        notes = ["[symmetry] one run: dials.cosym needs several, so dials.symmetry"]
        if space_group:
            return [["dials.reindex", expt, refl, f"space_group={space_group}", log, *_FINAL]], notes
        return [["dials.symmetry", expt, refl, "systematic_absences.check=True", log, *_FINAL]], notes
    cosym = ["dials.cosym", expt, refl, "lattice_symmetry_max_delta=0.5", log]
    cosym += ["output.experiments=cosym.expt", "output.reflections=cosym.refl"]
    if space_group:
        cosym.append(f"space_group={laue_acentric(space_group)}")
    commands = [[*cosym, *command_line(params)]]
    if space_group:
        commands.append(
            ["dials.reindex", "cosym.expt", "cosym.refl", f"space_group={space_group}", *_FINAL]
        )
    return commands, []


def needs_absences(commands: list[list[str]]) -> bool:
    """dials.cosym without a known space group: dials.symmetry finds it."""
    return len(commands) == 1 and commands[0][0] == "dials.cosym"


def absences_command(out_dir: str) -> list[str]:
    """dials.symmetry's systematic absence check of cosym's output; d_min given,
    as dials.symmetry's own resolution estimate fails on TOF data."""
    return [
        "dials.symmetry",
        "cosym.expt",
        "cosym.refl",
        "laue_group=None",
        "systematic_absences.check=True",
        f"d_min={_min_d(os.path.join(out_dir, 'cosym.refl'))}",
        *_FINAL,
    ]


def symmetry_failed(code: int, stderr: str) -> bool:
    return code != 0 or "Sorry" in stderr


def run_symmetry(
    files: dict[str, str],
    params: dict[str, str],
    out_dir: str,
    space_group: str,
    notes: list[str],
) -> StepResult:
    """Worker: consistent indexing and the space group of the integrated runs,
    into symmetrized.expt/.refl (symmetry_commands)."""
    commands, extra = symmetry_commands(
        files["experiments"], files["reflections"], params, space_group
    )
    lines = [*notes, *extra]
    output = []
    for i in range(len(commands) + needs_absences(commands)):
        argv = commands[i] if i < len(commands) else absences_command(out_dir)
        code, stdout, stderr = run_argv(argv, out_dir)
        output.append(stdout)
        if symmetry_failed(code, stderr):
            return _symmetry_result(out_dir, {}, [*lines, *output, stderr])
    outputs = {
        label: os.path.join(out_dir, label)
        for label in SYMMETRIZED
        if os.path.isfile(os.path.join(out_dir, label))
    }
    return _symmetry_result(out_dir, outputs, [*lines, *output])


def write_symmetry_log(out_dir: str, log: str) -> None:
    with open(os.path.join(out_dir, SYMMETRY_LOG), "w") as f:
        f.write(log)


def _symmetry_result(out_dir: str, outputs: dict[str, str], lines: list[str]) -> StepResult:
    log = "\n".join(lines)
    write_symmetry_log(out_dir, log)
    return StepResult(step="cosym", output_files=outputs, log_text=log)


def run_export(
    files: dict[str, str], params: dict[str, str], out_dir: str, notes: list[str]
) -> StepResult:
    """Worker: dials.export of the latest reflections, as exported.hkl (SHELX) or .mtz."""
    from diffralib.params import command_line

    params = {"format": "shelx", **params}
    output = EXPORT_FILES.get(params["format"])
    if output is None:
        return StepResult(
            step="exporter", log_text=f"Export format {params['format']!r}: use shelx or mtz."
        )
    argv = [
        "dials.export",
        files["experiments"],
        files["reflections"],
        f"shelx.hklout={EXPORT_FILES['shelx']}",
        "shelx.ins=exported.ins",
        f"mtz.hklout={EXPORT_FILES['mtz']}",
        f"output.log={EXPORT_LOG}",
        *command_line(params),
    ]
    code, stdout, stderr = run_argv(argv, out_dir)
    log = "\n".join([*notes, f"[export] {os.path.basename(files['reflections'])}", stdout])
    path = os.path.join(out_dir, output)
    if code != 0 or "Sorry" in stderr or not os.path.isfile(path):
        return StepResult(step="exporter", log_text=f"{log}\n{stderr}")
    metrics = {}
    match = re.search(r"Selected (\d+) ", stdout)
    if match:
        metrics["num_exported"] = float(match.group(1))
    return StepResult(
        step="exporter", output_files={output: path}, output_metrics=metrics, log_text=log
    )


def dials_metrics(kind: StepKind, stdout: str) -> dict[str, float]:
    """Metrics from a TOF step's DIALS output, named as the rotation steps' are."""
    metrics: dict[str, float] = {}
    if kind == StepKind.FIND_SPOTS:
        match = re.search(r"Saved (\d+) reflections to", stdout)
        if match:
            metrics["num_spots"] = float(match.group(1))
    elif kind == StepKind.INTEGRATE:
        from .dials_utils import parse_integrate_summary_tables

        tables = parse_integrate_summary_tables(stdout)
        if tables:
            summed = [t.get("number processed with summation") for t in tables]
            metrics["num_integrated"] = float(sum(s[0] for s in summed if s))
            isigma = tables[0].get("i/sigi (summation)")
            if isigma:
                metrics["isigma"] = float(isigma[0])
    elif kind == StepKind.SCALE:
        from .dials_utils import parse_scale_summary_table

        rows = parse_scale_summary_table(stdout)
        for name, row in (
            ("isigma", "I/sigma"), ("rmerge", "Rmerge(I)"), ("rmeas", "Rmeas(I)"),
            ("rpim", "Rpim(I)"), ("cc_half", "CC half"), ("completeness", "Completeness"),
            ("multiplicity", "Multiplicity"),
        ):
            if row in rows:
                metrics[name] = float(rows[row][0])
        if "CC half" in rows:
            metrics["cc_half_high"] = float(rows["CC half"][2])
    return metrics


def experiment_type_of(expt_path: str) -> str:
    """ROTATION, TOF, ... of an .expt's first experiment."""
    from dxtbx.model.experiment_list import ExperimentList

    experiments = ExperimentList.from_file(expt_path, check_format=False)
    return str(experiments[0].get_type()) if len(experiments) else ""
