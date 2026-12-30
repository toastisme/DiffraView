"""
Step parameters as flat {path: value} assignments, and conversion to and from
PHIL text. No libtbx: checking values against a program's PHIL is the
backend's job.
"""

from __future__ import annotations

import re

_ASSIGNMENT = re.compile(r"^([A-Za-z_][\w.]*)\s*=\s*(.*)$")
_SCOPE_OPEN = re.compile(r"^([A-Za-z_][\w.]*)\s*\{\s*$")


def _strip_comment(line: str) -> str:
    quote = None
    for i, char in enumerate(line):
        if char in "\"'":
            quote = None if quote == char else (quote or char)
        elif char == "#" and quote is None:
            return line[:i]
    return line


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _tokens(text: str) -> list[str]:
    """Lines with braces split onto their own lines."""
    out = []
    # A trailing backslash continues the line
    text = re.sub(r"\\[ \t]*\r?\n[ \t]*", " ", text)
    for raw in text.splitlines():
        line = _strip_comment(raw).strip()
        while line:
            if line.startswith("}"):
                out.append("}")
                line = line[1:].strip()
                continue
            brace = line.find("{")
            close = line.find("}")
            if brace != -1 and (close == -1 or brace < close) and "=" not in line[:brace]:
                out.append(line[: brace + 1].strip())
                line = line[brace + 1 :].strip()
            elif close != -1:
                out.append(line[:close].strip())
                line = line[close:].strip()
            else:
                out.append(line)
                line = ""
    return [t for t in out if t]


def _chosen(value: str) -> str:
    """The selected words of a PHIL choice ("a *b c" -> "b"), else value."""
    words = value.split()
    starred = [w[1:] for w in words if w.startswith("*")]
    return "+".join(starred) if starred else value


def phil_to_params(text: str) -> dict[str, str]:
    """Assignments in PHIL text, nested scopes flattened to dotted paths."""
    params: dict[str, str] = {}
    scopes: list[str] = []
    for token in _tokens(text):
        if token == "}":
            if not scopes:
                raise ValueError("Unmatched '}' in PHIL text")
            scopes.pop()
            continue
        if match := _SCOPE_OPEN.match(token):
            scopes.append(match.group(1))
            continue
        if match := _ASSIGNMENT.match(token):
            path = ".".join([*scopes, match.group(1)])
            params[path] = _chosen(_unquote(match.group(2).strip()))
            continue
        raise ValueError(f"Cannot read PHIL line {token!r}")
    if scopes:
        raise ValueError(f"Unclosed scope {'.'.join(scopes)!r} in PHIL text")
    return params


def params_to_phil(params: dict[str, str]) -> str:
    """One `path = value` line per parameter."""
    return "".join(f"{path} = {_phil_value(value)}\n" for path, value in params.items())


def _phil_value(value: str) -> str:
    value = str(value)
    if value.startswith(("'", '"')):
        return value
    if value == "" or re.search(r"[#{}]", value):
        return f'"{value}"'
    return value


def command_line(params: dict) -> list[str]:
    """
    Arguments for a DIALS-style command line; a list value gives a parameter
    repeated once per item.
    """
    return [
        f"{path}={v}"
        for path, value in params.items()
        for v in (value if isinstance(value, list) else [value])
    ]


def merge(*layers: dict[str, str]) -> dict[str, str]:
    """Later layers win."""
    merged: dict[str, str] = {}
    for layer in layers:
        merged.update(layer)
    return merged
