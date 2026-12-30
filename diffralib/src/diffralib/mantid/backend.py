"""
Mantid steps (spot finding, indexing, integration of ISIS SXD time-of-flight
data) on DIALS files. Each runs diffralib.mantid.driver, which runs Mantid in
its own Python and converts its peaks (README "Mantid").
"""

from __future__ import annotations

import json
import os

from ..backend import StepResult
from ..driver_backend import DriverBackend, output_metrics
from ..kinds import ExperimentType, StepKind
from ..record import Artefact
from . import params as mantid_params
from .driver import KINDS, mantid_python

__all__ = ["MantidBackend", "output_metrics"]


class MantidBackend(DriverBackend):
    implementation = "mantid"
    label = "Mantid"
    module = "diffralib.mantid.driver"
    kinds = frozenset(KINDS)
    experiment_types = frozenset({ExperimentType.TOF})

    def available(self) -> bool:
        return mantid_python() is not None

    def check_params(self, kind, params, experiment_type) -> None:
        mantid_params.check_params(kind, params)

    def _definitions(self, kind, exclude) -> list[dict]:
        return mantid_params.param_definitions(kind, exclude)

    def collect(self, invocation, stdout, stderr):
        if invocation.kind == StepKind.EXPORT:
            # The file is named by its format, read back from the command's params
            argv = list(invocation.commands[-1].argv)
            given = json.loads(argv[argv.index("--params") + 1]) if "--params" in argv else {}
            values = mantid_params.with_defaults(StepKind.EXPORT, given)
            folder, _names = super()._names(StepKind.EXPORT, invocation.node)
            path = f"{folder}/{mantid_params.EXPORT_FILES[values['Format']]}"
            if " failed: " in stderr or not os.path.isfile(os.path.join(invocation.work_dir, path)):
                return StepResult(False, stderr or stdout, command=argv)
            spec = self.registry.get(StepKind.EXPORT, self.implementation, invocation.experiment_type)
            return StepResult(True, stdout, {"hkl": Artefact(spec.outputs["hkl"].type, path)}, argv)
        return super().collect(invocation, stdout, stderr)
