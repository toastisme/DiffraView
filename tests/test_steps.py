"""
Step bookkeeping in ActiveFile, without the server: recovering folders made
before manifests, and steps run by different backends following each other.
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from diffralib import backend as lib
from diffralib.kinds import Stage, StepKind, experiments, reflections
from diffralib.pipeline import Node, Pipeline
from diffralib.record import Artefact
from diffralib.registry import default_registry

from diffraview import active_file as active_file_module
from diffraview.active_file import ActiveFile
from diffraview.algorithm_status import AlgorithmStatus
from diffraview.app_types import SoftwareBackend, Status
from diffraview.processing.backend import Backend
from diffraview.processing.manifest import MANIFEST_FILENAME
from diffraview.processing.steps import StepId, StepOutputs
from diffraview.utils import add_environment_to_path


def dials(command, *args, cwd):
    # As the server runs them: found on PATH, via shutil.which on Windows
    add_environment_to_path()
    exe = shutil.which(command) or command
    subprocess.run([exe, *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture(scope="session")
def dials_refined_dir(tmp_path_factory, sxd_nacl_nxs):
    """Processing dir made by running dials.* directly, up to refine."""
    folder = tmp_path_factory.mktemp("dials_refined")
    dials("dials.import", str(sxd_nacl_nxs), cwd=folder)
    dials("dials.find_spots", "imported.expt", cwd=folder)
    dials(
        "dials.index",
        "imported.expt",
        "strong.refl",
        "joint_indexing=True",
        cwd=folder,
    )
    dials(
        "dials.refine",
        "indexed.expt",
        "indexed.refl",
        "refinement.parameterisation.goniometer.fix=all",
        cwd=folder,
    )
    return folder


@pytest.fixture
def processing_dir(dials_refined_dir, tmp_path):
    folder = tmp_path / "processing"
    shutil.copytree(dials_refined_dir, folder)
    return folder


def open_folder(folder):
    return ActiveFile(
        file_dir=None,
        filenames=None,
        file_key="test",
        software_backend="DIALS",
        processing_dir=str(folder),
    )


class FakeXDS(lib.Backend):
    """Refines by copying its inputs into xds/, as a converting backend would."""

    implementation = "xds"

    def supports(self, kind, experiment_type):
        return kind == StepKind.REFINE

    def log_files(self, kind, experiment_type, node=None):
        return ["xds/fake.log"]

    def build(self, kind, inputs, params, work_dir, experiment_type, node=None):
        script = (
            "import os, shutil, sys; os.makedirs('xds', exist_ok=True); "
            "[shutil.copy(f, os.path.join('xds', 'refined' + os.path.splitext(f)[1])) "
            "for f in sys.argv[1:]]"
        )
        files = (inputs.files["experiments"], inputs.files["reflections"])
        return lib.Invocation(
            kind, (lib.Command((sys.executable, "-c", script, *files)),), work_dir, inputs
        )

    def collect(self, invocation, stdout, stderr):
        return lib.StepResult(
            True,
            "refined",
            {
                "experiments": Artefact(experiments(Stage.REFINED), "xds/refined.expt"),
                "reflections": Artefact(reflections(Stage.REFINED), "xds/refined.refl"),
            },
            list(invocation.commands[-1].argv),
        )


@pytest.fixture
def fake_xds(monkeypatch):
    real_get_backend = active_file_module.get_backend

    def get_backend(name):
        if name == SoftwareBackend.XDS:
            return Backend(SoftwareBackend.XDS, FakeXDS())
        return real_get_backend(name)

    monkeypatch.setattr(active_file_module, "get_backend", get_backend)


def test_legacy_folder_recovered(processing_dir):
    af = open_folder(processing_dir)

    assert af.get_last_successful_step() == StepId.REFINE
    assert Path(af.current_expt_file) == processing_dir / "refined.expt"
    assert Path(af.current_refl_file) == processing_dir / "refined.refl"
    assert af.steps[StepId.INDEX].backend == SoftwareBackend.DIALS
    inputs = af.step_inputs(StepId.INTEGRATE)
    assert Path(inputs.expt) == processing_dir / "refined.expt"
    assert not (processing_dir / MANIFEST_FILENAME).exists()


def test_step_run_by_other_backend(processing_dir, fake_xds):
    af = open_folder(processing_dir)

    asyncio.run(af.run(StepId.REFINE, SoftwareBackend.XDS))

    assert af.last_algorithm_status == AlgorithmStatus.finished
    refine = af.steps[StepId.REFINE]
    assert refine.backend == SoftwareBackend.XDS
    assert Path(af.current_refl_file) == processing_dir / "xds/refined.refl"
    # The DIALS refine output it replaced is removed
    assert not (processing_dir / "refined.refl").exists()
    # The next step reads the XDS step's files
    inputs = af.step_inputs(StepId.INTEGRATE)
    assert Path(inputs.expt) == processing_dir / "xds/refined.expt"

    with open(processing_dir / MANIFEST_FILENAME) as f:
        record = json.load(f)
    assert record["runs"]["refine"]["implementation"] == "xds"
    assert record["runs"]["index"]["implementation"] == "dials"
    assert record["pipeline"]["nodes"][0]["id"] == "import"

    reopened = open_folder(processing_dir)
    assert reopened.steps[StepId.REFINE].backend == SoftwareBackend.XDS
    assert reopened.get_last_successful_step() == StepId.REFINE
    assert Path(reopened.current_refl_file) == processing_dir / "xds/refined.refl"


def test_rerunning_step_resets_later_steps(processing_dir, fake_xds):
    af = open_folder(processing_dir)
    asyncio.run(af.run(StepId.REFINE, SoftwareBackend.XDS))

    # Refine reads reindex's files once it has run, else index's
    assert Path(af.step_inputs(StepId.REFINE).refl) == processing_dir / "indexed.refl"
    shutil.copy(processing_dir / "indexed.expt", processing_dir / "reindexed.expt")
    shutil.copy(processing_dir / "indexed.refl", processing_dir / "reindexed.refl")
    af.set_step_outputs(StepId.REINDEX, StepOutputs("reindexed.expt", "reindexed.refl"))
    assert Path(af.step_inputs(StepId.REFINE).refl) == processing_dir / "reindexed.refl"
    assert open_folder(processing_dir).steps[StepId.REINDEX].outputs.refl == "reindexed.refl"

    af._post_process_algorithm(StepId.INDEX, {})

    assert af.steps[StepId.REFINE].outputs is None
    assert af.steps[StepId.REINDEX].outputs is None
    assert not (processing_dir / "xds/refined.refl").exists()
    assert not (processing_dir / "reindexed.refl").exists()
    assert af.get_last_successful_step() == StepId.INDEX


def test_unsupported_step_fails(processing_dir, fake_xds):
    af = open_folder(processing_dir)

    asyncio.run(af.run(StepId.INDEX, SoftwareBackend.XDS))

    assert af.last_algorithm_status == AlgorithmStatus.failed
    assert af.steps[StepId.INDEX].status == Status.Failed
    assert "XDS cannot run index" in af.steps[StepId.INDEX].log
    assert af.steps[StepId.INDEX].backend == SoftwareBackend.DIALS


def test_unavailable_backend_fails(processing_dir, monkeypatch):
    monkeypatch.setattr("diffralib.mantid.driver.mantid_python", lambda: None)
    af = open_folder(processing_dir)

    asyncio.run(af.run(StepId.REFINE, "MANTID"))

    assert af.last_algorithm_status == AlgorithmStatus.failed
    assert af.steps[StepId.REFINE].log == "MANTID is not available"


def _fake_integrate_and_export(af, processing_dir):
    """Record integrate and export results (copies of the refine files)."""
    shutil.copy(processing_dir / "refined.expt", processing_dir / "integrated.expt")
    shutil.copy(processing_dir / "refined.refl", processing_dir / "integrated.refl")
    for step_id in (StepId.INTEGRATE, StepId.EXPORT):
        af.steps[step_id].backend = SoftwareBackend.DIALS
        af.steps[step_id].outputs = StepOutputs("integrated.expt", "integrated.refl")
    af._save_manifest()


def test_rerunning_find_spots_resets_export(processing_dir):
    af = open_folder(processing_dir)
    _fake_integrate_and_export(af, processing_dir)

    af._post_process_algorithm(StepId.FIND_SPOTS, {})

    assert af.steps[StepId.EXPORT].outputs is None
    assert not (processing_dir / "integrated.refl").exists()
    assert af.get_last_successful_step() == StepId.FIND_SPOTS


def test_step_without_input_results_forgotten(processing_dir):
    # As left by re-running find spots before it also reset export
    af = open_folder(processing_dir)
    _fake_integrate_and_export(af, processing_dir)
    for step_id in (StepId.INDEX, StepId.REFINE, StepId.INTEGRATE):
        af.steps[step_id].clear_result()
    af._save_manifest()

    reopened = open_folder(processing_dir)

    assert reopened.steps[StepId.EXPORT].outputs is None
    assert reopened.get_last_successful_step() == StepId.FIND_SPOTS


def test_record_from_another_app_is_kept(processing_dir):
    """Another app's pipeline, origin and runs of nodes DiffraView has no step for survive a save."""
    from diffralib import record as lib_record
    from diffralib.dials.pipelines import default_pipeline
    from diffralib.kinds import DataKind, ExperimentType, StepKind

    af = open_folder(processing_dir)
    pipeline = default_pipeline(ExperimentType.TOF)
    pipeline.node("index").params["indexing.method"] = "fft1d"
    blanks = lib_record.Run("blanks", StepKind.DETECT_BLANKS, "dials", metrics={"blank_fraction": 0.0})
    lib_record.save(
        str(processing_dir),
        lib_record.Record(
            pipeline=pipeline,
            origin=lib_record.Origin("diffraproc", dataset="sxd", work_dir="/work"),
            runs={"blanks": blanks},
        ),
    )

    af._save_manifest()

    saved = lib_record.load(str(processing_dir))
    assert saved.origin.app == "diffraproc"
    assert saved.pipeline.node("index").params == {"indexing.method": "fft1d"}
    assert saved.run("blanks") == blanks
    assert saved.run("refine").artefact(DataKind.REFLECTIONS).path == "refined.refl"
    assert open_folder(processing_dir).get_last_successful_step() == StepId.REFINE


def _diffraproc_record(processing_dir, cohort_dir=None):
    """A DiffraProc-style record of the folder's legacy files: import to refine, failed integrate."""
    from diffralib import record as lib_record
    from diffralib.dials import legacy
    from diffralib.kinds import ExperimentType

    recovered = legacy.recover(str(processing_dir))
    runs = dict(recovered.runs)
    runs["find_spots"].params = {
        "spotfinder.threshold.dispersion.gain": "1.7",
        "spotfinder.lookup.mask": "pixels.mask",
    }
    runs["index"].params = {"indexing.method": "fft1d", "output.experiments": "x.expt"}
    runs["index"].metrics = {"indexed_fraction": 0.9}
    runs["integrate"] = lib_record.Run(
        "integrate",
        StepKind.INTEGRATE,
        "dials",
        status=lib_record.RunStatus.FAILED,
        params={"method": "fitting"},
    )
    if cohort_dir is not None:
        shutil.copy(processing_dir / "refined.expt", cohort_dir / "joint_refined.expt")
        (cohort_dir / "dials.refine.log").write_text("Joint refinement")
        runs["refine"].artefacts["experiments"].path = str(cohort_dir / "joint_refined.expt")
        runs["refine"].cohort = lib_record.Cohort("group", ["a", "b"], str(cohort_dir))
    nodes = [Node(node, run.kind, "dials", dict(run.params)) for node, run in runs.items()]
    record = lib_record.Record(
        pipeline=Pipeline.chain(nodes, default_registry(), ExperimentType.TOF),
        runs=runs,
        experiment_type=ExperimentType.TOF,
        origin=lib_record.Origin("diffraproc", dataset="sxd"),
    )
    lib_record.save(str(processing_dir), record)
    return record


def test_other_apps_runs_kept_until_rerun(processing_dir):
    from diffralib import record as lib_record

    written = _diffraproc_record(processing_dir)
    af = open_folder(processing_dir)
    assert af.get_last_successful_step() == StepId.REFINE
    assert af.steps[StepId.INTEGRATE].args == {"method": "fitting"}
    assert [s["status"] for s in af.processed_by["steps"]][-2:] == ["succeeded", "failed"]

    af._save_manifest()

    saved = lib_record.load(str(processing_dir))
    assert saved.runs == written.runs
    assert saved.pipeline == written.pipeline


def test_tab_params_from_recorded_args(processing_dir):
    from diffraview.backends.dials.phil import params_from_args

    _diffraproc_record(processing_dir)
    af = open_folder(processing_dir)

    # Refused by the parameter checks
    assert af.safe_args(StepId.INDEX) == {"indexing.method": "fft1d"}
    find_spots = params_from_args(
        "find_spots", af.safe_args(StepId.FIND_SPOTS), None, af.experiment_type
    )
    # The mask is the tab's Use Mask switch
    assert find_spots == {"gain": "1.7", "advancedOptions": []}


def test_cohort_files_kept_and_logs_read(processing_dir, tmp_path):
    cohort_dir = tmp_path / "cohort"
    cohort_dir.mkdir()
    _diffraproc_record(processing_dir, cohort_dir)
    af = open_folder(processing_dir)
    assert af.steps[StepId.REFINE].cohort.name == "group"
    assert "Joint refinement" in af.get_algorithm_log(StepId.REFINE)

    af._post_process_algorithm(StepId.INDEX, {})

    assert af.steps[StepId.REFINE].outputs is None
    assert (cohort_dir / "joint_refined.expt").exists()
    assert (cohort_dir / "dials.refine.log").exists()


def test_step_run_added_to_other_apps_pipeline(processing_dir):
    from diffralib import record as lib_record

    _diffraproc_record(processing_dir)
    af = open_folder(processing_dir)
    _fake_integrate_and_export(af, processing_dir)
    af.steps[StepId.EXPORT].args = {"format": "mtz"}
    af.steps[StepId.EXPORT].command = ["dials.export"]
    af._save_manifest()

    pipeline = lib_record.load(str(processing_dir)).pipeline
    assert [n.id for n in pipeline.nodes][-2:] == ["integrate", "export"]
    assert pipeline.node("export").params == {"format": "mtz"}
    assert [e.source for e in pipeline.sources("export", "reflections")] == ["integrate"]
