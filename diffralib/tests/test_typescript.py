from pathlib import Path

import pytest

from diffralib import record as r
from diffralib.dials import pipelines as p
from diffralib.kinds import ExperimentType, Stage, StepKind, reflections
from diffralib.registry import default_registry
from diffralib.typescript import SHAPES, generate

# The DiffraView client's copy (not in the conda package's test files)
TS_FILE = Path(__file__).parents[2] / "client" / "src" / "lib" / "diffralib.ts"


def keys(shape: str) -> tuple[set[str], set[str]]:
    fields = SHAPES[shape]
    required = {f for f in fields if not f.endswith("?")}
    optional = {f[:-1] for f in fields if f.endswith("?")}
    return required, optional


def check(shape: str, data: dict):
    required, optional = keys(shape)
    assert required <= set(data), (shape, required - set(data))
    assert set(data) <= required | optional, (shape, set(data) - required - optional)


def test_shapes_match_json():
    pipeline = p.default_pipeline(ExperimentType.ROTATION)
    data = pipeline.to_json()
    check("Pipeline", data)
    check("PipelineNode", data["nodes"][0])
    check("PipelineEdge", data["edges"][0])
    spec = default_registry().get(StepKind.FIND_SPOTS, "dials").to_json()
    check("StepSpec", spec)
    check("InputSlot", spec["inputs"]["experiments"])
    check("OutputSlot", spec["outputs"]["reflections"])
    check("ArtefactType", spec["outputs"]["reflections"]["type"])
    run = r.Run(
        "scale",
        StepKind.SCALE,
        "dials",
        artefacts={"reflections": r.Artefact(reflections(Stage.SCALED), "a", {"xds": "b"})},
        cohort=r.Cohort("A"),
    )
    record = r.Record(pipeline, {"scale": run}, ExperimentType.ROTATION, r.Origin("diffraproc"))
    data = record.to_json()
    check("RunRecord", data)
    check("Run", data["runs"]["scale"])
    check("Artefact", data["runs"]["scale"]["artefacts"]["reflections"])
    check("Cohort", data["runs"]["scale"]["cohort"])
    check("Origin", data["origin"])


def test_generated_file_is_current():
    if not TS_FILE.is_file():
        pytest.skip("no DiffraView client here")
    assert TS_FILE.read_text() == generate(), (
        "Run: python -m diffralib.typescript ../client/src/lib/diffralib.ts"
    )
