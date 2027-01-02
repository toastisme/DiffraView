"""Experiment modes: behaviour that depends on the type of experiment."""

from __future__ import annotations

from ..app_types import ExperimentType
from .base import ExperimentMode


def mode_class(experiment_type: ExperimentType) -> type[ExperimentMode]:
    """The mode of experiment_type's datasets."""
    match experiment_type:
        case ExperimentType.TOF:
            from .tof import TOFMode

            return TOFMode
        case ExperimentType.ROTATION:
            from .rotation import RotationMode

            return RotationMode
        case ExperimentType.LAUE:
            from .laue import LaueMode

            return LaueMode
    raise NotImplementedError(f"{experiment_type.value} experiments")


def create_mode(experiment_type: ExperimentType, af) -> ExperimentMode:
    return mode_class(experiment_type)(af)
