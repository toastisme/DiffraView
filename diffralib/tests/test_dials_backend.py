"""Commands the DIALS backend builds and what it reads back, without running DIALS."""

from pathlib import Path

from diffralib.backend import StepInputs, run
from diffralib.dials.backend import INTEGRATE_MASK_ARG, DIALSBackend
from diffralib.kinds import DataKind, ExperimentType, Stage, StepKind

ROTATION = ExperimentType.ROTATION
TOF = ExperimentType.TOF


def fake_dials(writes=(), stdout="", stderr=""):
    """execute(argv, cwd) that writes the given files and records the commands."""
    ran = []

    def execute(argv, cwd):
        ran.append(argv)
        for name in writes.get(argv[0], ()) if isinstance(writes, dict) else writes:
            Path(cwd, name).write_text("")
        return stdout, stderr

    execute.ran = ran
    return execute


def test_supports():
    backend = DIALSBackend()
    assert backend.supports(StepKind.SCALE, ROTATION)
    assert backend.supports(StepKind.SCALE, TOF)
    assert backend.program(StepKind.COSYM, TOF) == "dials.cosym"
    assert not backend.supports(StepKind.COSYM, ROTATION)
    assert backend.supports(StepKind.INTEGRATE, TOF)
    # Specs without a command here (DiffraView reindexes itself)
    assert not backend.supports(StepKind.REINDEX, ROTATION)
    assert backend.program(StepKind.INTEGRATE, TOF) == "dials.tof_integrate"
    assert backend.log_file(StepKind.INTEGRATE, TOF) == "tof_integrate.log"
    assert backend.log_files(StepKind.INDEX, ROTATION) == [
        "dials.index.log",
        "dials.refine_bravais_settings.log",
        "dials.reindex.log",
    ]
    assert backend.report_file(StepKind.SCALE, ROTATION) == "dials.scale.html"


def test_import(tmp_path):
    backend = DIALSBackend()
    inputs = StepInputs(images=("/data/a.nxs",))
    invocation = backend.build(
        StepKind.IMPORT, inputs, {"geometry.beam.wavelength": "1"}, str(tmp_path), None
    )
    assert [c.argv for c in invocation.commands] == [
        ("dials.import", "/data/a.nxs", "geometry.beam.wavelength=1")
    ]
    result = run(backend, invocation, fake_dials(["imported.expt"]))
    assert result.success
    artefact = result.artefacts["experiments"]
    assert artefact.path == "imported.expt"
    assert artefact.type.stage == Stage.IMPORTED


def test_import_error_text(tmp_path):
    backend = DIALSBackend()
    invocation = backend.build(
        StepKind.IMPORT, StepInputs(images=("x",)), {}, str(tmp_path), None
    )
    result = run(backend, invocation, fake_dials(stdout="Some files x not found here", stderr="error"))
    assert not result.success
    assert result.output == "Some files x not found"


def test_find_spots_passes_experiments_through(tmp_path):
    backend = DIALSBackend()
    inputs = StepInputs({"experiments": str(tmp_path / "imported.expt")})
    invocation = backend.build(
        StepKind.FIND_SPOTS, inputs, {"gain": "2"}, str(tmp_path), ROTATION
    )
    assert invocation.commands[-1].argv == ("dials.find_spots", "imported.expt", "gain=2")
    result = run(backend, invocation, fake_dials(["strong.refl"]))
    assert {slot: a.path for slot, a in result.artefacts.items()} == {
        "experiments": "imported.expt",
        "reflections": "strong.refl",
    }


def test_failure(tmp_path):
    backend = DIALSBackend()
    inputs = StepInputs({"experiments": "imported.expt", "reflections": "strong.refl"})
    invocation = backend.build(StepKind.INDEX, inputs, {}, str(tmp_path), ROTATION)
    result = run(backend, invocation, fake_dials(stderr="Sorry: no lattice"))
    assert not result.success
    assert result.output == "Sorry: no lattice"
    assert result.command[0] == "dials.index"


def test_optional_outputs_only_if_written(tmp_path):
    backend = DIALSBackend()
    inputs = StepInputs({"experiments": "integrated.expt", "reflections": "integrated.refl"})
    invocation = backend.build(StepKind.SCALE, inputs, {}, str(tmp_path), ROTATION)
    result = run(backend, invocation, fake_dials(["scaled.expt", "scaled.refl"]))
    assert set(result.artefacts) == {"experiments", "reflections"}
    result = run(
        backend, invocation, fake_dials(["scaled.expt", "scaled.refl", "dials.scale.html"])
    )
    assert result.artefacts["report"].type.kind == DataKind.REPORT


def test_second_node_of_a_kind_has_its_own_log(tmp_path):
    backend = DIALSBackend()
    inputs = StepInputs({"experiments": "scaled.expt", "reflections": "scaled.refl"})
    invocation = backend.build(
        StepKind.EXPORT, inputs, {}, str(tmp_path), ROTATION, node="export_scaled"
    )
    assert invocation.commands[-1].argv == (
        "dials.export",
        "scaled.expt",
        "scaled.refl",
        "output.log=dials.export_scaled.log",
    )
    assert backend.log_file(StepKind.EXPORT, ROTATION, "export_scaled") == (
        "dials.export_scaled.log"
    )
    assert backend.log_file(StepKind.EXPORT, ROTATION, "export") == "dials.export.log"


def test_tof_integrate_mask(tmp_path):
    backend = DIALSBackend()
    inputs = StepInputs({"experiments": "refined.expt", "reflections": "refined.refl"})
    params = {INTEGRATE_MASK_ARG: "pixels.mask", "method": "summation"}
    invocation = backend.build(StepKind.INTEGRATE, inputs, params, str(tmp_path), TOF)
    assert [c.argv for c in invocation.commands] == [
        (
            "dials.apply_mask",
            "refined.expt",
            "input.mask=pixels.mask",
            "output.experiments=masked.expt",
        ),
        ("dials.tof_integrate", "masked.expt", "refined.refl", "method=summation"),
    ]
    execute = fake_dials(
        {
            "dials.apply_mask": ["masked.expt"],
            "dials.tof_integrate": ["integrated.expt", "integrated.refl"],
        }
    )
    result = run(backend, invocation, execute)
    assert result.success
    assert not (tmp_path / "masked.expt").exists()

    # Stops if the mask could not be applied
    execute = fake_dials(stderr="bad mask")
    result = run(backend, invocation, execute)
    assert not result.success
    assert result.output == "bad mask"
    assert len(execute.ran) == 1


def test_rotation_integrate_mask_is_a_param(tmp_path):
    backend = DIALSBackend()
    inputs = StepInputs({"experiments": "refined.expt", "reflections": "refined.refl"})
    params = {INTEGRATE_MASK_ARG: "pixels.mask"}
    invocation = backend.build(StepKind.INTEGRATE, inputs, params, str(tmp_path), ROTATION)
    assert [c.argv for c in invocation.commands] == [
        (
            "dials.integrate",
            "refined.expt",
            "refined.refl",
            "integration.lookup.mask=pixels.mask",
        )
    ]
