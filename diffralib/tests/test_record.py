import json
import os

from diffralib import record as r
from diffralib.dials import legacy
from diffralib.dials import pipelines as p
from diffralib.kinds import DataKind, ExperimentType, Stage, StepKind, experiments, reflections

V1_DIFFRAVIEW = {
    "version": 1,
    "steps": {
        "import": {
            "backend": "DIALS",
            "args": {},
            "command": ["dials.import", "/data/run.nxs"],
            "outputs": {"expt": "imported.expt", "refl": None},
        },
        "find_spots": {
            "backend": "DIALS",
            "args": {"spotfinder.threshold.dispersion.gain": "2"},
            "command": ["dials.find_spots", "imported.expt"],
            "outputs": {"expt": "imported.expt", "refl": "strong.refl"},
        },
        "export_scaled": {
            "backend": "XDS",
            "args": {},
            "command": None,
            "outputs": {"expt": "scaled.expt", "refl": "scaled.refl"},
        },
    },
    "descriptions": {"0": {"instrument": "SXD"}},
    "mask": {"file": "pixels.mask", "polygons": []},
}


def test_reads_v1():
    record = r.Record.from_json(V1_DIFFRAVIEW)
    assert record.pipeline is None
    spots = record.run("find_spots")
    assert spots.kind == StepKind.FIND_SPOTS
    assert spots.implementation == "dials"
    assert spots.params == {"spotfinder.threshold.dispersion.gain": "2"}
    assert spots.artefacts["reflections"].type == reflections(Stage.STRONG)
    assert spots.artefacts["experiments"].type == experiments(Stage.IMPORTED)
    assert "reflections" not in record.run("import").artefacts
    assert record.run("export_scaled").kind == StepKind.EXPORT
    assert record.run("export_scaled").implementation == "xds"
    assert record.extras == {
        "descriptions": {"0": {"instrument": "SXD"}},
        "mask": {"file": "pixels.mask", "polygons": []},
    }


def test_v2_round_trip(tmp_path):
    pipeline = p.default_pipeline(ExperimentType.ROTATION)
    record = r.Record(
        pipeline=pipeline,
        experiment_type=ExperimentType.ROTATION,
        origin=r.Origin("diffraproc", dataset="0001_x", work_dir="/work"),
        extras={"descriptions": {"0": {"experiment": "a"}}},
    )
    record.set_run(
        r.Run(
            "find_spots",
            StepKind.FIND_SPOTS,
            "xds",
            params={"MINIMUM_NUMBER_OF_PIXELS_IN_A_SPOT": "3"},
            artefacts={
                "experiments": r.Artefact(experiments(Stage.IMPORTED), "0001_x_imported.expt"),
                "reflections": r.Artefact(
                    reflections(Stage.STRONG), "strong.refl", native={"xds": "xds/SPOT.XDS"}
                ),
            },
            metrics={"num_spots": 1234.0},
            log="xds/COLSPOT.LP",
        )
    )
    record.set_run(
        r.Run(
            "scale",
            StepKind.SCALE,
            "dials",
            artefacts={"reflections": r.Artefact(reflections(Stage.SCALED), "../cohort_A/scaled.refl")},
            metrics={"cc_half": 0.99},
            cohort=r.Cohort("A", ["0000_x", "0001_x"], folder="../cohort_A"),
        )
    )
    record.set_run(r.Run("index", StepKind.INDEX, "dials", status=r.RunStatus.FAILED))
    r.save(str(tmp_path), record)
    data = json.loads((tmp_path / r.RECORD_FILENAME).read_text())
    assert data["version"] == 2 and data["descriptions"] == {"0": {"experiment": "a"}}
    loaded = r.load(str(tmp_path))
    assert loaded == record
    assert loaded.succeeded("find_spots") and not loaded.succeeded("index")
    assert loaded.run("find_spots").artefact(DataKind.REFLECTIONS).native == {"xds": "xds/SPOT.XDS"}


def test_load_without_record(tmp_path):
    assert r.load(str(tmp_path)) is None


def test_paths(tmp_path):
    folder = str(tmp_path)
    inside = os.path.join(folder, "sub", "a.refl")
    assert r.relative_path(inside, folder) == "sub/a.refl"
    outside = os.path.join(os.path.dirname(folder), "other.refl")
    assert r.relative_path(outside, folder) == outside
    assert r.absolute_path("sub/a.refl", folder) == os.path.normpath(inside)


def test_legacy_recovery(tmp_path):
    for name in ["imported.expt", "strong.refl", "indexed.expt", "indexed.refl",
                 "reindexed.expt", "reindexed.refl", "integrated.expt", "integrated.refl"]:
        (tmp_path / name).write_text("")
    record = legacy.recover(str(tmp_path))
    # Stops at the first gap: no refined files
    assert list(record.runs) == ["import", "find_spots", "index"]
    assert record.run("index").artefacts["experiments"].path == "reindexed.expt"
    assert legacy.recover(str(tmp_path / "missing")) is None
