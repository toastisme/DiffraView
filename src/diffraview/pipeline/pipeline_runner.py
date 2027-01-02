"""
Shared execution logic for the DIALS import -> find_spots -> index -> refine ->
integrate -> scale chain.

Used by both tests/test_dials_import_find_index_pipeline.py and
graph_server.py (pipelines exported from the diffraction_flow_graph
frontend), so the chain-building logic lives in exactly one place.

Exercises the plain (non-RL) DataProcessingStep interface directly, the same
way Pipeline would for steps wrapped in NullPolicy/NullTrainer, but without
any Agent/Pipeline machinery — see step.py's design goal that a step chain
must be constructible and runnable with zero optimization attached.

An import step is always run first and is never itself optional — it has no
tunable params (nothing to optimise) and every downstream step needs
imported.expt.
"""

from __future__ import annotations

import contextlib
import dataclasses
import multiprocessing
import os
import re
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from diffralib import record as lib_record
from diffralib import scripts
from diffralib.kinds import ExperimentType
from diffralib.pipeline import Node, Pipeline, is_data_edge
from diffralib.registry import default_registry

from ..processing.manifest import (
    CHAIN_STEPS,
    DIALS,
    EXPERIMENT_TYPE,
    LAMBDA_NORM_EXPT,
    build_pipeline,
    output_label,
    pipeline_implementations,
    pipeline_scripts,
    pipeline_steps,
    step_kind,
    step_name,
    write_record,
)
from .backend_step import BackendStep
from .beam_centre import (
    _check_indexing_symmetry,
    _search_beam_position,
    beam_search_summary,
    hkl_offset_summary,
)
from .dataset_discovery import (
    cohort_labels,
    normalize_image_dirs,
    output_subdirs,
    read_expt_scalars,
)
from .dials_utils import merge_phil_text, params_used
from .export_step import ExportDataset, ExporterStep
from . import extra_steps
from .extra_steps import EXTRA_STEPS, ExtraContext, run_extra
from .extra_steps import succeeded as extra_succeeded
from .graph_chain import SCRIPTS_DIR
from .import_step import ImportDataset, ImportStep
from .indexer_step import IndexDataset, IndexerStep
from .integrator_step import IntegrateDataset, IntegratorStep
from .multi_crystal import (
    _cluster_sweeps,
    _reindex_space_group,
    _two_theta_refine,
    clusters_summary,
    two_theta_summary,
)
from .pipeline_walker import FAILED, RECORDED_PARAMS, NodeInputs, NodeOutcome, walk
from .processing_inputs import ProcessingInputs
from .refiner_step import RefineDataset, RefinerStep
from .resolution_step import _estimate_resolution, cutoff_decision
from .scaler_step import ScaleDataset, ScalerStep
from .spotfinder_step import ExptDataset, SpotFinderStep
from .step import StepResult, validate_chain
from .sweep_prep import (
    SweepPrepOptions,
    _detect_blanks,
    _estimate_gain,
    _overload_report,
    _remove_blanks,
    blanks_summary,
    gain_summary,
    overloads_summary,
    phil_sets_gain,
    set_spotfinder_gain,
)
from .symmetry_step import SymmetryOutcome, SymmetryStep
from .tof_steps import experiment_type_of

OnStepResult = Callable[[str, StepResult], None]

# (dataset_index, n_datasets, dataset_name, dataset_dir) -> None. Called by
# run_pipeline_datasets before each dataset's chain starts, so a driver can
# report progress and point its log tail at the right subdirectory.
OnDatasetStart = Callable[[int, int, str, str], None]

# (dataset, upstream StepResult) -> a params object for that step, i.e. exactly
# what Agent's decode_fn(policy.forward(observation_fn(...))) produces during
# training, but with no RL loop around it. See dials/model_inference.py, which
# is where the only implementation lives — this module stays torch-free and
# only ever calls the callable.
ParamsProvider = Callable[[Any, StepResult | None], Any]


@dataclass
class ChainResult:
    """Per-step results from run_import_find_index_chain. Unrun steps are None."""

    import_result: StepResult
    spotfinder_result: StepResult | None = None
    indexer_result: StepResult | None = None
    refiner_result: StepResult | None = None
    integrator_result: StepResult | None = None
    # TOF pipelines' (tof_steps.py)
    cosym_result: StepResult | None = None
    lambda_norm_result: StepResult | None = None
    scaler_result: StepResult | None = None
    # The symmetry node (dials.symmetry/dials.cosym) before the scale. Not
    # part of ok: when it fails the chain falls back to scaling in P1.
    symmetry_result: StepResult | None = None
    # The "DIALS Export" node (export_step.py). In per-image mode this is the
    # dataset's cohort's export, shared like scaler_result.
    exporter_result: StepResult | None = None
    # Script node id -> result (custom nodes); not part of ok
    script_results: dict[str, StepResult] = field(default_factory=dict)
    # The xia2 steps' nodes (extra_steps.py)
    estimate_gain_result: StepResult | None = None
    detect_blanks_result: StepResult | None = None
    search_beam_position_result: StepResult | None = None
    check_indexing_symmetry_result: StepResult | None = None
    cluster_result: StepResult | None = None
    estimate_resolution_result: StepResult | None = None
    space_group_result: StepResult | None = None
    two_theta_refine_result: StepResult | None = None

    @property
    def ok(self) -> bool:
        """True if every step that ran actually produced its declared output."""
        for result, expected_file in (
            (self.import_result, "imported.expt"),
            (self.spotfinder_result, "strong.refl"),
            (self.indexer_result, "indexed.expt"),
            (self.refiner_result, "refined.expt"),
            (self.integrator_result, "integrated.expt"),
            (self.cosym_result, "symmetrized.expt"),
            (self.lambda_norm_result, LAMBDA_NORM_EXPT),
            (self.scaler_result, "scaled.expt"),
        ):
            if result is not None and expected_file not in result.output_files:
                return False
        if self.exporter_result is not None and not self.exporter_result.output_files:
            return False
        return all(
            extra_succeeded(name, result)
            for name in EXTRA_STEPS
            if (result := getattr(self, f"{name}_result")) is not None
        )


def final_scaled(chain: ChainResult) -> StepResult | None:
    """The scale's result with what the xia2 step nodes after it found
    (cut data, space group, refined cell, clusters), as one result."""
    scaler = chain.scaler_result
    if scaler is None:
        return None
    files = dict(scaler.output_files)
    descriptors = dict(scaler.output_descriptors)
    for name in ("cluster", "estimate_resolution", "space_group", "two_theta_refine"):
        extra = getattr(chain, f"{name}_result", None)
        if extra is None or not extra.output_files or extra.output_descriptors.get(FAILED):
            continue
        if name != "cluster":
            files.update(extra.output_files)
        descriptors.update(
            {k: v for k, v in extra.output_descriptors.items() if k not in (FAILED, "params")}
        )
    return dataclasses.replace(scaler, output_files=files, output_descriptors=descriptors)


def run_import_find_index_chain(
    image_paths: list[str],
    work_dir: str,
    dataset_name: str = "dataset",
    run_spotfinding: bool = True,
    run_indexing: bool = True,
    run_refining: bool = True,
    run_integrating: bool = True,
    run_scaling: bool = True,
    phil_overrides: dict[str, str] | None = None,
    params_providers: dict[str, ParamsProvider] | None = None,
    on_step_result: OnStepResult | None = None,
    determine_symmetry: bool = True,
    resolution_cutoff: bool = True,
    run_export: bool = False,
    small_molecule: bool = False,
    sweep_prep: SweepPrepOptions | None = None,
    inputs: ProcessingInputs | None = None,
    implementations: dict[str, str] | None = None,
    pipeline: Pipeline | None = None,
    origin: str = "diffraproc",
    experiment_type: ExperimentType = EXPERIMENT_TYPE,
    resume: dict[str, StepResult] | None = None,
    extras_as_nodes: bool = False,
) -> ChainResult:
    """
    Runs the chain (see _run_chain), then writes the run record (origin: the
    app that ran it) into
    work_dir so Pipeline Output's "Open in DiffraView" can open the folder
    -- including a chain that stopped early, which is when looking at the
    logs matters most. pipeline (graph_chain.graph_pipeline) is what runs;
    without one it is built from the run_* switches and implementations.
    resume: node id -> result of an earlier run in work_dir, for the nodes
    not run again (their params are taken from work_dir's record).
    """
    if pipeline is None:
        pipeline = pipeline_from_switches(
            run_spotfinding,
            run_indexing,
            run_refining,
            run_integrating,
            run_scaling,
            run_export,
            implementations,
            determine_symmetry,
        )
    elif not determine_symmetry:
        pipeline = _without_symmetry(pipeline)
    used_params = _recorded_params(work_dir, resume or {})
    step_names = record_step_names(pipeline)
    results: dict[str, StepResult] = {}

    def record_step(name: str, step_result: StepResult) -> None:
        # The record so far, so the folder can be opened while the run goes on
        if name in dict(CHAIN_STEPS):
            results[name] = step_result
            so_far = ChainResult(
                import_result=results.get("import"),
                **{attr: results.get(n) for n, attr in CHAIN_STEPS if n != "import"},
            )
            write_record(
                work_dir,
                so_far,
                step_names,
                used_params,
                dataset_name,
                work_dir,
                pipeline_implementations(pipeline),
                pipeline,
                origin,
                experiment_type,
            )
        if on_step_result:
            on_step_result(name, step_result)

    result = _run_chain(
        image_paths,
        work_dir,
        pipeline,
        dataset_name=dataset_name,
        phil_overrides=phil_overrides,
        params_providers=params_providers,
        on_step_result=record_step,
        determine_symmetry=determine_symmetry,
        resolution_cutoff=resolution_cutoff,
        small_molecule=small_molecule,
        sweep_prep=sweep_prep,
        inputs=inputs,
        used_params=used_params,
        experiment_type=experiment_type,
        done=resume,
        extras_as_nodes=extras_as_nodes,
    )
    write_record(
        work_dir,
        result,
        step_names,
        used_params,
        dataset_name,
        work_dir,
        pipeline_implementations(pipeline),
        pipeline,
        origin,
        experiment_type,
    )
    return result


def _recorded_params(work_dir: str, resume: dict[str, StepResult]) -> dict[str, dict[str, str]]:
    """Step name -> params of the resumed nodes: recorded in work_dir, else
    passed on with their results."""
    if not resume:
        return {}
    record = lib_record.load(work_dir)
    params = {}
    for node, result in resume.items():
        run = record.run(node) if record is not None else None
        if run is not None:
            params[step_name(node)] = dict(run.params)
        elif result.output_descriptors.get(RECORDED_PARAMS) is not None:
            params[step_name(node)] = dict(result.output_descriptors[RECORDED_PARAMS])
    return params


def pipeline_from_switches(
    run_spotfinding: bool = True,
    run_indexing: bool = True,
    run_refining: bool = True,
    run_integrating: bool = True,
    run_scaling: bool = True,
    run_export: bool = False,
    implementations: dict[str, str] | None = None,
    determine_symmetry: bool = True,
) -> Pipeline:
    """The pipeline of the old run_* switches (each implying the previous);
    a symmetry node before a DIALS scale if determine_symmetry."""
    implementations = implementations or {}
    step_names = chain_step_names(
        run_spotfinding,
        run_indexing,
        run_refining,
        run_integrating,
        run_scaling,
        determine_symmetry and "scaler" not in implementations,
        run_export,
    )
    implementations = {k: v for k, v in implementations.items() if k in step_names}
    return build_pipeline(step_names, implementations=implementations)


def _without_symmetry(pipeline: Pipeline) -> Pipeline:
    """pipeline with the symmetry node's readers reading what it read."""
    if not pipeline.has_node("symmetry"):
        return pipeline
    result = Pipeline.from_json(pipeline.to_json())
    reads = {e.target_slot: e.source for e in result.inputs_of("symmetry") if is_data_edge(e)}
    outputs = [e for e in result.outputs_of("symmetry") if is_data_edge(e)]
    result.remove("symmetry")
    for edge in outputs:
        if edge.source_slot in reads:
            result.connect(reads[edge.source_slot], edge.source_slot, edge.target, edge.target_slot)
    return result


def record_step_names(pipeline: Pipeline) -> list[str]:
    """The steps a run of pipeline records."""
    scripts_ = pipeline_scripts(pipeline)
    return [name for name in pipeline_steps(pipeline) if name not in scripts_]


def chain_step_names(
    run_spotfinding: bool,
    run_indexing: bool,
    run_refining: bool,
    run_integrating: bool,
    run_scaling: bool,
    determine_symmetry: bool,
    run_export: bool,
) -> list[str]:
    """The steps a chain with these switches runs, in order (see _run_chain)."""
    flags = [
        ("spotfinder", run_spotfinding),
        ("indexer", run_indexing),
        ("refiner", run_refining),
        ("integrator", run_integrating),
        ("scaler", run_scaling),
    ]
    names = ["import"]
    for name, on in flags:
        if not on:
            break
        if name == "scaler" and determine_symmetry:
            names.append("symmetry")
        names.append(name)
    if run_export and names[-1] == "scaler":
        names.append("exporter")
    return names


def _run_chain(
    image_paths: list[str],
    work_dir: str,
    pipeline: Pipeline,
    dataset_name: str = "dataset",
    phil_overrides: dict[str, str] | None = None,
    params_providers: dict[str, ParamsProvider] | None = None,
    on_step_result: OnStepResult | None = None,
    determine_symmetry: bool = True,
    resolution_cutoff: bool = True,
    small_molecule: bool = False,
    sweep_prep: SweepPrepOptions | None = None,
    inputs: ProcessingInputs | None = None,
    used_params: dict[str, dict[str, str]] | None = None,
    experiment_type: ExperimentType = EXPERIMENT_TYPE,
    done: dict[str, StepResult] | None = None,
    extras_as_nodes: bool = False,
) -> ChainResult:
    """
    Runs pipeline's nodes (dials.import, then any of spot finding, indexing,
    refinement, integration, scaling and export; see run_pipeline),
    threading each step's StepResult as the next step's upstream argument.
    Stops early (returning a partial ChainResult) if a step fails to produce
    its declared output file.

    phil_overrides, if given, maps a step name ("spotfinder", "indexer",
    "refiner", "integrator", "scaler") to a user-supplied one-off .phil
    file's raw text (see graph_server.py's "Load Params" button) — merged
    onto that step's own defaults via its parse_params(), instead of running
    with default_params() unmodified. A step with no entry runs with its own
    defaults, same as before.
    params_providers, if given, maps the same step names to a callable
    (dataset, upstream) -> params, and **takes precedence over
    phil_overrides** for that step. This is the "use model predictions"
    path: a trained policy predicting the step's params per dataset rather
    than the user's fixed .phil text or DIALS defaults. It has to be a
    callable evaluated here rather than a params object computed up front,
    because the prediction's observation depends on the upstream StepResult
    this chain is in the middle of producing. The precedence is deliberate
    and is the point of the switch — a model and a hand-written .phil are
    two answers to the same question, and the user asked for the model's.
    on_step_result, if given, is called with (step_name, StepResult) after
    each step completes — e.g. to stream progress over a websocket.
    The "symmetry" node runs dials.symmetry/dials.cosym on the integrated
    data; the scale node scales that instead of P1, then picks the space
    group from systematic absences -- see _symmetry_then_scale. Without the
    node the P1 data is scaled. determine_symmetry: for an XDS scale, its
    symmetry=pointless (else correct).
    resolution_cutoff (with scaling): estimate the CC1/2 = 0.3 limit on
    the scaled data and, when it lies inside the data, scale again with that
    d_min (xia2's resolution step, resolution_step.py).
    The "DIALS Export" node writes MTZ/.sca/mmCIF files from the scaled
    data into DataFiles/, xia2's defaults (export_step.py). Its one-off
    .phil is phil_overrides["exporter"].
    small_molecule: the pipeline's "Small Molecule" switch -- xia2's
    small-molecule export set unless the export .phil says otherwise. (The
    resolution cutoff, which xia2 also skips, is its own switch; the UI turns
    it off with this one.)
    sweep_prep: xia2's sweep preparation (sweep_prep.py) -- blank detection
    (and optionally removal before indexing) after spot finding, an optional
    gain estimate for spot finding, and an overload report after
    integration. None means xia2's defaults: detect blanks, nothing else
    changes the data.
    inputs: xia2's user inputs (processing_inputs.py) -- known space group and
    cell for indexing, anomalous, resolution limits and criteria, absorption
    level and reference for scaling, two-theta cell refinement and sweep
    clustering after it. None means xia2's defaults.
    used_params, if given, is filled with what each step ran with (step name
    -> PHIL assignments differing from its defaults), for the run record.
    done: node id -> result, of nodes a resumed run does not run again.
    extras_as_nodes: the xia2 steps around the main ones run only as their
    own nodes (extra_steps.py; DiffraView's pipelines), not by the
    sweep_prep, resolution_cutoff and inputs switches.
    A node run by a program other than DIALS (e.g. "xds") is a BackendStep.
    """
    context = _ChainContext(
        work_dir=work_dir,
        dataset_name=dataset_name,
        image_paths=image_paths,
        phil_overrides=phil_overrides or {},
        params_providers=params_providers or {},
        sweep_prep=sweep_prep or SweepPrepOptions(),
        inputs=inputs or ProcessingInputs(),
        implementations=pipeline_implementations(pipeline),
        used_params={} if used_params is None else used_params,
        determine_symmetry=determine_symmetry,
        resolution_cutoff=resolution_cutoff,
        small_molecule=small_molecule,
        steps_in_chain=set(pipeline_steps(pipeline)),
        experiment_type=experiment_type,
        extras_as_nodes=extras_as_nodes,
    )
    return run_pipeline(pipeline, context, on_step_result, done)


@dataclass
class _ChainContext:
    """What every node of one dataset's chain shares (see _run_chain)."""

    work_dir: str
    dataset_name: str
    image_paths: list[str]
    phil_overrides: dict[str, str]
    params_providers: dict[str, ParamsProvider]
    sweep_prep: SweepPrepOptions
    inputs: ProcessingInputs
    implementations: dict[str, str]
    used_params: dict[str, dict[str, str]]
    determine_symmetry: bool
    resolution_cutoff: bool
    small_molecule: bool
    steps_in_chain: set[str]
    experiment_type: ExperimentType = EXPERIMENT_TYPE
    pool: ProcessPoolExecutor | None = None
    # n_images, oscillation_deg, wavelength of the imported experiments
    scalars: tuple[int, float, float] = (0, 0.0, 0.0)
    # Step name -> reported result, of the nodes run or resumed so far
    results: dict[str, StepResult] = field(default_factory=dict)
    # Step name -> lines for the head of its log (params set by scripts)
    notes: dict[str, list[str]] = field(default_factory=dict)
    extras_as_nodes: bool = False
    # Scales again with a d_min, for the Resolution Cutoff node (set by the scale)
    rescale: Callable[[float], StepResult] | None = None

    def params_for(
        self,
        step_name: str,
        step: Any,
        dataset: Any,
        upstream: StepResult | None,
        adjustments: list[tuple[str, StepResult | None]] | None = None,
    ) -> Any:
        """
        A step's params. Precedence, most specific last: processing inputs,
        params set by scripts (adjustments), the node's .phil; a model
        prediction replaces the last two (see resolve_params).
        """
        script_text = self._script_phil(step_name, step, adjustments or [])
        if isinstance(step, BackendStep):
            params = step.resolve_params(self.inputs, self.phil_overrides.get(step_name))
            self.used_params[step_name] = dict(params)
            return params
        provider = self.params_providers.get(step_name)
        phil = "\n".join(t for t in (script_text, self.phil_overrides.get(step_name)) if t)
        if provider is not None:
            params = resolve_params(step, step_name, provider(dataset, upstream), None, self.inputs)
        else:
            params = resolve_params(step, step_name, None, phil or None, self.inputs)
        text = "\n".join(t for t in (self.inputs.phil_for(step_name), phil) if t)
        self.used_params[step_name] = params_used(step, params, text)
        return params

    def take_notes(self, step_name: str) -> list[str]:
        return self.notes.pop(step_name, [])

    def _script_phil(
        self, step_name: str, step: Any, adjustments: list[tuple[str, StepResult | None]]
    ) -> str:
        """PHIL lines for the params scripts set for step_name, noting each."""
        notes = self.notes.setdefault(step_name, [])
        kind = step_kind(step_name).value
        node_phil = self.phil_overrides.get(step_name) or ""
        lines: list[str] = []
        for source, result in adjustments:
            if result is None:
                notes.append(f"[{source}] did not finish; params unchanged")
                continue
            label = result.output_descriptors.get("label", source)
            values = (result.output_descriptors.get("params") or {}).get(kind) or {}
            if not values:
                notes.append(f"[{label}] no params changed")
            for name, value in values.items():
                items = value if isinstance(value, list) else [value]
                shown = f"{name}={', '.join(str(v) for v in items)}"
                if isinstance(step, BackendStep):
                    notes.append(
                        f"[{label}] {shown} not used: {step.implementation} runs this step"
                    )
                elif step_name in self.params_providers:
                    notes.append(f"[{label}] {shown} not used: model predictions set the params")
                elif _phil_sets(node_phil, name):
                    notes.append(f"[{label}] {shown} not used: the node's .phil sets it")
                else:
                    lines += [f"{name}={v}" for v in items]
                    notes.append(f"[{label}] set {shown}")
        return "\n".join(lines)


def _phil_sets(text: str, name: str) -> bool:
    leaf = re.escape(name.split(".")[-1])
    return re.search(rf"(^|[\s.{{]){leaf}\s*=", text, re.MULTILINE) is not None


class _StepRunner:
    """Runs one DiffraProc step as a pipeline node; subclasses add its
    dataset and the xia2 steps run around it."""

    # Output that has to exist for later nodes to run
    required = ""

    def __init__(self, name: str, step: Any, context: _ChainContext):
        self.name = name
        self.step = step
        self.context = context

    def dataset(self, inputs: NodeInputs) -> Any:
        raise NotImplementedError

    def submit(self, dataset: Any, params: Any, upstream: StepResult | None) -> StepResult:
        return self.step.submit_to_pool(
            self.context.pool, dataset, params=params, upstream=upstream
        ).result()

    def upstream(self, inputs: NodeInputs) -> StepResult | None:
        """The last main step's result, past any xia2 step nodes between."""
        if inputs.upstream is None or inputs.upstream.step not in EXTRA_STEPS:
            return inputs.upstream
        names = [name for name, _attr in CHAIN_STEPS]
        earlier = names[: names.index(self.name)] if self.name in names else names
        return next(
            (
                self.context.results[name]
                for name in reversed(earlier)
                if name not in EXTRA_STEPS and name in self.context.results
            ),
            inputs.upstream,
        )

    def run(self, node: Node, inputs: NodeInputs) -> NodeOutcome:
        dataset = self.dataset(inputs)
        upstream = self.upstream(inputs)
        params = self.context.params_for(
            self.name, self.step, dataset, upstream, inputs.adjustments
        )
        outcome = self.after(self.submit(dataset, params, upstream))
        outcome.result = _with_notes(outcome.result, self.context.take_notes(self.name), {})
        return outcome

    def after(self, result: StepResult) -> NodeOutcome:
        return NodeOutcome(result)

    def succeeded(self, result: StepResult) -> bool:
        return self.required in result.output_files

    def _scalars(self) -> dict[str, Any]:
        n_images, oscillation_deg, wavelength = self.context.scalars
        return {
            "name": self.context.dataset_name,
            "n_images": n_images,
            "oscillation_deg": oscillation_deg,
            "wavelength": wavelength,
        }


class _ImportRunner(_StepRunner):
    required = "imported.expt"

    def run(self, node: Node, inputs: NodeInputs) -> NodeOutcome:
        context = self.context
        result = self.step.submit_to_pool(
            context.pool,
            ImportDataset(name=context.dataset_name, image_paths=context.image_paths),
        ).result()
        if not self.succeeded(result) or len(context.steps_in_chain) <= 1:
            return NodeOutcome(result)
        imported = result.output_files["imported.expt"]
        found = experiment_type_of(imported)
        if found and found != context.experiment_type.value:
            message = (
                f"The images are {found} data, but the pipeline was set up for "
                f"{context.experiment_type.value} data: import them first, then run."
            )
            return NodeOutcome(dataclasses.replace(result, output_files={}, log_text=message))
        if context.experiment_type == EXPERIMENT_TYPE:
            # Read off the imported.expt, as graph_server passes one
            # unexpanded glob as the image paths.
            context.scalars = read_expt_scalars(imported)
        return NodeOutcome(result)

    def resume(self, result: StepResult) -> None:
        if self.context.experiment_type == EXPERIMENT_TYPE:
            self.context.scalars = read_expt_scalars(result.output_files["imported.expt"])


class _SpotFinderRunner(_StepRunner):
    required = "strong.refl"

    def dataset(self, inputs: NodeInputs) -> Any:
        return ExptDataset(imported_expt=inputs.files["imported.expt"], **self._scalars())

    def run(self, node: Node, inputs: NodeInputs) -> NodeOutcome:
        context = self.context
        dataset = self.dataset(inputs)
        upstream = self.upstream(inputs)
        params = context.params_for(self.name, self.step, dataset, upstream, inputs.adjustments)
        notes: list[str] = context.take_notes(self.name)
        metrics: dict[str, float] = {}
        if context.extras_as_nodes:
            gain = context.results.get("estimate_gain")
            gain = gain.output_metrics.get("estimated_gain") if gain is not None else None
            if gain is not None:
                params = self._use_gain(gain, params, notes, metrics)
            result = _with_notes(self.submit(dataset, params, upstream), notes, metrics)
            return NodeOutcome(result)
        if context.sweep_prep.estimate_gain:
            params = self._estimate_gain(inputs.files["imported.expt"], params, notes, metrics)
        result = self.submit(dataset, params, upstream)
        index_expt = result.output_files.get("imported.expt")
        index_refl = result.output_files.get("strong.refl")
        if index_refl is not None:
            index_expt, index_refl = self._prepare_sweep(index_expt, index_refl, notes, metrics)
        result = _with_notes(result, notes, metrics)
        # The indexer reads the prepared files (blanks cut, beam centre
        # moved) from its upstream; the result reported is the spot finder's.
        passed_on = dataclasses.replace(
            result,
            output_files={
                **result.output_files,
                **({"imported.expt": index_expt} if index_expt else {}),
                **({"strong.refl": index_refl} if index_refl else {}),
            },
        )
        return NodeOutcome(result, passed_on)

    def _estimate_gain(
        self, imported_expt: str, params: Any, notes: list[str], metrics: dict[str, float]
    ) -> Any:
        context = self.context
        gain_result = context.pool.submit(
            _estimate_gain, imported_expt, context.work_dir, context.dataset_name
        ).result()
        gain = gain_result.output_metrics.get("estimated_gain")
        if gain is None:
            notes.append(gain_summary(gain_result))
            return params
        return self._use_gain(gain, params, notes, metrics, gain_summary(gain_result))

    def _use_gain(
        self,
        gain: float,
        params: Any,
        notes: list[str],
        metrics: dict[str, float],
        note: str | None = None,
    ) -> Any:
        context = self.context
        note = note or f"[gain] estimated gain {gain:.2f}, used for spot finding"
        # A model prediction or a .phil that names the gain is the user's
        # answer to the same question; it wins.
        if isinstance(self.step, BackendStep):
            program = self.step.implementation
            note = f"[gain] estimated {gain:.2f}, not used: {program} spot finding"
        elif self.name in context.params_providers:
            note = f"[gain] estimated {gain:.2f}, not used: model predictions set the gain"
        elif phil_sets_gain(context.phil_overrides.get(self.name)):
            note = f"[gain] estimated {gain:.2f}, not used: the spot-finding .phil sets it"
        else:
            params = set_spotfinder_gain(params or self.step.default_params(), gain)
            context.used_params[self.name] = params_used(self.step, params)
        metrics["estimated_gain"] = gain
        notes.append(note)
        return params

    def _prepare_sweep(
        self, expt: str, refl: str, notes: list[str], metrics: dict[str, float]
    ) -> tuple[str, str]:
        context = self.context
        sweep_prep = context.sweep_prep
        indexing = "indexer" in context.steps_in_chain
        pool = context.pool
        if sweep_prep.detect_blanks or sweep_prep.remove_blanks:
            blanks = _run_or_fail(pool, "blanks", _detect_blanks, expt, refl)
            removed = None
            found = blanks.output_metrics.get("blank_images")
            if sweep_prep.remove_blanks and indexing and found:
                removed = _run_or_fail(
                    pool,
                    "blanks",
                    _remove_blanks,
                    expt,
                    refl,
                    blanks.output_descriptors["blanks"],
                    context.work_dir,
                    context.dataset_name,
                )
                if "strong.refl" in removed.output_files:
                    expt = removed.output_files["imported.expt"]
                    refl = removed.output_files["strong.refl"]
                    metrics.update(removed.output_metrics)
            elif sweep_prep.remove_blanks and found:
                removed = StepResult(step="blanks", output_metrics={"blank_images_removed": 0.0})
            metrics.update(blanks.output_metrics)
            notes.append(blanks_summary(blanks, removed))
        if indexing and sweep_prep.search_beam_centre:
            beam = _run_or_fail(
                pool,
                "beam_centre",
                _search_beam_position,
                expt,
                refl,
                context.work_dir,
                context.dataset_name,
            )
            if "imported.expt" in beam.output_files:
                expt = beam.output_files["imported.expt"]
            metrics.update(beam.output_metrics)
            notes.append(beam_search_summary(beam))
        return expt, refl


class _IndexerRunner(_StepRunner):
    required = "indexed.expt"

    def dataset(self, inputs: NodeInputs) -> Any:
        return IndexDataset(
            imported_expt=inputs.files["imported.expt"],
            strong_refl=inputs.files["strong.refl"],
            **self._scalars(),
        )

    def after(self, result: StepResult) -> NodeOutcome:
        context = self.context
        if (
            not context.extras_as_nodes
            and context.sweep_prep.check_indexing_symmetry
            and "indexed.refl" in result.output_files
            and n_experiments(result.output_files["indexed.expt"]) == 1
        ):
            # xia2 skips the check when several sweeps were indexed together.
            offset = _run_or_fail(
                context.pool,
                "hkl_offset",
                _check_indexing_symmetry,
                result.output_files["indexed.expt"],
                result.output_files["indexed.refl"],
                context.work_dir,
                context.dataset_name,
            )
            result = _with_notes(result, [hkl_offset_summary(offset)], offset.output_metrics)
            if "indexed.refl" in offset.output_files:
                result = dataclasses.replace(
                    result,
                    output_files={
                        **result.output_files,
                        "indexed.refl": offset.output_files["indexed.refl"],
                    },
                )
        return NodeOutcome(result)


class _RefinerRunner(_StepRunner):
    required = "refined.expt"

    def dataset(self, inputs: NodeInputs) -> Any:
        return RefineDataset(
            indexed_expt=inputs.files["indexed.expt"],
            indexed_refl=inputs.files["indexed.refl"],
            **self._scalars(),
        )


class _IntegratorRunner(_StepRunner):
    required = "integrated.expt"

    def dataset(self, inputs: NodeInputs) -> Any:
        # A program other than DIALS can integrate the indexed files
        files = inputs.files
        return IntegrateDataset(
            refined_expt=files.get("refined.expt") or files["indexed.expt"],
            refined_refl=files.get("refined.refl") or files["indexed.refl"],
            **self._scalars(),
        )

    def after(self, result: StepResult) -> NodeOutcome:
        if "integrated.refl" in result.output_files:
            overloads = _run_or_fail(
                self.context.pool,
                "overloads",
                _overload_report,
                result.output_files["integrated.expt"],
                result.output_files["integrated.refl"],
            )
            result = _with_notes(result, [overloads_summary(overloads)], overloads.output_metrics)
        return NodeOutcome(result)


class _SymmetryRunner(_StepRunner):
    """dials.symmetry (dials.cosym for several experiments) on the integrated
    data. Its failure does not stop the chain: the scale then scales the P1
    data (_symmetry_then_scale)."""

    def dataset(self, inputs: NodeInputs) -> Any:
        return ScaleDataset(
            integrated_expt=inputs.files["integrated.expt"],
            integrated_refl=inputs.files["integrated.refl"],
            **self._scalars(),
        )

    def run(self, node: Node, inputs: NodeInputs) -> NodeOutcome:
        result = self.submit(self.dataset(inputs), None, inputs.upstream)
        summary = SymmetryOutcome.from_result(result).summary_line()
        print(summary, flush=True)
        notes = [summary, *self.context.take_notes(self.name)]
        return NodeOutcome(_with_notes(result, notes, {}))

    def succeeded(self, result: StepResult) -> bool:
        return True


class _ScalerRunner(_StepRunner):
    required = "scaled.expt"

    def dataset(self, inputs: NodeInputs) -> Any:
        return ScaleDataset(
            integrated_expt=inputs.files["integrated.expt"],
            integrated_refl=inputs.files["integrated.refl"],
            # Part of the scaler's cell_stats observation; training fills it
            # from the refined cell too (see _scale_dataset).
            expected_unit_cell=_read_unit_cell(inputs.files.get("refined.expt")),
            **self._scalars(),
        )

    def run(self, node: Node, inputs: NodeInputs) -> NodeOutcome:
        if isinstance(self.step, BackendStep):
            # It finds the symmetry and cuts the resolution itself (_backend_options)
            return super().run(node, inputs)
        context = self.context
        dataset = self.dataset(inputs)
        symmetry_result = inputs.sources.get("symmetry")
        if symmetry_result is None and "cluster" in inputs.sources:
            symmetry_result = context.results.get("symmetry")
        upstream = context.results.get("integrator") if symmetry_result else inputs.upstream
        # Params are worked out from the P1 integrated data, as in training
        # (a scaler model's observation is built from it).
        params = context.params_for(self.name, self.step, dataset, upstream, inputs.adjustments)
        def scale(scale_params: Any) -> StepResult:
            return _symmetry_then_scale(
                context.pool,
                _symmetry_step(context) if symmetry_result else None,
                self.step,
                [dataset],
                [upstream],
                scale_params,
                tag=context.dataset_name,
                per_dataset_names=False,
                resolution_cutoff=context.resolution_cutoff and not context.extras_as_nodes,
                inputs=context.inputs,
                symmetry_result=symmetry_result,
                extras=not context.extras_as_nodes,
            )[0]

        result = scale(params)
        context.rescale = lambda d_min: scale(self.step.params_with_d_min(params, d_min))
        return NodeOutcome(_with_notes(result, context.take_notes(self.name), {}))


def _symmetry_step(context: _ChainContext, args: tuple[str, ...] = ()) -> SymmetryStep:
    return SymmetryStep(
        context.work_dir,
        context.inputs.laue_group,
        context.inputs.reference,
        context.small_molecule,
        args,
    )


def _phil_args(text: str) -> tuple[str, ...]:
    """A node's .phil as name=value arguments (one assignment per line)."""
    lines = (line.split("#", 1)[0] for line in text.splitlines())
    pairs = (line.split("=", 1) for line in lines if "=" in line)
    return tuple(f"{name.strip()}={value.strip()}" for name, value in pairs)


class _ScriptRunner:
    """Runs a custom node's script (diffralib.scripts) on its source's files."""

    def __init__(self, node: Node, pipeline: Pipeline, context: _ChainContext):
        self.pipeline = pipeline
        self.context = context
        self.declaration = scripts.find_script(
            SCRIPTS_DIR, scripts.script_name(node.implementation)
        )
        self.label = node.label or self.declaration.label

    def run(self, node: Node, inputs: NodeInputs) -> NodeOutcome:
        files = {}
        for edge in self.pipeline.inputs_of(node.id):
            if is_data_edge(edge):
                label = output_label(step_name(edge.source), edge.source_slot)
                path = inputs.sources[edge.source].output_files.get(label or "")
                if path:
                    files[edge.target_slot] = path
        work_dir = os.path.join(self.context.work_dir, f"script_{node.id}")
        log_path = os.path.join(self.context.work_dir, f"{node.id}.log")
        try:
            params = scripts.check_params(self.declaration, node.params)
            result = scripts.run_script(self.declaration, files, params, work_dir, log_path)
            adjustments = (
                scripts.check_adjustments(
                    self.declaration,
                    result.params,
                    scripts.dials_programs(default_registry(), EXPERIMENT_TYPE),
                )
                if result.ok
                else {}
            )
        except scripts.ScriptError as e:
            result, adjustments = scripts.ScriptResult(False, error=str(e)), {}
        log = ""
        with contextlib.suppress(OSError), open(log_path) as f:
            log = f.read()
        note = f"[{self.label}] {result.summary or result.error}".rstrip()
        return NodeOutcome(
            StepResult(
                step=node.id,
                output_files={"script_result.json": os.path.join(work_dir, "script_result.json")}
                if result.ok
                else {},
                output_metrics=result.metrics,
                output_descriptors={
                    "label": self.label,
                    "series": result.series,
                    "params": {kind.value: values for kind, values in adjustments.items()},
                },
                log_text=f"{note}\n\n{log}",
            )
        )

    def succeeded(self, result: StepResult) -> bool:
        return bool(result.output_files)


class _ExporterRunner(_StepRunner):
    def dataset(self, inputs: NodeInputs) -> Any:
        name = self.context.dataset_name
        return ExportDataset(
            name=name,
            integrated=[(name, inputs.files["integrated.expt"], inputs.files["integrated.refl"])],
        )

    def succeeded(self, result: StepResult) -> bool:
        return bool(result.output_files)


class _TOFRunner(_StepRunner):
    """A TOF step (tof_steps.py): its input files are all it reads."""

    def dataset(self, inputs: NodeInputs) -> Any:
        return SimpleNamespace(**{k.replace(".", "_"): v for k, v in inputs.files.items()})

    def succeeded(self, result: StepResult) -> bool:
        return bool(result.output_files)


class _ExtraRunner(_StepRunner):
    """One of the xia2 steps around the main ones (extra_steps.py)."""

    def run(self, node: Node, inputs: NodeInputs) -> NodeOutcome:
        context = self.context
        expt_label, refl_label = extra_steps.FILES[self.name]
        args = _phil_args(context.phil_overrides.get(self.name, ""))
        context.used_params[self.name] = dict(a.split("=", 1) for a in args)
        extra = ExtraContext(
            work_dir=context.work_dir,
            tag=context.dataset_name,
            inputs=context.inputs,
            small_molecule=context.small_molecule,
            rescale=context.rescale,
        )
        result = run_extra(
            self.name,
            inputs.files.get(expt_label, ""),
            inputs.files.get(refl_label) if refl_label else None,
            args,
            extra,
        )
        print(extra_steps.summary(result), flush=True)
        return NodeOutcome(_with_notes(result, context.take_notes(self.name), {}))

    def succeeded(self, result: StepResult) -> bool:
        return extra_succeeded(self.name, result)


_RUNNERS: dict[str, type[_StepRunner]] = {
    "import": _ImportRunner,
    "spotfinder": _SpotFinderRunner,
    "indexer": _IndexerRunner,
    "refiner": _RefinerRunner,
    "integrator": _IntegratorRunner,
    "symmetry": _SymmetryRunner,
    "scaler": _ScalerRunner,
    "exporter": _ExporterRunner,
    "cosym": _TOFRunner,
    "lambda_norm": _TOFRunner,
    **{name: _ExtraRunner for name in EXTRA_STEPS},
}


def _make_step(name: str, context: _ChainContext) -> Any:
    work_dir = context.work_dir
    if name in EXTRA_STEPS:
        return None
    if context.experiment_type != EXPERIMENT_TYPE and name != "import":
        implementation = context.implementations.get(name, DIALS)
        return BackendStep(name, implementation, work_dir, {}, context.experiment_type)
    if name in context.implementations:
        implementation = context.implementations[name]
        options = _backend_options(name, implementation, context)
        return BackendStep(name, implementation, work_dir, options)
    if name == "import":
        return ImportStep(work_dir=work_dir)
    if name == "exporter":
        return ExporterStep(work_dir, small_molecule=context.small_molecule)
    if name == "symmetry":
        args = _phil_args(context.phil_overrides.get(name, ""))
        context.used_params[name] = dict(a.split("=", 1) for a in args)
        return _symmetry_step(context, args)
    classes = {
        "spotfinder": SpotFinderStep,
        "indexer": IndexerStep,
        "refiner": RefinerStep,
        "integrator": IntegratorStep,
        "scaler": ScalerStep,
    }
    return classes[name](work_dir=work_dir)


def _backend_options(name: str, implementation: str, context: _ChainContext) -> dict[str, str]:
    """The chain's switches as a backend step's params (README "Pipelines")."""
    if name == "scaler" and implementation == "xds":
        options = {"symmetry": "pointless" if context.determine_symmetry else "correct"}
        if context.resolution_cutoff and context.inputs.d_min is None:
            options["cc_half"] = f"{context.inputs.cc_half:g}"
        return options
    if name == "exporter" and implementation == "ccp4":
        options = {}
        if context.inputs.anomalous:
            options["anomalous"] = "true"
        if context.small_molecule:
            options["small_molecule"] = "true"
        return options
    return {}


def _runner_class(name: str, context: _ChainContext) -> type[_StepRunner]:
    if context.experiment_type != EXPERIMENT_TYPE and name != "import":
        return _TOFRunner
    return _RUNNERS[name]


def run_pipeline(
    pipeline: Pipeline,
    context: _ChainContext,
    on_step_result: OnStepResult | None = None,
    done: dict[str, StepResult] | None = None,
) -> ChainResult:
    """Runs one dataset through pipeline's nodes (see pipeline_walker.walk;
    done: node id -> result of a resumed run's nodes not run again)."""
    names = {node_id: step_name(node_id) for node_id in pipeline.order()}
    script_ids = set(pipeline_scripts(pipeline))
    runners: dict[str, Any] = {
        node_id: _ScriptRunner(pipeline.node(node_id), pipeline, context)
        if node_id in script_ids
        else _runner_class(name, context)(name, _make_step(name, context), context)
        for node_id, name in names.items()
    }
    # Fails fast if the steps don't chain together (as Pipeline.__init__
    # checks before training).
    validate_chain(
        [r.step for nid, r in runners.items() if nid not in script_ids and r.step is not None]
    )

    def on_result(node: Node, result: StepResult) -> None:
        context.results[names[node.id]] = result
        if on_step_result:
            on_step_result(names[node.id], result)

    context.pool = ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn")
    )
    try:
        walked = walk(pipeline, lambda node: runners[node.id], on_result, done)
    finally:
        context.pool.shutdown()
        context.pool = None
    results = {names[node_id]: result for node_id, result in walked.results.items()}
    results.update(walked.extra)
    return ChainResult(
        import_result=results["import"],
        **{f"{name}_result": results.get(name) for name in _RUNNERS if name != "import"},
        script_results={nid: r for nid, r in walked.results.items() if nid in script_ids},
    )


@dataclass
class PlannedDataset:
    """One chain run_pipeline_datasets will execute, resolved before anything runs.

    Resolved up front so a driver can point its log tail at every output
    directory and size its progress bar before the first DIALS job starts.
    """

    name: str
    # What dials.import is given: one image file in per-image mode, the
    # folder's `<dir>/*` glob otherwise (DIALS resolves it, as before).
    image_paths: list[str]
    # The image file (per-image) or folder this dataset came from: the
    # summary's "data location", and in per-image mode how a dataset's
    # experiments are found inside its cohort's joint scaled.expt.
    data_location: str
    # This dataset's own output directory (fixed-name DIALS logs land here).
    output_dir: str
    # Its input folder's cohort label (None for a single folder).
    cohort: str | None
    # Where that cohort's joint dials.scale writes (per-image mode only).
    group_dir: str


def plan_datasets(images_dirs: str | list[str], work_dir: str) -> list[PlannedDataset]:
    """
    Every dataset a pipeline run over `images_dirs` (folders and/or image
    files) will process, in order: one per folder, its images imported
    together by one dials.import (DIALS handles several sweeps and crystals
    in it) and scaled in its own chain. Image files are grouped by their
    folder (only those files; a folder also given whole wins). (Per-image
    datasets, for training, are DiffraProc's per_image.py.)

    With more than one folder each folder gets its own subdirectory
    `work_dir/<cohort label>/`, so folders never share a log. A single folder
    keeps the old layout (its dataset, named "dataset", directly in work_dir).
    """
    images: dict[str, list[str]] = {}
    for path in normalize_image_dirs(images_dirs):
        if os.path.isfile(path):
            folder = os.path.dirname(os.path.abspath(path))
            if images.get(folder) != [os.path.join(folder, "*")]:
                images.setdefault(folder, []).append(path)
        else:
            images[path] = [os.path.join(path, "*")]
    dirs = list(images)
    labels = cohort_labels(dirs)
    group_dirs = {
        label: (os.path.join(work_dir, sub) if label else work_dir)
        for label, sub in zip(labels, output_subdirs(dirs))
    }
    return [
        PlannedDataset(
            name=label or "dataset",
            image_paths=images[d],
            data_location=d,
            output_dir=group_dirs[label],
            cohort=label,
            group_dir=group_dirs[label],
        )
        for d, label in zip(dirs, labels)
    ]


@dataclass
class PerImageResult:
    """What run_pipeline_datasets produces: one entry per planned dataset.

    (The name predates folder mode, where each entry is a whole folder.)
    """

    datasets: list[tuple[str, ChainResult]]
    # dataset name -> the image file (per-image) or folder it was imported
    # from (pipeline_summary's "data location").
    data_paths: dict[str, str] = field(default_factory=dict)
    # The one dials.scale over every dataset of a single folder (per-image
    # with run_scaling): its output_files are the joint scaled.expt/refl,
    # output_metrics the cohort's. Kept for single-folder callers; the
    # general form is cohort_scaler_results.
    cohort_scaler_result: StepResult | None = None
    # One joint scale per input folder, keyed by cohort label (None for a
    # single folder). Empty when there was no cohort scale.
    cohort_scaler_results: dict[str | None, StepResult] = field(default_factory=dict)
    # The dials.cosym/dials.symmetry run before each of those scales, if any.
    cohort_symmetry_results: dict[str | None, StepResult] = field(default_factory=dict)
    # The export of each of those scales (run_export), if any.
    cohort_export_results: dict[str | None, StepResult] = field(default_factory=dict)
    # dataset name -> its PlannedDataset (output dir, cohort, ...).
    plans: dict[str, PlannedDataset] = field(default_factory=dict)
    per_image: bool = True

    @property
    def n_datasets(self) -> int:
        return len(self.datasets)

    @property
    def n_failed(self) -> int:
        return sum(1 for _name, result in self.datasets if not result.ok)

    @property
    def failed_names(self) -> list[str]:
        return [name for name, result in self.datasets if not result.ok]

    @property
    def ok(self) -> bool:
        """True if at least one dataset completed its chain.

        Deliberately not "all of them". An images directory routinely contains
        files that are not independently importable -- an HDF5 `_meta.h5`
        beside the data files is the common case -- and a run that processed
        every real sweep is a success, not a failure. The count and the names
        are reported separately so nothing is hidden.
        """
        return any(result.ok for _name, result in self.datasets)


# (dataset_index, planned_dataset, chain_result) -> None. Called by
# run_pipeline_datasets as each dataset's own chain finishes -- before any
# cohort scale, so a live summary can show it straight away (see
# pipeline_summary.summarize_live_rows).
OnDatasetDone = Callable[[int, PlannedDataset, ChainResult], None]


def run_pipeline_datasets(
    plans: list[PlannedDataset],
    on_step_result: Callable[[str, str, StepResult], None] | None = None,
    on_dataset_start: OnDatasetStart | None = None,
    on_dataset_done: OnDatasetDone | None = None,
    **chain_kwargs: Any,
) -> PerImageResult:
    """
    Runs the chain once per planned dataset (see plan_datasets), each in its
    **own output directory**: output files would not collide (every step
    names them `f"{dataset_name}_..."`), but DIALS writes fixed-name logs into
    its cwd, so datasets sharing one directory would overwrite each other's.

    A dataset whose chain fails does not abort the run -- see PerImageResult.ok.

    chain_kwargs' pipeline (or its run_* switches) is what runs; its resume
    (dataset name -> node id -> result) is each dataset's.
    on_step_result is called as (dataset_name, step_name, result); the rest
    of chain_kwargs is forwarded to run_import_find_index_chain. Build
    `params_providers` once and pass them through: loading a checkpoint is
    the expensive part.
    """
    results: list[tuple[str, ChainResult]] = []
    chain_kwargs = dict(chain_kwargs)
    pipeline = _pop_pipeline(chain_kwargs)
    resume = chain_kwargs.pop("resume", None) or {}
    for index, plan in enumerate(plans):
        os.makedirs(plan.output_dir, exist_ok=True)
        if on_dataset_start:
            on_dataset_start(index, len(plans), plan.name, plan.output_dir)

        step_cb = None
        if on_step_result:

            def step_cb(step_name: str, result: StepResult, _name: str = plan.name) -> None:
                on_step_result(_name, step_name, result)

        try:
            chain_result = run_import_find_index_chain(
                plan.image_paths,
                plan.output_dir,
                dataset_name=plan.name,
                on_step_result=step_cb,
                pipeline=pipeline,
                resume=resume.get(plan.name),
                **chain_kwargs,
            )
        except Exception as exc:  # noqa: BLE001 - one bad file must not kill the run
            print(f"[pipeline] {plan.name} failed: {exc}")
            chain_result = ChainResult(
                import_result=StepResult(step="import", output_files={}, log_text=str(exc))
            )
        results.append((plan.name, chain_result))
        if on_dataset_done:
            try:
                on_dataset_done(index, plan, chain_result)
            except Exception as exc:  # noqa: BLE001 - a reporting hook must not stop the run
                print(f"[pipeline] on_dataset_done failed for {plan.name}: {exc}")

    return PerImageResult(
        datasets=results,
        data_paths={plan.name: plan.data_location for plan in plans},
        plans={plan.name: plan for plan in plans},
        per_image=False,
    )


def _pop_pipeline(chain_kwargs: dict[str, Any]) -> Pipeline:
    """chain_kwargs' pipeline, or the one of its run_* switches (removed)."""
    switches = {
        name: chain_kwargs.pop(name)
        for name in (
            "run_spotfinding",
            "run_indexing",
            "run_refining",
            "run_integrating",
            "run_scaling",
            "run_export",
            "implementations",
        )
        if name in chain_kwargs
    }
    pipeline = chain_kwargs.pop("pipeline", None)
    if pipeline is not None:
        return pipeline
    return pipeline_from_switches(
        **switches, determine_symmetry=chain_kwargs.get("determine_symmetry", True)
    )


def resolve_params(
    step: Any, step_name: str, params: Any, phil_text: str | None, inputs: ProcessingInputs
) -> Any:
    """
    A step's params with xia2's user inputs applied. Precedence, most
    specific last: the inputs, then the node's one-off .phil (it may override
    them); a model prediction (`params`) gets the inputs applied on top,
    since a model tunes processing and knows nothing of the crystal. None
    when nothing applies (the step's own defaults).
    """
    extra = inputs.phil_for(step_name)
    if params is not None:
        if not extra:
            return params
        scope = step._phil_scope
        base = scope.format(python_object=params).as_str()
        return merge_phil_text(scope, f"{base}\n{extra}\n")
    text = "\n".join(t for t in (extra, phil_text) if t)
    return step.parse_params(text) if text else None


def n_experiments(expt_path: str) -> int:
    """Experiments in an .expt file, read as JSON (no DIALS import needed)."""
    import json

    try:
        with open(expt_path) as fh:
            return len(json.load(fh).get("experiment", []))
    except (OSError, ValueError):
        return 0


def _run_or_fail(pool: ProcessPoolExecutor, step: str, fn: Callable, *args: Any) -> StepResult:
    """A sweep-preparation worker whose exception becomes a failed result."""
    try:
        return pool.submit(fn, *args).result()
    except Exception as exc:  # noqa: BLE001 -- a report must not stop the chain
        return StepResult(step=step, log_text=f"{type(exc).__name__}: {exc}")


def _with_notes(result: StepResult, notes: list[str], metrics: dict[str, float]) -> StepResult:
    """Sweep-preparation lines at the head of a step's log, metrics added."""
    if not notes and not metrics:
        return result
    return dataclasses.replace(
        result,
        output_metrics={**result.output_metrics, **metrics},
        log_text="\n".join(notes) + "\n\n" + (result.log_text or ""),
    )


def _tail(text: str | None, n: int = 40) -> str:
    return "\n".join((text or "").rstrip().splitlines()[-n:])


def _symmetry_then_scale(
    pool: ProcessPoolExecutor,
    symmetry_step: SymmetryStep | None,
    scaler_step: ScalerStep,
    datasets: list[ScaleDataset],
    upstreams: list[StepResult | None],
    params: Any,
    tag: str,
    per_dataset_names: bool,
    resolution_cutoff: bool = False,
    inputs: ProcessingInputs | None = None,
    symmetry_result: StepResult | None = None,
    extras: bool = True,
) -> tuple[StepResult, StepResult | None]:
    """
    xia2's scaler order: Laue group and consistent indexing (dials.symmetry
    for one experiment, dials.cosym for several), dials.scale on that, the
    resolution cutoff, then the space group from systematic absences
    (dials.symmetry laue_group=None).

    symmetry_result: the symmetry node's, run already; else symmetry_step
    runs here. With symmetry_step None, or when it fails, scales the P1 integrated data
    exactly as before -- a failed symmetry run makes the result no worse than
    it used to be, and says so at the top of the scaler's log.

    resolution_cutoff: after the scale, estimate the CC1/2 = 0.3 limit and,
    when it lies inside the data, scale again with that d_min (see
    resolution_step.py). Independent of symmetry; a failed estimate or second
    scale keeps the uncut result.

    per_dataset_names: datasets are separate sweeps (a per-image cohort), so
    the scaler's per-wedge metrics are keyed by cosym's surviving experiments.

    inputs (processing_inputs.py): a given d_min replaces the automatic
    cutoff and its criteria set dials.estimate_resolution's; a given space
    group replaces the absence check (dials.reindex space_group=); then
    dials.two_theta_refine for the final cell and, for a cosym cohort,
    dials.correlation_matrix clustering (multi_crystal.py). Their files join
    the result's output_files, their findings its descriptors and log head.
    extras False: none of these after the scale (their own nodes run them,
    extra_steps.py), only the symmetry and the scale.
    Returns (scaler result, symmetry result or None).
    """
    inputs = inputs or ProcessingInputs()
    header: list[str] = list(inputs.summary_lines())

    def scale_p1(scale_params: Any) -> StepResult:
        if len(datasets) > 1:
            return scaler_step.submit_cohort_to_pool(
                pool, datasets, params=scale_params, upstreams=upstreams
            ).result()
        return scaler_step.submit_to_pool(
            pool, datasets[0], params=scale_params, upstream=upstreams[0]
        ).result()

    def with_cutoff(scale: Callable[[Any], StepResult]) -> StepResult:
        scaled = scale(params)
        if not resolution_cutoff or not scaled.output_files:
            return scaled
        if inputs.d_min is not None:
            # xia2: a user d_min is the cutoff; nothing is estimated.
            header.append(f"[resolution] d_min = {inputs.d_min:g} A given; no automatic cutoff")
            return scaled
        scaled_expt = scaled.output_files["scaled.expt"]
        estimate = pool.submit(
            _estimate_resolution,
            scaled_expt,
            scaled.output_files["scaled.refl"],
            os.path.dirname(scaled_expt),
            tag,
            inputs.resolution_args(),
        ).result()
        d_min, line = cutoff_decision(estimate, inputs.resolution_labels())
        if d_min is not None:
            recut = scale(scaler_step.params_with_d_min(params, d_min))
            if recut.output_files:
                recut.output_descriptors["resolution_cutoff"] = d_min
                scaled = recut
            else:
                line += "\n[resolution] the second scale failed; keeping the uncut data\n" + _tail(
                    recut.log_text, 20
                )
        header.append(line)
        print(line.splitlines()[0], flush=True)
        return scaled

    def finish(scaled: StepResult, **changes: Any) -> StepResult:
        scaled = dataclasses.replace(scaled, **changes)
        if scaled.output_files:
            scaled = after_scale(scaled)
        if not header:
            return scaled
        return dataclasses.replace(
            scaled, log_text="\n".join(header) + "\n\n" + (scaled.log_text or "")
        )

    def after_scale(scaled: StepResult) -> StepResult:
        """Two-theta cell refinement on the final scaled data (multi_crystal.py)."""
        files = dict(scaled.output_files)
        descriptors = dict(scaled.output_descriptors)
        if not inputs.is_default:
            descriptors["processing_inputs"] = inputs.to_wire()
        if inputs.two_theta_refine and extras:
            scaled_expt = files["scaled.expt"]
            refined = _run_or_fail(
                pool,
                "two_theta",
                _two_theta_refine,
                scaled_expt,
                files["scaled.refl"],
                os.path.dirname(scaled_expt),
                tag,
            )
            header.append(two_theta_summary(refined))
            print(header[-1].splitlines()[0], flush=True)
            if refined.output_files:
                files.update(refined.output_files)
                descriptors["refined_cell"] = refined.output_descriptors.get("unit_cell")
                descriptors["refined_cell_sd"] = refined.output_descriptors.get("unit_cell_sd")
        return dataclasses.replace(scaled, output_files=files, output_descriptors=descriptors)

    if symmetry_step is None:
        return finish(with_cutoff(scale_p1)), None

    if symmetry_result is None:
        symmetry_result = symmetry_step.submit_cohort_to_pool(
            pool, datasets, upstreams=upstreams, trial_tag=tag
        ).result()
    outcome = SymmetryOutcome.from_result(symmetry_result)
    header.append(outcome.summary_line())
    print(header[-1], flush=True)
    if not outcome.ok:
        header.append(_tail(symmetry_result.log_text))
        return finish(with_cutoff(scale_p1)), symmetry_result

    scale_dataset = dataclasses.replace(
        datasets[0],
        name=tag,
        integrated_expt=outcome.expt,
        integrated_refl=outcome.refl,
        integrated_expts=[outcome.expt],
        integrated_refls=[outcome.refl],
        dataset_names=list(outcome.dataset_names) if per_dataset_names else None,
    )
    scaled = with_cutoff(
        lambda scale_params: scaler_step.submit_to_pool(
            pool, scale_dataset, params=scale_params
        ).result()
    )
    descriptors = dict(scaled.output_descriptors)
    descriptors["laue_group"] = outcome.laue_group
    descriptors["symmetry_excluded"] = list(outcome.excluded)
    output_files = dict(scaled.output_files)
    if not extras:
        descriptors["space_group"] = outcome.space_group
        return finish(
            scaled, output_files=output_files, output_descriptors=descriptors
        ), symmetry_result
    if inputs.cluster_sweeps and outcome.program == "dials.cosym":
        clusters = _run_or_fail(
            pool,
            "clusters",
            _cluster_sweeps,
            outcome.expt,
            outcome.refl,
            os.path.dirname(outcome.expt),
            tag,
        )
        header.append(clusters_summary(clusters))
        print(header[-1].splitlines()[0], flush=True)
        output_files.update(clusters.output_files)
        if "sweep_clusters" in clusters.output_descriptors:
            descriptors["sweep_clusters"] = clusters.output_descriptors["sweep_clusters"]
    if scaled.output_files and inputs.space_group:
        # The user's space group, as xia2 uses it, in place of the absences.
        given = _run_or_fail(
            pool,
            "space_group",
            _reindex_space_group,
            scaled.output_files["scaled.expt"],
            scaled.output_files["scaled.refl"],
            os.path.dirname(scaled.output_files["scaled.expt"]),
            tag,
            inputs.space_group,
        )
        if given.output_files:
            output_files.update(given.output_files)
            descriptors["space_group"] = given.output_descriptors.get("space_group", "")
            header.append(f"[symmetry] space group given: {descriptors['space_group']}")
        else:
            descriptors["space_group"] = outcome.space_group
            header.append(
                f"[symmetry] could not apply the given space group {inputs.space_group}; "
                f"keeping {outcome.space_group}\n{_tail(given.log_text, 20)}"
            )
        print(header[-1].splitlines()[0], flush=True)
    elif scaled.output_files:
        absences = symmetry_step.submit_absences(
            pool, scaled, os.path.dirname(scaled.output_files["scaled.expt"]), tag
        ).result()
        if absences.output_files:
            output_files.update(absences.output_files)
            space_group = absences.output_descriptors.get("space_group", "")
            descriptors["space_group"] = space_group
            tested = " (screw axes and glide planes)" if symmetry_step.small_molecule else ""
            header.append(f"[symmetry] space group from systematic absences{tested}: {space_group}")
        else:
            descriptors["space_group"] = outcome.space_group
            header.append(
                "[symmetry] systematic-absence check failed; keeping "
                f"{outcome.space_group}\n{_tail(absences.log_text, 20)}"
            )
        print(header[-1].splitlines()[0], flush=True)
    return finish(
        scaled, output_files=output_files, output_descriptors=descriptors
    ), symmetry_result


def _read_unit_cell(
    expt_path: str | None,
) -> tuple[float, float, float, float, float, float] | None:
    """The first crystal's unit cell in an .expt, or None (missing/unreadable)."""
    if not expt_path:
        return None
    from dxtbx.model.experiment_list import ExperimentListFactory

    try:
        experiments = ExperimentListFactory.from_json_file(expt_path, check_format=False)
        return tuple(float(v) for v in experiments[0].crystal.get_unit_cell().parameters())
    except Exception as exc:  # noqa: BLE001 - only feeds an observation
        print(f"[pipeline] could not read unit cell from {expt_path}: {exc}")
        return None


def _scale_dataset(name: str, chain: ChainResult) -> ScaleDataset:
    """
    A cohort member as the scaler sees it in training: its own image count,
    oscillation and wavelength (off its imported.expt) and its refined cell.
    A bare ScaleDataset(name) defaults to n_images=1 and no cell, which is
    not an input the scaler model was ever trained on.
    """
    imported = (
        chain.import_result.output_files.get("imported.expt") if chain.import_result else None
    )
    n_images, oscillation_deg, wavelength = (
        read_expt_scalars(imported) if imported else (1, 0.0, 1.0)
    )
    refined = (
        chain.refiner_result.output_files.get("refined.expt") if chain.refiner_result else None
    )
    return ScaleDataset(
        name=name,
        n_images=n_images,
        oscillation_deg=oscillation_deg,
        wavelength=wavelength,
        expected_unit_cell=_read_unit_cell(refined),
    )
