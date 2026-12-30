"""
A backend whose steps each run one driver module in this Python
(`python -m <module> <kind> ...`), which converts DIALS files to the
program's inputs, runs it and writes DIALS files back (XDS, Mantid). Each
step works in `<prefix>_<step>/` and writes `<prefix>_*.expt/.refl`.
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Sequence

from .backend import Backend, Command, Invocation, StepInputs, StepResult, relative_to
from .kinds import ExperimentType, StepKind
from .record import Artefact
from .registry import default_registry

# Files the driver writes per step: (folder suffix, {slot: file suffix}); a
# "{dir}/" name is the program's own file in the step's folder
_FILES = {
    StepKind.FIND_SPOTS: ("find_spots", {"reflections": "strong.refl"}),
    StepKind.INDEX: ("index", {"experiments": "indexed.expt", "reflections": "indexed.refl"}),
    StepKind.REFINE: ("refine", {"experiments": "refined.expt", "reflections": "refined.refl"}),
    StepKind.INTEGRATE: (
        "integrate",
        {
            "experiments": "integrated.expt",
            "reflections": "integrated.refl",
            "hkl": "{dir}/XDS_ASCII.HKL",
        },
    ),
    StepKind.SCALE: (
        "scale",
        {
            "experiments": "scaled.expt",
            "reflections": "scaled.refl",
            "hkl": "{dir}/XSCALE.HKL",
        },
    ),
    StepKind.EXPORT: ("export", {"hkl": "{dir}/merged.mtz"}),
}
_IN_DIR = "{dir}/"


class DriverBackend(Backend):
    implementation = ""
    label = ""
    module = ""
    kinds: frozenset = frozenset()
    experiment_types: frozenset = frozenset()

    def __init__(self, registry=None):
        self.registry = registry or default_registry()

    def available(self) -> bool:
        raise NotImplementedError

    def supports(self, kind: StepKind, experiment_type: ExperimentType | None) -> bool:
        return kind in self.kinds and experiment_type in self.experiment_types and self.available()

    def _names(self, kind: StepKind, node: str | None):
        prefix = self.implementation
        folder, outputs = _FILES[kind]
        # A second node of a kind gets its own folder and files
        stem = f"{prefix}_{node}" if node and node != kind.value else None
        folder = stem or f"{prefix}_{folder}"
        names = {}
        for slot, name in outputs.items():
            if name.startswith(_IN_DIR):
                names[slot] = f"{folder}/{name[len(_IN_DIR) :]}"
            elif stem:
                names[slot] = f"{stem}.{name.rsplit('.', 1)[1]}"
            else:
                names[slot] = f"{prefix}_{name}"
        return folder, names

    @staticmethod
    def _passed(kind: StepKind, slot: str) -> bool:
        return not _FILES[kind][1].get(slot, _IN_DIR).startswith(_IN_DIR)

    def log_file(self, kind, experiment_type, node=None) -> str | None:
        return f"{self.implementation}.{node or kind.value}.log" if kind in self.kinds else None

    def log_files(self, kind, experiment_type, node=None) -> list[str]:
        log = self.log_file(kind, experiment_type, node)
        return [log] if log else []

    def build(
        self,
        kind: StepKind,
        inputs: StepInputs,
        params: dict,
        work_dir: str,
        experiment_type: ExperimentType | None,
        node: str | None = None,
    ) -> Invocation:
        if not self.supports(kind, experiment_type):
            raise ValueError(f"{self.label} cannot run {kind.value}")
        folder, outputs = self._names(kind, node)
        argv = [sys.executable, "-m", self.module, kind.value, "--dir", folder]
        argv += ["--experiments", relative_to(inputs.files["experiments"], work_dir)]
        if kind != StepKind.FIND_SPOTS and inputs.files.get("reflections"):
            argv += ["--reflections", relative_to(inputs.files["reflections"], work_dir)]
        if inputs.files.get("hkl"):
            argv += ["--hkl", relative_to(inputs.files["hkl"], work_dir)]
        for slot in ("experiments", "reflections"):
            if slot in outputs and self._passed(kind, slot):
                argv += [f"--out-{slot}", outputs[slot]]
        if params:
            argv += ["--params", json.dumps(params, sort_keys=True)]
        argv += ["--log", self.log_file(kind, experiment_type, node)]
        return Invocation(
            kind=kind,
            commands=(Command(tuple(argv)),),
            work_dir=work_dir,
            inputs=inputs,
            experiment_type=experiment_type,
            node=node,
        )

    def collect(self, invocation: Invocation, stdout: str, stderr: str) -> StepResult:
        argv = list(invocation.commands[-1].argv)
        spec = self.registry.get(invocation.kind, self.implementation, invocation.experiment_type)
        _folder, outputs = self._names(invocation.kind, invocation.node)
        artefacts = {}
        for slot, output in spec.outputs.items():
            if output.passthrough is not None:
                path = invocation.inputs.files.get(output.passthrough)
                path = relative_to(path, invocation.work_dir) if path else None
            else:
                path = outputs.get(slot)
                if path and not os.path.isfile(os.path.join(invocation.work_dir, path)):
                    path = None
            if path:
                artefacts[slot] = Artefact(output.type, path)
        missing = [s for s, o in spec.outputs.items() if not o.optional and s not in artefacts]
        if missing or " failed: " in stderr:
            return StepResult(False, stderr or stdout, command=argv)
        return StepResult(True, stdout, artefacts, argv)

    def param_definitions(
        self, kind, experiment_type, hidden: tuple[str, ...] = (), exclude: Sequence[str] = ()
    ) -> list[dict]:
        return [
            d
            for d in self._definitions(kind, exclude)
            if not any(d["path"].startswith(h) for h in hidden)
        ]

    def _definitions(self, kind, exclude) -> list[dict]:
        return []


def output_metrics(kind: StepKind, stdout: str) -> dict[str, float]:
    """Counts from a driver's summary (num_spots, num_indexed, num_integrated), and
    scale/export's merging statistics."""
    patterns = {
        StepKind.FIND_SPOTS: {"num_spots": r"Found (\d+) spots"},
        StepKind.INDEX: {"num_indexed": r"Indexed (\d+) of", "num_spots": r"Indexed \d+ of (\d+)"},
        StepKind.INTEGRATE: {"num_integrated": r"Integrated (\d+) reflections"},
    }
    metrics = {}
    match = re.search(r"^Merging statistics: (\{.*\})$", stdout, re.MULTILINE)
    if match:
        try:
            stats = json.loads(match.group(1))
            metrics.update({k: float(v) for k, v in stats.items() if isinstance(v, (int, float))})
        except ValueError:
            pass
    for name, pattern in patterns.get(kind, {}).items():
        match = re.search(pattern, stdout)
        if match:
            metrics[name] = float(match.group(1))
    return metrics
