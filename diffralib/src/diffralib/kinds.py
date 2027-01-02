"""Names shared by every app and backend: experiment types, data and step kinds."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ExperimentType(str, Enum):
    ROTATION = "ROTATION"
    STILL = "STILL"
    TOF = "TOF"
    LAUE = "LAUE"


class DataKind(str, Enum):
    IMAGES = "images"
    EXPERIMENTS = "experiments"
    REFLECTIONS = "reflections"
    # Candidate settings to choose from (Bravais lattices, space groups)
    SOLUTIONS = "solutions"
    # Reflection files written for other programs (MTZ, .sca, mmCIF, .hkl)
    HKL = "hkl"
    MASK = "mask"
    REPORT = "report"


class Stage(str, Enum):
    IMPORTED = "imported"
    STRONG = "strong"
    INDEXED = "indexed"
    REFINED = "refined"
    INTEGRATED = "integrated"
    SYMMETRISED = "symmetrised"
    SCALED = "scaled"
    MERGED = "merged"


@dataclass(frozen=True)
class ArtefactType:
    kind: DataKind
    stage: Stage | None = None

    def __str__(self) -> str:
        return self.kind.value if self.stage is None else f"{self.stage.value} {self.kind.value}"

    def to_json(self) -> dict:
        return {"kind": self.kind.value, "stage": self.stage.value if self.stage else None}

    @classmethod
    def from_json(cls, data: dict) -> ArtefactType:
        stage = data.get("stage")
        return cls(DataKind(data["kind"]), Stage(stage) if stage else None)


def experiments(stage: Stage) -> ArtefactType:
    return ArtefactType(DataKind.EXPERIMENTS, stage)


def reflections(stage: Stage) -> ArtefactType:
    return ArtefactType(DataKind.REFLECTIONS, stage)


IMAGES = ArtefactType(DataKind.IMAGES)
SOLUTIONS = ArtefactType(DataKind.SOLUTIONS)
MASK = ArtefactType(DataKind.MASK)
REPORT = ArtefactType(DataKind.REPORT)


class StepKind(str, Enum):
    """What a step does, whichever program or model does it."""

    IMPORT = "import"
    FIND_SPOTS = "find_spots"
    INDEX = "index"
    REFINE_BRAVAIS_SETTINGS = "refine_bravais_settings"
    REINDEX = "reindex"
    REFINE = "refine"
    INTEGRATE = "integrate"
    SYMMETRY = "symmetry"
    APPLY_SYMMETRY = "apply_symmetry"
    # Consistent indexing and symmetry of several TOF/Laue runs
    COSYM = "cosym"
    # TOF/Laue intensities normalised as a function of wavelength
    LAMBDA_NORM = "lambda_norm"
    SCALE = "scale"
    MERGE = "merge"
    EXPORT = "export"
    # Steps xia2 runs around the main ones
    ESTIMATE_GAIN = "estimate_gain"
    DETECT_BLANKS = "detect_blanks"
    REMOVE_BLANKS = "remove_blanks"
    SEARCH_BEAM_POSITION = "search_beam_position"
    CHECK_INDEXING_SYMMETRY = "check_indexing_symmetry"
    OVERLOAD_REPORT = "overload_report"
    ESTIMATE_RESOLUTION = "estimate_resolution"
    TWO_THETA_REFINE = "two_theta_refine"
    CLUSTER = "cluster"
    # Space group from systematic absences (or the one given) on scaled data
    SPACE_GROUP = "space_group"
    # A script that reads a step's outputs and may set later steps' params
    ANALYSIS = "analysis"


class Implementation(str, Enum):
    """Program family that runs a step. ML models use "ml:<model>" strings."""

    DIALS = "dials"
    XDS = "xds"
    MANTID = "mantid"
    CCP4 = "ccp4"


def ml_implementation(model: str) -> str:
    return f"ml:{model}"


def implementation_name(implementation: Implementation | str) -> str:
    return implementation.value if isinstance(implementation, Implementation) else implementation
