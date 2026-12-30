import os

import pytest

from diffralib.backend import StepInputs
from diffralib.dials.pipelines import default_pipeline
from diffralib.kinds import ExperimentType, StepKind
from diffralib.registry import default_registry
from diffralib.xds import inp
from diffralib.xds.backend import XDSBackend

R = ExperimentType.ROTATION


def test_set_keywords_splits_shared_lines():
    text = "NX=2068 NY=2162 QX=0.0750 QY=0.0750\nJOB=XYCORR INIT COLSPOT IDXREF ! all\n"
    out = inp.set_keywords(text, {"JOB": "IDXREF", "NY": None, "MINIMUM_NUMBER_OF_PIXELS_IN_A_SPOT": "4"})
    assert "JOB= IDXREF" in out and "COLSPOT" not in out
    assert "NY=" not in out and "NX=2068" in out and "QY=0.0750" in out
    assert inp.get_keyword(out, "MINIMUM_NUMBER_OF_PIXELS_IN_A_SPOT") == "4"
    assert inp.get_keyword(text, "QX") == "0.0750"


def test_params_checked():
    inp.check_params(StepKind.INDEX, {"UNIT_CELL_CONSTANTS": "78 78 37 90 90 90"})
    for bad in (
        {"LIB": "/tmp/evil.so"},
        {"NAME_TEMPLATE_OF_DATA_FRAMES": "x"},
        {"SIGNAL_PIXEL": "4\nLIB=/tmp/evil.so"},
        {"SIGNAL_PIXEL": "4 LIB=/tmp/evil.so"},
    ):
        with pytest.raises(ValueError):
            inp.check_params(StepKind.FIND_SPOTS, bad)


def test_mixed_pipeline_checks():
    pipeline = default_pipeline(R, {"find_spots": "xds", "index": "xds", "integrate": "xds"})
    assert pipeline.node("index").implementation == "xds"
    assert default_registry().get(StepKind.INTEGRATE, "xds", R).program == "xds INTEGRATE, CORRECT"


def test_build_and_collect(tmp_path, monkeypatch):
    monkeypatch.setattr("diffralib.xds.backend.xds_program", lambda: "/usr/bin/xds_par")
    backend = XDSBackend()
    assert backend.supports(StepKind.INDEX, R)
    assert not backend.supports(StepKind.INDEX, ExperimentType.TOF)
    assert not backend.supports(StepKind.REFINE, R)
    inputs = StepInputs(
        files={"experiments": str(tmp_path / "imported.expt"), "reflections": str(tmp_path / "strong.refl")}
    )
    invocation = backend.build(StepKind.INDEX, inputs, {"INDEX_ERROR": "0.08"}, str(tmp_path), R, "index")
    argv = invocation.commands[0].argv
    assert argv[1:4] == ("-m", "diffralib.xds.driver", "index")
    assert ["--experiments", "imported.expt", "--reflections", "strong.refl"] == list(argv[6:10])
    assert '{"INDEX_ERROR": "0.08"}' in argv

    failed = backend.collect(invocation, "", "XDS index failed: no spots")
    assert not failed.success and "no spots" in failed.output
    for name in ("xds_indexed.expt", "xds_indexed.refl"):
        (tmp_path / name).write_text("{}")
    result = backend.collect(invocation, "Indexed 10 of 12 spots", "")
    assert result.success
    assert {k: a.path for k, a in result.artefacts.items()} == {
        "experiments": "xds_indexed.expt",
        "reflections": "xds_indexed.refl",
    }


def test_second_node_gets_own_files(tmp_path, monkeypatch):
    monkeypatch.setattr("diffralib.xds.backend.xds_program", lambda: "/usr/bin/xds_par")
    inputs = StepInputs(files={"experiments": str(tmp_path / "imported.expt")})
    argv = XDSBackend().build(StepKind.FIND_SPOTS, inputs, {}, str(tmp_path), R, "find_spots_2").commands[0].argv
    assert "xds_find_spots_2" in argv and "xds_find_spots_2.refl" in argv and "xds.find_spots_2.log" in argv


def test_spot_xds_round_trip(tmp_path):
    pytest.importorskip("dials")
    from dials.array_family import flex
    from dxtbx.model import Experiment, ExperimentList

    from diffralib.xds import convert

    table = flex.reflection_table()
    table["xyzobs.px.value"] = flex.vec3_double([(10.25, 20.5, 3.4), (100.0, 50.0, 0.5)])
    table["intensity.sum.value"] = flex.double([100.0, 50.0])
    table.set_flags(flex.bool(2, True), table.flags.strong)
    path = str(tmp_path / "SPOT.XDS")
    assert convert.write_spot_xds(table, path) == 2
    first = open(path).read().split()[:3]
    # XDS pixel coordinates are DIALS' plus half a pixel; frames are the same
    assert [float(v) for v in first] == pytest.approx([10.75, 21.0, 3.4])

    from dxtbx.model import BeamFactory, DetectorFactory, GoniometerFactory, ScanFactory

    experiment = Experiment(
        beam=BeamFactory.simple(1.0),
        detector=DetectorFactory.simple("PAD", 100, (50, 50), "+x", "-y", (0.1, 0.1), (200, 200)),
        goniometer=GoniometerFactory.known_axis((1, 0, 0)),
        scan=ScanFactory.make_scan((1, 10), 0.1, (0, 0.1), [0] * 10),
        identifier="abc",
    )
    read = convert.read_spot_xds(path, ExperimentList([experiment]))
    flat = [v for xyz in read["xyzobs.px.value"] for v in xyz]
    assert flat == pytest.approx([v for xyz in table["xyzobs.px.value"] for v in xyz])
    assert read.experiment_identifiers()[0] == "abc"


def test_parse_keywords():
    text = "SIGNAL_PIXEL= 6 ! comment\nMINIMUM_NUMBER_OF_PIXELS_IN_A_SPOT= 4 SPOT_MAXIMUM-CENTROID= 2\n"
    assert inp.parse_keywords(text) == {
        "SIGNAL_PIXEL": "6",
        "MINIMUM_NUMBER_OF_PIXELS_IN_A_SPOT": "4",
        "SPOT_MAXIMUM-CENTROID": "2",
    }


def test_output_metrics():
    from diffralib.xds.backend import output_metrics

    assert output_metrics(StepKind.FIND_SPOTS, "Found 459 spots") == {"num_spots": 459.0}
    out = "Indexed 169 of 278 spots\nUnit cell: 1 2 3 90 90 90"
    assert output_metrics(StepKind.INDEX, out) == {"num_indexed": 169.0, "num_spots": 278.0}
    assert output_metrics(StepKind.INTEGRATE, "nothing") == {}


XSCALE_LP = """
 SUBSET OF INTENSITY DATA WITH SIGNAL/NOISE >= -3.0 AS FUNCTION OF RESOLUTION
 RESOLUTION     NUMBER OF REFLECTIONS    COMPLETENESS R-FACTOR  R-FACTOR COMPARED I/SIGMA   R-meas  CC(1/2)  Anomal  SigAno   Nano
   LIMIT     OBSERVED  UNIQUE  POSSIBLE     OF DATA   observed  expected                                      Corr

     3.34          58      50       635        7.9%       3.4%      1.9%       16   28.33      4.8%    99.2*     0    0.000       0
     1.67         151     143      1530        9.3%      25.1%     36.9%       16    4.47     35.5%    76.6      0    0.000       0
    total         430     402      4503        8.9%       3.8%      3.0%       56   11.47      5.4%    99.6*     0    0.000       0

"""


def test_xscale_statistics(tmp_path):
    from diffralib.xds.scale import statistics

    lp = tmp_path / "XSCALE.LP"
    lp.write_text(XSCALE_LP)
    stats = statistics(str(lp))
    assert stats["d_min"] == 1.67 and stats["cc_half"] == pytest.approx(0.996)
    assert stats["cc_half_high"] == pytest.approx(0.766) and stats["d_min_cc_half"] == 1.67
    assert stats["isigma"] == 11.47 and stats["multiplicity"] == pytest.approx(430 / 402)


def test_scale_reads_and_writes_hkl(tmp_path, monkeypatch):
    monkeypatch.setattr("diffralib.xds.backend.xds_program", lambda: "/usr/bin/xds_par")
    backend = XDSBackend()
    inputs = StepInputs(
        files={
            "experiments": str(tmp_path / "xds_integrated.expt"),
            "reflections": str(tmp_path / "xds_integrated.refl"),
            "hkl": str(tmp_path / "xds_integrate" / "XDS_ASCII.HKL"),
        }
    )
    invocation = backend.build(StepKind.SCALE, inputs, {"cc_half": "0.3"}, str(tmp_path), R, "scale")
    argv = list(invocation.commands[0].argv)
    assert argv[argv.index("--hkl") + 1] == os.path.join("xds_integrate", "XDS_ASCII.HKL")
    assert argv[argv.index("--out-reflections") + 1] == "xds_scaled.refl"
    (tmp_path / "xds_scale").mkdir()
    for name in ("xds_scaled.expt", "xds_scaled.refl", "xds_scale/XSCALE.HKL"):
        (tmp_path / name).write_text("")
    result = backend.collect(invocation, 'Merging statistics: {"cc_half": 0.99}', "")
    assert result.success and result.artefacts["hkl"].path == "xds_scale/XSCALE.HKL"
    from diffralib.xds.backend import output_metrics

    assert output_metrics(StepKind.SCALE, 'x\nMerging statistics: {"cc_half": 0.99}\n') == {
        "cc_half": 0.99
    }
    second = backend.build(StepKind.SCALE, inputs, {}, str(tmp_path), R, "scale_2")
    assert "xds_scale_2" in second.commands[0].argv


def test_scale_options_checked():
    inp.check_params(StepKind.SCALE, {"symmetry": "pointless", "cc_half": "0.3", "FRIEDEL'S_LAW": "FALSE"})
    keywords, options = inp.split_options(StepKind.SCALE, {"symmetry": "correct", "SPACE_GROUP_NUMBER": "89"})
    assert keywords == {"SPACE_GROUP_NUMBER": "89"} and options == {"symmetry": "correct"}
