import pytest

from diffralib.params import command_line, merge, params_to_phil, phil_to_params


def test_nested_scopes_and_comments():
    text = """
# a comment
spotfinder {
  threshold {
    dispersion.gain = 1.5  # trailing
    algorithm = *dispersion dispersion_extended
  }
  filter.min_spot_size = 3
}
indexing { method = fft1d }
output.log = "my file.log"
"""
    assert phil_to_params(text) == {
        "spotfinder.threshold.dispersion.gain": "1.5",
        "spotfinder.threshold.algorithm": "dispersion",
        "spotfinder.filter.min_spot_size": "3",
        "indexing.method": "fft1d",
        "output.log": "my file.log",
    }


def test_round_trip():
    params = {
        "known_symmetry.space_group": "P 21 21 21",
        "known_symmetry.unit_cell": "10 20 30 90 90 90",
        "output.html": "",
    }
    assert phil_to_params(params_to_phil(params)) == params


def test_bad_text():
    with pytest.raises(ValueError):
        phil_to_params("a {\n b = 1\n")
    with pytest.raises(ValueError):
        phil_to_params("}")
    with pytest.raises(ValueError):
        phil_to_params("just words")


def test_command_line_and_merge():
    assert command_line({"a.b": "1", "c": "x y"}) == ["a.b=1", "c=x y"]
    assert merge({"a": "1", "b": "2"}, {"b": "3"}) == {"a": "1", "b": "3"}


def test_choices_read_as_chosen_words():
    text = "spotfinder.threshold.algorithm = dispersion *dispersion_extended radial_profile\nfix = *cell orientation *all\n"
    assert phil_to_params(text) == {
        "spotfinder.threshold.algorithm": "dispersion_extended",
        "fix": "cell+all",
    }


def test_continued_lines():
    text = "indexing {\n  method = *fft1d fft3d \\\n           pink_indexer\n}\n"
    assert phil_to_params(text) == {"indexing.method": "fft1d"}
