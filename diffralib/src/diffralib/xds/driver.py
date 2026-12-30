"""
Runs one XDS step on DIALS files: writes XDS.INP (and SPOT.XDS or
XPARM.XDS) in its own folder, runs xds_par there and converts what it wrote
back to DIALS files. Integration also runs CORRECT; scaling (scale.py) runs
CORRECT again in the chosen space group, then XSCALE. The XDS backend's command:

  python -m diffralib.xds.driver <kind> --dir xds_index --experiments imported.expt
      [--reflections strong.refl] [--hkl xds_integrate/XDS_ASCII.HKL]
      --out-experiments ... --out-reflections ... [--params JSON] [--log xds.index.log]

Runs in the DIALS Python, from the processing folder. README "XDS backend".
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys

from ..kinds import StepKind
from . import inp

JOBS = {
    StepKind.FIND_SPOTS: "XYCORR INIT COLSPOT",
    StepKind.INDEX: "XYCORR IDXREF",
    StepKind.INTEGRATE: "XYCORR INIT DEFPIX INTEGRATE",
    StepKind.SCALE: "CORRECT",
}

# Converted frames, shared by the steps of a processing folder
CBF_DIR = "xds_images"


class XDSError(RuntimeError):
    pass


def xds_program() -> str | None:
    return shutil.which("xds_par") or shutil.which("xds")


def neggia_plugin() -> str | None:
    """The DECTRIS HDF5 plugin: $XDS_NEGGIA_LIB, else next to XDS or in ~/xds."""
    path = os.environ.get("XDS_NEGGIA_LIB")
    if path:
        return path if os.path.isfile(path) else None
    program = xds_program()
    folders = [os.path.dirname(os.path.realpath(program))] if program else []
    folders += [os.path.expanduser("~/xds"), "/usr/local/lib"]
    for folder in folders:
        found = sorted(glob.glob(os.path.join(folder, "*neggia*.so")))
        if found:
            return found[0]
    return None


def _is_dectris_master(path: str) -> bool:
    try:
        import h5py

        with h5py.File(path, "r") as f:
            return "entry/instrument/detector/detectorSpecific/pixel_mask" in f
    except (OSError, ImportError):
        return False


def _link(target: str, link: str) -> None:
    if os.path.lexists(link):
        os.remove(link)
    os.symlink(target, link)


def prepare_images(experiment, xds_dir: str) -> tuple[str, dict[str, str], dict[str, str]]:
    """
    (NAME_TEMPLATE_OF_DATA_FRAMES, other keywords, environment) for XDS to
    read experiment's images: CBF and other templates as they are, DECTRIS
    HDF5 with the Neggia plugin, other NeXus files converted to CBF.
    """
    imageset = experiment.imageset
    path = os.path.abspath(imageset.paths()[0])
    if not path.endswith((".h5", ".nxs", ".hdf5")):
        template = os.path.abspath(imageset.get_template())
        # XDS can't read paths with spaces or long ones: link the folder
        _link(os.path.dirname(template), os.path.join(xds_dir, "images"))
        return "images/" + os.path.basename(template).replace("#", "?"), {}, {}
    plugin = neggia_plugin()
    if plugin and _is_dectris_master(path):
        _link(path, os.path.join(xds_dir, "image_master.h5"))
        env = {"HDF5_EXT_PREFIX": os.path.dirname(os.path.realpath(path))}
        return "image_??????.h5", {"LIB": plugin}, env
    return _converted_cbf(path, xds_dir), {}, {}


def _converted_cbf(path: str, xds_dir: str) -> str:
    """NeXus frames as CBF (once per processing folder), for XDS."""
    out = os.path.abspath(CBF_DIR)
    stamp = os.path.join(out, "source.txt")
    if not (os.path.isfile(stamp) and open(stamp).read() == path):
        shutil.rmtree(out, ignore_errors=True)
        os.makedirs(out)
        converter = shutil.which("dxtbx.dlsnxs2cbf")
        if converter is None:
            raise XDSError(f"XDS cannot read {path}, and dxtbx.dlsnxs2cbf is not installed")
        print(f"Converting {os.path.basename(path)} to CBF for XDS", flush=True)
        result = subprocess.run(
            [converter, path, "-o", out, "-t", "image_", "-n", "6"],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise XDSError(f"Could not convert {path} to CBF:\n{result.stderr}")
        with open(stamp, "w") as f:
            f.write(path)
    _link(out, os.path.join(xds_dir, "images"))
    return "images/image_??????.cbf"


def write_xds_inp(kind: StepKind, experiments, reflections, xds_dir: str, params: dict) -> dict:
    """XDS.INP (and SPOT.XDS for indexing) in xds_dir; the environment to run XDS with."""
    from dials.util.xds import dump

    if len(experiments) != 1 or len(experiments[0].detector) != 1:
        raise XDSError("The XDS backend needs one experiment with a single-panel detector")
    os.makedirs(xds_dir, exist_ok=True)
    for name in ("XDS.INP", "XPARM.XDS", "SPOT.XDS"):
        if os.path.exists(os.path.join(xds_dir, name)):
            os.remove(os.path.join(xds_dir, name))
    if kind == StepKind.INTEGRATE:
        exported = _static_models(experiments)
    else:
        exported = _without_crystal(experiments)
    dump(exported, None, xds_dir)
    template, keywords, env = prepare_images(experiments[0], xds_dir)
    if kind == StepKind.INDEX:
        from . import convert

        if convert.write_spot_xds(reflections, os.path.join(xds_dir, "SPOT.XDS")) == 0:
            raise XDSError("No strong spots to index")
    path = os.path.join(xds_dir, "XDS.INP")
    text = open(path).read()
    values = {"JOB": JOBS[kind], "NAME_TEMPLATE_OF_DATA_FRAMES": template, **keywords}
    # dxtbx leaves this out for non-silicon sensors, so XDS would use silicon's
    mu = experiments[0].detector[0].get_mu()
    if mu > 0:
        values["SILICON"] = f"{mu:.6f}"
    if (inp.get_keyword(text, "MINIMUM_VALID_PIXEL_VALUE") or "0").startswith("-"):
        values["MINIMUM_VALID_PIXEL_VALUE"] = "0"
    values.update(params)
    with open(path, "w") as f:
        f.write(inp.set_keywords(text, values))
    return env


def _static_models(experiments):
    """Scan-varying crystal and beam as their values mid-scan: XDS has one of each."""
    from copy import deepcopy

    copied = deepcopy(experiments)
    for experiment in copied:
        crystal, beam = experiment.crystal, experiment.beam
        middle = experiment.scan.get_num_images() // 2
        if crystal is not None and crystal.num_scan_points:
            crystal.set_A(crystal.get_A_at_scan_point(min(middle, crystal.num_scan_points - 1)))
            crystal.reset_scan_points()
        if beam.num_scan_points:
            beam.set_s0(beam.get_s0_at_scan_point(min(middle, beam.num_scan_points - 1)))
            beam.reset_scan_points()
    return copied


def _without_crystal(experiments):
    from copy import deepcopy

    copied = deepcopy(experiments)
    for experiment in copied:
        experiment.crystal = None
    return copied


def run_xds(xds_dir: str, env: dict, log, program: str | None = None) -> None:
    """Runs XDS (or program, e.g. XSCALE) in xds_dir, copying its output to stdout and log."""
    program = program or xds_program()
    if program is None:
        raise XDSError("XDS is not installed (xds_par or xds not found)")
    process = subprocess.Popen(
        [program],
        cwd=xds_dir,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env={**os.environ, **env},
    )
    errors = []
    for line in process.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        log.write(line)
        log.flush()
        if "!!! ERROR" in line:
            errors.append(line.strip())
    process.wait()
    if errors or process.returncode != 0:
        raise XDSError("\n".join(errors) or f"XDS exited with {process.returncode}")


def correct_after_integrate(xds_dir: str, env: dict, log) -> str:
    """CORRECT in the integration's space group (P1 unless known), as xia2; a summary line."""
    path = os.path.join(xds_dir, "XDS.INP")
    with open(path) as f:
        text = f.read()
    with open(path, "w") as f:
        f.write(inp.set_keywords(text, {"JOB": "CORRECT"}))
    try:
        run_xds(xds_dir, env, log)
    except XDSError as e:
        return f"CORRECT failed, so XDS scaling can't follow: {e}"
    isa = None
    with open(os.path.join(xds_dir, "CORRECT.LP")) as f:
        lines = f.read().splitlines()
    for i, line in enumerate(lines):
        if line.split() == ["a", "b", "ISa"] and i + 1 < len(lines):
            isa = lines[i + 1].split()[-1]
    return "CORRECT done" + (f", ISa {isa}" if isa else "")


def convert_outputs(kind: StepKind, experiments, xds_dir: str, out_expt, out_refl) -> str:
    """Converts what XDS wrote to DIALS files; a summary."""
    from . import convert

    def need(name):
        path = os.path.join(xds_dir, name)
        if not os.path.isfile(path):
            raise XDSError(f"XDS did not write {name} (see the .LP files in {xds_dir})")
        return path

    if kind == StepKind.FIND_SPOTS:
        table = convert.read_spot_xds(need("SPOT.XDS"), experiments)
        table.as_file(out_refl)
        return f"Found {len(table)} spots"
    if kind == StepKind.INDEX:
        indexed = convert.experiments_from_xds(need("XPARM.XDS"), experiments)
        table = convert.read_spot_xds(need("SPOT.XDS"), indexed, indexed=True)
        indexed.as_file(out_expt)
        table.as_file(out_refl)
        crystal = indexed[0].crystal
        return (
            f"Indexed {table.get_flags(table.flags.indexed).count(True)} of {len(table)} spots\n"
            "Unit cell: " + " ".join(f"{v:.3f}" for v in crystal.get_unit_cell().parameters()) + "\n"
            f"Space group: {crystal.get_space_group().info()}"
        )
    integrated = convert.experiments_from_xds(need("INTEGRATE.HKL"), experiments)
    count = convert.read_integrate_hkl(need("INTEGRATE.HKL"), integrated, out_refl)
    integrated.as_file(out_expt)
    return f"Integrated {count} reflections"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="diffralib.xds.driver")
    parser.add_argument("kind", choices=[k.value for k in JOBS])
    parser.add_argument("--dir", required=True)
    parser.add_argument("--experiments", required=True)
    parser.add_argument("--reflections")
    parser.add_argument("--hkl")
    parser.add_argument("--out-experiments")
    parser.add_argument("--out-reflections", required=True)
    parser.add_argument("--params", default="{}")
    parser.add_argument("--log")
    args = parser.parse_args(argv)
    kind = StepKind(args.kind)
    log = open(args.log, "w") if args.log else open(os.devnull, "w")
    try:
        params = json.loads(args.params)
        inp.check_params(kind, params)
        from dials.array_family import flex

        from . import convert

        experiments = convert.load_experiments(args.experiments)
        reflections = (
            flex.reflection_table.from_file(args.reflections) if args.reflections else None
        )
        if kind == StepKind.SCALE:
            from .scale import scale

            if not args.hkl:
                raise XDSError("XDS scaling needs XDS integration's XDS_ASCII.HKL (CORRECT)")
            outputs = {"experiments": args.out_experiments, "reflections": args.out_reflections}
            summary = scale(experiments, args.hkl, args.dir, params, outputs, log, run_xds)
        else:
            env = write_xds_inp(kind, experiments, reflections, args.dir, params)
            run_xds(args.dir, env, log)
            summary = convert_outputs(
                kind, experiments, args.dir, args.out_experiments, args.out_reflections
            )
            if kind == StepKind.INTEGRATE:
                summary += "\n" + correct_after_integrate(args.dir, env, log)
        print(summary)
        log.write(summary + "\n")
        return 0
    except (XDSError, ValueError, OSError, RuntimeError) as e:
        print(f"XDS {kind.value} failed: {e}", file=sys.stderr)
        log.write(f"XDS {kind.value} failed: {e}\n")
        return 1
    finally:
        log.close()


if __name__ == "__main__":
    sys.exit(main())
