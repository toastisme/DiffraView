"""What each CCP4 step reads and writes (rotation data only)."""

from __future__ import annotations

from ..kinds import (
    ArtefactType,
    DataKind,
    ExperimentType,
    Implementation,
    Stage,
    StepKind,
    experiments,
    reflections,
)
from ..spec import InputSlot, OutputSlot, SpecRegistry, StepSpec

CCP4 = Implementation.CCP4.value

SPECS: tuple[StepSpec, ...] = (
    StepSpec(
        kind=StepKind.EXPORT,
        implementation=CCP4,
        inputs={
            "experiments": InputSlot((experiments(Stage.SCALED),)),
            "reflections": InputSlot((reflections(Stage.SCALED),)),
            # XSCALE's output, read in place of the DIALS files when given
            "hkl": InputSlot((ArtefactType(DataKind.HKL, Stage.SCALED),), optional=True),
        },
        outputs={"hkl": OutputSlot(ArtefactType(DataKind.HKL, Stage.MERGED))},
        experiment_types=frozenset({ExperimentType.ROTATION}),
        program="aimless, ctruncate, freerflag",
        label="Export (CCP4)",
    ),
)


def register(registry: SpecRegistry) -> None:
    for spec in SPECS:
        registry.register(spec)
