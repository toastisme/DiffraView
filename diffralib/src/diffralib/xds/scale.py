"""
XDS scaling as xia2's XDS pipelines do it (README "XDS"): CORRECT again in
the space group pointless picks from integrate's P1 XDS_ASCII.HKL (or XDS'
own choice without CCP4, or the known one), then XSCALE, optionally cut
where CC1/2 falls to a limit and scaled again. Its output is converted to
DIALS scaled files. Runs in the DIALS Python, from the processing folder.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

from ..ccp4 import tools as ccp4
from ..kinds import StepKind
from . import inp

SCALED_HKL = "XSCALE.HKL"


def xscale_program() -> str | None:
    return shutil.which("xscale_par") or shutil.which("xscale")


def copy_correct_inputs(integrate_dir: str, scale_dir: str) -> None:
    """What CORRECT reads, from the integrate step's folder."""
    os.makedirs(scale_dir, exist_ok=True)
    for name in os.listdir(integrate_dir):
        path = os.path.join(integrate_dir, name)
        target = os.path.join(scale_dir, name)
        if os.path.islink(path):
            if os.path.lexists(target):
                os.remove(target)
            os.symlink(os.readlink(path), target)
        elif os.path.isfile(path) and (
            name == "INTEGRATE.HKL" or not name.endswith((".LP", ".HKL"))
        ):
            shutil.copy2(path, target)


def pointless_symmetry(hkl: str, work_dir: str, log) -> tuple[int, str, str]:
    """(space group number, its symbol, cell) pointless picks for hkl."""
    output = ccp4.run(
        "pointless", ["XDSIN", os.path.abspath(hkl), "XMLOUT", "pointless.xml"], "", work_dir, log
    )
    import xml.etree.ElementTree as ET

    best = ET.parse(os.path.join(work_dir, "pointless.xml")).getroot().find("BestSolution")
    cell = re.search(r"Unit cell:\s+([\d. ]+)", output[output.find("Best Solution:") :])
    if best is None or best.find("SGnumber") is None or cell is None:
        raise RuntimeError("Could not read pointless' best solution")
    symbol = (best.findtext("GroupName") or "").strip()
    return int(best.findtext("SGnumber")), symbol, " ".join(cell.group(1).split())


def correct(scale_dir: str, env: dict, keywords: dict, log, run_xds) -> None:
    path = os.path.join(scale_dir, "XDS.INP")
    values = {"JOB": "CORRECT", **keywords}
    if "UNIT_CELL_CONSTANTS" in keywords:
        values.update({f"UNIT_CELL_{axis}-AXIS": None for axis in "ABC"})
    with open(path) as f:
        text = f.read()
    with open(path, "w") as f:
        f.write(inp.set_keywords(text, values))
    run_xds(scale_dir, env, log)


def xscale(scale_dir: str, friedel: str, d_min: float | None, log, run_xds) -> None:
    lines = [f"OUTPUT_FILE={SCALED_HKL}", f"FRIEDEL'S_LAW={friedel}", "INPUT_FILE=XDS_ASCII.HKL"]
    if d_min:
        lines.append(f"INCLUDE_RESOLUTION_RANGE= 999 {d_min:.3f}")
    with open(os.path.join(scale_dir, "XSCALE.INP"), "w") as f:
        f.write("\n".join(lines) + "\n")
    program = xscale_program()
    if program is None:
        raise RuntimeError("XSCALE is not installed (xscale_par or xscale not found)")
    run_xds(scale_dir, {}, log, program)


def _shells(lp_text: str) -> list[list[str]]:
    title = "SUBSET OF INTENSITY DATA WITH SIGNAL/NOISE >= -3.0 AS FUNCTION OF RESOLUTION"
    start = lp_text.rfind(title)
    if start < 0:
        return []
    rows = []
    for line in lp_text[start:].splitlines()[3:]:
        fields = line.split()
        if len(fields) < 14:
            if rows:
                break
            continue
        rows.append(fields)
    return rows


def statistics(lp_path: str) -> dict[str, float]:
    """
    Merging statistics from XSCALE.LP, named as the DIALS scaler's (rmerge,
    rmeas and cc_half as fractions, completeness in %).
    """
    with open(lp_path) as f:
        rows = _shells(f.read())
    if not rows or rows[-1][0] != "total":
        return {}
    shells, total = rows[:-1], rows[-1]

    def value(row, i):
        return float(row[i].rstrip("%*"))

    def fraction(row, i):
        v = value(row, i)
        return v / 100 if v > -99 else 0.0

    with_data = [r for r in shells if int(r[2]) > 0]
    high = with_data[-1] if with_data else total
    d_min_cc_half = float(shells[0][0]) if shells else 99.0
    for row in with_data:
        if value(row, 10) < 30:
            break
        d_min_cc_half = float(row[0])
    observed, unique = int(total[1]), int(total[2])
    return {
        "isigma": value(total, 8),
        "rmerge": fraction(total, 5),
        "rmeas": fraction(total, 9),
        "cc_half": fraction(total, 10),
        "cc_half_high": fraction(high, 10),
        "completeness": value(total, 4),
        "completeness_high": value(high, 4),
        "multiplicity": observed / unique if unique else 0.0,
        "d_min": float(high[0]),
        "d_min_cc_half": d_min_cc_half,
    }


def estimate_resolution(expt: str, refl: str, cc_half: float, work_dir: str, log) -> float | None:
    """dials.estimate_resolution's CC1/2 limit for the scaled files, or None."""
    program = shutil.which("dials.estimate_resolution")
    if program is None:
        return None
    result = subprocess.run(
        [program, expt, refl, f"cc_half={cc_half}"],
        cwd=work_dir,
        capture_output=True,
        text=True,
    )
    log.write(result.stdout + result.stderr)
    match = re.search(r"Resolution cc_half:\s+([\d.]+)", result.stdout)
    return float(match.group(1)) if match else None


def scale(experiments, hkl: str, scale_dir: str, params: dict, outputs: dict, log, run_xds) -> str:
    """Runs the scale step in scale_dir; its summary."""
    from . import convert

    keywords, options = inp.split_options(StepKind.SCALE, params)
    integrate_dir = os.path.dirname(os.path.abspath(hkl))
    copy_correct_inputs(integrate_dir, scale_dir)
    env = {}
    notes = []
    if "SPACE_GROUP_NUMBER" in keywords:
        notes.append(f"Space group {keywords['SPACE_GROUP_NUMBER']} as given")
    elif options.get("symmetry", "pointless") == "pointless" and ccp4.available(("pointless",)):
        number, symbol, cell = pointless_symmetry(hkl, scale_dir, log)
        keywords.update({"SPACE_GROUP_NUMBER": str(number), "UNIT_CELL_CONSTANTS": cell})
        notes.append(f"Space group {symbol} (pointless), cell {cell}")
    else:
        keywords["SPACE_GROUP_NUMBER"] = "0"
        reason = "" if options.get("symmetry") == "correct" else " (pointless not installed)"
        notes.append("Space group chosen by CORRECT" + reason)
    for note in notes:
        ccp4.echo(note, log)
    friedel = keywords.pop("FRIEDEL'S_LAW", "TRUE")
    d_range = keywords.pop("INCLUDE_RESOLUTION_RANGE", None)
    d_min = float(d_range.split()[-1]) if d_range else None
    correct(scale_dir, env, {**keywords, "FRIEDEL'S_LAW": friedel}, log, run_xds)

    out_expt, out_refl = outputs["experiments"], outputs["reflections"]
    scaled = convert.experiments_from_xds(os.path.join(scale_dir, "GXPARM.XDS"), experiments)

    def scale_and_convert(limit):
        xscale(scale_dir, friedel, limit, log, run_xds)
        scaled.as_file(out_expt)
        return convert.read_xscale_hkl(os.path.join(scale_dir, SCALED_HKL), scaled, out_refl)

    count = scale_and_convert(d_min)
    stats = statistics(os.path.join(scale_dir, "XSCALE.LP"))
    cc_half = options.get("cc_half")
    if cc_half:
        limit = estimate_resolution(out_expt, out_refl, float(cc_half), os.getcwd(), log)
        if limit and stats and limit > stats["d_min"] + 0.005 and not (d_min and limit <= d_min):
            ccp4.echo(f"Resolution cut at {limit:.2f} A (CC1/2 = {cc_half}); scaling again", log)
            count = scale_and_convert(limit)
            stats = {**statistics(os.path.join(scale_dir, "XSCALE.LP")), "d_min_cc_half": limit}
        elif limit:
            ccp4.echo(f"CC1/2 = {cc_half} at {limit:.2f} A: no cut needed", log)
            stats["d_min_cc_half"] = limit
        else:
            ccp4.echo(f"No CC1/2 = {cc_half} limit found (too few data?); not cut", log)
    symmetry = scaled[0].crystal.get_space_group().info()
    cell = " ".join(f"{v:.3f}" for v in scaled[0].crystal.get_unit_cell().parameters())
    return (
        f"Scaled {count} reflections\nSpace group: {symmetry}\nUnit cell: {cell}\n"
        f"Merging statistics: {json.dumps({k: round(v, 4) for k, v in stats.items()}, sort_keys=True)}"
    )
