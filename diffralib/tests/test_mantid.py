import json
import os
import sys

import pytest

from diffralib.backend import StepInputs
from diffralib.dials.pipelines import default_pipeline
from diffralib.kinds import ExperimentType, StepKind
from diffralib.mantid import convert, params
from diffralib.mantid.backend import MantidBackend


def test_params_typed_and_checked(tmp_path):
    values = params.check_params(StepKind.FIND_SPOTS, {"NStd": "5", "MaskEdges": "false"})
    assert values == {"NStd": 5.0, "MaskEdges": False}
    for bad in ({"NStd": "__import__('os')"}, {"Load": "x"}, {"MaskEdges": "maybe"}):
        with pytest.raises(ValueError):
            params.check_params(StepKind.FIND_SPOTS, bad)
    with pytest.raises(ValueError):
        params.check_params(StepKind.INTEGRATE, {"ReflectionCondition": "Anything"})


def test_run_paths_must_be_existing_runs(tmp_path):
    run = tmp_path / "van.nxs"
    run.write_text("")
    assert params.check_params(StepKind.INTEGRATE, {"VanadiumRun": str(run)})
    for bad in ("van.nxs", str(tmp_path / "missing.nxs"), str(tmp_path / "x.py")):
        with pytest.raises(ValueError):
            params.check_params(StepKind.INTEGRATE, {"VanadiumRun": bad})


def test_defaults_and_definitions():
    values = params.with_defaults(StepKind.INDEX, {"MinD": "2"})
    assert values["MinD"] == 2.0 and values["MaxD"] == 15.0 and values["a"] is None
    paths = [d["path"] for d in params.param_definitions(StepKind.INTEGRATE)]
    assert "PeakRadius" in paths and "ReflectionCondition" in paths


def test_pixel_mapping_round_trip():
    for panel, fast, slow in ((0, 0, 0), (1, 63, 0), (10, 12, 40)):
        wi = convert.spectrum_index(panel, fast + 0.7, slow + 0.2)
        assert wi == panel * 4100 + fast * 64 + slow
        assert convert.pixel(wi) == (panel, fast + 0.5, slow + 0.5)


def test_tof_frame_round_trip():
    np = pytest.importorskip("numpy")
    tofs = np.array([500.5, 501.5, 503.0, 505.0])
    z = convert.z_from_tof(502.25, tofs)
    assert z == pytest.approx(2.0)
    assert convert.tof_from_z(z, tofs) == pytest.approx(502.25)


def test_crystal_right_handed():
    np = pytest.importorskip("numpy")
    pytest.importorskip("dxtbx")
    A = np.diag([0.2, 0.25, 0.1])
    hkl = np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 1], [2, -1, 3]], dtype=float)
    for flip in (1.0, -1.0):
        crystal, sign = convert._crystal((A @ (flip * hkl).T).T, hkl)
        assert sign == flip
        assert np.linalg.det(np.array(crystal.get_A()).reshape(3, 3)) > 0
        assert crystal.get_unit_cell().parameters()[:3] == pytest.approx((5, 4, 10))


def test_mixed_tof_pipeline():
    pipeline = default_pipeline(
        ExperimentType.TOF, {"find_spots": "mantid", "index": "mantid", "integrate": "mantid"}
    )
    assert pipeline.node("refine").implementation == "dials"
    with pytest.raises(KeyError, match="No mantid spec"):
        default_pipeline(ExperimentType.ROTATION, {"find_spots": "mantid"})


def test_build_and_collect(tmp_path, monkeypatch):
    monkeypatch.setattr("diffralib.mantid.backend.mantid_python", lambda: "/opt/mantid/python")
    backend = MantidBackend()
    assert backend.supports(StepKind.INTEGRATE, ExperimentType.TOF)
    assert not backend.supports(StepKind.INTEGRATE, ExperimentType.LAUE)
    assert backend.supports(StepKind.REFINE, ExperimentType.TOF)
    assert backend.supports(StepKind.EXPORT, ExperimentType.TOF)
    inputs = StepInputs(
        {"experiments": str(tmp_path / "refined.expt"), "reflections": str(tmp_path / "refined.refl")}
    )
    invocation = backend.build(
        StepKind.INTEGRATE, inputs, {"PeakRadius": "0.2"}, str(tmp_path), ExperimentType.TOF
    )
    argv = list(invocation.commands[0].argv)
    assert argv[:4] == [sys.executable, "-m", "diffralib.mantid.driver", "integrate"]
    assert json.loads(argv[argv.index("--params") + 1]) == {"PeakRadius": "0.2"}
    assert argv[argv.index("--log") + 1] == "mantid.integrate.log"
    assert not backend.collect(invocation, "", "").success
    for name in ("mantid_integrated.expt", "mantid_integrated.refl"):
        (tmp_path / name).write_text("")
    result = backend.collect(invocation, "Integrated 3 reflections", "")
    assert result.success
    assert result.artefacts["reflections"].path == "mantid_integrated.refl"


def test_export_collect(tmp_path, monkeypatch):
    monkeypatch.setattr("diffralib.mantid.backend.mantid_python", lambda: "/opt/mantid/python")
    backend = MantidBackend()
    inputs = StepInputs(
        {"experiments": str(tmp_path / "scaled.expt"), "reflections": str(tmp_path / "scaled.refl")}
    )
    invocation = backend.build(
        StepKind.EXPORT, inputs, {"Format": "Jana"}, str(tmp_path), ExperimentType.TOF
    )
    assert not backend.collect(invocation, "", "").success
    folder = tmp_path / invocation.commands[0].argv[invocation.commands[0].argv.index("--dir") + 1]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "exported.int").write_text("")
    result = backend.collect(invocation, "Exported 3 reflections (Jana)", "")
    assert result.success and result.artefacts["hkl"].path.endswith("exported.int")


def test_params_for_new_steps(tmp_path):
    values = params.with_defaults(StepKind.REFINE, {})
    assert values["AdjustSampleOffsets"] is True
    assert params.with_defaults(StepKind.INDEX, {})["GlobalB"] is False
    assert params.check_params(StepKind.INTEGRATE, {"VanadiumRebunch": "3"}) == {"VanadiumRebunch": 3}
    for bad in ({"VanadiumRebunch": "0"}, {"VanadiumRadius": "3"}):
        with pytest.raises(ValueError):
            params.check_params(StepKind.INTEGRATE, bad)
    with pytest.raises(ValueError):
        params.check_params(StepKind.EXPORT, {"Format": "CIF"})
    calibration = tmp_path / "sxd.xml"
    calibration.write_text("")
    assert params.check_params(StepKind.FIND_SPOTS, {"DetectorCalibration": str(calibration)})
    with pytest.raises(ValueError):
        params.check_params(StepKind.FIND_SPOTS, {"DetectorCalibration": str(tmp_path / "x.py")})


def test_sidecar(tmp_path):
    from diffralib.mantid import driver

    refl = tmp_path / "refined.refl"
    refl.write_text("table")
    folder = tmp_path / "refine"
    folder.mkdir()
    peaks = [str(folder / f"refined_{i}.nxs") for i in range(2)]
    calibration = tmp_path / "index" / "calibration.xml"
    driver.write_sidecar(str(refl), peaks, str(calibration))
    assert driver.read_sidecar(str(refl)) == {"peaks": None, "calibration": None}
    for path in peaks:
        open(path, "w").close()
    calibration.parent.mkdir()
    calibration.write_text("")
    found = driver.read_sidecar(str(refl))
    assert [os.path.basename(p) for p in found["peaks"]] == ["refined_0.nxs", "refined_1.nxs"]
    assert os.path.samefile(found["calibration"], calibration)
    refl.write_text("changed")
    assert driver.read_sidecar(str(refl)) == {"peaks": None, "calibration": None}


def test_mantid_python_override(tmp_path, monkeypatch):
    from diffralib.mantid import driver

    python = tmp_path / "python"
    python.write_text("")
    monkeypatch.setenv("DIFFRALIB_MANTID_PYTHON", str(python))
    assert driver.mantid_python() == str(python)
    monkeypatch.setenv("DIFFRALIB_MANTID_PYTHON", str(tmp_path / "missing"))
    assert driver.mantid_python() is None


def test_script_has_no_diffralib_imports():
    # It runs in Mantid's Python, where diffralib isn't installed
    with open(os.path.join(os.path.dirname(convert.__file__), "mantid_script.py")) as f:
        text = f.read()
    assert "diffralib" not in text.split('"""', 2)[2]
