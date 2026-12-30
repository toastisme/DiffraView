from diffralib.catalogue import implementation_label, node_types
from diffralib.kinds import ExperimentType, StepKind
from diffralib.registry import default_registry


def test_rotation_node_types():
    kinds = [StepKind.FIND_SPOTS, StepKind.INDEX, StepKind.REFINE]
    types = node_types(default_registry(), ExperimentType.ROTATION, kinds)
    assert [(s.kind, s.implementation) for s in types] == [
        (StepKind.FIND_SPOTS, "dials"),
        (StepKind.FIND_SPOTS, "xds"),
        (StepKind.INDEX, "dials"),
        (StepKind.INDEX, "xds"),
        (StepKind.REFINE, "dials"),
    ]


def test_tof_node_types_have_mantid_not_xds():
    types = node_types(default_registry(), ExperimentType.TOF, [StepKind.INTEGRATE])
    assert [s.implementation for s in types] == ["dials", "mantid"]
    assert types[0].program == "dials.tof_integrate"


def test_all_kinds_by_default():
    types = node_types(default_registry())
    assert {s.kind for s in types} == {s.kind for s in default_registry().all()}
    assert implementation_label("xds") == "XDS"
    assert implementation_label("ml:unet") == "ml:unet"
