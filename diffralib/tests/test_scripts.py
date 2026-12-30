import os
import textwrap

import pytest

from diffralib import scripts
from diffralib.kinds import ExperimentType, Stage, StepKind, experiments, reflections
from diffralib.pipeline import PARAMS_SLOT, Node, Pipeline
from diffralib.registry import default_registry
from diffralib.spec import SpecRegistry

SCRIPT = """
NAME = "spot_trend"
LABEL = "Spot Trend"
INPUTS = {"experiments": "imported experiments", "reflections": ["strong reflections"]}
PARAMS = {
    "fraction": {"type": "float", "default": 0.5, "help": "Cutoff"},
    "mode": {"type": "choice", "default": "count", "choices": ["count", "sum"]},
}
METRICS = ["decay"]
ADJUSTS = {"scale": ["exclude_images", "d_min"]}


def run(inputs, params, work_dir):
    print("reading", sorted(inputs))
    BODY
"""


def _script(tmp_path, body="return {'metrics': {'decay': 0.25}}", name="spot_trend.py"):
    path = tmp_path / name
    path.write_text(textwrap.dedent(SCRIPT).replace("BODY", body))
    return str(path)


def test_declaration(tmp_path):
    declaration = scripts.read_declaration(_script(tmp_path))
    assert declaration.implementation == "script:spot_trend"
    assert declaration.inputs == {
        "experiments": (experiments(Stage.IMPORTED),),
        "reflections": (reflections(Stage.STRONG),),
    }
    assert declaration.adjusts == {
        StepKind.SCALE: frozenset({"exclude_images", "d_min"})
    }
    assert declaration.to_json()["params"]["mode"]["choices"] == ["count", "sum"]


def test_declaration_is_not_run(tmp_path):
    marker = tmp_path / "ran"
    path = tmp_path / "bad.py"
    path.write_text(
        f"open({str(marker)!r}, 'w')\nNAME = 'bad'\nINPUTS = {{}}\ndef run(*a): pass\n"
    )
    with pytest.raises(scripts.ScriptError, match="INPUTS"):
        scripts.read_declaration(str(path))
    assert not marker.exists()


def test_find_scripts(tmp_path):
    _script(tmp_path)
    (tmp_path / "broken.py").write_text("NAME = 1\n")
    assert list(scripts.find_scripts(str(tmp_path))) == ["spot_trend"]
    for name in ("../spot_trend", "spot/trend", "missing"):
        with pytest.raises(scripts.ScriptError):
            scripts.find_script(str(tmp_path), name)


def test_check_params(tmp_path):
    declaration = scripts.read_declaration(_script(tmp_path))
    assert scripts.check_params(declaration, {"fraction": "0.7"}) == {
        "fraction": 0.7,
        "mode": "count",
    }
    for bad in ({"fraction": "__import__('os')"}, {"mode": "max"}, {"other": "1"}):
        with pytest.raises(scripts.ScriptError):
            scripts.check_params(declaration, bad)


def test_check_adjustments(tmp_path):
    declaration = scripts.read_declaration(_script(tmp_path))
    programs = scripts.dials_programs(default_registry(), ExperimentType.ROTATION)
    checked = scripts.check_adjustments(
        declaration, {"scale": {"exclude_images": ["0:10:20"], "d_min": 1.5}}, programs
    )
    assert checked == {StepKind.SCALE: {"exclude_images": ["0:10:20"], "d_min": 1.5}}
    for bad in (
        {"scale": {"absorption_level": "high"}},
        {"integrate": {"d_min": 1.5}},
        {"scale": {"d_min": "1;rm"}},
    ):
        with pytest.raises(scripts.ScriptError):
            scripts.check_adjustments(declaration, bad, programs)


def test_run_script(tmp_path):
    body = (
        "return {'metrics': {'decay': 0.25}, 'series': {'n': {'x': [1, 2], 'y': [5, 3]}},"
        " 'params': {'scale': {'d_min': 2.0}}, 'summary': 'ok'}"
    )
    declaration = scripts.read_declaration(_script(tmp_path, body))
    work = tmp_path / "work"
    log = str(tmp_path / "script.log")
    result = scripts.run_script(
        declaration, {"reflections": "a.refl"}, {}, str(work), log
    )
    assert result.ok, result.error
    assert result.metrics == {"decay": 0.25}
    assert result.series["n"]["y"] == [5, 3]
    assert result.params == {"scale": {"d_min": 2.0}}
    with open(log) as f:
        assert "reading ['reflections']" in f.read()


def test_failing_script(tmp_path):
    declaration = scripts.read_declaration(
        _script(tmp_path, "raise RuntimeError('no data')")
    )
    log = str(tmp_path / "script.log")
    result = scripts.run_script(declaration, {}, {}, str(tmp_path / "w"), log)
    assert not result.ok and "failed" in result.error
    with open(log) as f:
        assert "no data" in f.read()
    declaration = scripts.read_declaration(
        _script(tmp_path, "return {'metrics': {'decay': 'big'}}", "other.py")
    )
    assert not scripts.run_script(declaration, {}, {}, str(tmp_path / "w2"), log).ok


def test_params_edges(tmp_path):
    registry = SpecRegistry()
    for spec in default_registry().all():
        registry.register(spec)
    declaration = scripts.read_declaration(_script(tmp_path))
    scripts.register(registry, declaration)
    scripts.register(registry, declaration)
    pipeline = Pipeline.chain(
        [
            Node("import", StepKind.IMPORT, "dials"),
            Node("find_spots", StepKind.FIND_SPOTS, "dials"),
            Node("index", StepKind.INDEX, "dials"),
        ],
        registry,
        ExperimentType.ROTATION,
    )
    pipeline.add(Node("trend", StepKind.ANALYSIS, declaration.implementation))
    pipeline.connect("find_spots", "experiments", "trend", "experiments")
    pipeline.connect("find_spots", "reflections", "trend", "reflections")
    assert pipeline.problems(registry, ExperimentType.ROTATION) == []
    pipeline.connect("trend", PARAMS_SLOT, "index", PARAMS_SLOT)
    assert pipeline.problems(registry, ExperimentType.ROTATION) == [
        "trend cannot set params of index (index)"
    ]
    assert os.path.basename(scripts.spec(declaration).program) == "spot_trend.py"
