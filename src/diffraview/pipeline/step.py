"""
Abstract base class for a single data-processing pipeline step.

A DataProcessingStep is a wrapper for a software command that wraps its
output into file/descriptor types. DiffraProc's MLProcessingStep subclasses
it for steps done by an ML model.

DataProcessingSteps can be linked together based on matching input/output files

output_metrics and output_descriptors can be used as the basis for optimisation.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from concurrent.futures import Future, ProcessPoolExecutor
from dataclasses import dataclass, field
from typing import Any


@dataclass
class StepResult:
    """
    Output of running one DataProcessingStep on one dataset.

    output_files:        {label: path) e.g. {"strong.refl": "/path/to/strong.refl"}
    output_metrics:      named raw metrics (num_spots, f1_logit, uc_rmsd, …)
    output_descriptors: named intermediate representations for a downstream
                         step's process or an attached model's observation to
                         consume directly, e.g. {"image_volume": tensor} from
                         an import step, or {"reflection_pointcloud": tensor}
                         from a spotfinder.
    log_text:            captured process stdout, for user-supplied log-scraping
    """

    step: str = ""
    output_files: dict[str, str] = field(default_factory=dict)
    output_metrics: dict[str, float] = field(default_factory=dict)
    output_descriptors: dict[str, Any] = field(default_factory=dict)
    log_text: str | None = None


class DataProcessingStep(ABC):
    """
    Single step of a data-processing pipeline.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Used in logging/displaying to user"""

    @property
    @abstractmethod
    def input_files(self) -> set[str]:
        """
        labels this step needs from upstream, e.g. {"imported.expt"}.

        Used by validate_chain()/Pipeline to check that a pipeline's steps
        actually chain together before running.
        """

    @property
    @abstractmethod
    def output_files(self) -> set[str]:
        """labels this step's output adds, e.g. {"strong.refl"}."""

    @property
    def metric_specs(self) -> tuple[Any, ...]:
        """
        Declarative `MetricSpec` definitions for the metrics this step may emit
        in `StepResult.output_metrics`. Concrete steps may set a `METRIC_SPECS`
        class attribute or override this property.
        """
        return tuple(getattr(self, "METRIC_SPECS", ()))

    @property
    def output_metrics(self) -> set[str]:
        """
        Metric-name labels this step's StepResult.output_metrics may contain,
        e.g. {"f1_logit", "num_spots"}. Derived automatically from
        `metric_specs` when defined. Declarative only — unlike
        input_files/output_files, not enforced by validate_chain.
        """
        return {m.name for m in self.metric_specs}

    @property
    def output_descriptors(self) -> set[str]:
        """
        Descriptor-name labels this step's StepResult.output_descriptors may
        contain, e.g. {"image_volume"} for an import step or
        {"reflection_pointcloud"} for a spotfinder
        """
        return set()

    @property
    def optional_params(self) -> Any | None:
        """
        Declares this step's tunable parameter schema (e.g. a
        param_spec.ParamSpec parsed from a .rl.phil file), so an attached
        optimizer knows what it's allowed to recommend. None if this step
        has no tunable params (fixed config, or an ML-model step whose
        "params" are its own trained weights instead). Declarative only —
        DataProcessingStep and Pipeline never interpret this themselves; the
        actual param-encoding logic (e.g. ActionSpaceEncoder) lives on the
        concrete step as a plain attribute, not in this ABC.
        """
        return None

    @abstractmethod
    def default_params(self) -> Any:
        """
        The params this step runs with when none are supplied to
        submit_to_pool, e.g. a DIALS PHIL scope's own defaults. Lets a
        pipeline of this step run with no optimization attached at all.
        """

    @abstractmethod
    def submit_to_pool(
        self,
        pool: ProcessPoolExecutor,
        dataset,
        params: Any = None,
        upstream: StepResult | None = None,
    ) -> Future[StepResult]:
        """
        Submit this step's process to the process pool.

        params: overrides default_params() when given
            None runs with this step's own defaults
        upstream: the previous step's output, e.g. upstream.output_files as
            algorithm input, or upstream.output_descriptors as ML input
        """

    def submit_for_chaining(
        self,
        pool: ProcessPoolExecutor,
        dataset,
        params: Any = None,
        upstream: StepResult | None = None,
    ) -> Future[StepResult]:
        """
        Submit only the part of the step needed to produce output for the
        next step in a chained run.

        Override when producing downstream output is cheaper than the full metric
        computation
        """
        return self.submit_to_pool(pool, dataset, params, upstream)

    @property
    def is_cohort_step(self) -> bool:
        """
        True for N-to-1 reduction steps (e.g. `ScalerStep`) that jointly merge
        all datasets in a cohort rather than running 1-to-1 per dataset.
        """
        return False

    @property
    def n_cohort_trials(self) -> int:
        """
        Number of parallel policy action trials evaluated per epoch on the
        merged cohort when this cohort step's own policy is being trained.
        """
        return 4

    def submit_cohort_to_pool(
        self,
        pool: ProcessPoolExecutor,
        datasets: list[Any],
        params: Any = None,
        upstreams: list[StepResult | None] | None = None,
        trial_tag: str = "",
    ) -> Future[StepResult]:
        """
        Submit a joint N-to-1 cohort execution across `datasets` and their
        corresponding `upstreams`. Cohort steps (`is_cohort_step = True`)
        override this to process all datasets together in a single job and
        populate `StepResult.output_descriptors["per_dataset_metrics"]` with
        each dataset's individual agreement metrics for upstream credit
        assignment.
        """
        first_ds = datasets[0] if datasets else None
        first_up = upstreams[0] if upstreams else None
        return self.submit_to_pool(pool, first_ds, params=params, upstream=first_up)


def validate_chain(
    steps: list[DataProcessingStep], initial_available: set[str] | None = None
) -> None:
    """
    Raises error if a step's input_files aren't covered by the cumulative
    output_files of all upstream steps.

    Checked against the cumulative union of all upstream outputs, not just
    the immediately preceding step's

    initial_available: Anything the raw datasets already provide before
        the first step runs (e.g. {"imported.expt"}), so the first step's
        input_files aren't wrongly flagged as missing
    """
    available: set[str] = set(initial_available or ())
    for step in steps:
        missing = step.input_files - available
        if missing:
            raise ValueError(
                f"Step '{step.name}' requires {sorted(missing)}, which "
                f"{'is' if len(missing) == 1 else 'are'} not produced by any "
                f"upstream step. Available at this point in the chain: "
                f"{sorted(available) or '(none)'}."
            )
        available |= step.output_files
