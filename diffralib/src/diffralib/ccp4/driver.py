"""
CCP4 export, as xia2's XDS pipelines finish (README "CCP4"): the scaled
data as an unmerged MTZ (pointless from XSCALE.HKL, else dials.export),
merged by aimless (ONLYMERGE: already scaled), then ctruncate and freerflag.
The CCP4 backend's command:

  python -m diffralib.ccp4.driver export --dir ccp4_export --experiments scaled.expt
      --reflections scaled.refl [--hkl xds_scale/XSCALE.HKL] [--params JSON] [--log ...]

Runs in the DIALS Python, from the processing folder.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

from ..kinds import StepKind
from . import params as ccp4_params
from . import tools

MERGED_MTZ = "merged.mtz"

# aimless' summary rows -> (name, column, scale): column 0 overall, 2 outer shell
_AIMLESS_ROWS = {
    "Rmerge  (all I+ and I-)": [("rmerge", 0, 1)],
    "Rmeas (all I+ & I-)": [("rmeas", 0, 1)],
    "Mean((I)/sd(I))": [("isigma", 0, 1)],
    "Mn(I) half-set correlation CC(1/2)": [("cc_half", 0, 1), ("cc_half_high", 2, 1)],
    "Completeness": [("completeness", 0, 1), ("completeness_high", 2, 1)],
    "Multiplicity": [("multiplicity", 0, 1)],
    "High resolution limit": [("d_min", 0, 1)],
}


def aimless_statistics(log_text: str) -> dict[str, float]:
    start = log_text.rfind("Overall  InnerShell  OuterShell")
    stats: dict[str, float] = {}
    if start < 0:
        return stats
    for line in log_text[start:].splitlines()[1:60]:
        for label, values in _AIMLESS_ROWS.items():
            if line.startswith(label):
                numbers = re.findall(r"-?\d+\.\d+|-?\d+", line[len(label) :])
                for name, column, scale in values:
                    if column < len(numbers):
                        stats.setdefault(name, float(numbers[column]) * scale)
    return stats


def _dials(argv: list[str], cwd: str, log) -> None:
    program = shutil.which(argv[0])
    if program is None:
        raise RuntimeError(f"{argv[0]} is not installed")
    result = subprocess.run([program, *argv[1:]], cwd=cwd, capture_output=True, text=True)
    log.write(result.stdout + result.stderr)
    if result.returncode != 0:
        raise RuntimeError(f"{argv[0]} failed:\n{result.stderr or result.stdout}")


def export(args, options: dict, log) -> str:
    work = args.dir
    os.makedirs(work, exist_ok=True)
    anomalous = ccp4_params.is_true(options.get("anomalous"))
    if args.hkl:
        tools.run(
            "pointless",
            ["XDSIN", os.path.abspath(args.hkl), "HKLOUT", "unmerged.mtz"],
            "COPY\n",
            work,
            log,
        )
        source = os.path.basename(args.hkl)
    else:
        _dials(
            [
                "dials.export",
                os.path.abspath(args.experiments),
                os.path.abspath(args.reflections),
                "mtz.hklout=unmerged.mtz",
            ],
            work,
            log,
        )
        source = "the DIALS scaled files"
    keywords = "ONLYMERGE\n" + ("ANOMALOUS ON\n" if anomalous else "")
    output = tools.run(
        "aimless",
        ["HKLIN", "unmerged.mtz", "HKLOUT", "aimless.mtz", "XMLOUT", "aimless.xml"],
        keywords,
        work,
        log,
    )
    stats = aimless_statistics(output)
    colin = ["-colin", "/*/*/[IMEAN,SIGIMEAN]"]
    if anomalous:
        colin += ["-colano", "/*/*/[I(+),SIGI(+),I(-),SIGI(-)]"]
    tools.run(
        "ctruncate", ["-hklin", "aimless.mtz", "-hklout", "truncated.mtz", *colin], "", work, log
    )
    freerfrac = options.get("freerfrac") or "0.05"
    tools.run(
        "freerflag",
        ["HKLIN", "truncated.mtz", "HKLOUT", MERGED_MTZ],
        f"FREERFRAC {freerfrac}\nEND\n",
        work,
        log,
    )
    lines = [f"Merged {source} with aimless, then ctruncate and freerflag: {work}/{MERGED_MTZ}"]
    if ccp4_params.is_true(options.get("small_molecule")):
        _dials(
            [
                "dials.export",
                os.path.abspath(args.experiments),
                os.path.abspath(args.reflections),
                "format=shelx",
                "shelx.hklout=merged.hkl",
                "shelx.ins=merged.ins",
            ],
            work,
            log,
        )
        lines.append(f"SHELX files: {work}/merged.hkl, {work}/merged.ins")
    lines.append(f"Merging statistics: {json.dumps(stats, sort_keys=True)}")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="diffralib.ccp4.driver")
    parser.add_argument("kind", choices=[StepKind.EXPORT.value])
    parser.add_argument("--dir", required=True)
    parser.add_argument("--experiments", required=True)
    parser.add_argument("--reflections", required=True)
    parser.add_argument("--hkl")
    parser.add_argument("--params", default="{}")
    parser.add_argument("--log")
    args = parser.parse_args(argv)
    kind = StepKind(args.kind)
    log = open(args.log, "w") if args.log else open(os.devnull, "w")
    try:
        options = json.loads(args.params)
        ccp4_params.check_params(kind, options)
        summary = export(args, options, log)
        print(summary)
        log.write(summary + "\n")
        return 0
    except (ValueError, OSError, RuntimeError) as e:
        print(f"CCP4 {kind.value} failed: {e}", file=sys.stderr)
        log.write(f"CCP4 {kind.value} failed: {e}\n")
        return 1
    finally:
        log.close()


if __name__ == "__main__":
    sys.exit(main())
