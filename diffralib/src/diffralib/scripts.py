"""
Analysis scripts (README "Scripts"): Python files an app ships in a folder,
each read by a pipeline node after a step. A script declares, as module-level
literals, what it reads, its params, the metrics it reports and the params of
later steps it may set; DiffraLib reads these without running the script.
It runs in its own process (`script_runner`), with the app's Python.
"""

from __future__ import annotations

import ast
import json
import math
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Any

from .kinds import ArtefactType, DataKind, ExperimentType, Stage, StepKind
from .spec import InputSlot, SpecRegistry, StepSpec

PREFIX = "script:"
_NAME = re.compile(r"[a-z][a-z0-9_]*")
_NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?")
_PARAM_TYPES = ("float", "int", "bool", "choice")
_DECLARED = ("NAME", "LABEL", "DESCRIPTION", "INPUTS", "PARAMS", "METRICS", "ADJUSTS")


class ScriptError(ValueError):
    pass


@dataclass(frozen=True)
class Param:
    type: str
    default: Any
    help: str = ""
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class Declaration:
    name: str
    path: str
    label: str
    description: str
    inputs: dict[str, tuple[ArtefactType, ...]]
    params: dict[str, Param] = field(default_factory=dict)
    metrics: tuple[str, ...] = ()
    adjusts: dict[StepKind, frozenset[str]] = field(default_factory=dict)

    @property
    def implementation(self) -> str:
        return PREFIX + self.name

    def to_json(self) -> dict:
        return {
            "name": self.name,
            "label": self.label,
            "description": self.description,
            "inputs": {
                slot: [str(t) for t in types] for slot, types in self.inputs.items()
            },
            "params": {
                name: {
                    "type": p.type,
                    "default": p.default,
                    "help": p.help,
                    "choices": list(p.choices),
                }
                for name, p in self.params.items()
            },
            "metrics": list(self.metrics),
            "adjusts": {k.value: sorted(v) for k, v in self.adjusts.items()},
        }


def script_name(implementation: str) -> str | None:
    """The script of a node's implementation ("script:<name>"), else None."""
    return implementation[len(PREFIX) :] if implementation.startswith(PREFIX) else None


def artefact_type(text: str) -> ArtefactType:
    """'strong reflections' or 'experiments' as an ArtefactType."""
    words = text.split()
    try:
        if len(words) == 1:
            return ArtefactType(DataKind(words[0]))
        if len(words) == 2:
            return ArtefactType(DataKind(words[1]), Stage(words[0]))
    except ValueError:
        pass
    raise ScriptError(f"Unknown data type {text!r}")


def read_declaration(path: str) -> Declaration:
    """A script's declaration, read without running it; ScriptError if invalid."""
    try:
        with open(path) as f:
            tree = ast.parse(f.read(), filename=path)
    except (OSError, SyntaxError) as e:
        raise ScriptError(f"Cannot read {os.path.basename(path)}: {e}") from e
    values: dict[str, Any] = {}
    has_run = False
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "run":
            has_run = True
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id in _DECLARED:
                try:
                    values[target.id] = ast.literal_eval(node.value)
                except ValueError as e:
                    raise ScriptError(f"{target.id} must be a literal") from e
    if not has_run:
        raise ScriptError("No run(inputs, params, work_dir) function")
    name = values.get("NAME")
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ScriptError("NAME must be lower-case letters, digits and _")
    inputs = values.get("INPUTS")
    if not isinstance(inputs, dict) or not inputs:
        raise ScriptError("INPUTS must map slot names to data types")
    return Declaration(
        name=name,
        path=os.path.abspath(path),
        label=str(values.get("LABEL") or name),
        description=str(values.get("DESCRIPTION") or ""),
        inputs={
            str(slot): tuple(artefact_type(t) for t in _as_list(types))
            for slot, types in inputs.items()
        },
        params={str(k): _param(k, v) for k, v in (values.get("PARAMS") or {}).items()},
        metrics=tuple(str(m) for m in values.get("METRICS") or ()),
        adjusts={
            _step_kind(kind): frozenset(str(p) for p in _as_list(names))
            for kind, names in (values.get("ADJUSTS") or {}).items()
        },
    )


def _as_list(value: Any) -> list:
    return list(value) if isinstance(value, (list, tuple, set, frozenset)) else [value]


def _step_kind(value: Any) -> StepKind:
    try:
        return StepKind(value)
    except ValueError as e:
        raise ScriptError(f"ADJUSTS names an unknown step {value!r}") from e


def _param(name: str, value: Any) -> Param:
    if not isinstance(value, dict) or value.get("type") not in _PARAM_TYPES:
        raise ScriptError(
            f"PARAMS[{name!r}] needs a type: one of {', '.join(_PARAM_TYPES)}"
        )
    param = Param(
        value["type"],
        value.get("default"),
        str(value.get("help", "")),
        tuple(str(c) for c in value.get("choices", ())),
    )
    if param.type == "choice" and not param.choices:
        raise ScriptError(f"PARAMS[{name!r}] is a choice without choices")
    if param.default is not None:
        _check_param(name, param, param.default)
    return param


def find_scripts(folder: str) -> dict[str, Declaration]:
    """The valid scripts in folder by name (invalid ones are left out)."""
    scripts: dict[str, Declaration] = {}
    if not os.path.isdir(folder):
        return scripts
    for filename in sorted(os.listdir(folder)):
        if not filename.endswith(".py") or filename.startswith("_"):
            continue
        try:
            declaration = read_declaration(os.path.join(folder, filename))
        except ScriptError:
            continue
        scripts.setdefault(declaration.name, declaration)
    return scripts


def find_script(folder: str, name: str) -> Declaration:
    """The script called name in folder; ScriptError if there is none."""
    if not _NAME.fullmatch(name or ""):
        raise ScriptError(f"Invalid script name {name!r}")
    declaration = find_scripts(folder).get(name)
    if declaration is None:
        raise ScriptError(f"No script {name!r} in {folder}")
    return declaration


def spec(declaration: Declaration) -> StepSpec:
    return StepSpec(
        kind=StepKind.ANALYSIS,
        implementation=declaration.implementation,
        inputs={slot: InputSlot(types) for slot, types in declaration.inputs.items()},
        outputs={},
        program=os.path.basename(declaration.path),
        metrics=frozenset(declaration.metrics),
        label=declaration.label,
        adjusts=dict(declaration.adjusts),
    )


def register(registry: SpecRegistry, declaration: Declaration) -> StepSpec:
    """Registers the script's spec once; returns it."""
    existing = registry.find(StepKind.ANALYSIS, declaration.implementation)
    if existing is not None:
        return existing
    script_spec = spec(declaration)
    registry.register(script_spec)
    return script_spec


def check_params(
    declaration: Declaration, values: dict[str, Any] | None
) -> dict[str, Any]:
    """The script's params with values (text from a client, or typed) checked
    and typed, defaults filled in; ScriptError if one is not valid."""
    values = dict(values or {})
    unknown = sorted(set(values) - set(declaration.params))
    if unknown:
        raise ScriptError(f"{declaration.label} has no parameter {unknown[0]!r}")
    result = {}
    for name, param in declaration.params.items():
        value = values.get(name, param.default)
        result[name] = None if value in (None, "") else _check_param(name, param, value)
    return result


def _check_param(name: str, param: Param, value: Any) -> Any:
    text = str(value).strip()
    if param.type == "bool":
        if text.lower() in ("true", "false"):
            return text.lower() == "true"
    elif param.type == "choice":
        if text in param.choices:
            return text
    elif _NUMBER.fullmatch(text):
        number = float(text)
        if param.type == "float":
            return number
        if number.is_integer():
            return int(number)
    raise ScriptError(f"{name}: {value!r} is not a valid {param.type}")


def check_adjustments(
    declaration: Declaration,
    adjustments: Any,
    programs: dict[StepKind, str],
) -> dict[StepKind, dict[str, Any]]:
    """
    The params a script returned for later steps, by step kind: only those
    it declared, as plain values, each checked by the DIALS parameter checks
    for its step's program (programs: kind -> e.g. "dials.scale").
    """
    if not adjustments:
        return {}
    if not isinstance(adjustments, dict):
        raise ScriptError("params must map step kinds to {name: value}")
    result: dict[StepKind, dict[str, Any]] = {}
    for kind_name, values in adjustments.items():
        kind = _step_kind(kind_name)
        allowed = declaration.adjusts.get(kind, frozenset())
        if not isinstance(values, dict):
            raise ScriptError(f"params[{kind_name!r}] must be {{name: value}}")
        for name, value in values.items():
            if name not in allowed:
                raise ScriptError(
                    f"{declaration.label} did not declare {kind.value} {name}"
                )
            items = value if isinstance(value, list) else [value]
            if not items or not all(
                isinstance(v, (str, int, float, bool)) for v in items
            ):
                raise ScriptError(
                    f"{kind.value} {name}: values must be text or numbers"
                )
        if kind in programs and values:
            from .dials.params import check_args

            try:
                check_args(programs[kind], values)
            except ValueError as e:
                raise ScriptError(f"{kind.value}: {e}") from e
        result[kind] = dict(values)
    return result


@dataclass
class ScriptResult:
    ok: bool
    metrics: dict[str, float] = field(default_factory=dict)
    # name -> {x, y, x_label, y_label}
    series: dict[str, dict[str, Any]] = field(default_factory=dict)
    # step kind -> {name: value}, for later steps (not yet checked)
    params: dict[str, dict[str, Any]] = field(default_factory=dict)
    summary: str = ""
    error: str = ""


def run_script(
    declaration: Declaration,
    inputs: dict[str, str],
    params: dict[str, Any],
    work_dir: str,
    log_path: str,
    timeout: float | None = None,
) -> ScriptResult:
    """Runs the script in a new process in work_dir; its output goes to log_path."""
    os.makedirs(work_dir, exist_ok=True)
    request = os.path.join(work_dir, "script_request.json")
    result_path = os.path.join(work_dir, "script_result.json")
    with open(request, "w") as f:
        json.dump({"inputs": inputs, "params": params}, f)
    if os.path.exists(result_path):
        os.remove(result_path)
    command = [
        sys.executable,
        "-m",
        "diffralib.script_runner",
        declaration.path,
        request,
        result_path,
    ]
    with open(log_path, "w") as log:
        try:
            completed = subprocess.run(
                command,
                cwd=work_dir,
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return ScriptResult(
                False, error=f"{declaration.label} took longer than {timeout} s"
            )
    if completed.returncode != 0 or not os.path.exists(result_path):
        return ScriptResult(False, error=f"{declaration.label} failed (see {log_path})")
    with open(result_path) as f:
        data = json.load(f)
    try:
        return ScriptResult(
            True,
            metrics=_metrics(data.get("metrics")),
            series=_series(data.get("series")),
            params=data.get("params") or {},
            summary=str(data.get("summary") or ""),
        )
    except ScriptError as e:
        return ScriptResult(False, error=f"{declaration.label}: {e}")


def _metrics(value: Any) -> dict[str, float]:
    if not value:
        return {}
    if not isinstance(value, dict):
        raise ScriptError("metrics must be {name: number}")
    result = {}
    for name, number in value.items():
        if isinstance(number, bool) or not isinstance(number, (int, float)):
            raise ScriptError(f"metric {name!r} is not a number")
        if math.isfinite(number):
            result[str(name)] = float(number)
    return result


def _series(value: Any) -> dict[str, dict[str, Any]]:
    if not value:
        return {}
    if not isinstance(value, dict):
        raise ScriptError("series must be {name: {x, y}}")
    result = {}
    for name, data in value.items():
        if not isinstance(data, dict):
            raise ScriptError(f"series {name!r} must be {{x, y}}")
        x, y = list(data.get("x") or []), list(data.get("y") or [])
        if len(x) != len(y) or not all(isinstance(v, (int, float)) for v in x + y):
            raise ScriptError(
                f"series {name!r}: x and y must be numbers of the same length"
            )
        result[str(name)] = {
            "x": x,
            "y": y,
            "x_label": str(data.get("x_label", "")),
            "y_label": str(data.get("y_label", "")),
        }
    return result


def dials_programs(
    registry: SpecRegistry, experiment_type: ExperimentType | None
) -> dict[StepKind, str]:
    """Kind -> DIALS program, for the steps a script may set params of."""
    programs = {}
    for kind in StepKind:
        found = registry.find(kind, "dials", experiment_type)
        if found is not None and found.program and found.program.startswith("dials."):
            programs[kind] = found.program.split()[0]
    return programs
