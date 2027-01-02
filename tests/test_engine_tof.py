"""TOF pipelines in the engine: Pipeline Setup's corrections and export options,
each step's params and the tof_dials chain on the SXD NaCl run (one run, so
cosym falls back to dials.symmetry, and no scaling: export follows cosym), and
the all-Mantid chain on it (skipped without Mantid). With DIFFRAVIEW_SXD_BENCHMARK
set to a benchmark dataset folder (SXD*.nxs, vanadium.nxs, empty.nxs and
pipeline.toml's [dataset] cell and space group), the tof_dials and tof_mantid
templates run on it."""

from __future__ import annotations

import glob
import json
import os

import pytest
from diffralib.kinds import ExperimentType
from diffraview.handlers.pipeline import without_files
from diffraview.pipeline.graph_chain import check_pipeline, load_template, pipeline_steps
from diffraview.pipeline.processing_inputs import ProcessingInputs
from diffraview.pipeline.tof_steps import TOF_RANGE_PARAM, params_from_inputs, tof_scan_range

TOF = ExperimentType.TOF


def _has_mantid():
    from diffralib.mantid.driver import mantid_python

    return mantid_python() is not None


needs_mantid = pytest.mark.skipif(not _has_mantid(), reason="Mantid not found")


def _inputs(**wire):
    inputs, problems = ProcessingInputs.from_wire(wire).validate(check_files=False)
    return inputs, problems


def test_corrections_reach_integrate():
    inputs, problems = _inputs(
        tofCorrections={
            "corrections.lorentz": "True",
            "corrections.incident_run": "/data/vanadium.nxs",
            "corrections.absorption.target_spectrum.sample_radius": "1.5",
            "corrections.empty_run": "",
        }
    )
    assert not problems
    params, _ = params_from_inputs("integrator", inputs)
    assert params == {
        "corrections.lorentz": "True",
        "corrections.incident_run": "/data/vanadium.nxs",
        "corrections.absorption.target_spectrum.sample_radius": "1.5",
    }
    assert inputs.correction_files() == {os.path.abspath("/data/vanadium.nxs")}
    assert ProcessingInputs.from_wire(inputs.to_wire()) == inputs


@pytest.mark.parametrize(
    "corrections, problem",
    [
        ({"corrections.lorentz": "maybe"}, "true or false"),
        ({"integration.method": "x"}, "not a TOF correction"),
        ({"corrections.incident_run": "/v.nxs",
          "corrections.absorption.incident_spectrum.sample_radius": "big"}, "not a number"),
        ({"corrections.absorption.target_spectrum.sample_radius": "1"}, "incident"),
    ],
)
def test_corrections_checked(corrections, problem):
    _, problems = _inputs(tofCorrections=corrections)
    assert any(problem in p for p in problems), problems


def test_missing_run_checked(tmp_path):
    _, problems = ProcessingInputs.from_wire(
        {"tofCorrections": {"corrections.incident_run": str(tmp_path / "v.nxs")}}
    ).validate()
    assert any("does not exist" in p for p in problems)


def test_export_options():
    inputs, problems = _inputs(
        tofExport={"format": "mtz", "intensity": "sum", "mtz.min_isigi": "3",
                   "mtz.partiality_threshold": ""}
    )
    assert not problems
    params, _ = params_from_inputs("exporter", inputs)
    assert params == {"format": "mtz", "intensity": "sum", "mtz.min_isigi": "3"}
    assert ProcessingInputs.from_wire(inputs.to_wire()) == inputs


@pytest.mark.parametrize(
    "export, problem",
    [
        ({"format": "xds"}, "must be one of"),
        ({"mtz.min_isigi": "high"}, "not a number"),
        ({"output.log": "x"}, "not a TOF export option"),
    ],
)
def test_export_options_checked(export, problem):
    _, problems = _inputs(tofExport=export)
    assert any(problem in p for p in problems), problems


def test_index_and_scale_params():
    inputs, problems = _inputs(
        unitCell="5.64 5.64 5.64 90 90 90", spaceGroup="F m -3 m", anomalous=True, dMin="0.6"
    )
    assert not problems
    index, _ = params_from_inputs("indexer", inputs)
    assert index == {
        "indexing.joint_indexing": "False",
        "indexing.known_symmetry.unit_cell": "5.64,5.64,5.64,90,90,90",
        "indexing.known_symmetry.space_group": "F m -3 m",
    }
    scale, _ = params_from_inputs("scaler", inputs)
    assert scale == {"anomalous": "True", "cut_data.d_min": "0.6"}


def test_mantid_params():
    inputs, problems = _inputs(
        unitCell="5.64 5.64 5.64 90 90 90",
        spaceGroup="F m -3 m",
        tofCorrections={
            "corrections.lorentz": "False",
            "corrections.incident_run": "/data/vanadium.nxs",
            "corrections.absorption.incident_spectrum.sample_radius": "3.0",
            "corrections.absorption.target_spectrum.sample_number_density": "0.1",
        },
        tofExport={"format": "jana", "mtz.min_isigi": "2"},
        tofMantid={
            "detector_calibration": "/data/sxd.xml",
            "index_runs": "global",
            "calibrate_panels": "true",
            "vanadium_rebunch": "3",
        },
    )
    assert not problems
    index, _ = params_from_inputs("indexer", inputs, "mantid")
    assert index == {
        "DetectorCalibration": "/data/sxd.xml",
        "a": "5.64", "b": "5.64", "c": "5.64", "alpha": "90", "beta": "90", "gamma": "90",
        "GlobalB": "True",
        "CalibratePanels": "True",
    }
    integrate, _ = params_from_inputs("integrator", inputs, "mantid")
    assert integrate == {
        "DetectorCalibration": "/data/sxd.xml",
        "LorentzCorrection": "False",
        "VanadiumRun": "/data/vanadium.nxs",
        "VanadiumRadius": "3.0",
        "SampleNumberDensity": "0.1",
        "VanadiumRebunch": "3",
        "ReflectionCondition": "All-face centred",
    }
    export, _ = params_from_inputs("exporter", inputs, "mantid")
    assert export == {"DetectorCalibration": "/data/sxd.xml", "Format": "Jana", "MinIntensOverSigma": "2"}
    mtz, _ = _inputs(tofExport={"format": "mtz"})
    params, notes = params_from_inputs("exporter", mtz, "mantid")
    assert params["Format"] == "mtz" and "can't export mtz" in notes[0]


@pytest.mark.parametrize(
    ("mantid", "problem"),
    [
        ({"index_runs": "both"}, "each or global"),
        ({"vanadium_rebunch": "0"}, "whole number"),
        ({"detector_calibration": "sxd.txt"}, ".xml"),
        ({"GlobalB": "True"}, "not a Mantid option"),
    ],
)
def test_mantid_options_checked(mantid, problem):
    _, problems = _inputs(tofMantid=mantid)
    assert any(problem in p for p in problems), problems


def test_tof_range(tmp_path):
    """Pipeline Setup's TOF range: spot finding's images, or every Mantid step's crop."""
    inputs, problems = ProcessingInputs.from_wire({"tofRange": [1000, 3000]}).validate()
    assert not problems
    assert params_from_inputs("spotfinder", inputs)[0] == {TOF_RANGE_PARAM: "1000,3000"}
    assert TOF_RANGE_PARAM not in params_from_inputs("integrator", inputs)[0]
    mantid = params_from_inputs("integrator", inputs, "mantid")[0]
    assert (mantid["TofMin"], mantid["TofMax"]) == ("1000", "3000")
    expt = tmp_path / "imported.expt"
    tofs = [500.0 + 500 * i for i in range(10)]
    expt.write_text(json.dumps({"scan": [{"image_range": [1, 10], "properties": {"time_of_flight": tofs}}]}))
    assert tof_scan_range(str(expt), "1000,3000") == "2,6"
    with pytest.raises(ValueError, match="outside"):
        tof_scan_range(str(expt), "1,2")
    assert ProcessingInputs.from_wire({"tofRange": [3000, 1000]}).validate()[1]


def test_mantid_templates():
    for template in ("tof_mantid", "tof_mantid_only"):
        pipeline = check_pipeline(load_template(template, False), False, TOF)
        impls = {n.id: n.implementation for n in pipeline.nodes}
        assert impls["integrate"] == impls["refine"] == "mantid"
        assert impls["export_scaled"] == ("mantid" if template == "tof_mantid_only" else "dials")


def test_correction_runs_left_out_of_images(tmp_path, monkeypatch):
    runs = [tmp_path / n for n in ("SXD1.nxs", "SXD2.nxs", "vanadium.nxs")]
    for run in runs:
        run.write_bytes(b"")
    monkeypatch.setattr(
        "diffraview.handlers.pipeline.image_files", lambda folder: sorted(glob.glob(f"{folder}/*"))
    )
    excluded = {str(runs[2])}
    assert without_files([str(tmp_path)], excluded) == [str(r) for r in runs[:2]]
    assert without_files([str(r) for r in runs], excluded) == [str(r) for r in runs[:2]]
    assert without_files([str(tmp_path)], set()) == [str(tmp_path)]


def _run(images, work, pipeline, inputs, name):
    from diffraview.pipeline.graph_chain import node_phil
    from diffraview.pipeline.pipeline_runner import run_import_find_index_chain
    from diffraview.processing.manifest import step_name

    results = {}
    # Each node's params, as run.py gives them
    overrides = {step_name(n.id): node_phil(n, TOF) for n in pipeline.nodes if n.params}
    chain = run_import_find_index_chain(
        images, str(work), dataset_name=name, pipeline=pipeline, inputs=inputs,
        experiment_type=TOF, on_step_result=lambda step, r: results.setdefault(step, r),
        origin="diffraview", phil_overrides=overrides,
    )
    return chain, results


def test_nacl_chain(sxd_nacl_nxs, tmp_path):
    graph = load_template("tof_dials", False)
    for node in ("lambda_norm", "scale"):
        graph.remove(node)
    for slot in ("experiments", "reflections"):
        graph.connect("cosym", slot, "export_scaled", slot)
    pipeline = check_pipeline(graph, True, TOF)
    assert pipeline_steps(pipeline)[-2:] == ["cosym", "exporter"]
    inputs, _ = _inputs(tofExport={"format": "mtz"})
    chain, results = _run([str(sxd_nacl_nxs)], tmp_path, pipeline, inputs, "nacl")
    assert chain.ok, {k: r.log_text[-2000:] for k, r in results.items() if not r.output_files}
    assert results["spotfinder"].output_metrics["num_spots"] > 100
    assert results["integrator"].output_metrics["num_integrated"] > 50
    assert (tmp_path / "symmetrized.expt").is_file()
    assert "dials.symmetry" in results["cosym"].log_text
    assert set(results["exporter"].output_files) == {"exported.mtz"}
    assert "symmetrized.refl" in results["exporter"].log_text

    from diffralib import record as rec

    run = rec.load(str(tmp_path)).run("export_scaled")
    assert run.artefacts["hkl"].path == "exported.mtz"


@needs_mantid
def test_mantid_nacl_chain(sxd_nacl_nxs, tmp_path):
    pipeline = check_pipeline(load_template("tof_mantid_only", False), True, TOF)
    inputs, problems = _inputs(
        unitCell="5.64 5.64 5.64 90 90 90", spaceGroup="F m -3 m", tofExport={"format": "shelx"}
    )
    assert not problems
    chain, results = _run([str(sxd_nacl_nxs)], tmp_path, pipeline, inputs, "nacl")
    assert chain.ok, {k: r.log_text[-2000:] for k, r in results.items() if not r.output_files}
    hkl = results["exporter"].output_files["exported.hkl"]
    assert hkl.endswith("exported.hkl") and os.path.getsize(hkl) > 0

    from diffralib import record as rec

    run = rec.load(str(tmp_path)).run("export_scaled")
    assert run.implementation == "mantid" and run.artefacts["hkl"].path.endswith("exported.hkl")


def test_rotation_images_refused(centroid_images, tmp_path):
    pipeline = check_pipeline(load_template("tof_dials", False), True, TOF)
    chain, results = _run([str(p) for p in centroid_images], tmp_path, pipeline, ProcessingInputs(), "rotation")
    assert not chain.ok
    assert "set up for TOF data" in results["import"].log_text


@pytest.mark.skipif(
    not os.environ.get("DIFFRAVIEW_SXD_BENCHMARK"), reason="DIFFRAVIEW_SXD_BENCHMARK not set"
)
@pytest.mark.parametrize(
    "template",
    ["tof_dials", pytest.param("tof_mantid", marks=needs_mantid)],
)
def test_benchmark_chain(tmp_path, template):
    import tomllib

    folder = os.environ["DIFFRAVIEW_SXD_BENCHMARK"]
    with open(os.path.join(folder, "pipeline.toml"), "rb") as f:
        dataset = tomllib.load(f).get("dataset", {})
    inputs, problems = ProcessingInputs.from_wire(
        {
            "unitCell": dataset.get("unit_cell", ""),
            "spaceGroup": dataset.get("space_group", ""),
            "tofCorrections": {
                "corrections.lorentz": "True",
                "corrections.incident_run": os.path.join(folder, "vanadium.nxs"),
                "corrections.empty_run": os.path.join(folder, "empty.nxs"),
            },
            "tofMantid": {"index_runs": "global", "calibrate_panels": "true"},
        }
    ).validate()
    assert not problems
    graph = load_template(template, False)
    if template == "tof_mantid":
        # gly-ala's cell needs smaller spheres than the NaCl defaults; the observed
        # spots only, as the tof_dials run integrates
        graph.node("integrate").params.update(
            {
                "PeakRadius": "0.155",
                "BackgroundInnerRadius": "0.16",
                "BackgroundOuterRadius": "0.2",
                "PeakSource": "Indexed",
            }
        )
    pipeline = check_pipeline(graph, True, TOF)
    images = sorted(glob.glob(os.path.join(folder, "SXD*.nxs")))
    chain, results = _run(images, tmp_path, pipeline, inputs, "benchmark")
    assert chain.ok, {k: r.log_text[-2000:] for k, r in results.items() if not r.output_files}
    assert results["scaler"].output_metrics["cc_half"] > 0.5
    assert (tmp_path / "exported.hkl").is_file()
