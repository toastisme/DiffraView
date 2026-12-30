"""
Finding CCP4 and running its programs. Pure Python: no DIALS. CCP4 is
$CCP4, else the CCP4 whose aimless is on the PATH, else the newest
/opt/xtal/ccp4-* or /opt/ccp4-* (README "CCP4").
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import tempfile

PROGRAMS = ("pointless", "aimless", "ctruncate", "freerflag")


class CCP4Error(RuntimeError):
    pass


def ccp4_root() -> str | None:
    root = os.environ.get("CCP4")
    if root and os.path.isdir(os.path.join(root, "bin")):
        return root
    aimless = shutil.which("aimless")
    if aimless:
        return os.path.dirname(os.path.dirname(os.path.realpath(aimless)))
    found = sorted(glob.glob("/opt/xtal/ccp4-*") + glob.glob("/opt/ccp4-*"))
    found = [f for f in found if os.path.isfile(os.path.join(f, "bin", "aimless"))]
    return found[-1] if found else None


def program(name: str, root: str | None = None) -> str | None:
    root = root or ccp4_root()
    if root is None:
        return None
    path = os.path.join(root, "bin", name)
    return path if os.path.isfile(path) else None


def available(names=PROGRAMS) -> bool:
    root = ccp4_root()
    return root is not None and all(program(n, root) for n in names)


def environment(root: str) -> dict[str, str]:
    """What CCP4's setup script sets that its programs need."""
    scratch = os.environ.get("CCP4_SCR") or tempfile.gettempdir()
    return {
        "CCP4": root,
        "CLIBD": os.path.join(root, "lib", "data"),
        "CINCL": os.path.join(root, "include"),
        "CCP4_SCR": scratch,
        "PATH": os.path.join(root, "bin") + os.pathsep + os.environ.get("PATH", ""),
    }


def run(name: str, args: list[str], stdin: str, cwd: str, log) -> str:
    """Runs a CCP4 program in cwd with keyword input stdin; its output, also copied to log."""
    root = ccp4_root()
    path = program(name, root)
    if path is None:
        raise CCP4Error(f"CCP4 {name} is not installed")
    log.write(f"\n=== {name} {' '.join(args)}\n{stdin}\n")
    result = subprocess.run(
        [path, *args],
        cwd=cwd,
        input=stdin,
        capture_output=True,
        text=True,
        env={**os.environ, **environment(root)},
    )
    output = result.stdout + result.stderr
    log.write(output)
    log.flush()
    if result.returncode != 0:
        tail = "\n".join(output.strip().splitlines()[-15:])
        raise CCP4Error(f"{name} failed (exit {result.returncode}):\n{tail}")
    return output


def echo(message: str, log) -> None:
    print(message, flush=True)
    log.write(message + "\n")
    log.flush()
