"""What a step reads and writes, independent of how it is run."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .kinds import ArtefactType, ExperimentType, StepKind


class Cardinality(str, Enum):
    # One dataset in, one out
    PER_DATASET = "per_dataset"
    # Many datasets in, one joint result out (e.g. scaling a cohort)
    COHORT = "cohort"


@dataclass(frozen=True)
class InputSlot:
    accepts: tuple[ArtefactType, ...]
    optional: bool = False

    def accepts_type(self, artefact_type: ArtefactType) -> bool:
        return artefact_type in self.accepts


@dataclass(frozen=True)
class OutputSlot:
    type: ArtefactType
    # Input slot whose artefact is passed through unchanged
    passthrough: str | None = None
    # Not always written (e.g. a format the user did not ask for)
    optional: bool = False


@dataclass(frozen=True)
class StepSpec:
    kind: StepKind
    implementation: str
    inputs: dict[str, InputSlot]
    outputs: dict[str, OutputSlot]
    experiment_types: frozenset[ExperimentType] = frozenset(ExperimentType)
    cardinality: Cardinality = Cardinality.PER_DATASET
    # Program run, for display and records
    program: str | None = None
    metrics: frozenset[str] = frozenset()
    descriptors: frozenset[str] = frozenset()
    label: str = ""
    # Params of later steps it may set, by their kind (Pipeline PARAMS_SLOT edges)
    adjusts: dict[StepKind, frozenset[str]] = field(default_factory=dict)

    @property
    def key(self) -> tuple[StepKind, str]:
        return (self.kind, self.implementation)

    def required_inputs(self) -> dict[str, InputSlot]:
        return {name: slot for name, slot in self.inputs.items() if not slot.optional}

    def supports(self, experiment_type: ExperimentType | None) -> bool:
        return experiment_type is None or experiment_type in self.experiment_types

    def to_json(self) -> dict:
        return {
            "kind": self.kind.value,
            "implementation": self.implementation,
            "inputs": {
                name: {"accepts": [t.to_json() for t in slot.accepts], "optional": slot.optional}
                for name, slot in self.inputs.items()
            },
            "outputs": {
                name: {
                    "type": slot.type.to_json(),
                    "passthrough": slot.passthrough,
                    "optional": slot.optional,
                }
                for name, slot in self.outputs.items()
            },
            "experiment_types": sorted(t.value for t in self.experiment_types),
            "cardinality": self.cardinality.value,
            "program": self.program,
            "metrics": sorted(self.metrics),
            "descriptors": sorted(self.descriptors),
            "label": self.label,
            "adjusts": {k.value: sorted(v) for k, v in self.adjusts.items()},
        }


@dataclass
class SpecRegistry:
    """Specs by (kind, implementation); one per experiment type set."""

    _specs: dict[tuple[StepKind, str], list[StepSpec]] = field(default_factory=dict)

    def register(self, spec: StepSpec) -> None:
        existing = self._specs.setdefault(spec.key, [])
        for other in existing:
            if other.experiment_types & spec.experiment_types:
                raise ValueError(
                    f"{spec.implementation} {spec.kind.value} already registered for "
                    f"{sorted(t.value for t in other.experiment_types & spec.experiment_types)}"
                )
        existing.append(spec)

    def get(
        self,
        kind: StepKind,
        implementation: str,
        experiment_type: ExperimentType | None = None,
    ) -> StepSpec:
        for spec in self._specs.get((kind, implementation), []):
            if spec.supports(experiment_type):
                return spec
        suffix = f" for {experiment_type.value}" if experiment_type else ""
        raise KeyError(f"No {implementation} spec for {kind.value}{suffix}")

    def find(
        self,
        kind: StepKind,
        implementation: str,
        experiment_type: ExperimentType | None = None,
    ) -> StepSpec | None:
        try:
            return self.get(kind, implementation, experiment_type)
        except KeyError:
            return None

    def implementations(
        self, kind: StepKind, experiment_type: ExperimentType | None = None
    ) -> list[str]:
        return sorted(
            impl
            for (k, impl), specs in self._specs.items()
            if k == kind and any(s.supports(experiment_type) for s in specs)
        )

    def all(self) -> list[StepSpec]:
        return [spec for specs in self._specs.values() for spec in specs]
