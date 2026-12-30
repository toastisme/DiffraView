"""
XDS.INP editing and the XDS parameters a user can set per step. Pure
Python: no DIALS.
"""

from __future__ import annotations

import re

from ..kinds import StepKind

# Keywords a user may set, per step, with their help (README "XDS backend").
# Others (LIB=, NAME_TEMPLATE_OF_DATA_FRAMES=, JOB=, ...) are set by the driver.
PARAMS: dict[StepKind, dict[str, str]] = {
    StepKind.FIND_SPOTS: {
        "MAXIMUM_NUMBER_OF_STRONG_PIXELS": "Most strong pixels kept (default 1500000)",
        "MINIMUM_NUMBER_OF_PIXELS_IN_A_SPOT": "Fewest strong pixels in a spot (default 6)",
        "BACKGROUND_PIXEL": "Signal/noise below which a pixel is background (default 6.0)",
        "SIGNAL_PIXEL": "Signal/noise above which a pixel belongs to a spot (default 3.0)",
        "NBX": "Half-width of the background box along x (default 3)",
        "NBY": "Half-width of the background box along y (default 3)",
        "SPOT_MAXIMUM-CENTROID": "Largest distance of a spot's maximum from its centroid (default 3.0)",
        "SPOT_RANGE": "First and last image to search, e.g. '1 50' (default: all)",
        "INCLUDE_RESOLUTION_RANGE": "Low and high resolution limits, e.g. '50 0.8'",
        "EXCLUDE_RESOLUTION_RANGE": "A resolution range to leave out (e.g. an ice ring), '3.93 3.87'",
        "VALUE_RANGE_FOR_TRUSTED_DETECTOR_PIXELS": "Range of the pixel mask, e.g. '6000 30000'",
        "MAXIMUM_NUMBER_OF_PROCESSORS": "Threads (default: all)",
    },
    StepKind.INDEX: {
        "SPACE_GROUP_NUMBER": "Known space group number (0: unknown)",
        "UNIT_CELL_CONSTANTS": "Known cell, e.g. '78 78 37 90 90 90'",
        "INDEX_ERROR": "Largest error of indexed spots in index units (default 0.05)",
        "INDEX_MAGNITUDE": "Largest index of difference vectors (default 8)",
        "INDEX_QUALITY": "Fraction of spots a lattice must explain (default 0.8)",
        "MAXIMUM_ERROR_OF_SPOT_POSITION": "In pixels (default 3.0)",
        "MAXIMUM_ERROR_OF_SPINDLE_POSITION": "In degrees (default 2.0)",
        "MINIMUM_FRACTION_OF_INDEXED_SPOTS": "Fewest spots that must index (default 0.50)",
        "SEPMIN": "Smallest distance between spots in reciprocal space (default 6.0)",
        "CLUSTER_RADIUS": "Radius of reciprocal space clusters (default 3)",
        "REFINE(IDXREF)": "Parameters refined, e.g. 'CELL BEAM ORIENTATION AXIS DISTANCE'",
        "INCLUDE_RESOLUTION_RANGE": "Low and high resolution limits, e.g. '50 0.8'",
        "MAXIMUM_NUMBER_OF_PROCESSORS": "Threads (default: all)",
    },
    StepKind.INTEGRATE: {
        "INCLUDE_RESOLUTION_RANGE": "Low and high resolution limits, e.g. '50 0.8'",
        "DELPHI": "Rotation range of a profile-fitting batch in degrees (default 5)",
        "REFINE(INTEGRATE)": "Parameters refined, e.g. 'POSITION BEAM ORIENTATION CELL'",
        "BEAM_DIVERGENCE": "Fixed beam divergence in degrees (default: from the data)",
        "BEAM_DIVERGENCE_E.S.D.": "Its standard deviation",
        "REFLECTING_RANGE": "Fixed mosaicity in degrees (default: from the data)",
        "REFLECTING_RANGE_E.S.D.": "Its standard deviation",
        "MINPK": "Smallest percentage of a reflection's profile observed (default 75)",
        "NUMBER_OF_PROFILE_GRID_POINTS_ALONG_ALPHA/BETA": "Profile grid size (default 9)",
        "NUMBER_OF_PROFILE_GRID_POINTS_ALONG_GAMMA": "Profile grid size (default 9)",
        "MAXIMUM_NUMBER_OF_PROCESSORS": "Threads (default: all)",
    },
    StepKind.SCALE: {
        "SPACE_GROUP_NUMBER": "Known space group number (default: pointless, else CORRECT, decides)",
        "UNIT_CELL_CONSTANTS": "Known cell, with the space group",
        "FRIEDEL'S_LAW": "FALSE to keep anomalous pairs apart (default TRUE)",
        "INCLUDE_RESOLUTION_RANGE": "Low and high resolution limits, e.g. '50 0.8'",
        "STRICT_ABSORPTION_CORRECTION": "TRUE for a strict absorption correction (default FALSE)",
        "MAXIMUM_NUMBER_OF_PROCESSORS": "Threads (default: all)",
    },
}

# The driver's own options (lowercase, not written to XDS.INP)
OPTIONS: dict[StepKind, dict[str, str]] = {
    StepKind.SCALE: {
        "symmetry": "pointless (CCP4's, if installed; default) or correct (XDS' own choice)",
        "cc_half": "Cut the resolution where CC1/2 falls to this, as xia2 (blank: no cut)",
    },
}

# Numbers and words, separated by spaces: nothing that starts another keyword
_VALUE = re.compile(r"^[A-Za-z0-9 .+\-]{1,200}$")


def split_options(kind: StepKind, params: dict) -> tuple[dict, dict]:
    """(XDS keywords, driver options) of params."""
    options = OPTIONS.get(kind, {})
    keywords = {k: v for k, v in params.items() if k not in options}
    return keywords, {k: v for k, v in params.items() if k in options}


def check_params(kind: StepKind, params: dict) -> None:
    """Raises ValueError unless params are allowed XDS keywords with plain values."""
    allowed = {**PARAMS.get(kind, {}), **OPTIONS.get(kind, {})}
    for key, value in params.items():
        if key not in allowed:
            raise ValueError(f"{key} is not an XDS parameter of {kind.value}")
        if not isinstance(value, str) or not _VALUE.match(value):
            raise ValueError(f"{key}: value must be numbers or words separated by spaces")


def param_definitions(kind: StepKind, exclude=()) -> list[dict]:
    return [
        {
            "path": key,
            "type": "str",
            "help": help_text,
            "default": "",
            "choices": [],
            "multiple": False,
            "expertLevel": 0,
        }
        for key, help_text in {**PARAMS.get(kind, {}), **OPTIONS.get(kind, {})}.items()
        if key not in exclude
    ]


def _keyword(line: str) -> list[str]:
    """Keywords set on an XDS.INP line (several may share a line)."""
    line = line.split("!", 1)[0]
    return re.findall(r"([A-Z][A-Z0-9_'().\-/]*)=", line)


def set_keywords(text: str, values: dict[str, str]) -> str:
    """
    XDS.INP text with each keyword in values set (removed where None).
    Lines setting several keywords are split first.
    """
    lines = []
    for line in text.splitlines():
        content = line.split("!", 1)[0]
        keywords = _keyword(content)
        if len(keywords) > 1:
            parts = re.split(r"\s(?=[A-Z][A-Z0-9_'().\-/]*=)", content.strip())
            lines.extend(parts)
        else:
            lines.append(line)
    out = [line for line in lines if not (set(_keyword(line)) & set(values))]
    for key, value in values.items():
        if value is not None:
            out.append(f"{key}= {value}")
    return "\n".join(out) + "\n"


def get_keyword(text: str, key: str) -> str | None:
    for line in text.splitlines():
        content = line.split("!", 1)[0]
        match = re.search(rf"(?:^|\s){re.escape(key)}=\s*(.*?)(?=\s[A-Z][A-Z0-9_'().\-/]*=|$)", content)
        if match:
            return match.group(1).strip()
    return None


def parse_keywords(text: str) -> dict[str, str]:
    """{keyword: value} from XDS.INP-style text (later lines win)."""
    values = {}
    for line in text.splitlines():
        for key in _keyword(line):
            value = get_keyword(line, key)
            if value is not None:
                values[key] = value
    return values
