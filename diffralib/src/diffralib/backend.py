"""
What each processing program implements: the commands that run a step, and
reading back what they wrote as DIALS artefacts. Running the commands is the
app's job (DiffraView runs them async, DiffraProc in a pool).
"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from .kinds import ExperimentType, StepKind
from .record import Artefact


@dataclass(frozen=True)
class StepInputs:
    # Input slot -> path, e.g. {"experiments": ..., "reflections": ...}
    files: Mapping[str, str] = field(default_factory=dict)
    images: tuple[str, ...] = ()


@dataclass(frozen=True)
class Command:
    argv: tuple[str, ...]
    # Files (relative to the work dir) it must write for the next to run
    writes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Invocation:
    kind: StepKind
    # Run in order in work_dir; the last is the step itself
    commands: tuple[Command, ...]
    work_dir: str
    inputs: StepInputs
    # Removed once the commands have run
    temporary: tuple[str, ...] = ()
    experiment_type: ExperimentType | None = None
    node: str | None = None


@dataclass
class StepResult:
    success: bool
    output: str
    # Output slot -> artefact, paths relative to the work dir when inside it
    artefacts: dict[str, Artefact] = field(default_factory=dict)
    command: list[str] | None = None


class Backend(ABC):
    """
    One program's steps. Every backend reads and writes DIALS .expt/.refl
    files, so steps of different backends can follow each other. Methods take
    the node id as well as the kind, as two nodes of one kind need their own
    log files.
    """

    implementation: str

    @abstractmethod
    def supports(self, kind: StepKind, experiment_type: ExperimentType | None) -> bool: ...

    @abstractmethod
    def build(
        self,
        kind: StepKind,
        inputs: StepInputs,
        params: dict,
        work_dir: str,
        experiment_type: ExperimentType | None,
        node: str | None = None,
    ) -> Invocation:
        """Commands that run kind. params are checked with check_params first."""

    @abstractmethod
    def collect(self, invocation: Invocation, stdout: str, stderr: str) -> StepResult:
        """The result once the last command has run (converted to DIALS files)."""

    def log_file(
        self, kind: StepKind, experiment_type: ExperimentType | None, node: str | None = None
    ) -> str | None:
        """Log written while kind runs (relative to the work dir)."""
        return None

    def log_files(
        self, kind: StepKind, experiment_type: ExperimentType | None, node: str | None = None
    ) -> list[str]:
        """Logs of kind, shown with its result and removed when it is reset."""
        log = self.log_file(kind, experiment_type, node)
        return [log] if log else []

    def report_file(
        self, kind: StepKind, experiment_type: ExperimentType | None, node: str | None = None
    ) -> str | None:
        """HTML report kind writes, if any."""
        return None

    def check_params(
        self, kind: StepKind, params: dict, experiment_type: ExperimentType | None
    ) -> None:
        """
        Raises ValueError if params are not safe to run kind with. A backend
        that cannot check them accepts none.
        """
        if params:
            raise ValueError(f"{self.implementation} cannot check parameters")

    def param_definitions(
        self,
        kind: StepKind,
        experiment_type: ExperimentType | None,
        hidden: tuple[str, ...] = (),
        exclude: Sequence[str] = (),
    ) -> list[dict]:
        """
        Parameters of kind a user can search for, except those starting with
        any of hidden and those named in exclude.
        """
        return []


def missing_output(command: Command, work_dir: str) -> str | None:
    """The first file command should have written but did not."""
    for name in command.writes:
        if not os.path.isfile(os.path.join(work_dir, name)):
            return name
    return None


def remove_temporary(invocation: Invocation) -> None:
    for name in invocation.temporary:
        path = os.path.join(invocation.work_dir, name)
        if os.path.isfile(path):
            os.remove(path)


def run(
    backend: Backend,
    invocation: Invocation,
    execute: Callable[[list[str], str], tuple[str, str]],
) -> StepResult:
    """
    Run invocation with execute(argv, cwd) -> (stdout, stderr). Apps that run
    commands async follow the same steps.
    """
    try:
        for command in invocation.commands[:-1]:
            stdout, stderr = execute(list(command.argv), invocation.work_dir)
            if missing_output(command, invocation.work_dir):
                return StepResult(False, stderr or stdout, command=list(command.argv))
        stdout, stderr = execute(list(invocation.commands[-1].argv), invocation.work_dir)
    finally:
        remove_temporary(invocation)
    return backend.collect(invocation, stdout, stderr)


def relative_to(path: str, folder: str) -> str:
    """path relative to folder if it is inside it."""
    if not os.path.isabs(path):
        return path
    try:
        rel = os.path.relpath(path, folder)
    except ValueError:  # different drive on Windows
        return path
    return path if rel.startswith("..") else rel
