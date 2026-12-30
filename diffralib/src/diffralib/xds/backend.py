"""
XDS steps (spot finding, indexing, integration of rotation data) on DIALS
files. Each runs diffralib.xds.driver, which writes XDS' inputs, runs it and
converts its results (README "XDS").
"""

from __future__ import annotations

from ..driver_backend import DriverBackend, output_metrics
from ..kinds import ExperimentType
from . import inp
from .driver import JOBS, xds_program

__all__ = ["XDSBackend", "output_metrics"]


class XDSBackend(DriverBackend):
    implementation = "xds"
    label = "XDS"
    module = "diffralib.xds.driver"
    kinds = frozenset(JOBS)
    experiment_types = frozenset({ExperimentType.ROTATION})

    def available(self) -> bool:
        return xds_program() is not None

    def check_params(self, kind, params, experiment_type) -> None:
        inp.check_params(kind, params)

    def _definitions(self, kind, exclude) -> list[dict]:
        return inp.param_definitions(kind, exclude)
