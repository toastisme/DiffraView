"""
xia2's multi-sweep / multi-crystal steps after scaling, for pipeline runs
(xia2_additions.md item 10). All run inside
`pipeline_runner._symmetry_then_scale`; none is a graph node.

- **Final cell, `dials.two_theta_refine`** (xia2's
  `scale.two_theta_refine = True`): one cell with standard uncertainties,
  refined from the 2θ angles of every integrated reflection with the crystal
  models combined. xia2 runs it on the integrated data reindexed into the
  final setting; here it runs on the final scaled data, which are exactly
  that. The combined cell is only in its `.cif` (and the SHELX `.p4p`):
  with `combine_crystal_models` the saved `.expt` keeps each sweep's own
  crystal, so the cell is read from the `.cif`, with its uncertainties. The
  report quotes it; unlike xia2 it is not written into the exported MTZ
  files (they keep the scaled crystal models).
- **Space group given by the user** (processing_inputs.py): instead of the
  systematic-absence check, `dials.reindex space_group=` puts the scaled data
  in it, under the same `<tag>_scaled_spacegroup.*` names.
- **Sweep clustering**, xia2.multiplex's analysis: `dials.correlation_matrix`
  on cosym's output -- the CC matrix between sweeps, hierarchical clusters,
  and OPTICS's significant clusters and outliers. Report only: like
  xia2.multiplex's defaults, nothing is filtered on it.
- **Multi-wavelength**: nothing to run. `dials.scale` scales every
  wavelength together, `dials.merge` and `dials.export` already write one
  MTZ dataset per wavelength, and processing_report.py gives Table 1 per
  wavelength.

Torch-free; workers are module-level so they pickle under spawn.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

from .dials_utils import run_dials_command
from .step import StepResult


def _read_cell(expt_path: str) -> tuple[list[float], list[float] | None, str]:
    """(cell, its standard uncertainties or None, space group) of the first
    crystal in an .expt."""
    from dxtbx.model.experiment_list import ExperimentListFactory

    crystal = ExperimentListFactory.from_json_file(expt_path, check_format=False)[0].crystal
    cell = [float(v) for v in crystal.get_unit_cell().parameters()]
    sds = crystal.get_cell_parameter_sd()
    sds = [float(v) for v in sds] if sds and len(sds) == 6 else None
    return cell, sds, str(crystal.get_space_group().info())


_CIF_CELL_RE = re.compile(
    r"^_cell_(length_a|length_b|length_c|angle_alpha|angle_beta|angle_gamma)\s+"
    r"([0-9.]+)(?:\((\d+)\))?",
    re.MULTILINE,
)
_CIF_ORDER = ("length_a", "length_b", "length_c", "angle_alpha", "angle_beta", "angle_gamma")


def read_cif_cell(cif_path: str) -> tuple[list[float], list[float]]:
    """The cell and its standard uncertainties from a CIF's `_cell_*` items,
    written as value(esd), e.g. 11.3783(10) -> 11.3783 +- 0.0010. An item
    with no esd (fixed by symmetry) gets 0."""
    with open(cif_path) as fh:
        text = fh.read()
    found: dict[str, tuple[float, float]] = {}
    for m in _CIF_CELL_RE.finditer(text):
        value_text, esd_text = m.group(2), m.group(3)
        decimals = len(value_text.split(".")[1]) if "." in value_text else 0
        sd = int(esd_text) * 10**-decimals if esd_text else 0.0
        found[m.group(1)] = (float(value_text), sd)
    missing = [k for k in _CIF_ORDER if k not in found]
    if missing:
        raise ValueError(f"no _cell_{missing[0]} in {cif_path}")
    return [found[k][0] for k in _CIF_ORDER], [found[k][1] for k in _CIF_ORDER]


def _two_theta_refine(
    scaled_expt: str,
    scaled_refl: str,
    work_dir: str,
    tag: str,
    extra_args: tuple[str, ...] = (),
) -> StepResult:
    """dials.two_theta_refine on the final scaled data. output_files:
    refined_cell.cif/.p4p/.expt; descriptors unit_cell, unit_cell_sd (from
    the .cif -- see the module docstring)."""
    out = {
        "refined_cell.expt": os.path.join(work_dir, f"{tag}_refined_cell.expt"),
        "refined_cell.cif": os.path.join(work_dir, f"{tag}_refined_cell.cif"),
        "refined_cell.p4p": os.path.join(work_dir, f"{tag}_refined_cell.p4p"),
    }
    success, stdout, stderr = run_dials_command(
        [
            "dials.two_theta_refine",
            scaled_expt,
            scaled_refl,
            f"output.experiments={out['refined_cell.expt']}",
            f"output.cif={out['refined_cell.cif']}",
            f"output.p4p={out['refined_cell.p4p']}",
            f"output.log={os.path.join(work_dir, f'{tag}_two_theta_refine.log')}",
            *extra_args,
        ],
        work_dir,
    )
    log = stdout + stderr
    if not success or not os.path.exists(out["refined_cell.expt"]):
        return StepResult(step="two_theta", log_text=log)
    try:
        cell, sds = read_cif_cell(out["refined_cell.cif"])
    except Exception as exc:  # noqa: BLE001
        return StepResult(step="two_theta", log_text=f"{log}\ncannot read the refined cell: {exc}")
    return StepResult(
        step="two_theta",
        output_files={k: v for k, v in out.items() if os.path.exists(v)},
        output_descriptors={"unit_cell": cell, "unit_cell_sd": sds},
        log_text=log,
    )


def two_theta_summary(result: StepResult) -> str:
    cell = result.output_descriptors.get("unit_cell")
    if not result.output_files or not cell:
        tail = "\n".join((result.log_text or "").rstrip().splitlines()[-5:])
        return f"[two theta] dials.two_theta_refine failed; the cell is the scaled models'\n{tail}"
    sds = result.output_descriptors.get("unit_cell_sd") or [0.0] * 6
    text = "  ".join(f"{v:g}" + (f" +- {s:g}" if s else "") for v, s in zip(cell, sds, strict=True))
    return f"[two theta] refined cell (dials.two_theta_refine): {text}"


def _reindex_space_group(
    scaled_expt: str,
    scaled_refl: str,
    work_dir: str,
    tag: str,
    space_group: str,
    extra_args: tuple[str, ...] = (),
) -> StepResult:
    """The user's space group on the scaled data (replaces the absence check):
    output_files scaled.expt/refl as `<tag>_scaled_spacegroup.*`."""
    out_expt = os.path.join(work_dir, f"{tag}_scaled_spacegroup.expt")
    out_refl = os.path.join(work_dir, f"{tag}_scaled_spacegroup.refl")
    success, stdout, stderr = run_dials_command(
        [
            "dials.reindex",
            scaled_expt,
            scaled_refl,
            f"space_group={space_group}",
            f"output.experiments={out_expt}",
            f"output.reflections={out_refl}",
            f"output.log={os.path.join(work_dir, f'{tag}_reindex_space_group.log')}",
            *extra_args,
        ],
        work_dir,
    )
    log = stdout + stderr
    if not (success and os.path.exists(out_expt) and os.path.exists(out_refl)):
        return StepResult(step="space_group", log_text=log)
    try:
        _cell, _sds, applied = _read_cell(out_expt)
    except Exception:  # noqa: BLE001
        applied = space_group
    return StepResult(
        step="space_group",
        output_files={"scaled.expt": out_expt, "scaled.refl": out_refl},
        output_descriptors={"space_group": applied},
        log_text=log,
    )


_OPTICS_RE = re.compile(r"OPTICS identified (\d+) clusters and (\d+) outlier datasets")
_CLUSTER_RE = re.compile(
    r"^Cluster (\d+)\s*\n\s*Number of datasets: (\d+)\s*\n\s*Completeness: ([0-9.]+) %"
    r"\s*\n\s*Multiplicity: ([0-9.]+)\s*\n\s*Datasets:\s*([0-9,\s]+)$",
    re.MULTILINE,
)


def parse_optics(stdout: str, n: int) -> dict[str, Any]:
    """dials.correlation_matrix's OPTICS summary: significant clusters as
    0-based experiment positions (DIALS prints them 1-based), and the
    outliers, which are every position in no cluster."""
    clusters = []
    for m in _CLUSTER_RE.finditer(stdout):
        positions = [int(p) - 1 for p in re.split(r"[,\s]+", m.group(5).strip()) if p]
        clusters.append(
            {
                "positions": [p for p in positions if 0 <= p < n],
                "completeness": float(m.group(3)),
                "multiplicity": float(m.group(4)),
            }
        )
    clustered = {p for c in clusters for p in c["positions"]}
    found = _OPTICS_RE.search(stdout)
    return {
        "clusters": clusters,
        "outliers": [p for p in range(n) if p not in clustered] if found else [],
        "found": bool(found),
    }


def _cluster_sweeps(
    symmetrized_expt: str,
    symmetrized_refl: str,
    work_dir: str,
    tag: str,
    extra_args: tuple[str, ...] = (),
):
    """dials.correlation_matrix on cosym's output. Descriptor `sweep_clusters`
    (JSON-safe): `labels` (each experiment's image file, matrix order),
    `cc_matrix`, OPTICS `clusters`/`outliers` (positions into labels) and the
    hierarchical CC clusters as position lists with their heights."""
    from dxtbx.model.experiment_list import ExperimentListFactory

    out_json = os.path.join(work_dir, f"{tag}_correlation_matrix.json")
    out_html = os.path.join(work_dir, f"{tag}_correlation_matrix.html")
    success, stdout, stderr = run_dials_command(
        [
            "dials.correlation_matrix",
            symmetrized_expt,
            symmetrized_refl,
            f"output.json={out_json}",
            f"output.html={out_html}",
            f"output.log={os.path.join(work_dir, f'{tag}_correlation_matrix.log')}",
            *extra_args,
        ],
        work_dir,
    )
    log = stdout + stderr
    if not success or not os.path.exists(out_json):
        return StepResult(step="clusters", log_text=log)
    experiments = ExperimentListFactory.from_json_file(symmetrized_expt, check_format=False)
    labels = []
    position_of: dict[str, int] = {}
    for i, expt in enumerate(experiments):
        try:
            labels.append(os.path.basename(expt.imageset.paths()[0]))
        except Exception:  # noqa: BLE001
            labels.append(f"sweep {i + 1}")
        position_of[expt.identifier] = i
    with open(out_json) as fh:
        data = json.load(fh)
    hierarchical = []
    for node in (data.get("correlation_matrix_clustering") or {}).values():
        positions = sorted(position_of[i] for i in node.get("datasets", []) if i in position_of)
        hierarchical.append({"positions": positions, "height": float(node.get("height", 0.0))})
    clusters = {
        "labels": labels,
        "cc_matrix": [
            [round(float(v), 4) for v in row] for row in data.get("correlation_matrix", [])
        ],
        "hierarchical": hierarchical,
        **parse_optics(stdout, len(labels)),
    }
    files = {"correlation_matrix.json": out_json}
    if os.path.exists(out_html):
        files["correlation_matrix.html"] = out_html
    return StepResult(
        step="clusters",
        output_files=files,
        output_descriptors={"sweep_clusters": clusters},
        log_text=log,
    )


def clusters_summary(result: StepResult) -> str:
    clusters = result.output_descriptors.get("sweep_clusters")
    if not clusters:
        tail = "\n".join((result.log_text or "").rstrip().splitlines()[-5:])
        return f"[clusters] dials.correlation_matrix failed\n{tail}"
    labels = clusters["labels"]
    if not clusters.get("found"):
        return f"[clusters] CC matrix over {len(labels)} sweeps; no OPTICS clustering reported"
    sizes = ", ".join(str(len(c["positions"])) for c in clusters["clusters"]) or "none"
    outliers = [labels[p] for p in clusters["outliers"]]
    line = (
        f"[clusters] dials.correlation_matrix: {len(clusters['clusters'])} cluster(s) "
        f"of {sizes} sweeps, {len(outliers)} outlier(s)"
    )
    return line + (f": {', '.join(outliers)}" if outliers else "")
