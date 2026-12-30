"""
Mantid step parameters: a fixed list per step, each with a type, checked
before anything runs (values are never evaluated). Names are the Mantid
algorithm properties they set, except NStd (FindSXPeaks' background is the
bank's mean + NStd standard deviations), PeakSource, GlobalB, the
DetectorCalibration file (LoadParameterFile on every run) and the
corrections (README "Mantid").
"""

from __future__ import annotations

import os
import re

from ..kinds import StepKind

_CROP = {
    "TofMin": ("float", 700.0, "Lowest time of flight used (µs)"),
    "TofMax": ("float", 18800.0, "Highest time of flight used (µs)"),
    "DetectorCalibration": (
        "file", None, "Detector calibration (.xml, LoadParameterFile) for every run", (".xml",)
    ),
}

_RUN_SUFFIXES = (".nxs", ".raw")


SPHERE_FIELDS = ("Radius", "NumberDensity", "ScatteringXSection", "AbsorptionXSection")


def _sphere(who: str, radius_help: str) -> dict[str, tuple]:
    """A sphere's absorption (SetSample + SphericalAbsorption), as dials.tof_integrate's."""
    return {
        f"{who}Radius": ("float", None, f"{radius_help} sphere radius (mm)"),
        f"{who}NumberDensity": ("float", None, f"{who} number density (atoms / Å³)"),
        f"{who}ScatteringXSection": ("float", None, f"{who} scattering cross section (barn)"),
        f"{who}AbsorptionXSection": ("float", None, f"{who} absorption cross section (barn)"),
    }


# name -> (type, default, help[, choices]); type: float, int, bool, choice, path
PARAMS: dict[StepKind, dict[str, tuple]] = {
    StepKind.FIND_SPOTS: {
        "NStd": ("float", 8.0, "Background: the bank's mean + NStd standard deviations"),
        "XResolution": ("float", 400.0, "Peaks closer in time of flight are merged (µs)"),
        "PhiResolution": ("float", 3.0, "Peaks closer in phi are merged (degrees)"),
        "TwoThetaResolution": ("float", 3.0, "Peaks closer in two theta are merged (degrees)"),
        "MaskEdges": ("bool", True, "Ignore the edge pixels and tubes of each bank"),
        **_CROP,
    },
    StepKind.INDEX: {
        "GlobalB": (
            "bool",
            False,
            "Several runs: one cell fitted to all (needs the cell), else each run's own",
        ),
        "CalibratePanels": (
            "bool",
            False,
            (
                "Fit each bank's position to the run with most indexed peaks "
                "(SCDCalibratePanels; needs the cell); later Mantid steps use it"
            ),
        ),
        "MinD": ("float", 3.0, "FindUBUsingFFT: shortest cell edge (Å)"),
        "MaxD": ("float", 15.0, "FindUBUsingFFT: longest cell edge (Å)"),
        "Tolerance": ("float", 0.15, "Largest hkl error of an indexed peak"),
        "a": ("float", None, "Known cell (all six or none): FindUBUsingLatticeParameters"),
        "b": ("float", None, "Known cell b (Å)"),
        "c": ("float", None, "Known cell c (Å)"),
        "alpha": ("float", None, "Known cell alpha (degrees)"),
        "beta": ("float", None, "Known cell beta (degrees)"),
        "gamma": ("float", None, "Known cell gamma (degrees)"),
        **_CROP,
    },
    StepKind.REFINE: {
        "Tolerance": ("float", 0.15, "Largest hkl error of an indexed peak"),
        "AdjustSampleOffsets": ("bool", True, "OptimizeCrystalPlacement: refine the sample position"),
        "OptimizeGoniometerTilt": ("bool", True, "OptimizeCrystalPlacement: refine the goniometer tilt"),
        "MaxSamplePositionChangeMeters": (
            "float", 0.025, "OptimizeCrystalPlacement: largest sample move (m)"
        ),
        **_CROP,
    },
    StepKind.INTEGRATE: {
        "PeakSource": (
            "choice",
            "Predicted",
            "Integrate peaks predicted from the cell, or only the indexed spots",
            ("Predicted", "Indexed"),
        ),
        "Tolerance": ("float", 0.15, "FindUBUsingIndexedPeaks: largest hkl error"),
        "WavelengthMin": ("float", 0.45, "PredictPeaks: shortest wavelength (Å)"),
        "WavelengthMax": ("float", 10.0, "PredictPeaks: longest wavelength (Å)"),
        "MinDSpacing": ("float", 0.35, "PredictPeaks: smallest d-spacing (Å)"),
        "MaxDSpacing": ("float", 100.0, "PredictPeaks: largest d-spacing (Å)"),
        "ReflectionCondition": (
            "choice",
            "Primitive",
            "PredictPeaks: lattice centring",
            (
                "Primitive",
                "C-face centred",
                "A-face centred",
                "B-face centred",
                "Body centred",
                "All-face centred",
                "Rhombohedrally centred, obverse",
                "Rhombohedrally centred, reverse",
                "Hexagonally centred, reverse",
            ),
        ),
        "PeakRadius": ("float", 0.3, "IntegratePeaksMD: peak radius (Å⁻¹)"),
        "BackgroundInnerRadius": ("float", 0.31, "IntegratePeaksMD: background inner radius"),
        "BackgroundOuterRadius": ("float", 0.385, "IntegratePeaksMD: background outer radius"),
        "Ellipsoid": ("bool", True, "IntegratePeaksMD: ellipsoidal peaks"),
        "FixQAxis": ("bool", False, "IntegratePeaksMD: fix the ellipsoid's Q axis"),
        "FixMajorAxisLength": ("bool", True, "IntegratePeaksMD: fix the major axis length"),
        "UseCentroid": ("bool", True, "IntegratePeaksMD: centre on the peak's centroid"),
        "VanadiumRun": ("file", None, "Vanadium run (.nxs/.raw) to normalise by", _RUN_SUFFIXES),
        "EmptyRun": (
            "file", None, "Empty instrument run (.nxs/.raw) to subtract", _RUN_SUFFIXES
        ),
        "VanadiumRebunch": ("int", 7, "Vanadium and empty runs: Rebunch NBunch"),
        "VanadiumSmoothPoints": ("int", 15, "Vanadium and empty runs: SmoothData NPoints"),
        **_sphere("Vanadium", "Vanadium"),
        **_sphere("Sample", "Sample"),
        "LorentzCorrection": ("bool", True, "ConvertToDiffractionMDWorkspace: Lorentz correction"),
        **_CROP,
    },
    StepKind.EXPORT: {
        "Format": ("choice", "SHELX", "SaveReflections format", ("SHELX", "Jana", "GSAS", "Fullprof")),
        "MinIntensOverSigma": ("float", 0.0, "SaveReflections: smallest I/σ written"),
        **_CROP,
    },
}

# SaveReflections format -> the file the export step writes in its folder
EXPORT_FILES = {
    "SHELX": "exported.hkl",
    "Jana": "exported.int",
    "GSAS": "exported_gsas.hkl",
    "Fullprof": "exported_fullprof.int",
}

_FLOAT = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
_INT = re.compile(r"^\d+$")


def _value(kind: StepKind, name: str, value):
    spec = PARAMS[kind][name]
    type_ = spec[0]
    text = value if isinstance(value, str) else str(value)
    text = text.strip()
    if type_ == "float":
        if isinstance(value, bool) or not _FLOAT.match(text):
            raise ValueError(f"{name} must be a number")
        return float(text)
    if type_ == "int":
        if isinstance(value, bool) or not _INT.match(text) or int(text) < 1:
            raise ValueError(f"{name} must be a whole number above 0")
        return int(text)
    if type_ == "bool":
        if text.lower() not in ("true", "false"):
            raise ValueError(f"{name} must be True or False")
        return text.lower() == "true"
    if type_ == "choice":
        if text not in spec[3]:
            raise ValueError(f"{name} must be one of {', '.join(spec[3])}")
        return text
    if type_ == "file":
        if any(ord(ch) < 32 for ch in text) or not os.path.isabs(text):
            raise ValueError(f"{name} must be an absolute path")
        if not text.lower().endswith(spec[3]) or not os.path.isfile(text):
            raise ValueError(f"{name} must be an existing {' or '.join(spec[3])} file")
        return text
    raise ValueError(f"{name} has unknown type {type_}")


def check_params(kind: StepKind, params: dict) -> dict:
    """The params as typed values; ValueError for any not allowed."""
    allowed = PARAMS.get(kind)
    if allowed is None:
        raise ValueError(f"Mantid cannot run {kind.value}")
    values = {}
    for name, value in params.items():
        if name not in allowed:
            raise ValueError(f"{name} is not a Mantid {kind.value} parameter")
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        values[name] = _value(kind, name, value)
    for who in ("Vanadium", "Sample"):
        given = [n for n in SPHERE_FIELDS if f"{who}{n}" in values]
        if given and len(given) != len(SPHERE_FIELDS):
            raise ValueError(f"{who} absorption needs all of {', '.join(who + n for n in SPHERE_FIELDS)}")
    return values


def with_defaults(kind: StepKind, params: dict) -> dict:
    values = {name: spec[1] for name, spec in PARAMS[kind].items()}
    values.update(check_params(kind, params))
    return values


def param_definitions(kind: StepKind, exclude=()) -> list[dict]:
    definitions = []
    for name, spec in PARAMS.get(kind, {}).items():
        if name in exclude:
            continue
        type_, default, help_ = spec[:3]
        choices = list(spec[3]) if type_ == "choice" else (["True", "False"] if type_ == "bool" else [])
        definitions.append(
            {
                "path": name,
                "type": "str",
                "help": help_,
                "default": "" if default is None else str(default),
                "choices": choices,
                "multiple": False,
                "expertLevel": 0,
            }
        )
    return definitions
