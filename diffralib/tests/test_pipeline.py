import pytest

from diffralib.dials import pipelines as p
from diffralib.dials.specs import register as register_dials
from diffralib.kinds import ExperimentType, Stage, StepKind, experiments, reflections
from diffralib.pipeline import Node, Pipeline, PipelineError
from diffralib.registry import default_registry
from diffralib.spec import InputSlot, OutputSlot, SpecRegistry, StepSpec

ROTATION = ExperimentType.ROTATION


def fake_xds_registry() -> SpecRegistry:
    """DIALS plus XDS specs with the same DIALS-typed inputs and outputs."""
    registry = SpecRegistry()
    register_dials(registry)
    imported = experiments(Stage.IMPORTED)
    for kind, inputs, outputs in [
        (
            StepKind.FIND_SPOTS,
            {"experiments": InputSlot((imported,))},
            {
                "experiments": OutputSlot(imported, passthrough="experiments"),
                "reflections": OutputSlot(reflections(Stage.STRONG)),
            },
        ),
        (
            StepKind.INDEX,
            {
                "experiments": InputSlot((imported,)),
                "reflections": InputSlot((reflections(Stage.STRONG),)),
            },
            {
                "experiments": OutputSlot(experiments(Stage.INDEXED)),
                "reflections": OutputSlot(reflections(Stage.INDEXED)),
            },
        ),
        (
            StepKind.INTEGRATE,
            {
                "experiments": InputSlot((experiments(Stage.REFINED), experiments(Stage.INDEXED))),
                "reflections": InputSlot((reflections(Stage.REFINED), reflections(Stage.INDEXED))),
            },
            {
                "experiments": OutputSlot(experiments(Stage.INTEGRATED)),
                "reflections": OutputSlot(reflections(Stage.INTEGRATED)),
            },
        ),
    ]:
        registry.register(
            StepSpec(
                kind,
                "xds",
                inputs,
                outputs,
                experiment_types=frozenset({ROTATION}),
                program="xds",
            )
        )
    return registry


# DiffraView's processing/steps.py tables, which the default pipeline must reproduce
STEP_INPUT_FROM = {
    "find_spots": "import",
    "index": "find_spots",
    "refine_bravais_settings": "index",
    "reindex": "index",
    "refine": "index",
    "integrate": "refine",
    "symmetry": "integrate",
    "apply_symmetry": "integrate",
    "scale": "integrate",
    "export_scaled": "scale",
    "merge": "scale",
    "export": "integrate",
}
STEP_INPUT_OPTIONS = {
    "scale": ["integrate", "apply_symmetry"],
    "export": ["integrate", "apply_symmetry"],
}
AFTER_INTEGRATE = ["symmetry", "apply_symmetry", "scale", "export_scaled", "merge", "export"]
SUCCEEDING_STEPS = {
    "find_spots": ["index", "refine_bravais_settings", "reindex", "refine", "integrate", *AFTER_INTEGRATE],
    "index": ["refine_bravais_settings", "reindex", "refine", "integrate", *AFTER_INTEGRATE],
    "reindex": ["refine", "integrate", *AFTER_INTEGRATE],
    "refine": ["integrate", *AFTER_INTEGRATE],
    "integrate": AFTER_INTEGRATE,
    "apply_symmetry": ["scale", "export_scaled", "merge", "export"],
    "scale": ["export_scaled", "merge"],
}


def test_rotation_pipeline_reproduces_diffraview_tables():
    pipeline = p.default_pipeline(ROTATION)
    assert pipeline.problems(default_registry(), ROTATION) == []
    for node, source in STEP_INPUT_FROM.items():
        assert p.primary_source(pipeline, node) == source, node
    for node, options in STEP_INPUT_OPTIONS.items():
        assert p.input_options(pipeline, node) == options
    for node, after in SUCCEEDING_STEPS.items():
        assert sorted(pipeline.downstream(node)) == sorted(after), node


def test_tof_pipeline_scales_after_cosym():
    registry = default_registry()
    pipeline = p.default_pipeline(ExperimentType.TOF)
    ids = [n.id for n in pipeline.nodes]
    assert ids[-4:] == ["cosym", "lambda_norm", "scale", "export_scaled"]
    assert "symmetry" not in ids and "merge" not in ids and "export" not in ids
    assert pipeline.specs(registry, ExperimentType.TOF)["integrate"].program == "dials.tof_integrate"
    assert p.input_options(pipeline, "scale") == ["integrate", "cosym", "lambda_norm"]
    options = ["integrate", "cosym", "lambda_norm", "scale"]
    assert p.input_options(pipeline, "export_scaled") == options


def test_order_puts_sources_first():
    pipeline = p.default_pipeline(ROTATION)
    order = pipeline.order()
    for edge in pipeline.edges:
        assert order.index(edge.source) < order.index(edge.target)


def test_mixed_xds_and_dials_default_pipeline():
    registry = fake_xds_registry()
    pipeline = p.default_pipeline(
        ROTATION, {"find_spots": "xds", "integrate": "xds"}, registry=registry
    )
    assert pipeline.node("find_spots").implementation == "xds"
    assert pipeline.node("index").implementation == "dials"
    assert pipeline.problems(registry, ROTATION) == []


def test_mixed_chain_connects_latest_matching_outputs():
    registry = fake_xds_registry()
    pipeline = Pipeline.chain(
        [
            Node("a", StepKind.IMPORT, "dials"),
            Node("b", StepKind.FIND_SPOTS, "xds"),
            Node("c", StepKind.INDEX, "xds"),
            Node("d", StepKind.REFINE, "dials"),
            Node("e", StepKind.INTEGRATE, "xds"),
            Node("f", StepKind.SYMMETRY, "dials"),
            Node("g", StepKind.SCALE, "dials"),
            Node("h", StepKind.EXPORT, "dials"),
        ],
        registry,
        ROTATION,
    )
    assert pipeline.problems(registry, ROTATION) == []
    assert [e.source for e in pipeline.sources("c", "experiments")] == ["b"]
    assert [e.source for e in pipeline.sources("g", "reflections")] == ["f"]
    assert [e.source for e in pipeline.sources("h", "reflections")] == ["g"]


def test_implementation_without_spec_is_rejected():
    with pytest.raises(KeyError):
        p.default_pipeline(ROTATION, {"refine": "xds"}, registry=fake_xds_registry())
    pipeline = Pipeline([Node("a", StepKind.IMPORT, "dials"), Node("b", StepKind.REFINE, "xds")])
    problems = pipeline.problems(fake_xds_registry(), ROTATION)
    assert "xds cannot run refine for ROTATION data" in problems


def test_type_mismatch_and_missing_input():
    registry = default_registry()
    pipeline = Pipeline([Node("a", StepKind.IMPORT, "dials"), Node("b", StepKind.INDEX, "dials")])
    pipeline.connect("a", "experiments", "b", "reflections")
    problems = pipeline.problems(registry, ROTATION)
    assert "b reflections cannot read imported experiments from a" in problems
    assert "b needs imported experiments (experiments) from an earlier step" in problems
    with pytest.raises(PipelineError):
        pipeline.check(registry, ROTATION)


def test_unsupported_experiment_type():
    pipeline = Pipeline([Node("a", StepKind.IMPORT, "dials"), Node("s", StepKind.MERGE, "dials")])
    pipeline.auto_connect("s", default_registry(), None)
    problems = pipeline.problems(default_registry(), ExperimentType.TOF)
    assert "dials cannot run merge for TOF data" in problems


def test_cycle():
    pipeline = Pipeline([Node("a", StepKind.REFINE, "dials"), Node("b", StepKind.REFINE, "dials")])
    pipeline.connect("a", "experiments", "b", "experiments")
    pipeline.connect("b", "experiments", "a", "experiments")
    with pytest.raises(PipelineError, match="Cycle"):
        pipeline.order()


def test_json_round_trip():
    pipeline = p.default_pipeline(ROTATION)
    pipeline.node("index").params["indexing.method"] = "fft1d"
    pipeline.node("index").ui["x"] = 12
    pipeline.inputs["space_group"] = "P 21 21 21"
    copy = Pipeline.from_json(pipeline.to_json())
    assert copy == pipeline


def test_remove_node_drops_edges():
    pipeline = p.default_pipeline(ROTATION)
    pipeline.remove("reindex")
    assert not any("reindex" in (e.source, e.target) for e in pipeline.edges)
    assert pipeline.problems(default_registry(), ROTATION) == []


def test_downstream_through_chosen_edges():
    pipeline = p.default_pipeline(ROTATION)
    data_only = lambda edge: edge.target_slot != "solutions"  # noqa: E731
    assert "apply_symmetry" in pipeline.downstream("symmetry")
    assert pipeline.downstream("symmetry", data_only) == []
    assert pipeline.upstream("reindex", data_only) == ["import", "find_spots", "index"]


def test_add_default_node_to_another_pipeline():
    nodes = [
        Node("import", StepKind.IMPORT, "dials"),
        Node("find_spots", StepKind.FIND_SPOTS, "dials"),
        Node("index", StepKind.INDEX, "dials"),
        Node("refine", StepKind.REFINE, "dials"),
    ]
    pipeline = Pipeline.chain(nodes, default_registry(), ExperimentType.ROTATION)
    p.add_default_node(pipeline, "reindex")
    assert [n.id for n in pipeline.nodes] == ["import", "find_spots", "index", "reindex", "refine"]
    assert [e.source for e in pipeline.sources("refine", "reflections")] == ["index", "reindex"]
    assert [e.source for e in pipeline.sources("reindex", "experiments")] == ["index"]
    p.add_default_node(pipeline, "reindex")
    assert len(pipeline.nodes) == 5


def test_ui_round_trip_and_links():
    pipeline = p.default_pipeline(ROTATION)
    pipeline.ui = {"groups": [{"id": "g1", "nodeIds": ["find_spots", "index"]}]}
    pipeline.node("index").ui = {"x": 10, "y": 20}
    copy = Pipeline.from_json(pipeline.to_json())
    assert copy.ui == pipeline.ui
    assert copy.node("index").ui == {"x": 10, "y": 20}
    links = pipeline.links()
    assert ("find_spots", "index") in links
    assert len(links) == len(set(links))
    assert Pipeline.from_json({"nodes": [], "edges": []}).ui == {}
