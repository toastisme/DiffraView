"""
Loading a xia2 run (DIALS pipeline) as DiffraView processing folders, one per
sweep. The step outputs and logs are copied under DiffraView's names, with a
manifest, so the xia2 run itself is not changed.
"""

from __future__ import annotations

import json
import re
import shlex
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from os import listdir, mkdir
from os.path import basename, dirname, isdir, isfile, join, normpath

from diffralib import record as lib_record
from diffralib.kinds import ArtefactType, DataKind, Stage

from ...app_types import SoftwareBackend
from ...processing import manifest
from ...processing.steps import Step, StepId, StepOutputs

XIA2_STATE = "xia2.json"
XIA2_DEBUG = "xia2-debug.txt"
XIA2_SUMMARY = "xia2-summary.dat"

# xia2 classes of the DIALS pipeline; others write XDS files
_DIALS_CLASSES = {
    "_indexer": "DialsIndexer",
    "_refiner": "DialsRefiner",
    "_integrater": "DialsIntegrater",
}

# Numbered xia2 job logs, e.g. 9_dials.refine_REFINE.log
_JOB_LOG = re.compile(r"^(\d+)_(dials\.[a-z_]+?)(?:_[A-Z]+)?\.log$")

# DiffraView log file: (stage dir, xia2 programs whose logs it holds)
_STEP_LOGS = {
    StepId.FIND_SPOTS: {
        "dials.find_spots.log": (
            "index",
            ("dials.generate_mask", "dials.find_spots", "dials.detect_blanks"),
        ),
    },
    StepId.INDEX: {
        "dials.index.log": ("index", ("dials.search_beam_position", "dials.index")),
        "dials.refine_bravais_settings.log": (
            "index",
            ("dials.refine_bravais_settings",),
        ),
        "dials.reindex.log": ("index", ("dials.reindex",)),
    },
    StepId.REFINE: {"dials.refine.log": ("refine", ("dials.refine",))},
    StepId.INTEGRATE: {
        "dials.integrate.log": ("integrate", ("dials.integrate", "dials.reindex")),
    },
    StepId.SCALE: {
        "dials.scale.log": ("scale", ("dials.scale", "dials.estimate_resolution")),
    },
    StepId.EXPORT_SCALED: {"dials.export_scaled.log": ("scale", ("dials.export",))},
}
# The xia2 program whose arguments are a step's args
_STEP_PROGRAMS = {
    StepId.FIND_SPOTS: "dials.find_spots",
    StepId.INDEX: "dials.index",
    StepId.REFINE: "dials.refine",
    StepId.INTEGRATE: "dials.integrate",
    StepId.SCALE: "dials.scale",
    StepId.EXPORT_SCALED: "dials.export",
}


class Xia2Error(ValueError):
    pass


@dataclass
class Xia2Sweep:
    """A sweep's final files (absolute paths) and xia2 stage directories."""

    crystal: str
    name: str
    imported_expt: str
    strong_expt: str
    strong_refl: str
    indexed_expt: str
    indexed_refl: str
    refined_expt: str
    refined_refl: str
    integrated_expt: str
    integrated_refl: str
    stage_dirs: dict[str, str] = field(default_factory=dict)


def is_xia2_run(folder: str) -> bool:
    return isfile(join(folder, XIA2_STATE))


def _job_commands(run_dir: str) -> dict[str, list[str]]:
    """{job log path: command} from xia2-debug.txt."""
    path = join(run_dir, XIA2_DEBUG)
    if not isfile(path):
        return {}
    commands = {}
    log = None
    old_root = _old_root(run_dir)
    with open(path) as f:
        for line in f:
            match = re.match(r"Logfile: \S+ -> (.+)$", line.strip())
            if match:
                log = normpath(match.group(1).strip())
                # A moved run's logs are looked up where they are now
                if log.startswith(old_root + "/"):
                    log = run_dir + log[len(old_root) :]
            elif log is not None and line.startswith("# dials."):
                commands[log] = shlex.split(line[2:])
                log = None
    return commands


def _job_logs(stage_dir: str) -> list[tuple[int, str, str]]:
    """(job number, program, path) of a stage dir's numbered logs, in run order."""
    logs = []
    for name in listdir(stage_dir):
        match = _JOB_LOG.match(name)
        if match:
            logs.append((int(match.group(1)), match.group(2), join(stage_dir, name)))
    return sorted(logs)


def _args(command: list[str]) -> dict[str, str]:
    """A command's key=value arguments, other than its input and output files."""
    args = {}
    for token in command[1:]:
        key, sep, value = token.partition("=")
        if (
            sep
            and not key.startswith(("input.", "output."))
            and key not in ("experiments", "reflections")
            and not key.endswith("hklout")
        ):
            args[key] = value
    return args


def _sweeps(run_dir: str) -> list[Xia2Sweep]:
    with open(join(run_dir, XIA2_STATE)) as f:
        state = json.load(f)
    old_root = state.get("path", run_dir)

    def resolve(path: str) -> str:
        # Paths are absolute in xia2.json; the run may have been moved
        if not isfile(path) and path.startswith(old_root):
            path = run_dir + path[len(old_root) :]
        if not isfile(path):
            raise Xia2Error(f"xia2 output {path} not found")
        return path

    sweeps = []
    for crystal_name, crystal in state["_crystals"].items():
        # The crystal's sweeps are scaled together, so only one is a sweep's scaling
        scale_dir = join(run_dir, crystal_name, "scale")
        num_sweeps = sum(len(s["_sweeps"]) for s in crystal["_samples"].values())
        for sample in crystal["_samples"].values():
            for sweep in sample["_sweeps"]:
                for key, expected in _DIALS_CLASSES.items():
                    found = (sweep.get(key) or {}).get("__name__")
                    if found != expected:
                        raise Xia2Error(
                            f"Only xia2 runs using the DIALS pipeline can be "
                            f"loaded ({sweep['_name']} used {found})"
                        )
                indexer = sweep["_indexer"]["_indxr_payload"]
                refiner = sweep["_refiner"]
                integrater = sweep["_integrater"]
                strong_refl = resolve(indexer["spot_lists"][0])
                index_dir = dirname(strong_refl)
                imported_expt = join(index_dir, f"{sweep['_name']}_import.expt")
                strong_expt = strong_refl[: -len(".refl")] + ".expt"
                sweeps.append(
                    Xia2Sweep(
                        crystal=crystal_name,
                        name=sweep["_name"],
                        imported_expt=resolve(imported_expt),
                        strong_expt=strong_expt
                        if isfile(strong_expt)
                        else imported_expt,
                        strong_refl=strong_refl,
                        indexed_expt=resolve(indexer["experiments_filename"]),
                        indexed_refl=resolve(indexer["indexed_filename"]),
                        refined_expt=resolve(refiner["_refinr_experiments_filename"]),
                        refined_refl=resolve(refiner["_refinr_indexed_filename"]),
                        integrated_expt=resolve(
                            integrater["_intgr_experiments_filename"]
                        ),
                        integrated_refl=resolve(
                            integrater["_intgr_integrated_filename"]
                        ),
                    )
                )
                sweeps[-1].stage_dirs = {
                    "index": index_dir,
                    "refine": dirname(sweeps[-1].refined_expt),
                    "integrate": dirname(sweeps[-1].integrated_expt),
                }
                if num_sweeps == 1 and isdir(scale_dir):
                    sweeps[-1].stage_dirs["scale"] = scale_dir
    if not sweeps:
        raise Xia2Error("The xia2 run has no sweeps")
    return sweeps


def _write_logs(
    run_dir: str, sweep: Xia2Sweep, processing_dir: str
) -> dict[StepId, list[str]]:
    """Writes each step's DiffraView log files; returns its main job's command."""
    commands = _job_commands(run_dir)
    step_commands = {}
    for step_id, log_files in _STEP_LOGS.items():
        for log_name, (stage, programs) in log_files.items():
            if stage not in sweep.stage_dirs:
                continue
            parts = []
            for number, program, path in _job_logs(sweep.stage_dirs[stage]):
                if program not in programs:
                    continue
                with open(path) as f:
                    parts.append(f"xia2 job {number}: {basename(path)}\n\n{f.read()}")
                command = commands.get(normpath(path))
                if program == _STEP_PROGRAMS[step_id] and command is not None:
                    # The last run (e.g. scan-varying refinement)
                    step_commands[step_id] = command
            if parts:
                with open(join(processing_dir, log_name), "w") as f:
                    f.write("\n\n".join(parts))
    return step_commands


def _scaled_files(run_dir: str, sweep: Xia2Sweep) -> dict[str, str] | None:
    """
    {DiffraView name: path} of the sweep's last dials.scale job's files (and
    report if written), if it was scaled alone.
    """
    scale_dir = sweep.stage_dirs.get("scale")
    if scale_dir is None:
        return None
    jobs = [(n, path) for n, program, path in _job_logs(scale_dir) if program == "dials.scale"]
    if not jobs:
        return None
    number, log = jobs[-1]
    names = {
        "experiments": f"{number}_scaled.expt",
        "reflections": f"{number}_scaled.refl",
        "html": f"{number}_scaling.html",
    }
    for token in _job_commands(run_dir).get(normpath(log), []):
        key, sep, value = token.partition("=")
        if sep and key.startswith("output.") and key[len("output.") :] in names:
            names[key[len("output.") :]] = value
    files = {
        "scaled.expt": join(scale_dir, names["experiments"]),
        "scaled.refl": join(scale_dir, names["reflections"]),
    }
    if not all(isfile(f) for f in files.values()):
        return None
    report = join(scale_dir, names["html"])
    if isfile(report):
        files["dials.scale.html"] = report
    return files


def _scaled_export(run_dir: str, sweep: Xia2Sweep) -> tuple[list[str], str, int | None] | None:
    """
    (command, MTZ, reflections saved) of the first dials.export job of the
    sweep's scaled data to MTZ (xia2's scaled_unmerged.mtz), if it was scaled alone.
    """
    scale_dir = sweep.stage_dirs.get("scale")
    if scale_dir is None:
        return None
    commands = _job_commands(run_dir)
    for _n, program, log in _job_logs(scale_dir):
        command = commands.get(normpath(log))
        if program != "dials.export" or command is None:
            continue
        args = dict(token.partition("=")[::2] for token in command[1:] if "=" in token)
        if args.get("format", "mtz") != "mtz" or "scaled" not in args.get("reflections", ""):
            continue
        mtz = join(scale_dir, args.get("mtz.hklout", "scaled.mtz"))
        if not isfile(mtz):
            continue
        with open(log) as f:
            match = re.search(r"^Saving (\d+) ", f.read(), re.MULTILINE)
        return command, mtz, int(match.group(1)) if match else None
    return None


def _import_log(run_dir: str, sweep: Xia2Sweep) -> str:
    text = f"Loaded from xia2 run {run_dir} (crystal {sweep.crystal}, {sweep.name})\n"
    summary = join(run_dir, XIA2_SUMMARY)
    if isfile(summary):
        with open(summary) as f:
            text += "\nxia2 summary:\n\n" + f.read()
    return text


def _source(run_dir: str, sweep: Xia2Sweep) -> dict:
    return {"xia2": normpath(run_dir), "crystal": sweep.crystal, "sweep": sweep.name}


def _new_folder(root: str, sweep: Xia2Sweep) -> str:
    time_str = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    folder = join(root, f"dv_xia2_{sweep.name}_{time_str}")
    count = 1
    while isdir(folder):
        count += 1
        folder = join(root, f"dv_xia2_{sweep.name}_{time_str}_{count}")
    mkdir(folder)
    return folder


def _old_root(run_dir: str) -> str:
    """Where the run was made (xia2.json's path), if it has been moved since."""
    with open(join(run_dir, XIA2_STATE)) as f:
        return normpath(json.load(f).get("path") or run_dir)


def _relocated(value, old_root: str, run_dir: str):
    """value (JSON) with paths under old_root moved to run_dir, where that exists."""
    if isinstance(value, dict):
        return {k: _relocated(v, old_root, run_dir) for k, v in value.items()}
    if isinstance(value, list):
        return [_relocated(v, old_root, run_dir) for v in value]
    if isinstance(value, str) and value.startswith(old_root + "/"):
        moved = run_dir + value[len(old_root) :]
        if isdir(dirname(moved)):
            return moved
    return value


def _copy(path: str, dest: str, old_root: str, run_dir: str) -> None:
    """A moved run's .expt files point at the images' new place."""
    if old_root == run_dir or not path.endswith(".expt"):
        shutil.copyfile(path, dest)
        return
    with open(path) as f:
        data = json.load(f)
    with open(dest, "w") as f:
        json.dump(_relocated(data, old_root, run_dir), f, indent=2)


def load_xia2_run(run_dir: str, root: str) -> list[tuple[str, str]]:
    """
    (sweep name, DiffraView processing folder) for each sweep of a xia2 run,
    made in root. Each load makes new folders, so workflows can be compared.
    """
    run_dir = normpath(run_dir)
    folders = []
    for sweep in _sweeps(run_dir):
        folder = _new_folder(root, sweep)
        _convert_sweep(run_dir, sweep, folder, _source(run_dir, sweep))
        folders.append((sweep.name, folder))
    return folders


def _convert_sweep(run_dir: str, sweep: Xia2Sweep, folder: str, source: dict):
    copies = {
        "imported.expt": sweep.imported_expt,
        "strong.expt": sweep.strong_expt,
        "strong.refl": sweep.strong_refl,
        "reindexed.expt": sweep.indexed_expt,
        "reindexed.refl": sweep.indexed_refl,
        "refined.expt": sweep.refined_expt,
        "refined.refl": sweep.refined_refl,
        "integrated.expt": sweep.integrated_expt,
        "integrated.refl": sweep.integrated_refl,
    }
    scaled = _scaled_files(run_dir, sweep)
    export = _scaled_export(run_dir, sweep) if scaled is not None else None
    if scaled is not None:
        copies.update(scaled)
    if export is not None:
        copies[basename(export[1])] = export[1]
    else:
        sweep.stage_dirs.pop("scale", None)
    old_root = _old_root(run_dir)
    for name, path in copies.items():
        _copy(path, join(folder, name), old_root, run_dir)
    with open(join(folder, "dials.import.log"), "w") as f:
        f.write(_import_log(run_dir, sweep))
    commands = _write_logs(run_dir, sweep, folder)

    outputs = {
        StepId.IMPORT: StepOutputs("imported.expt"),
        StepId.FIND_SPOTS: StepOutputs("strong.expt", "strong.refl"),
        # xia2's chosen Bravais setting, as after DiffraView's own reindexing
        StepId.INDEX: StepOutputs("reindexed.expt", "reindexed.refl"),
        StepId.REFINE: StepOutputs("refined.expt", "refined.refl"),
        StepId.INTEGRATE: StepOutputs("integrated.expt", "integrated.refl"),
    }
    if scaled is not None:
        outputs[StepId.SCALE] = StepOutputs("scaled.expt", "scaled.refl")
    if export is not None:
        # Marked done by its input files, as DiffraView's own export
        outputs[StepId.EXPORT_SCALED] = StepOutputs("scaled.expt", "scaled.refl")
        commands[StepId.EXPORT_SCALED] = export[0]
    steps = {}
    for step_id, step_outputs in outputs.items():
        command = commands.get(step_id)
        steps[step_id] = Step(
            step_id,
            args=_args(command) if command else {},
            backend=SoftwareBackend.DIALS,
            outputs=step_outputs,
            command=command,
        )
    if export is not None:
        step = steps[StepId.EXPORT_SCALED]
        step.run = manifest.run_from_step(step)
        step.run.artefacts["hkl"] = lib_record.Artefact(
            ArtefactType(DataKind.HKL, Stage.SCALED), basename(export[1])
        )
        if export[2] is not None:
            step.run.metrics["num_exported"] = float(export[2])
    manifest.save(folder, steps, source=source)


def _crystal_scale(run_dir: str, crystal_name: str, scaler: dict) -> dict[str, str] | None:
    """The crystal's final scaled files: DataFiles', else its last dials.scale job's."""
    prefix = f"{scaler.get('_scalr_pname', '')}_{scaler.get('_scalr_xname', crystal_name)}"
    files = {
        "scaled.expt": join(run_dir, "DataFiles", f"{prefix}_scaled.expt"),
        "scaled.refl": join(run_dir, "DataFiles", f"{prefix}_scaled.refl"),
    }
    if all(isfile(f) for f in files.values()):
        return files
    scale_dir = join(run_dir, crystal_name, "scale")
    if not isdir(scale_dir):
        return None
    jobs = [n for n, program, _path in _job_logs(scale_dir) if program == "dials.scale"]
    if not jobs:
        return None
    files = {
        "scaled.expt": join(scale_dir, f"{jobs[-1]}_scaled.expt"),
        "scaled.refl": join(scale_dir, f"{jobs[-1]}_scaled.refl"),
    }
    return files if all(isfile(f) for f in files.values()) else None


def _exported_files(run_dir: str) -> dict[str, str]:
    """xia2's deliverables (DataFiles, the reports and exports at the top)."""
    files = {}
    data_dir = join(run_dir, "DataFiles")
    if isdir(data_dir):
        for name in sorted(listdir(data_dir)):
            if name.endswith((".mtz", ".sca", ".hkl", ".cif", ".mmcif.bz2")):
                files[name] = join(data_dir, name)
    for name in sorted(listdir(run_dir)):
        if name in ("xia2.html", "xia2.txt") or name.endswith((".hkl", ".mtz", ".ins")):
            files[name] = join(run_dir, name)
    return files


def _first_image(expt_path: str) -> str:
    from dxtbx.model.experiment_list import ExperimentListFactory

    experiments = ExperimentListFactory.from_json_file(expt_path, check_format=False)
    try:
        return experiments[0].imageset.paths()[0]
    except (IndexError, AttributeError):
        return expt_path


def xia2_log(folders: list[tuple[str, str]]) -> str:
    """The Pipeline tab's log (`pipeline` state `log`): each sweep's step logs, in order."""
    from ...execution.runs import format_log

    names = [(StepId.IMPORT, "dials.import.log")] + [
        (step_id, name) for step_id, files in _STEP_LOGS.items() for name in files
    ]
    blocks = []
    for sweep_name, folder in folders:
        parts = []
        for step_id, name in names:
            path = join(folder, name)
            if isfile(path):
                with open(path, errors="replace") as f:
                    parts.append(format_log(step_id.value, f.read()))
        if parts and len(folders) > 1:
            blocks.append(f"<b>=== {sweep_name} ===</b>")
        blocks.extend(parts)
    return "<br><br>".join(blocks)


def xia2_summary(run_dir: str, folders: list[tuple[str, str]]) -> dict:
    """
    The Pipeline Report (`pipeline` state `summary`) of a xia2 run: a row per
    sweep and a report per crystal, from xia2's files; `folders` are
    load_xia2_run's, whose folders the rows open. Each crystal's sweeps are
    scaled together, so one with several sweeps gets a combined row.
    """
    from ...pipeline.pipeline_runner import ChainResult
    from ...pipeline.pipeline_summary import summarize_chain, summarize_cohort
    from ...pipeline.processing_report import build_report
    from ...pipeline.step import StepResult

    run_dir = normpath(run_dir)
    with open(join(run_dir, XIA2_STATE)) as f:
        state = json.load(f)
    old_root = _old_root(run_dir)
    export = StepResult(step="exporter", output_files=_exported_files(run_dir))
    rows: list[dict] = []
    combined: list[dict] = []
    reports: list[dict] = []
    sweeps = _sweeps(run_dir)
    for crystal_name, crystal in state["_crystals"].items():
        scaler_state = crystal.get("_scaler") or {}
        scaled = _crystal_scale(run_dir, crystal_name, scaler_state)
        scaler = None
        if scaled is not None:
            scaler = StepResult(step="scaler", output_files=scaled)
            cell = scaler_state.get("_scalr_cell")
            if cell:
                # dials.two_theta_refine's, as xia2 reports it
                scaler.output_descriptors["refined_cell"] = cell
                scaler.output_descriptors["refined_cell_sd"] = scaler_state.get("_scalr_cell_esd")
            scaler.output_descriptors["processing_inputs"] = {
                "anomalous": bool(scaler_state.get("_scalr_anomalous")),
            }
        members = []
        crystal_rows = []
        for sweep, (_name, folder) in zip(sweeps, folders, strict=True):
            if sweep.crystal != crystal_name:
                continue
            chain = ChainResult(
                import_result=StepResult("import", {"imported.expt": sweep.imported_expt}),
                spotfinder_result=StepResult("spotfinder", {"strong.refl": sweep.strong_refl}),
                indexer_result=StepResult(
                    "indexer",
                    {"indexed.expt": sweep.indexed_expt, "indexed.refl": sweep.indexed_refl},
                ),
                refiner_result=StepResult(
                    "refiner",
                    {"refined.expt": sweep.refined_expt, "refined.refl": sweep.refined_refl},
                ),
                integrator_result=StepResult(
                    "integrator",
                    {
                        "integrated.expt": sweep.integrated_expt,
                        "integrated.refl": sweep.integrated_refl,
                    },
                ),
                scaler_result=scaler,
            )
            location = _relocated(_first_image(sweep.imported_expt), old_root, run_dir)
            members.append((sweep.name, chain, location))
            for row in summarize_chain(sweep.name, chain, location, folder, match_location=location):
                row["group"] = crystal_name
                crystal_rows.append(row)
        rows.extend(crystal_rows)
        if len(members) > 1:
            row = summarize_cohort(
                scaler, crystal_rows, dirname(members[0][2]), run_dir, crystal_name
            )
            if row is not None:
                row["groupName"] = crystal_name
                combined.append(row)
        reports.append(build_report(crystal_name, members, scaler, export))
    return {
        "rows": rows,
        "combined": combined[0] if len(combined) == 1 else None,
        "combinedGroups": combined,
        "csvPath": None,
        "reports": reports,
        "reportPath": join(run_dir, "xia2.txt") if isfile(join(run_dir, "xia2.txt")) else None,
        "host": "local",
    }
