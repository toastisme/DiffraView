"""What each DIALS program reads and writes."""

from __future__ import annotations

from ..spec import Cardinality, InputSlot, OutputSlot, SpecRegistry, StepSpec
from ..kinds import (
    IMAGES,
    MASK,
    REPORT,
    SOLUTIONS,
    ArtefactType,
    DataKind,
    ExperimentType,
    Implementation,
    Stage,
    StepKind,
    experiments,
    reflections,
)

DIALS = Implementation.DIALS.value

ROTATION = frozenset({ExperimentType.ROTATION})
TOF_LAUE = frozenset({ExperimentType.TOF, ExperimentType.LAUE})
NOT_TOF_LAUE = frozenset(ExperimentType) - TOF_LAUE
ALL = frozenset(ExperimentType)

HKL = ArtefactType(DataKind.HKL)


def _pair(*stages: Stage, optional: bool = False) -> dict[str, InputSlot]:
    return {
        "experiments": InputSlot(tuple(experiments(s) for s in stages), optional),
        "reflections": InputSlot(tuple(reflections(s) for s in stages), optional),
    }


def _out(stage: Stage) -> dict[str, OutputSlot]:
    return {
        "experiments": OutputSlot(experiments(stage)),
        "reflections": OutputSlot(reflections(stage)),
    }


def _spec(kind, program, inputs, outputs, types=ALL, label="", **kwargs) -> StepSpec:
    return StepSpec(
        kind=kind,
        implementation=DIALS,
        inputs=inputs,
        outputs=outputs,
        experiment_types=types,
        program=program,
        label=label,
        **kwargs,
    )


_MASK = {"mask": InputSlot((MASK,), optional=True)}

SPECS: tuple[StepSpec, ...] = (
    _spec(
        StepKind.IMPORT,
        "dials.import",
        {"images": InputSlot((IMAGES,))},
        {"experiments": OutputSlot(experiments(Stage.IMPORTED))},
        label="Import",
    ),
    _spec(
        StepKind.FIND_SPOTS,
        "dials.find_spots",
        {"experiments": InputSlot((experiments(Stage.IMPORTED),)), **_MASK},
        {
            "experiments": OutputSlot(experiments(Stage.IMPORTED), passthrough="experiments"),
            "reflections": OutputSlot(reflections(Stage.STRONG)),
        },
        label="Find Spots",
    ),
    _spec(
        StepKind.INDEX,
        "dials.index",
        {
            "experiments": InputSlot((experiments(Stage.IMPORTED),)),
            "reflections": InputSlot((reflections(Stage.STRONG),)),
        },
        _out(Stage.INDEXED),
        label="Index",
    ),
    _spec(
        StepKind.REFINE_BRAVAIS_SETTINGS,
        "dials.refine_bravais_settings",
        _pair(Stage.INDEXED),
        {"solutions": OutputSlot(SOLUTIONS)},
        label="Bravais Settings",
    ),
    _spec(
        StepKind.REINDEX,
        "dials.reindex",
        {**_pair(Stage.INDEXED), "solutions": InputSlot((SOLUTIONS,), optional=True)},
        _out(Stage.INDEXED),
        label="Reindex",
    ),
    _spec(
        StepKind.REFINE,
        "dials.refine",
        _pair(Stage.INDEXED, Stage.REFINED),
        _out(Stage.REFINED),
        label="Refine",
    ),
    _spec(
        StepKind.INTEGRATE,
        "dials.integrate",
        {**_pair(Stage.REFINED, Stage.INDEXED), **_MASK},
        _out(Stage.INTEGRATED),
        types=NOT_TOF_LAUE,
        label="Integrate",
    ),
    _spec(
        StepKind.INTEGRATE,
        "dials.tof_integrate",
        {**_pair(Stage.REFINED, Stage.INDEXED), **_MASK},
        _out(Stage.INTEGRATED),
        types=TOF_LAUE,
        label="Integrate",
    ),
    _spec(
        StepKind.SYMMETRY,
        "dials.symmetry",
        _pair(Stage.INTEGRATED),
        {**_out(Stage.SYMMETRISED), "solutions": OutputSlot(SOLUTIONS)},
        label="Symmetry",
    ),
    _spec(
        StepKind.APPLY_SYMMETRY,
        "dials.reindex",
        {**_pair(Stage.INTEGRATED), "solutions": InputSlot((SOLUTIONS,), optional=True)},
        _out(Stage.SYMMETRISED),
        label="Apply Symmetry",
    ),
    _spec(
        StepKind.COSYM,
        "dials.cosym",
        _pair(Stage.INTEGRATED),
        _out(Stage.SYMMETRISED),
        types=TOF_LAUE,
        label="Symmetry (cosym)",
    ),
    _spec(
        StepKind.LAMBDA_NORM,
        "dials.lambda_norm",
        _pair(Stage.INTEGRATED, Stage.SYMMETRISED),
        _out(Stage.SYMMETRISED),
        types=TOF_LAUE,
        label="Wavelength Normalisation",
    ),
    _spec(
        StepKind.SCALE,
        "dials.scale",
        _pair(Stage.INTEGRATED, Stage.SYMMETRISED, Stage.SCALED),
        {**_out(Stage.SCALED), "report": OutputSlot(REPORT, optional=True)},
        types=ROTATION | TOF_LAUE,
        cardinality=Cardinality.COHORT,
        label="Scale",
    ),
    _spec(
        StepKind.MERGE,
        "dials.merge",
        _pair(Stage.SCALED),
        {
            "hkl": OutputSlot(ArtefactType(DataKind.HKL, Stage.MERGED)),
            "report": OutputSlot(REPORT, optional=True),
        },
        types=ROTATION,
        label="Merge",
    ),
    _spec(
        StepKind.EXPORT,
        "dials.export",
        _pair(Stage.INTEGRATED, Stage.SYMMETRISED, Stage.SCALED),
        {"hkl": OutputSlot(HKL)},
        label="Export",
    ),
    _spec(
        StepKind.ESTIMATE_GAIN,
        "dials.estimate_gain",
        {"experiments": InputSlot((experiments(Stage.IMPORTED),))},
        {},
        types=NOT_TOF_LAUE,
        metrics=frozenset({"gain"}),
        label="Estimate Gain",
    ),
    _spec(
        StepKind.DETECT_BLANKS,
        "dials.detect_blanks",
        {
            "experiments": InputSlot((experiments(Stage.IMPORTED),)),
            "reflections": InputSlot((reflections(Stage.STRONG),)),
        },
        {},
        types=ROTATION,
        label="Detect Blanks",
    ),
    _spec(
        StepKind.REMOVE_BLANKS,
        "dials.slice_sequence",
        {
            "experiments": InputSlot((experiments(Stage.IMPORTED),)),
            "reflections": InputSlot((reflections(Stage.STRONG),)),
        },
        {
            "experiments": OutputSlot(experiments(Stage.IMPORTED)),
            "reflections": OutputSlot(reflections(Stage.STRONG)),
        },
        types=ROTATION,
        label="Remove Blanks",
    ),
    _spec(
        StepKind.SEARCH_BEAM_POSITION,
        "dials.search_beam_position",
        {
            "experiments": InputSlot((experiments(Stage.IMPORTED),)),
            "reflections": InputSlot((reflections(Stage.STRONG),)),
        },
        {"experiments": OutputSlot(experiments(Stage.IMPORTED))},
        types=ROTATION,
        label="Search Beam Position",
    ),
    _spec(
        StepKind.CHECK_INDEXING_SYMMETRY,
        "dials.check_indexing_symmetry",
        _pair(Stage.INDEXED),
        {},
        types=ROTATION,
        label="Check Indexing Symmetry",
    ),
    _spec(
        StepKind.OVERLOAD_REPORT,
        None,
        _pair(Stage.INTEGRATED),
        {},
        label="Overloads",
    ),
    _spec(
        StepKind.ESTIMATE_RESOLUTION,
        "dials.estimate_resolution",
        _pair(Stage.SCALED),
        {"report": OutputSlot(REPORT, optional=True)},
        types=ROTATION,
        metrics=frozenset({"d_min"}),
        label="Estimate Resolution",
    ),
    _spec(
        StepKind.TWO_THETA_REFINE,
        "dials.two_theta_refine",
        _pair(Stage.INTEGRATED, Stage.SYMMETRISED, Stage.SCALED),
        {"experiments": OutputSlot(experiments(Stage.SCALED))},
        types=ROTATION,
        label="Refine Cell (2θ)",
    ),
    _spec(
        StepKind.CLUSTER,
        "dials.correlation_matrix",
        _pair(Stage.SYMMETRISED, Stage.SCALED),
        {"report": OutputSlot(REPORT, optional=True)},
        types=ROTATION,
        cardinality=Cardinality.COHORT,
        label="Cluster Sweeps",
    ),
)


def register(registry: SpecRegistry) -> None:
    for spec in SPECS:
        registry.register(spec)
