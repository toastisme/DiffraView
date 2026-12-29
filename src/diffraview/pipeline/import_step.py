"""
Concrete DIALS import DataProcessingStep: raw images -> imported.expt via
`dials.import`.

First step in a pipeline chain — no upstream input_files requirement and no
tunable params (fixed config), so it pairs with NullPolicy/NullTrainer if
wired into an Agent; most pipelines will just call submit_to_pool directly
with params=None. See spotfinder_step.py/indexer_step.py for the RL-tunable
steps that chain after this one.

"""

from __future__ import annotations

import os
from concurrent.futures import Future, ProcessPoolExecutor
from dataclasses import dataclass
from typing import Any

from .dataset_discovery import dataset_output_dir
from .dials_utils import run_dials_command
from .step import DataProcessingStep, StepResult


@dataclass
class ImportDataset:
    """One raw dataset to import. image_paths are the raw image file(s) (or a
    template/glob DIALS can resolve) passed straight to `dials.import`."""

    name: str
    image_paths: list[str]
    # Training only: this dataset's output subdirectory under the step's
    # work_dir -- its input folder's path below the inputs' shared root
    # (dataset_discovery.output_subdirs), e.g. "A/rotations".
    # None writes to work_dir itself (pipeline runs, which are per dataset).
    output_subdir: str | None = None


class ImportStep(DataProcessingStep):
    """DIALS import step. See module docstring."""

    def __init__(self, work_dir: str, reuse_existing: bool = False):
        # Absolute so worker functions' os.path.join(work_dir, ...) output
        # paths stay correct regardless of subprocess cwd (run_dials_command
        # runs with cwd=work_dir; a relative work_dir would otherwise get
        # doubled up against that cwd).
        self._work_dir = os.path.abspath(work_dir)
        # Training sets this: dials.import over a large training set is a
        # long start-up, and a re-run in the same work dir would repeat it
        # for files it already imported. An existing
        # `<dataset>_imported.expt` is then taken as valid as-is -- it is
        # not re-checked against the images. Pipeline runs leave it off.
        self._reuse_existing = reuse_existing

    @property
    def name(self) -> str:
        return "import"

    @property
    def input_files(self) -> set[str]:
        return set()

    @property
    def output_files(self) -> set[str]:
        return {"imported.expt"}

    def default_params(self) -> Any:
        """No tunable params — fixed config, runs with dials.import's own defaults."""
        return None

    def submit_to_pool(
        self,
        pool: ProcessPoolExecutor,
        dataset: ImportDataset,
        params: Any = None,
        upstream: StepResult | None = None,
    ) -> Future[StepResult]:
        if self._reuse_existing:
            existing = imported_expt_path(dataset_output_dir(self._work_dir, dataset), dataset.name)
            if os.path.isfile(existing):
                done: Future[StepResult] = Future()
                done.set_result(
                    StepResult(
                        step="import",
                        output_files={"imported.expt": existing},
                        log_text=f"Reused existing {os.path.basename(existing)}; import skipped.",
                    )
                )
                return done
        return pool.submit(
            _run_import,
            dataset.image_paths,
            dataset_output_dir(self._work_dir, dataset),
            dataset.name,
        )


def imported_expt_path(work_dir: str, dataset_name: str) -> str:
    """Where dials.import writes a dataset's experiments (see _run_import)."""
    return os.path.join(work_dir, f"{dataset_name}_imported.expt")


def _run_import(image_paths: list[str], work_dir: str, dataset_name: str) -> StepResult:
    """
    Module-level so it's picklable under ProcessPoolExecutor(mp_context='spawn').

    Runs dials.import as a subprocess via the shared run_dials_command runner
    (dials_utils.py), same as the spotfinder/indexer steps.
    """
    os.makedirs(work_dir, exist_ok=True)
    imported_expt = imported_expt_path(work_dir, dataset_name)

    success, stdout, stderr = run_dials_command(
        ["dials.import", *image_paths, f"output.experiments={imported_expt}"],
        work_dir,
    )

    # run_dials_command's success heuristic scans for known failure
    # messages, which won't catch every silent failure mode (e.g. a
    # dxtbx/format WARN with no output actually written) — cheaply confirm
    # the expected output file exists before declaring success.
    if not success or not os.path.isfile(imported_expt):
        return StepResult(step="import", log_text=stdout + stderr)

    return StepResult(
        step="import",
        output_files={"imported.expt": imported_expt},
        log_text=stdout,
    )
