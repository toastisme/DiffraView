"""
The run record in a dataset's processing folder: the pipeline it follows and
what each node's last run produced. Written and read by every app.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .pipeline import Pipeline
from .kinds import ArtefactType, DataKind, ExperimentType, Stage, StepKind

RECORD_FILENAME = "diffraview_state.json"
VERSION = 2


class RunStatus(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass
class Artefact:
    type: ArtefactType
    # Relative to the record's folder when inside it
    path: str
    # The same data in a program's own format, e.g. {"xds": "xds/SPOT.XDS"},
    # so steps of that program can follow each other without converting
    native: dict[str, str] = field(default_factory=dict)

    def to_json(self) -> dict:
        data = {"type": self.type.to_json(), "path": self.path}
        if self.native:
            data["native"] = dict(self.native)
        return data

    @classmethod
    def from_json(cls, data: dict) -> Artefact:
        return cls(ArtefactType.from_json(data["type"]), data["path"], dict(data.get("native", {})))


@dataclass
class Cohort:
    """The datasets a cohort step (e.g. scaling) processed together."""

    name: str
    datasets: list[str] = field(default_factory=list)
    # Folder holding the cohort's own files and record
    folder: str | None = None

    def to_json(self) -> dict:
        return {"name": self.name, "datasets": list(self.datasets), "folder": self.folder}

    @classmethod
    def from_json(cls, data: dict) -> Cohort:
        return cls(data["name"], list(data.get("datasets", [])), data.get("folder"))


@dataclass
class Run:
    """A node's last run."""

    node: str
    kind: StepKind
    implementation: str
    status: RunStatus = RunStatus.SUCCEEDED
    params: dict[str, str] = field(default_factory=dict)
    command: list[str] | None = None
    artefacts: dict[str, Artefact] = field(default_factory=dict)
    metrics: dict[str, float] = field(default_factory=dict)
    log: str | None = None
    cohort: Cohort | None = None

    @property
    def succeeded(self) -> bool:
        return self.status == RunStatus.SUCCEEDED

    def artefact(self, kind: DataKind) -> Artefact | None:
        return next((a for a in self.artefacts.values() if a.type.kind == kind), None)

    def to_json(self) -> dict:
        data = {
            "kind": self.kind.value,
            "implementation": self.implementation,
            "status": self.status.value,
            "params": dict(self.params),
            "command": self.command,
            "artefacts": {slot: a.to_json() for slot, a in self.artefacts.items()},
            "metrics": dict(self.metrics),
            "log": self.log,
        }
        if self.cohort is not None:
            data["cohort"] = self.cohort.to_json()
        return data

    @classmethod
    def from_json(cls, node: str, data: dict) -> Run:
        cohort = data.get("cohort")
        return cls(
            node=node,
            kind=StepKind(data["kind"]),
            implementation=data["implementation"],
            status=RunStatus(data.get("status", RunStatus.SUCCEEDED.value)),
            params=dict(data.get("params", {})),
            command=data.get("command"),
            artefacts={s: Artefact.from_json(a) for s, a in data.get("artefacts", {}).items()},
            metrics=dict(data.get("metrics", {})),
            log=data.get("log"),
            cohort=Cohort.from_json(cohort) if cohort else None,
        )


@dataclass
class Origin:
    """The app and run that made the folder."""

    app: str
    dataset: str | None = None
    # Root folder of the app's run, e.g. a DiffraProc work_dir
    work_dir: str | None = None

    def to_json(self) -> dict:
        return {"app": self.app, "dataset": self.dataset, "work_dir": self.work_dir}

    @classmethod
    def from_json(cls, data: dict) -> Origin:
        return cls(data["app"], data.get("dataset"), data.get("work_dir"))


@dataclass
class Record:
    pipeline: Pipeline | None = None
    runs: dict[str, Run] = field(default_factory=dict)
    experiment_type: ExperimentType | None = None
    origin: Origin | None = None
    # App-owned state kept as is (DiffraView: descriptions, source, mask)
    extras: dict[str, Any] = field(default_factory=dict)

    def run(self, node_id: str) -> Run | None:
        return self.runs.get(node_id)

    def succeeded(self, node_id: str) -> bool:
        run = self.runs.get(node_id)
        return run is not None and run.succeeded

    def set_run(self, run: Run) -> None:
        self.runs[run.node] = run

    def clear(self, node_ids) -> None:
        for node_id in node_ids:
            self.runs.pop(node_id, None)

    def to_json(self) -> dict:
        data: dict[str, Any] = {"version": VERSION}
        if self.experiment_type is not None:
            data["experiment_type"] = self.experiment_type.value
        if self.origin is not None:
            data["origin"] = self.origin.to_json()
        if self.pipeline is not None:
            data["pipeline"] = self.pipeline.to_json()
        data["runs"] = {node: run.to_json() for node, run in self.runs.items()}
        data.update(self.extras)
        return data

    @classmethod
    def from_json(cls, data: dict) -> Record:
        version = data.get("version", 1)
        if version == 1:
            return _from_v1(data)
        if version > VERSION:
            raise ValueError(f"Record version {version} is newer than {VERSION}")
        known = {"version", "experiment_type", "origin", "pipeline", "runs"}
        experiment_type = data.get("experiment_type")
        origin = data.get("origin")
        pipeline = data.get("pipeline")
        return cls(
            pipeline=Pipeline.from_json(pipeline) if pipeline else None,
            runs={node: Run.from_json(node, run) for node, run in data.get("runs", {}).items()},
            experiment_type=ExperimentType(experiment_type) if experiment_type else None,
            origin=Origin.from_json(origin) if origin else None,
            extras={k: v for k, v in data.items() if k not in known},
        )


def save(folder: str, record: Record) -> str:
    path = os.path.join(folder, RECORD_FILENAME)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(record.to_json(), f, indent=4)
    os.replace(tmp, path)
    return path


def load(folder: str) -> Record | None:
    """The folder's record, or None if it has none."""
    path = os.path.join(folder, RECORD_FILENAME)
    if not os.path.isfile(path):
        return None
    with open(path) as f:
        return Record.from_json(json.load(f))


def relative_path(path: str, folder: str) -> str:
    """path relative to folder if inside it, else unchanged; '/' separators."""
    if not os.path.isabs(path):
        return path.replace(os.sep, "/")
    try:
        rel = os.path.relpath(path, folder)
    except ValueError:  # another drive on Windows
        return path
    return path if rel.startswith("..") else rel.replace(os.sep, "/")


def absolute_path(path: str, folder: str) -> str:
    return path if os.path.isabs(path) else os.path.normpath(os.path.join(folder, path))


# Version 1: DiffraView's {step id: {backend, args, command, outputs: {expt, refl}}}
V1_STEPS: dict[str, tuple[StepKind, Stage | None, Stage | None]] = {
    "import": (StepKind.IMPORT, Stage.IMPORTED, None),
    "find_spots": (StepKind.FIND_SPOTS, Stage.IMPORTED, Stage.STRONG),
    "index": (StepKind.INDEX, Stage.INDEXED, Stage.INDEXED),
    "refine_bravais_settings": (StepKind.REFINE_BRAVAIS_SETTINGS, None, None),
    "reindex": (StepKind.REINDEX, Stage.INDEXED, Stage.INDEXED),
    "refine": (StepKind.REFINE, Stage.REFINED, Stage.REFINED),
    "integrate": (StepKind.INTEGRATE, Stage.INTEGRATED, Stage.INTEGRATED),
    "symmetry": (StepKind.SYMMETRY, Stage.SYMMETRISED, Stage.SYMMETRISED),
    "apply_symmetry": (StepKind.APPLY_SYMMETRY, Stage.SYMMETRISED, Stage.SYMMETRISED),
    "cosym": (StepKind.COSYM, Stage.SYMMETRISED, Stage.SYMMETRISED),
    "lambda_norm": (StepKind.LAMBDA_NORM, Stage.SYMMETRISED, Stage.SYMMETRISED),
    "scale": (StepKind.SCALE, Stage.SCALED, Stage.SCALED),
    "export_scaled": (StepKind.EXPORT, Stage.SCALED, Stage.SCALED),
    "merge": (StepKind.MERGE, Stage.SCALED, Stage.SCALED),
    "export": (StepKind.EXPORT, Stage.INTEGRATED, Stage.INTEGRATED),
    "estimate_gain": (StepKind.ESTIMATE_GAIN, Stage.IMPORTED, None),
    "detect_blanks": (StepKind.DETECT_BLANKS, Stage.IMPORTED, Stage.STRONG),
    "search_beam_position": (StepKind.SEARCH_BEAM_POSITION, Stage.IMPORTED, Stage.STRONG),
    "check_indexing_symmetry": (StepKind.CHECK_INDEXING_SYMMETRY, Stage.INDEXED, Stage.INDEXED),
    "cluster": (StepKind.CLUSTER, Stage.SYMMETRISED, Stage.SYMMETRISED),
    "estimate_resolution": (StepKind.ESTIMATE_RESOLUTION, Stage.SCALED, Stage.SCALED),
    "space_group": (StepKind.SPACE_GROUP, Stage.SCALED, Stage.SCALED),
    "two_theta_refine": (StepKind.TWO_THETA_REFINE, Stage.SCALED, Stage.SCALED),
}

V1_KEYS = {"version", "steps"}


def _from_v1(data: dict) -> Record:
    runs = {}
    for step_id, step in data.get("steps", {}).items():
        kind, expt_stage, refl_stage = V1_STEPS[step_id]
        outputs = step.get("outputs") or {}
        artefacts = {}
        if outputs.get("expt"):
            artefacts["experiments"] = Artefact(
                ArtefactType(DataKind.EXPERIMENTS, expt_stage), outputs["expt"]
            )
        if outputs.get("refl"):
            artefacts["reflections"] = Artefact(
                ArtefactType(DataKind.REFLECTIONS, refl_stage), outputs["refl"]
            )
        runs[step_id] = Run(
            node=step_id,
            kind=kind,
            implementation=step["backend"].lower(),
            params=dict(step.get("args") or {}),
            command=step.get("command"),
            artefacts=artefacts,
        )
    return Record(runs=runs, extras={k: v for k, v in data.items() if k not in V1_KEYS})
