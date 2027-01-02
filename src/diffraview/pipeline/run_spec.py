"""A pipeline run: what the run process (run.py) is given, as one JSON file."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from typing import Any

from diffralib.kinds import ExperimentType
from diffralib.pipeline import Pipeline

from .processing_inputs import ProcessingInputs
from .sweep_prep import SweepPrepOptions


@dataclass
class RunSpec:
    run_id: str
    work_dir: str
    image_dirs: list[str]
    pipeline: dict  # Pipeline.to_json()
    # Node id -> .phil text
    phil_overrides: dict[str, str] = field(default_factory=dict)
    determine_symmetry: bool = True
    resolution_cutoff: bool = True
    small_molecule: bool = False
    sweep_prep: dict = field(default_factory=dict)  # SweepPrepOptions fields
    inputs: dict | None = None  # ProcessingInputs.to_wire()
    # Node id -> model file, predicted by params_provider ("module:function")
    models: dict[str, str] = field(default_factory=dict)
    params_provider: str | None = None
    predict_samples: int = 1
    # None: steps run directly; else {"type": "slurm", ...SlurmOptions}
    step_executor: dict | None = None
    # The app recorded as having made the folders
    origin: str = "diffraview"
    # The images' (ROTATION or TOF), which decides how the steps run
    experiment_type: str = ExperimentType.ROTATION.value
    # Nodes not run again (a resumed run's, or an import already done):
    # dataset name -> node id -> its status entry (run.step_result_json)
    resume: dict[str, dict[str, dict]] = field(default_factory=dict)
    # The xia2 steps run only as their own nodes (DiffraView's runs)
    extras_as_nodes: bool = False

    def load_pipeline(self) -> Pipeline:
        return Pipeline.from_json(self.pipeline)

    def data_type(self) -> ExperimentType:
        return ExperimentType(self.experiment_type)

    def sweep_prep_options(self) -> SweepPrepOptions:
        return SweepPrepOptions(**self.sweep_prep)

    def processing_inputs(self) -> ProcessingInputs:
        return ProcessingInputs.from_wire(self.inputs)

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> RunSpec:
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)

    @classmethod
    def read(cls, path: str) -> RunSpec:
        with open(path) as f:
            return cls.from_json(json.load(f))


def run_dir(work_dir: str, run_id: str, paths=os.path) -> str:
    """Where a run's spec, status and launch log are kept (paths: posixpath
    for another host)."""
    return paths.join(work_dir, ".diffraview", run_id)


def spec_path(folder: str, paths=os.path) -> str:
    return paths.join(folder, "spec.json")


def status_path(folder: str, paths=os.path) -> str:
    return paths.join(folder, "status.json")


def launch_log_path(folder: str, paths=os.path) -> str:
    return paths.join(folder, "launch.log")


def resume_entries(
    old: RunSpec, status: dict, pipeline: Pipeline, phil_overrides: dict[str, str]
) -> dict[str, dict[str, dict]]:
    """
    A RunSpec.resume for running pipeline again where old ran (status: its
    status file): per dataset, the nodes that succeeded, are unchanged (kind,
    program, params, .phil, inputs) and read only from such nodes.
    """
    before = old.load_pipeline()

    def unchanged(node_id: str) -> bool:
        if not before.has_node(node_id):
            return False
        a, b = before.node(node_id), pipeline.node(node_id)
        return (
            (a.kind, a.implementation, a.params) == (b.kind, b.implementation, b.params)
            and old.phil_overrides.get(node_id) == phil_overrides.get(node_id)
            and sorted(map(_edge_key, before.inputs_of(node_id)))
            == sorted(map(_edge_key, pipeline.inputs_of(node_id)))
        )

    resume: dict[str, dict[str, dict]] = {}
    for dataset in status.get("dataset_names") or []:
        entries = {
            e["node"]: e
            for e in (status.get("steps") or {}).values()
            if e.get("dataset") == dataset and e.get("ok")
        }
        done: dict[str, dict] = {}
        for node_id in pipeline.order():
            sources = {e.source for e in pipeline.inputs_of(node_id)}
            if node_id in entries and unchanged(node_id) and sources <= set(done):
                done[node_id] = entries[node_id]
        if done:
            resume[dataset] = done
    return resume


def _edge_key(edge) -> tuple[str, str, str]:
    return (edge.source, edge.source_slot, edge.target_slot)
