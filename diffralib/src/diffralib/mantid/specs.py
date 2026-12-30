"""What each Mantid step reads and writes, as DIALS artefacts (ISIS SXD time-of-flight data)."""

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

MANTID = Implementation.MANTID.value

TOF = frozenset({ExperimentType.TOF})


def _out(stage: Stage) -> dict[str, OutputSlot]:
    return {
        "experiments": OutputSlot(experiments(stage)),
        "reflections": OutputSlot(reflections(stage)),
    }


SPECS: tuple[StepSpec, ...] = (
    StepSpec(
        kind=StepKind.FIND_SPOTS,
        implementation=MANTID,
        inputs={"experiments": InputSlot((experiments(Stage.IMPORTED),))},
        outputs={
            "experiments": OutputSlot(experiments(Stage.IMPORTED), passthrough="experiments"),
            "reflections": OutputSlot(reflections(Stage.STRONG)),
        },
        experiment_types=TOF,
        program="Mantid FindSXPeaks",
        label="Find Spots (Mantid)",
    ),
    StepSpec(
        kind=StepKind.INDEX,
        implementation=MANTID,
        inputs={
            "experiments": InputSlot((experiments(Stage.IMPORTED),)),
            "reflections": InputSlot((reflections(Stage.STRONG),)),
        },
        outputs=_out(Stage.INDEXED),
        experiment_types=TOF,
        program="Mantid FindUBUsingFFT",
        label="Index (Mantid)",
    ),
    StepSpec(
        kind=StepKind.REFINE,
        implementation=MANTID,
        inputs={
            "experiments": InputSlot((experiments(Stage.INDEXED),)),
            "reflections": InputSlot((reflections(Stage.INDEXED),)),
        },
        outputs=_out(Stage.REFINED),
        experiment_types=TOF,
        program="Mantid OptimizeCrystalPlacement",
        label="Refine (Mantid)",
    ),
    StepSpec(
        kind=StepKind.INTEGRATE,
        implementation=MANTID,
        inputs={
            "experiments": InputSlot(
                (experiments(Stage.REFINED), experiments(Stage.INDEXED))
            ),
            "reflections": InputSlot(
                (reflections(Stage.REFINED), reflections(Stage.INDEXED))
            ),
        },
        outputs=_out(Stage.INTEGRATED),
        experiment_types=TOF,
        program="Mantid IntegratePeaksMD",
        label="Integrate (Mantid)",
    ),
    StepSpec(
        kind=StepKind.EXPORT,
        implementation=MANTID,
        inputs={
            "experiments": InputSlot(
                (
                    experiments(Stage.SCALED),
                    experiments(Stage.SYMMETRISED),
                    experiments(Stage.INTEGRATED),
                )
            ),
            "reflections": InputSlot(
                (
                    reflections(Stage.SCALED),
                    reflections(Stage.SYMMETRISED),
                    reflections(Stage.INTEGRATED),
                )
            ),
        },
        outputs={"hkl": OutputSlot(ArtefactType(DataKind.HKL))},
        experiment_types=TOF,
        program="Mantid SaveReflections",
        label="Export (Mantid)",
    ),
)


def register(registry: SpecRegistry) -> None:
    for spec in SPECS:
        registry.register(spec)
