"""Runs steps with the dials.* command line programs, in the work dir itself."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from ..backend import Backend, Command, Invocation, StepInputs, StepResult, relative_to
from ..kinds import ExperimentType, StepKind
from ..params import command_line
from ..record import Artefact
from ..registry import default_registry
from .specs import DIALS

# Text in stderr that means a run failed
_FAILURE_MESSAGES = (
    "error",
    "No suitable lattice could be found",
    "Sorry: ",
    "Unable to set joint_indexing automatically",
)
# dials.import reports bad arguments on stdout
_BAD_ARGUMENTS = "Unable to handle the following arguments"

# Mask for dials.integrate. dials.tof_integrate ignores it, so for that the
# mask is attached to its input experiments with dials.apply_mask instead
INTEGRATE_MASK_ARG = "integration.lookup.mask"
_MASKED_EXPT = "masked.expt"


@dataclass(frozen=True)
class _Files:
    log: str
    # Output slot -> file written
    outputs: Mapping[str, str] = field(default_factory=dict)
    # Also removed when the step is reset
    extra_logs: tuple[str, ...] = ()
    # Passed before the step's params
    fixed_args: tuple[str, ...] = ()


def _pair(prefix: str) -> dict[str, str]:
    return {"experiments": f"{prefix}.expt", "reflections": f"{prefix}.refl"}


_FILES: dict[tuple[StepKind, str], _Files] = {
    (StepKind.IMPORT, "dials.import"): _Files(
        "dials.import.log", {"experiments": "imported.expt"}
    ),
    (StepKind.FIND_SPOTS, "dials.find_spots"): _Files(
        "dials.find_spots.log", {"reflections": "strong.refl"}
    ),
    (StepKind.INDEX, "dials.index"): _Files(
        "dials.index.log",
        _pair("indexed"),
        extra_logs=("dials.refine_bravais_settings.log", "dials.reindex.log"),
    ),
    (StepKind.REFINE_BRAVAIS_SETTINGS, "dials.refine_bravais_settings"): _Files(
        "dials.refine_bravais_settings.log", {"solutions": "bravais_summary.json"}
    ),
    (StepKind.REFINE, "dials.refine"): _Files("dials.refine.log", _pair("refined")),
    (StepKind.INTEGRATE, "dials.integrate"): _Files(
        "dials.integrate.log", _pair("integrated")
    ),
    (StepKind.INTEGRATE, "dials.tof_integrate"): _Files(
        "tof_integrate.log", _pair("integrated")
    ),
    (StepKind.SYMMETRY, "dials.symmetry"): _Files(
        "dials.symmetry.log", {**_pair("symmetrized"), "solutions": "dials.symmetry.json"}
    ),
    (StepKind.APPLY_SYMMETRY, "dials.reindex"): _Files(
        "dials.reindex_symmetry.log",
        _pair("symmetry_reindexed"),
        fixed_args=(
            "output.experiments=symmetry_reindexed.expt",
            "output.reflections=symmetry_reindexed.refl",
            "output.log=dials.reindex_symmetry.log",
        ),
    ),
    # DiffraView runs cosym with dials.reindex or dials.symmetry, all logged here
    (StepKind.COSYM, "dials.cosym"): _Files("cosym.log", _pair("symmetrized")),
    (StepKind.LAMBDA_NORM, "dials.lambda_norm"): _Files(
        "dials.lambda_norm.log", _pair("lambda_norm")
    ),
    (StepKind.SCALE, "dials.scale"): _Files(
        "dials.scale.log", {**_pair("scaled"), "report": "dials.scale.html"}
    ),
    (StepKind.MERGE, "dials.merge"): _Files(
        "dials.merge.log", {"hkl": "merged.mtz", "report": "dials.merge.html"}
    ),
    (StepKind.EXPORT, "dials.export"): _Files("dials.export.log"),
    # The xia2 steps around the main ones; DiffraView runs them itself
    (StepKind.ESTIMATE_GAIN, "dials.estimate_gain"): _Files("dials.estimate_gain.log"),
    (StepKind.DETECT_BLANKS, "dials.detect_blanks"): _Files("dials.detect_blanks.log"),
    (StepKind.SEARCH_BEAM_POSITION, "dials.search_beam_position"): _Files(
        "dials.search_beam_position.log"
    ),
    (StepKind.CHECK_INDEXING_SYMMETRY, "dials.check_indexing_symmetry"): _Files(
        "dials.check_indexing_symmetry.log"
    ),
    (StepKind.CLUSTER, "dials.correlation_matrix"): _Files("dials.correlation_matrix.log"),
    (StepKind.ESTIMATE_RESOLUTION, "dials.estimate_resolution"): _Files(
        "dials.estimate_resolution.log"
    ),
    (StepKind.SPACE_GROUP, "dials.symmetry"): _Files("dials.space_group.log"),
    (StepKind.TWO_THETA_REFINE, "dials.two_theta_refine"): _Files("dials.two_theta_refine.log"),
}


class DIALSBackend(Backend):
    implementation = DIALS

    def __init__(self, registry=None):
        self.registry = registry or default_registry()

    def _spec(self, kind, experiment_type):
        return self.registry.find(kind, DIALS, experiment_type)

    def program(self, kind: StepKind, experiment_type: ExperimentType | None) -> str | None:
        spec = self._spec(kind, experiment_type)
        if spec is None or (kind, spec.program) not in _FILES:
            return None
        return spec.program

    def _files(self, kind, experiment_type) -> _Files | None:
        program = self.program(kind, experiment_type)
        return _FILES[(kind, program)] if program else None

    def supports(self, kind, experiment_type) -> bool:
        return self.program(kind, experiment_type) is not None

    def log_file(self, kind, experiment_type, node=None) -> str | None:
        files = self._files(kind, experiment_type)
        if files is None:
            return None
        # Another node of this kind keeps its own log
        return f"dials.{node}.log" if node and node != kind.value else files.log

    def log_files(self, kind, experiment_type, node=None) -> list[str]:
        files = self._files(kind, experiment_type)
        if files is None:
            return []
        return [self.log_file(kind, experiment_type, node), *files.extra_logs]

    def report_file(self, kind, experiment_type, node=None) -> str | None:
        files = self._files(kind, experiment_type)
        return files.outputs.get("report") if files else None

    def check_params(self, kind, params, experiment_type) -> None:
        from .params import check_args

        program = self.program(kind, experiment_type)
        if program is None:
            raise ValueError(f"DIALS cannot run {kind.value}")
        check_args(program, params)

    def param_definitions(
        self, kind, experiment_type, hidden=(), exclude: Sequence[str] = ()
    ) -> list[dict]:
        from .params import full_path, parameter_definitions

        program = self.program(kind, experiment_type)
        if program is None:
            return []
        excluded = {full_path(program, name) for name in exclude}
        return parameter_definitions(program, hidden, excluded)

    def build(
        self,
        kind: StepKind,
        inputs: StepInputs,
        params: dict,
        work_dir: str,
        experiment_type: ExperimentType | None,
        node: str | None = None,
    ) -> Invocation:
        program = self.program(kind, experiment_type)
        if program is None:
            raise ValueError(f"DIALS cannot run {kind.value}")
        files = _FILES[(kind, program)]
        input_files = list(inputs.images) or [
            relative_to(inputs.files[slot], work_dir)
            for slot in ("experiments", "reflections")
            if inputs.files.get(slot)
        ]
        params = dict(params)
        commands = []
        temporary = ()
        if program == "dials.tof_integrate" and INTEGRATE_MASK_ARG in params:
            commands.append(
                Command(
                    (
                        "dials.apply_mask",
                        input_files[0],
                        f"input.mask={params.pop(INTEGRATE_MASK_ARG)}",
                        f"output.experiments={_MASKED_EXPT}",
                    ),
                    writes=(_MASKED_EXPT,),
                )
            )
            input_files[0] = _MASKED_EXPT
            temporary = (_MASKED_EXPT,)
        fixed = list(files.fixed_args)
        log = self.log_file(kind, experiment_type, node)
        if log != files.log:
            fixed.append(f"output.log={log}")
        argv = (program, *input_files, *fixed, *command_line(params))
        commands.append(Command(argv))
        return Invocation(
            kind=kind,
            commands=tuple(commands),
            work_dir=work_dir,
            inputs=inputs,
            temporary=temporary,
            experiment_type=experiment_type,
            node=node,
        )

    def collect(self, invocation: Invocation, stdout: str, stderr: str) -> StepResult:
        argv = list(invocation.commands[-1].argv)
        failed = _BAD_ARGUMENTS + ":" in stdout or any(
            message in stderr for message in _FAILURE_MESSAGES
        )
        if failed:
            return StepResult(False, _error_text(invocation.kind, stdout, stderr), command=argv)

        spec = self._spec(invocation.kind, invocation.experiment_type)
        files = _FILES[(invocation.kind, spec.program)]
        artefacts = {}
        for slot, output in spec.outputs.items():
            if output.passthrough is not None:
                path = invocation.inputs.files.get(output.passthrough)
                path = relative_to(path, invocation.work_dir) if path else None
            else:
                path = files.outputs.get(slot)
                if path and not os.path.isfile(os.path.join(invocation.work_dir, path)):
                    path = None
            if path:
                artefacts[slot] = Artefact(output.type, path)
        return StepResult(True, stdout, artefacts, argv)


def _error_text(kind: StepKind, stdout: str, stderr: str) -> str:
    if kind == StepKind.IMPORT and stdout:
        if "not found" in stdout:
            return stdout[: stdout.find("not found")] + "not found"
        if _BAD_ARGUMENTS in stdout and "usage" in stdout:
            return stdout[: stdout.find("usage")]
    return stderr
