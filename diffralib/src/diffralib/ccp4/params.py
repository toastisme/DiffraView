"""The CCP4 export's options. Pure Python."""

from __future__ import annotations

import re

from ..kinds import StepKind

PARAMS: dict[StepKind, dict[str, str]] = {
    StepKind.EXPORT: {
        "anomalous": "true to merge I+ and I- separately (default false)",
        "small_molecule": "true to also write SHELX files (dials.export) (default false)",
        "freerfrac": "Fraction of reflections flagged free (default 0.05)",
    },
}

_VALUE = re.compile(r"^[A-Za-z0-9.]{1,20}$")


def check_params(kind: StepKind, params: dict) -> None:
    allowed = PARAMS.get(kind, {})
    for key, value in params.items():
        if key not in allowed:
            raise ValueError(f"{key} is not a CCP4 parameter of {kind.value}")
        if not isinstance(value, str) or not _VALUE.match(value):
            raise ValueError(f"{key}: value must be a number or a word")


def is_true(value: str | None) -> bool:
    return (value or "").lower() in ("true", "yes", "1")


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
        for key, help_text in PARAMS.get(kind, {}).items()
        if key not in exclude
    ]
