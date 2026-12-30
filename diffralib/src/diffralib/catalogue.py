"""The node types a pipeline editor offers: one per registered spec."""

from __future__ import annotations

from collections.abc import Iterable

from .kinds import ExperimentType, StepKind
from .spec import SpecRegistry, StepSpec

IMPLEMENTATION_LABELS = {"dials": "DIALS", "xds": "XDS", "mantid": "Mantid", "ccp4": "CCP4"}

DIALS = "dials"


def implementation_label(implementation: str) -> str:
    return IMPLEMENTATION_LABELS.get(implementation, implementation)


def node_types(
    registry: SpecRegistry,
    experiment_type: ExperimentType | None = None,
    kinds: Iterable[StepKind] | None = None,
) -> list[StepSpec]:
    """
    The specs that can run for experiment_type, grouped by kind in the order
    of kinds (default: all kinds), DIALS first within a kind.
    """
    order = list(kinds) if kinds is not None else list(StepKind)
    result = []
    for kind in order:
        implementations = registry.implementations(kind, experiment_type)
        implementations.sort(key=lambda impl: (impl != DIALS, impl))
        result.extend(registry.get(kind, impl, experiment_type) for impl in implementations)
    return result
