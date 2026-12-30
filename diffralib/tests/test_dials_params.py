"""Parameters are checked before they reach DIALS (needs DIALS)."""

import pytest

pytest.importorskip("dials")

from diffralib.dials.params import (  # noqa: E402
    ParameterError,
    check_args,
    parameter_definitions,
)
from diffralib.params import command_line  # noqa: E402


def test_tab_args_accepted():
    # As the find spots tab sends them: suffixes of the full paths
    check_args(
        "dials.find_spots",
        {
            "threshold.algorithm": "dispersion_extended",
            "gain": "1.0",
            "kernel_size": "3,3",
            "min_local": 2,
            "spotfinder.filter.d_min": "None",
            "per_image_statistics": True,
            "region_of_interest": "0 100 0 100",
        },
    )
    check_args(
        "dials.index", {"space_group": "P 21 21 21", "unit_cell": "10,10,10,90,90,90"}
    )


@pytest.mark.parametrize(
    "args, message",
    [
        # DIALS would evaluate these as Python
        ({"gain": "__import__('os').getpid()"}, "not allowed"),
        ({"gain": "2*3"}, "not a number"),
        ({"spotfinder.filter.min_spot_size": "len(x)"}, "not a whole number"),
        # Phil syntax in a value
        ({"gain": "1\noutput.reflections=x"}, "not allowed"),
        ({"gain": "1 } output { log = x"}, "not allowed"),
        ({"no_such_parameter": "1"}, "has no parameter"),
        ({"d_min": "2"}, "could be any of"),
        ({"output.reflections": "/tmp/strong.refl"}, "set automatically"),
        ({"output.log": "x.log"}, "set automatically"),
        ({"spotfinder.lookup.mask": "/tmp/pixels.mask"}, "set automatically"),
        ({"spotfinder.hot_mask_prefix": "../../hot"}, "plain text"),
        ({"threshold.algorithm": "other"}, "one of"),
        ({"per_image_statistics": "maybe"}, "True or False"),
        ({"gain": ["1"]}, "can only be given once"),
        ({"untrusted.circle": ["1 2 3", "1 2 x"]}, "list of whole numbers"),
        ({"untrusted.circle": [["1"]]}, "Unsupported value"),
        ({"gain; rm": "1"}, "Not a parameter name"),
    ],
)
def test_unsafe_args_rejected(args, message):
    with pytest.raises(ParameterError, match=message):
        check_args("dials.find_spots", args)


def test_repeated_args():
    args = {"untrusted.circle": ["1,2,3", "4 5 6"], "spotfinder.filter.d_min": "2"}
    check_args("dials.find_spots", args)
    assert command_line(args) == [
        "untrusted.circle=1,2,3",
        "untrusted.circle=4 5 6",
        "spotfinder.filter.d_min=2",
    ]


@pytest.mark.parametrize(
    "command, name",
    [
        ("dials.refine", "sauter_poon.pdf"),
        ("dials.integrate", "integration.debug.reference.filename"),
        ("dials.integrate", "background.gmodel.model"),
        ("dials.scale", "filtering.output.scale_and_filter_results"),
    ],
)
def test_file_names_rejected(command, name):
    with pytest.raises(ParameterError, match="names a file"):
        check_args(command, {name: "integrated.refl"})
    paths = {d["path"] for d in parameter_definitions(command)}
    assert not [p for p in paths if p.endswith(name)]


def test_param_definitions():
    by_path = {d["path"]: d for d in parameter_definitions("dials.find_spots")}
    assert not [p for p in by_path if p.startswith("output.")]
    assert "spotfinder.lookup.mask" not in by_path
    assert by_path["spotfinder.threshold.algorithm"]["choices"] == [
        "dispersion",
        "dispersion_extended",
        "radial_profile",
    ]
    assert by_path["spotfinder.threshold.algorithm"]["default"] == "dispersion_extended"
    assert by_path["spotfinder.filter.untrusted.circle"]["multiple"] is True
    assert by_path["spotfinder.filter.d_min"]["multiple"] is False


def test_input_paths_must_be_files(tmp_path):
    reference = tmp_path / "reference.mtz"
    with pytest.raises(ParameterError, match="not a file"):
        check_args("dials.merge", {"r_free_flags.reference": str(reference)})
    reference.write_bytes(b"")
    check_args("dials.merge", {"r_free_flags.reference": str(reference)})


def test_tof_correction_runs_are_input_paths(tmp_path):
    vanadium = tmp_path / "vanadium run.nxs"
    vanadium.write_bytes(b"")
    check_args(
        "dials.tof_integrate",
        {"corrections.incident_run": str(vanadium), "corrections.empty_run": "None"},
    )
    with pytest.raises(ParameterError, match="not a file"):
        check_args("dials.tof_integrate", {"corrections.empty_run": str(tmp_path / "x.nxs")})
