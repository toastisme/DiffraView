"""Runs a DiffraLib backend's steps (diffralib.backend) for DiffraView."""

from __future__ import annotations

import functools
import json
import os
import sys
from collections.abc import Callable

from diffralib.dials.pipelines import default_pipeline
from diffralib.kinds import ExperimentType as LibExperimentType
from diffralib.kinds import StepKind
from diffralib.params import command_line

from diffralib import backend as lib

from ..app_types import ExperimentType, SoftwareBackend
from .runner import run_command
from .steps import EXTRA_STEP_IDS, StepId, StepInputs, StepOutputs, StepResult

# Steps only the pipeline engine runs with a program other than DIALS (they
# read that program's own files)
_ENGINE_ONLY = frozenset({StepKind.SCALE, StepKind.EXPORT})
# Steps that write no .expt/.refl, marked as done by their input files
_DONE_WITH_INPUTS = (StepId.EXPORT_SCALED, StepId.MERGE, StepId.EXPORT)
# Params of the xia2 steps that are DiffraView's, not their program's
_OWN_PARAMS = {StepId.DETECT_BLANKS: ("remove_blanks",)}


def extra_result_path(processing_dir: str, step_id: StepId) -> str:
    return os.path.join(processing_dir, f"{step_id.value}_result.json")


def extra_result(processing_dir: str, step_id: StepId) -> dict:
    """What a xia2 step run in the Details view found (extra_steps.main)."""
    result = {"success": False, "output_files": {}, "metrics": {}, "descriptors": {}}
    try:
        with open(extra_result_path(processing_dir, step_id)) as f:
            result.update(json.load(f))
    except (OSError, ValueError):
        pass
    return result


def _lib_type(experiment_type: ExperimentType | None) -> LibExperimentType | None:
    return LibExperimentType(experiment_type.value) if experiment_type else None


@functools.cache
def _pipeline(experiment_type: ExperimentType | None):
    """Steps for experiment_type (rotation's before import)."""
    return default_pipeline(_lib_type(experiment_type) or LibExperimentType.ROTATION)


class Backend:
    """
    One processing program. Every backend reads and writes DIALS .expt/.refl
    files, so steps run by different backends can follow each other.
    """

    def __init__(
        self,
        name: SoftwareBackend,
        backend: lib.Backend,
        tab_keys: Callable[[StepId, ExperimentType | None], list[str]] | None = None,
    ):
        self.name = name
        self.lib = backend
        # Parameters set by a tab's own controls, left out of its option search
        self._tab_keys = tab_keys

    def _kind(self, step_id: StepId, experiment_type):
        pipeline = _pipeline(experiment_type)
        return pipeline.node(step_id.value).kind if pipeline.has_node(step_id.value) else None

    def supports(self, step_id: StepId, experiment_type: ExperimentType | None) -> bool:
        kind = self._kind(step_id, experiment_type)
        if kind in _ENGINE_ONLY and self.name != SoftwareBackend.DIALS:
            return False
        return kind is not None and self.lib.supports(kind, _lib_type(experiment_type))

    def log_file(self, step_id, experiment_type) -> str | None:
        """Log streamed to the GUI while step_id runs (relative to processing dir)."""
        kind = self._kind(step_id, experiment_type)
        return kind and self.lib.log_file(kind, _lib_type(experiment_type), step_id.value)

    def log_files(self, step_id, experiment_type) -> list[str]:
        """Logs shown for, and removed when resetting, step_id."""
        kind = self._kind(step_id, experiment_type)
        if kind is None:
            return []
        return self.lib.log_files(kind, _lib_type(experiment_type), step_id.value)

    def report_file(self, step_id, experiment_type) -> str | None:
        kind = self._kind(step_id, experiment_type)
        return kind and self.lib.report_file(kind, _lib_type(experiment_type), step_id.value)

    def check_args(self, step_id, args: dict, experiment_type) -> None:
        """Raises ValueError if args from the client are not safe to run step_id with."""
        kind = self._kind(step_id, experiment_type)
        if kind is None:
            raise ValueError(f"{self.name.value} cannot run {step_id.value}")
        own = _OWN_PARAMS.get(step_id, ())
        args = {k: v for k, v in args.items() if k not in own}
        self.lib.check_params(kind, args, _lib_type(experiment_type))

    def param_definitions(self, step_id, experiment_type, hidden) -> list[dict]:
        """Parameters of step_id the client can search for (README "Advanced options")."""
        kind = self._kind(step_id, experiment_type)
        if kind is None:
            return []
        exclude = self._tab_keys(step_id, experiment_type) if self._tab_keys else []
        return self.lib.param_definitions(kind, _lib_type(experiment_type), hidden, exclude)

    async def run_step(
        self,
        step_id: StepId,
        inputs: StepInputs,
        args: dict,
        processing_dir: str,
        experiment_type: ExperimentType | None,
        space_group: str = "",
        options: dict | None = None,
    ) -> StepResult:
        """options: a xia2 step's {inputs, small_molecule, rescale} (_run_extra)."""
        kind = self._kind(step_id, experiment_type)
        if kind == StepKind.COSYM and self.name == SoftwareBackend.DIALS:
            return await _run_symmetry(inputs, args, processing_dir, space_group)
        if step_id in EXTRA_STEP_IDS and self.name == SoftwareBackend.DIALS:
            log = self.log_file(step_id, experiment_type)
            return await _run_extra(step_id, inputs, args, processing_dir, log, options or {})
        files = {"experiments": inputs.expt, "reflections": inputs.refl}
        invocation = self.lib.build(
            kind,
            lib.StepInputs({k: v for k, v in files.items() if v}, tuple(inputs.images or ())),
            args,
            processing_dir,
            _lib_type(experiment_type),
            step_id.value,
        )
        try:
            for command in invocation.commands[:-1]:
                stdout, stderr = await run_command(list(command.argv), cwd=processing_dir)
                if lib.missing_output(command, processing_dir):
                    return StepResult(
                        success=False, output=stderr or stdout, command=list(command.argv)
                    )
            stdout, stderr = await run_command(
                list(invocation.commands[-1].argv), cwd=processing_dir
            )
        finally:
            lib.remove_temporary(invocation)
        result = self.lib.collect(invocation, stdout, stderr)
        if not result.success:
            return StepResult(success=False, output=result.output, command=result.command)

        expt = result.artefacts.get("experiments")
        refl = result.artefacts.get("reflections")
        outputs = StepOutputs(expt.path if expt else None, refl.path if refl else None)
        if outputs.expt is None and outputs.refl is None and step_id in _DONE_WITH_INPUTS:
            outputs = StepOutputs(
                lib.relative_to(inputs.expt, processing_dir),
                lib.relative_to(inputs.refl, processing_dir) if inputs.refl else None,
            )
        if outputs.expt is None and outputs.refl is None:
            outputs = None
        return StepResult(
            success=True, output=result.output, outputs=outputs, command=result.command
        )


async def _run_symmetry(
    inputs: StepInputs, args: dict, processing_dir: str, space_group: str
) -> StepResult:
    """TOF/Laue symmetry as the pipeline engine runs it (tof_steps.symmetry_commands)."""
    from ..pipeline import tof_steps

    commands, output = tof_steps.symmetry_commands(
        lib.relative_to(inputs.expt, processing_dir),
        lib.relative_to(inputs.refl, processing_dir),
        args,
        space_group,
        processing_dir,
    )
    for i in range(len(commands) + tof_steps.needs_absences(commands)):
        argv = commands[i] if i < len(commands) else tof_steps.absences_command(processing_dir)
        stdout, stderr = await run_command(argv, cwd=processing_dir)
        output.append(stdout)
        if tof_steps.symmetry_failed(0, stderr):
            return StepResult(False, "\n".join([*output, stderr]), command=argv)
    log = "\n".join(output)
    tof_steps.write_symmetry_log(processing_dir, log)
    expt, refl = tof_steps.SYMMETRIZED
    if not all(os.path.isfile(os.path.join(processing_dir, f)) for f in (expt, refl)):
        return StepResult(False, log, command=argv)
    return StepResult(True, log, StepOutputs(expt, refl), argv)


async def _run_extra(
    step_id: StepId,
    inputs: StepInputs,
    args: dict,
    processing_dir: str,
    log_file: str,
    options: dict,
) -> StepResult:
    """A xia2 step as the pipeline engine runs it (pipeline/extra_steps.py),
    in a process of its own. options["rescale"]: dials.scale's argv without
    outputs, for Resolution Cutoff's second scale."""
    from ..pipeline.extra_steps import FILES

    result_path = extra_result_path(processing_dir, step_id)
    spec_path = os.path.join(processing_dir, f"{step_id.value}_spec.json")
    spec = {
        "step": step_id.value,
        "expt": inputs.expt,
        "refl": inputs.refl,
        "args": command_line(args),
        "work_dir": processing_dir,
        "tag": step_id.value,
        "inputs": options.get("inputs"),
        "small_molecule": bool(options.get("small_molecule")),
        "rescale": {"argv": options["rescale"]} if options.get("rescale") else None,
        "log": os.path.join(processing_dir, log_file),
        "result": result_path,
    }
    with open(spec_path, "w") as f:
        json.dump(spec, f)
    if os.path.exists(result_path):
        os.remove(result_path)
    argv = [sys.executable, "-m", "diffraview.pipeline.extra_steps", spec_path]
    stdout, stderr = await run_command(argv, cwd=processing_dir)
    found = extra_result(processing_dir, step_id)
    log = stdout if found["success"] else (stdout + stderr)
    command = [f"dials.{step_id.value}", *command_line(args)]
    if not found["success"]:
        return StepResult(False, log or "The step did not run.", command=command)
    expt_label, refl_label = FILES[step_id.value]
    files = found["output_files"]
    outputs = StepOutputs(
        lib.relative_to(files[expt_label], processing_dir),
        lib.relative_to(files[refl_label], processing_dir) if refl_label in files else None,
    )
    return StepResult(True, log, outputs, command)
