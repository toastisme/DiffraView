"""What each XDS step reads and writes, as DIALS artefacts (rotation data only)."""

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

XDS = Implementation.XDS.value

ROTATION = frozenset({ExperimentType.ROTATION})


def _pair(*stages: Stage) -> dict[str, InputSlot]:
    return {
        "experiments": InputSlot(tuple(experiments(s) for s in stages)),
        "reflections": InputSlot(tuple(reflections(s) for s in stages)),
    }


def _hkl(stage: Stage) -> ArtefactType:
    return ArtefactType(DataKind.HKL, stage)


def _out(stage: Stage) -> dict[str, OutputSlot]:
    return {
        "experiments": OutputSlot(experiments(stage)),
        "reflections": OutputSlot(reflections(stage)),
    }


SPECS: tuple[StepSpec, ...] = (
    StepSpec(
        kind=StepKind.FIND_SPOTS,
        implementation=XDS,
        inputs={"experiments": InputSlot((experiments(Stage.IMPORTED),))},
        outputs={
            "experiments": OutputSlot(experiments(Stage.IMPORTED), passthrough="experiments"),
            "reflections": OutputSlot(reflections(Stage.STRONG)),
        },
        experiment_types=ROTATION,
        program="xds COLSPOT",
        label="Find Spots (XDS)",
    ),
    StepSpec(
        kind=StepKind.INDEX,
        implementation=XDS,
        inputs={
            "experiments": InputSlot((experiments(Stage.IMPORTED),)),
            "reflections": InputSlot((reflections(Stage.STRONG),)),
        },
        outputs=_out(Stage.INDEXED),
        experiment_types=ROTATION,
        program="xds IDXREF",
        label="Index (XDS)",
    ),
    StepSpec(
        kind=StepKind.INTEGRATE,
        implementation=XDS,
        inputs=_pair(Stage.REFINED, Stage.INDEXED),
        # XDS_ASCII.HKL from CORRECT, which the XDS scale step reads
        outputs={
            **_out(Stage.INTEGRATED),
            "hkl": OutputSlot(_hkl(Stage.INTEGRATED), optional=True),
        },
        experiment_types=ROTATION,
        program="xds INTEGRATE, CORRECT",
        label="Integrate (XDS)",
    ),
    StepSpec(
        kind=StepKind.SCALE,
        implementation=XDS,
        inputs={**_pair(Stage.INTEGRATED), "hkl": InputSlot((_hkl(Stage.INTEGRATED),))},
        outputs={**_out(Stage.SCALED), "hkl": OutputSlot(_hkl(Stage.SCALED), optional=True)},
        experiment_types=ROTATION,
        program="xds CORRECT, XSCALE",
        label="Scale (XDS)",
    ),
)


def register(registry: SpecRegistry) -> None:
    for spec in SPECS:
        registry.register(spec)
