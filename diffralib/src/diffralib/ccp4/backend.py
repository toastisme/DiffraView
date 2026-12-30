"""
CCP4 export (aimless, ctruncate, freerflag) of scaled data, as xia2 ends its
XDS pipelines. Runs diffralib.ccp4.driver (README "CCP4").
"""

from __future__ import annotations

from ..driver_backend import DriverBackend
from ..kinds import ExperimentType, StepKind
from . import params, tools


class CCP4Backend(DriverBackend):
    implementation = "ccp4"
    label = "CCP4"
    module = "diffralib.ccp4.driver"
    kinds = frozenset({StepKind.EXPORT})
    experiment_types = frozenset({ExperimentType.ROTATION})

    def available(self) -> bool:
        return tools.available()

    def check_params(self, kind, params_, experiment_type) -> None:
        params.check_params(kind, params_)

    def _definitions(self, kind, exclude) -> list[dict]:
        return params.param_definitions(kind, exclude)
