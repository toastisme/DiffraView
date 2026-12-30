import pytest

from diffralib.backend import StepInputs
from diffralib.ccp4 import params
from diffralib.ccp4.backend import CCP4Backend
from diffralib.ccp4.driver import aimless_statistics
from diffralib.kinds import ExperimentType, StepKind
from diffralib.registry import default_registry

R = ExperimentType.ROTATION

AIMLESS_LOG = """
                                           Overall  InnerShell  OuterShell
Low resolution limit                       13.66     13.66      1.87
High resolution limit                       1.67      3.74      1.67

Rmerge  (within I+/I-)                     0.033     0.027     0.147
Rmerge  (all I+ and I-)                    0.039     0.027     0.253
Rmeas (all I+ & I-)                        0.055     0.038     0.358
Mean((I)/sd(I))                             11.5      29.7       4.1
Mn(I) half-set correlation CC(1/2)         0.997     0.997     0.765
Completeness                                 9.2       9.0       9.8
Multiplicity                                 1.1       1.1       1.1
"""


def test_aimless_statistics():
    stats = aimless_statistics(AIMLESS_LOG)
    assert stats == {
        "d_min": 1.67,
        "rmerge": 0.039,
        "rmeas": 0.055,
        "isigma": 11.5,
        "cc_half": 0.997,
        "cc_half_high": 0.765,
        "completeness": 9.2,
        "completeness_high": 9.8,
        "multiplicity": 1.1,
    }


def test_params_checked():
    params.check_params(StepKind.EXPORT, {"anomalous": "true", "freerfrac": "0.05"})
    for bad in ({"hklout": "x"}, {"freerfrac": "0.05\nEND"}):
        with pytest.raises(ValueError):
            params.check_params(StepKind.EXPORT, bad)


def test_export_build_and_collect(tmp_path, monkeypatch):
    monkeypatch.setattr("diffralib.ccp4.tools.available", lambda names=None: True)
    backend = CCP4Backend()
    assert backend.supports(StepKind.EXPORT, R) and not backend.supports(StepKind.SCALE, R)
    assert default_registry().get(StepKind.EXPORT, "ccp4", R).label == "Export (CCP4)"
    inputs = StepInputs(
        files={
            "experiments": str(tmp_path / "xds_scaled.expt"),
            "reflections": str(tmp_path / "xds_scaled.refl"),
        }
    )
    invocation = backend.build(StepKind.EXPORT, inputs, {}, str(tmp_path), R, "export_scaled")
    argv = list(invocation.commands[0].argv)
    assert argv[1:4] == ["-m", "diffralib.ccp4.driver", "export"]
    assert argv[argv.index("--dir") + 1] == "ccp4_export_scaled"
    assert "--out-reflections" not in argv and "--hkl" not in argv
    assert not backend.collect(invocation, "", "CCP4 export failed: x").success
    (tmp_path / "ccp4_export_scaled").mkdir()
    (tmp_path / "ccp4_export_scaled" / "merged.mtz").write_text("")
    result = backend.collect(invocation, "Merged", "")
    assert result.success and result.artefacts["hkl"].path == "ccp4_export_scaled/merged.mtz"
