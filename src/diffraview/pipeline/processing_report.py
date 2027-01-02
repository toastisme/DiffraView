"""
xia2-style processing report for a finished pipeline run (xia2_additions.md
item 11): shown in the Pipeline Output tab under the per-dataset table, and
written as plain text to `<work_dir>/processing_report.txt` (xia2.txt's
counterpart).

One report per *scaled unit*: in per-image mode each input folder's cohort
scale, in folder mode each folder's own chain. Each has what xia2.txt and
xia2.html show:

- **Table 1** (Overall / Low / High shell, 20 resolution bins as xia2), the
  space group and the unit cell. xia2's cell comes from
  `dials.two_theta_refine`, which DiffraProc does not run (item 10), so with
  several sweeps the cell is the mean of their crystal models with the spread
  between them as the error -- labelled as such.
- **Statistics by resolution shell** (the table and the plots drawn from it).
- **Analysis by batch** (scale, Rmerge, I/sigma), DIALS's
  `combined_table_to_batch_dependent_properties`, which dials.scale's and
  xia2's HTML reports also use.
- **Per sweep**, as xia2.txt prints during processing: spots per image,
  the indexing solution (lattice and cell in the final setting when the sweep
  was scaled), rmsd range, xia2's integration status per image and the
  mosaic spread, and the sweep-preparation notes (`[blanks]`, `[beam centre]`,
  ...). Status characters follow xia2's `show_per_image_statistics`; xia2's
  DIALS path never prints "O", here it is set from the overloaded flags
  (> 1% of an image's reflections), xia2's XDS rule.
- The output files: the export node's files, the scaled files and the DIALS
  HTML reports/logs beside them.

Torch-free; DIALS is imported lazily. Never raises out of `build_reports`:
each part of a report is filled independently and a failure blanks that part
with a note, like pipeline_summary.
"""

from __future__ import annotations

import glob
import math
import os
import re
from typing import Any

from .pipeline_runner import ChainResult, PerImageResult, final_scaled
from .step import StepResult

#: xia2's merging_statistics.n_bins default.
N_BINS = 20

#: Sweep-preparation and post-scale notes copied from the steps' log_text.
_SWEEP_NOTE_RE = re.compile(r"^\[(blanks|gain|beam centre|hkl offset|overloads)\]")
_COHORT_NOTE_RE = re.compile(r"^\[(inputs|symmetry|resolution|two theta|clusters)\]")
#: Beams this close (A) are one wavelength, as dials.merge's default tolerance.
WAVELENGTH_TOLERANCE = 1e-4

#: xia2's legend for the integration status string.
STATUS_LEGEND = {
    "o": "good",
    "%": "ok",
    "!": "bad rmsd",
    "O": "overloaded",
    "#": "many bad",
    ".": "weak",
    "@": "abandoned",
}

_STEPS = (
    ("import", "import_result", "imported.expt"),
    ("spot finding", "spotfinder_result", "strong.refl"),
    ("indexing", "indexer_result", "indexed.expt"),
    ("refinement", "refiner_result", "refined.expt"),
    ("integration", "integrator_result", "integrated.expt"),
)


def _output(result: StepResult | None, label: str) -> str | None:
    path = result.output_files.get(label) if result is not None else None
    return path if path and os.path.exists(path) else None


def _finite(value: Any) -> float | None:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


class _Files:
    """Each experiment/reflection file loaded once per report run."""

    def __init__(self) -> None:
        self._cache: dict[tuple[str, str], Any] = {}

    def experiments(self, path: str) -> Any:
        key = ("expt", path)
        if key not in self._cache:
            from dxtbx.model.experiment_list import ExperimentListFactory

            self._cache[key] = ExperimentListFactory.from_json_file(path, check_format=False)
        return self._cache[key]

    def reflections(self, path: str) -> Any:
        key = ("refl", path)
        if key not in self._cache:
            from dials.array_family import flex

            self._cache[key] = flex.reflection_table.from_file(path)
        return self._cache[key]


def _basenames(expt: Any) -> set[str]:
    try:
        return {os.path.basename(p) for p in expt.imageset.paths()}
    except Exception:  # noqa: BLE001
        return set()


def _lattice(crystal: Any) -> str:
    from cctbx.sgtbx import bravais_types

    try:
        return str(bravais_types.bravais_lattice(group=crystal.get_space_group()))
    except Exception:  # noqa: BLE001
        return "aP"


# --------------------------------------------------------------------------
# Merging statistics: Table 1 and the resolution shells
# --------------------------------------------------------------------------

_BIN_FIELDS = (
    ("dMax", "d_max"),
    ("dMin", "d_min"),
    ("nObs", "n_obs"),
    ("nUniq", "n_uniq"),
    ("multiplicity", "mean_redundancy"),
    ("completeness", "completeness"),
    ("iOverSigma", "i_over_sigma_mean"),
    ("rMerge", "r_merge"),
    ("rMeas", "r_meas"),
    ("rPim", "r_pim"),
    ("ccHalf", "cc_one_half"),
)

#: (key, xia2.txt label, decimals) in xia2's Table 1 order.
TABLE1_ROWS = (
    ("dMin", "High resolution limit", 2),
    ("dMax", "Low resolution limit", 2),
    ("completeness", "Completeness", 1),
    ("multiplicity", "Multiplicity", 1),
    ("iOverSigma", "I/sigma", 1),
    ("rMerge", "Rmerge(I)", 3),
    ("rMeas", "Rmeas(I)", 3),
    ("rPim", "Rpim(I)", 3),
    ("ccHalf", "CC half", 3),
    ("nObs", "Total observations", 0),
    ("nUniq", "Total unique", 0),
)

#: xia2's extra Table 1 rows for anomalous data.
TABLE1_ANOM_ROWS = (
    ("anomCompleteness", "Anomalous completeness", 1),
    ("anomMultiplicity", "Anomalous multiplicity", 1),
    ("ccAnom", "Anomalous correlation", 3),
    ("anomSlope", "Anomalous slope", 3),
)


def _anom_dict(anom_bin: Any) -> dict[str, Any]:
    """The anomalous rows from the anomalous-flagged statistics' bin."""
    completeness = _finite(getattr(anom_bin, "anom_completeness", None))
    # Normal probability plot slope of the anomalous differences (expected
    # delta 0.9 when DIALS gives one, else all data); ~1 means no signal.
    slope = None
    for attr in ("anom_probability_plot_expected_delta", "anom_probability_plot_all_data"):
        plot = getattr(anom_bin, attr, None)
        value = plot.get("slope") if isinstance(plot, dict) else getattr(plot, "slope", None)
        slope = _finite(value)
        if slope is not None:
            break
    return {
        "anomCompleteness": None if completeness is None else completeness * 100.0,
        "anomMultiplicity": _finite(getattr(anom_bin, "mean_redundancy", None)),
        "ccAnom": _finite(getattr(anom_bin, "cc_anom", None)),
        "anomSlope": slope,
    }


def _bin_dict(stats_bin: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, attr in _BIN_FIELDS:
        out[key] = _finite(getattr(stats_bin, attr, None))
    if out["completeness"] is not None:
        out["completeness"] *= 100.0
    for key in ("nObs", "nUniq"):
        if out[key] is not None:
            out[key] = int(out[key])
    # The significance star xia2/DIALS put on CC1/2.
    significant = getattr(stats_bin, "cc_one_half_significance", None)
    out["ccHalfSignificant"] = None if significant is None else bool(significant)
    return out


def merging_statistics(
    table: Any, experiments: Any, n_bins: int = N_BINS, anomalous: bool = False
) -> dict[str, Any]:
    """{"overall", "low", "high", "shells", "nBins"} from scaled data, or
    {"note"} when DIALS can't compute them (e.g. no symmetry equivalents).
    `anomalous` adds xia2's anomalous rows (TABLE1_ANOM_ROWS) to every bin."""
    from dials.algorithms.scaling.scaling_library import (
        merging_stats_from_scaled_array,
        scaled_data_as_miller_array,
    )

    array = scaled_data_as_miller_array([table], experiments, anomalous_flag=False)
    if array.size() == 0:
        return {"note": "dials.scale excluded every reflection."}
    note = None
    for bins in dict.fromkeys((n_bins, 10, 1)):
        try:
            stats, anom = merging_stats_from_scaled_array(array, n_bins=bins, anomalous=anomalous)
        except Exception as exc:  # noqa: BLE001
            note = str(exc)
            continue
        shells = [_bin_dict(b) for b in stats.bins]
        overall = _bin_dict(stats.overall)
        if anomalous and anom is not None:
            overall.update(_anom_dict(anom.overall))
            for shell, anom_bin in zip(shells, anom.bins, strict=False):
                shell.update(_anom_dict(anom_bin))
        return {
            "anomalous": bool(anomalous and anom is not None),
            "overall": overall,
            "low": shells[0],
            "high": shells[-1],
            "shells": shells,
            "nBins": bins,
        }
    return {"note": note or "Merging statistics unavailable."}


def unit_cell_summary(experiments: Any) -> dict[str, Any] | None:
    """The cell xia2 prints under "Unit cell (with estimated std devs)"."""
    crystals = [e.crystal for e in experiments if e.crystal is not None]
    if not crystals:
        return None
    params = [list(c.get_unit_cell().parameters()) for c in crystals]
    mean = [sum(p[i] for p in params) / len(params) for i in range(6)]
    if len(crystals) == 1:
        sds = crystals[0].get_cell_parameter_sd() or ()
        sds = [float(s) for s in sds] if len(sds) == 6 else None
        basis = "refined crystal model"
    else:
        n = len(params)
        sds = [math.sqrt(sum((p[i] - mean[i]) ** 2 for p in params) / (n - 1)) for i in range(6)]
        basis = f"mean of {n} sweeps' crystal models; error = spread between sweeps"
    return {"values": mean, "sds": sds, "nCrystals": len(crystals), "basis": basis}


def wavelength_groups(experiments: Any) -> list[tuple[float, list[int]]]:
    """[(wavelength, experiment positions)] in first-seen order, beams
    within WAVELENGTH_TOLERANCE together (a MAD/multi-wavelength run)."""
    groups: list[tuple[float, list[int]]] = []
    for i, expt in enumerate(experiments):
        wavelength = float(expt.beam.get_wavelength())
        for ref, members in groups:
            if abs(ref - wavelength) <= WAVELENGTH_TOLERANCE:
                members.append(i)
                break
        else:
            groups.append((wavelength, [i]))
    return groups


def per_wavelength_statistics(table: Any, experiments: Any, anomalous: bool) -> list[dict]:
    """xia2's Table 1 per wavelength, when there is more than one."""
    groups = wavelength_groups(experiments)
    if len(groups) < 2:
        return []
    from dxtbx.model.experiment_list import ExperimentList

    out = []
    for wavelength, positions in groups:
        subset = ExperimentList([experiments[i] for i in positions])
        selected = table.select_on_experiment_identifiers([e.identifier for e in subset])
        entry: dict[str, Any] = {"wavelength": wavelength, "nSweeps": len(positions)}
        try:
            stats = merging_statistics(selected, subset, anomalous=anomalous)
        except Exception as exc:  # noqa: BLE001
            stats = {"note": str(exc)}
        if "note" in stats:
            entry["statsNote"] = stats["note"]
        else:
            entry["merging"] = {k: stats[k] for k in ("overall", "low", "high", "anomalous")}
        out.append(entry)
    return out


def refined_cell_summary(scaler: StepResult | None) -> dict[str, Any] | None:
    """The dials.two_theta_refine cell (multi_crystal.py), as xia2 reports it."""
    if scaler is None:
        return None
    values = scaler.output_descriptors.get("refined_cell")
    if not values or len(values) != 6:
        return None
    sds = scaler.output_descriptors.get("refined_cell_sd")
    return {
        "values": [float(v) for v in values],
        "sds": [float(v) for v in sds] if sds and len(sds) == 6 else None,
        "nCrystals": None,
        "basis": "dials.two_theta_refine, all sweeps combined",
    }


def cluster_report(scaler: StepResult | None, members: list) -> dict[str, Any] | None:
    """The sweep_clusters descriptor (multi_crystal._cluster_sweeps) with its
    image-file labels mapped to the report's sweep names."""
    clusters = scaler.output_descriptors.get("sweep_clusters") if scaler else None
    if not clusters:
        return None
    by_file = {os.path.basename(loc): name for name, _chain, loc in members}
    return {**clusters, "names": [by_file.get(label, label) for label in clusters["labels"]]}


def batch_analysis(table: Any, experiments: Any, sweep_names: list[str]) -> dict[str, Any] | None:
    """Scale, Rmerge and I/sigma per batch, plus each sweep's batch range."""
    from dials.report.analysis import combined_table_to_batch_dependent_properties

    batches, rmerge, isigi, scales, batch_data = combined_table_to_batch_dependent_properties(
        table, experiments
    )
    ranges = []
    for entry in batch_data:
        i = entry["id"]
        lo, hi = entry["range"]
        name = sweep_names[i] if i < len(sweep_names) else f"sweep {i + 1}"
        ranges.append({"name": name, "start": int(lo), "end": int(hi)})
    return {
        "batch": [int(b) for b in batches],
        "rMerge": [_finite(v) for v in rmerge],
        "iOverSigma": [_finite(v) for v in isigi],
        "scale": [_finite(v) for v in scales] if scales is not None else None,
        "ranges": ranges,
    }


# --------------------------------------------------------------------------
# Per sweep
# --------------------------------------------------------------------------


def _first_failed_step(chain: ChainResult) -> str | None:
    for label, attr, expected in _STEPS:
        result = getattr(chain, attr)
        if result is not None and expected not in result.output_files:
            return label
    return None


def _notes(results: list[StepResult | None], pattern: re.Pattern[str]) -> list[str]:
    lines: list[str] = []
    for result in results:
        if result is None or not result.log_text:
            continue
        for line in result.log_text.splitlines():
            line = line.strip()
            if pattern.match(line) and line not in lines:
                lines.append(line)
    return lines


def _spots_per_image(strong: Any, expt: Any) -> list[int]:
    from dials.array_family import flex

    scan = expt.scan
    if scan is None:
        return [len(strong)]
    first, last = scan.get_array_range()
    z = strong["xyzobs.px.value"].parts()[2]
    counts = [0] * max(last - first, 1)
    for frame in flex.floor(z).iround():
        i = int(frame) - first
        if 0 <= i < len(counts):
            counts[i] += 1
    return counts


def integration_status(expt: Any, refl: Any) -> dict[str, Any]:
    """xia2's per-image integration status line, rmsd range and image count,
    from dials' integration report (the same table xia2 reads from
    dials.integrate's report.json)."""
    from dials.algorithms.integration.report import generate_integration_report

    image = generate_integration_report(expt, refl)["image"]
    n_images = len(image["bins"]) - 1
    status = ""
    rmsds: list[float] = []
    for i in range(n_images):
        n_prf = image["n_fitted"][i]
        if n_prf > 0:
            ios, n_ref = image["ios_prf"][i], n_prf
        else:
            ios, n_ref = image["ios_sum"][i], image["n_summed"][i]
        rmsd = float(image["rmsd_xy"][i])
        if n_ref > 0:
            rmsds.append(rmsd)
        overloads = image["n_overload"][i]
        if n_ref == 0 or ios < 1.0:
            status += "."
        elif rmsd > 2.5:
            status += "!"
        elif rmsd > 1.0:
            status += "%"
        elif overloads > 0.01 * n_ref:
            status += "O"
        else:
            status += "o"
    # xia2 drops the extremes when there are enough values to make it fair.
    distinct = sorted(set(rmsds))
    if len(distinct) > 4:
        distinct = distinct[1:-1]
    return {
        "status": status,
        "rmsdLow": distinct[0] if distinct else None,
        "rmsdHigh": distinct[-1] if distinct else None,
    }


def _mosaicity(expt: Any) -> float | None:
    try:
        return _finite(expt.profile.sigma_m())
    except Exception:  # noqa: BLE001
        return None


def sweep_summaries(
    name: str,
    chain: ChainResult,
    data_location: str,
    files: _Files,
    scaled_experiments: Any = None,
    batch_ranges: dict[int, tuple[int, int]] | None = None,
) -> list[dict[str, Any]]:
    """
    One entry per sweep of a dataset's chain: a per-image dataset is one
    sweep, a folder-mode dataset one per imported experiment. Each part is
    filled independently (a sweep that failed at indexing still shows its
    spots).
    """
    imported_path = _output(chain.import_result, "imported.expt")
    if imported_path is None:
        return [_failed_entry(name, data_location, "import")]
    try:
        imported = files.experiments(imported_path)
    except Exception as exc:  # noqa: BLE001
        return [_failed_entry(name, data_location, "import", note=str(exc))]

    failed = _first_failed_step(chain)
    notes = _notes(
        [chain.spotfinder_result, chain.indexer_result, chain.integrator_result], _SWEEP_NOTE_RE
    )
    strong = _load(files, _output(chain.spotfinder_result, "strong.refl"), "reflections")
    indexed_expts = _load(files, _output(chain.indexer_result, "indexed.expt"), "experiments")
    indexed_refl = _load(files, _output(chain.indexer_result, "indexed.refl"), "reflections")
    integrated_expts = _load(
        files, _output(chain.integrator_result, "integrated.expt"), "experiments"
    )
    integrated_refl = _load(
        files, _output(chain.integrator_result, "integrated.refl"), "reflections"
    )

    out = []
    multi = len(imported) > 1
    for i, expt in enumerate(imported):
        keys = _basenames(expt)
        location = data_location
        label = name
        if multi:  # a folder-mode dataset: name each sweep by its image file
            try:
                location = expt.imageset.paths()[0]
                label = os.path.basename(location)
            except Exception:  # noqa: BLE001
                label = f"{name} #{i + 1}"
        entry: dict[str, Any] = {
            "name": label,
            "dataLocation": location,
            "imageset": _imageset_index(imported, i),
            "notes": list(notes),
        }
        if expt.scan is not None:
            first, last = expt.scan.get_image_range()
            entry["imageRange"] = [int(first), int(last)]
        _fill_spots(entry, strong, expt, i)
        _fill_indexing(entry, indexed_expts, indexed_refl, keys)
        _fill_integration(entry, integrated_expts, integrated_refl, keys)
        _fill_scaled(entry, scaled_experiments, batch_ranges, keys)
        if failed is not None:
            entry["outcome"] = f"failed at {failed}"
        elif entry.get("scaled"):
            entry["outcome"] = "scaled"
        elif scaled_experiments is not None and "integration" in entry:
            entry["outcome"] = "excluded from scaling"
        elif "integration" in entry:
            entry["outcome"] = "integrated"
        else:
            entry["outcome"] = "incomplete"
        out.append(entry)
    return out


def _imageset_index(experiments: Any, i: int) -> int:
    """Experiment i's imageset's index (as pipeline_summary's rows), else i."""
    imageset = experiments[i].imageset
    if imageset is None:
        return i
    try:
        return list(experiments.imagesets()).index(imageset)
    except (ValueError, AttributeError):
        return i


def _failed_entry(name: str, data_location: str, step: str, note: str = "") -> dict[str, Any]:
    return {
        "name": name,
        "dataLocation": data_location,
        "outcome": f"failed at {step}",
        "notes": [note] if note else [],
    }


def _load(files: _Files, path: str | None, kind: str) -> Any:
    if path is None:
        return None
    try:
        return getattr(files, kind)(path)
    except Exception as exc:  # noqa: BLE001
        print(f"[report] cannot read {path}: {exc}")
        return None


def _matching(experiments: Any, keys: set[str]) -> list[int]:
    if experiments is None:
        return []
    if len(experiments) == 1 or not keys:
        return list(range(len(experiments)))
    return [j for j, e in enumerate(experiments) if _basenames(e) & keys]


def _fill_spots(entry: dict[str, Any], strong: Any, expt: Any, i: int) -> None:
    if strong is None:
        return
    try:
        subset = strong.select(strong["id"] == i) if "id" in strong else strong
        per_image = _spots_per_image(subset, expt)
        entry["spots"] = {"total": len(subset), "perImage": per_image}
    except Exception as exc:  # noqa: BLE001
        entry["notes"].append(f"spot counts unavailable: {exc}")


def _fill_indexing(entry: dict[str, Any], expts: Any, refl: Any, keys: set[str]) -> None:
    ids = _matching(expts, keys)
    if not ids:
        return
    try:
        crystal = expts[ids[0]].crystal
        indexing: dict[str, Any] = {
            "lattice": _lattice(crystal),
            "cell": [float(v) for v in crystal.get_unit_cell().parameters()],
        }
        if refl is not None:
            from dials.array_family import flex

            sel = flex.bool(len(refl), False)
            for j in ids:
                sel |= refl["id"] == j
            mine = refl.select(sel)
            indexing["nIndexed"] = int(mine.get_flags(mine.flags.indexed).count(True))
            # Unindexed spots (id -1) can't be attributed to one of several
            # experiments indexed together.
            if len(expts) == 1:
                indexing["nSpots"] = len(refl)
        entry["indexing"] = indexing
    except Exception as exc:  # noqa: BLE001
        entry["notes"].append(f"indexing summary unavailable: {exc}")


def _fill_integration(entry: dict[str, Any], expts: Any, refl: Any, keys: set[str]) -> None:
    ids = _matching(expts, keys)
    if not ids or refl is None:
        return
    try:
        j = ids[0]
        subset = refl.select(refl["id"] == j)
        integration = integration_status(expts[j], subset)
        integration["mosaicity"] = _mosaicity(expts[j])
        entry["integration"] = integration
    except Exception as exc:  # noqa: BLE001
        entry["notes"].append(f"integration status unavailable: {exc}")


def _fill_scaled(
    entry: dict[str, Any],
    scaled: Any,
    batch_ranges: dict[int, tuple[int, int]] | None,
    keys: set[str],
) -> None:
    if scaled is None:
        return
    ids = [j for j, e in enumerate(scaled) if _basenames(e) & keys] if keys else []
    if not ids:
        return
    j = ids[0]
    entry["scaled"] = True
    crystal = scaled[j].crystal
    # The indexing solution in the final setting, as xia2 reports it.
    indexing = entry.setdefault("indexing", {})
    indexing["lattice"] = _lattice(crystal)
    indexing["cell"] = [float(v) for v in crystal.get_unit_cell().parameters()]
    indexing["finalSetting"] = True
    if batch_ranges and j in batch_ranges:
        entry["batches"] = list(batch_ranges[j])


# --------------------------------------------------------------------------
# One report
# --------------------------------------------------------------------------


def _output_files(scaler: StepResult | None, export: StepResult | None) -> list[dict[str, str]]:
    files: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(label: str, path: str | None) -> None:
        if path and path not in seen and os.path.exists(path):
            seen.add(path)
            files.append({"label": label, "path": path})

    if export is not None:
        for label, path in sorted(export.output_files.items()):
            add(label, path)
    for label in (
        "scaled.expt",
        "scaled.refl",
        "refined_cell.cif",
        "refined_cell.p4p",
        "correlation_matrix.html",
    ):
        add(label, _output(scaler, label))
    scaled = _output(scaler, "scaled.expt")
    if scaled:
        folder = os.path.dirname(scaled)
        for path in sorted(glob.glob(os.path.join(folder, "dials.*.html"))):
            add(os.path.basename(path), path)
        for path in sorted(glob.glob(os.path.join(folder, "dials.*.log"))):
            add(os.path.basename(path), path)
    return files


def build_report(
    title: str,
    members: list[tuple[str, ChainResult, str]],
    scaler: StepResult | None,
    export: StepResult | None = None,
    files: _Files | None = None,
) -> dict[str, Any]:
    """
    The report for one scaled unit. `members` are (dataset name, chain, image
    file or folder) for every dataset that went into it; `scaler` is the
    scale that merged them (None if the run stopped before scaling).
    """
    files = files or _Files()
    report: dict[str, Any] = {"title": title, "notes": _notes([scaler], _COHORT_NOTE_RE)}
    inputs = (scaler.output_descriptors.get("processing_inputs") if scaler else None) or {}
    anomalous = bool(inputs.get("anomalous"))

    scaled_expt = _output(scaler, "scaled.expt")
    scaled_refl = _output(scaler, "scaled.refl")
    experiments = table = None
    if scaler is not None and not (scaled_expt and scaled_refl):
        report["statsNote"] = "Scaling failed; see dials.scale.log."
    elif scaled_expt and scaled_refl:
        experiments = _load(files, scaled_expt, "experiments")
        table = _load(files, scaled_refl, "reflections")

    sweep_names = []
    batch_ranges: dict[int, tuple[int, int]] = {}
    if experiments is not None and table is not None:
        try:
            report["spaceGroup"] = str(experiments[0].crystal.get_space_group().info())
            report["unitCell"] = refined_cell_summary(scaler) or unit_cell_summary(experiments)
        except Exception as exc:  # noqa: BLE001
            report["statsNote"] = f"Symmetry unavailable: {exc}"
        try:
            stats = merging_statistics(table, experiments, anomalous=anomalous)
            if "note" in stats:
                report["statsNote"] = stats["note"]
            else:
                report["merging"] = stats
        except Exception as exc:  # noqa: BLE001
            report["statsNote"] = f"Merging statistics unavailable: {exc}"
        try:
            wavelengths = per_wavelength_statistics(table, experiments, anomalous)
            if wavelengths:
                report["wavelengths"] = wavelengths
        except Exception as exc:  # noqa: BLE001
            print(f"[report] per-wavelength statistics: {exc}")
        sweep_names = [_sweep_name(e, members) for e in experiments]
        try:
            batches = batch_analysis(table, experiments, sweep_names)
            report["batches"] = batches
            batch_ranges = {i: (r["start"], r["end"]) for i, r in enumerate(batches["ranges"])}
        except Exception as exc:  # noqa: BLE001
            report["batchNote"] = f"Batch analysis unavailable: {exc}"

    sweeps: list[dict[str, Any]] = []
    for name, chain, data_location in members:
        try:
            sweeps.extend(
                sweep_summaries(name, chain, data_location, files, experiments, batch_ranges)
            )
        except Exception as exc:  # noqa: BLE001
            sweeps.append(_failed_entry(name, data_location, "reporting", note=str(exc)))
    # cosym's [symmetry] note names the sweeps it dropped; say so per sweep.
    excluded_by = next((n for n in report["notes"] if "excluded" in n), "")
    for sweep in sweeps:
        if sweep["outcome"] == "excluded from scaling" and sweep["name"] in excluded_by:
            sweep["outcome"] = "excluded by dials.cosym"
    clusters = cluster_report(scaler, members)
    if clusters:
        report["clusters"] = clusters
    report["sweeps"] = sweeps
    report["nScaled"] = sum(1 for s in sweeps if s.get("scaled"))
    report["files"] = _output_files(scaler, export)
    return report


def _sweep_name(expt: Any, members: list[tuple[str, ChainResult, str]]) -> str:
    keys = _basenames(expt)
    for name, _chain, data_location in members:
        if os.path.basename(data_location) in keys:
            return name
    return next(iter(sorted(keys)), "sweep")


def build_reports(
    per_image_result: PerImageResult | None = None,
    chain_result: ChainResult | None = None,
    image_paths: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Every report for a run: one per input folder (per-image mode) or per
    folder-mode dataset. Never raises."""
    try:
        return _build_reports(per_image_result, chain_result, image_paths or [])
    except Exception:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        return []


def _build_reports(
    result: PerImageResult | None, chain: ChainResult | None, image_paths: list[str]
) -> list[dict[str, Any]]:
    files = _Files()
    if result is None:
        if chain is None:
            return []
        location = image_paths[0] if len(image_paths) == 1 else ", ".join(image_paths)
        return [
            build_report(
                "dataset",
                [("dataset", chain, location)],
                final_scaled(chain),
                chain.exporter_result,
                files,
            )
        ]

    if not result.per_image:
        reports = []
        for name, chain in result.datasets:
            location = result.data_paths.get(name, "")
            title = os.path.basename(location.rstrip("/")) or name
            reports.append(
                build_report(
                    title,
                    [(name, chain, location)],
                    final_scaled(chain),
                    chain.exporter_result,
                    files,
                )
            )
        return reports

    groups: dict[str | None, list[tuple[str, ChainResult, str]]] = {}
    folders: dict[str | None, str] = {}
    for name, chain in result.datasets:
        plan = result.plans.get(name)
        cohort = plan.cohort if plan else None
        location = result.data_paths.get(name, "")
        groups.setdefault(cohort, []).append((name, chain, location))
        folders.setdefault(cohort, os.path.dirname(location))
    reports = []
    for cohort, members in groups.items():
        title = os.path.basename(folders[cohort].rstrip("/")) or (cohort or "All datasets")
        reports.append(
            build_report(
                title,
                members,
                result.cohort_scaler_results.get(cohort),
                result.cohort_export_results.get(cohort),
                files,
            )
        )
    return reports


# --------------------------------------------------------------------------
# Plain text, xia2.txt's layout
# --------------------------------------------------------------------------


def _fmt(value: Any, decimals: int) -> str:
    if value is None:
        return "-"
    if decimals == 0:
        return str(int(value))
    return f"{value:.{decimals}f}"


def _histogram(counts: list[int], height: int = 10) -> list[str]:
    """xia2's spots-per-image histogram: one column per image."""
    peak = max(counts) if counts else 0
    if peak == 0:
        return []
    rows = []
    for level in range(height, 0, -1):
        threshold = peak * (level - 0.5) / height
        rows.append("".join("*" if c >= threshold else " " for c in counts))
    return rows


def render_text(report: dict[str, Any]) -> str:
    lines: list[str] = []
    title = report.get("title", "")
    for sweep in report.get("sweeps", []):
        name = sweep["name"]
        lines.append(f" Spotfinding {name} ".center(60, "-"))
        spots = sweep.get("spots")
        if spots:
            per = spots["perImage"]
            lines.append(
                f"{spots['total']} spots found on {len(per)} images (max {max(per or [0])} / bin)"
            )
            lines.extend(_histogram(per))
            if per:
                first = (sweep.get("imageRange") or [1])[0]
                last = first + len(per) - 1
                lines.append(f"{first}{'image'.center(max(len(per) - 6, 5))}{last}")
        indexing = sweep.get("indexing")
        if indexing:
            lines.append(f" Autoindexing {name} ".center(60, "-"))
            cell = "  ".join(f"{v:.2f}" for v in indexing["cell"])
            lines.append("Indexing solution:")
            lines.append(f"{indexing['lattice']}  {cell}")
            if indexing.get("nSpots"):
                lines.append(f"{indexing['nIndexed']} of {indexing['nSpots']} spots indexed")
        integration = sweep.get("integration")
        if integration:
            lines.append(f" Integrating {name} ".center(60, "-"))
            if sweep.get("batches"):
                lo, hi = sweep["batches"]
                lines.append(f"Processed batches {lo} to {hi}")
            if integration.get("rmsdLow") is not None:
                lines.append(
                    "Standard Deviation in pixel range: "
                    f"{integration['rmsdLow']:.2f} {integration['rmsdHigh']:.2f}"
                )
            status = integration["status"]
            lines.append(
                "Integration status per image (60/record):"
                if len(status) > 60
                else "Integration status per image:"
            )
            lines.extend(status[i : i + 60] for i in range(0, len(status), 60))
            lines.append('"o" => good        "%" => ok        "!" => bad rmsd')
            lines.append('"O" => overloaded  "#" => many bad  "." => weak')
            lines.append('"@" => abandoned')
            if integration.get("mosaicity") is not None:
                lines.append(f"Mosaic spread: {integration['mosaicity']:.3f}")
        lines.extend(sweep.get("notes", []))
        if sweep.get("outcome") != "scaled":
            lines.append(f"Sweep {name}: {sweep.get('outcome')}")
        lines.append("")

    lines.append(f" Scaling {title} ".center(60, "-"))
    lines.extend(report.get("notes", []))
    merging = report.get("merging")
    if merging:
        lines.extend(_table1(f"For {title}", merging))
    elif report.get("statsNote"):
        lines.append(report["statsNote"])
    for entry in report.get("wavelengths", []):
        label = f"For wavelength {entry['wavelength']:.5f} A ({entry['nSweeps']} sweeps)"
        if entry.get("merging"):
            lines.extend(_table1(label, entry["merging"]))
        else:
            lines.append(f"{label}: {entry.get('statsNote', '')}")
    if report.get("spaceGroup"):
        lines.append(f"Assuming spacegroup: {report['spaceGroup']}")
    cell = report.get("unitCell")
    if cell:
        lines.append(f"Unit cell (with estimated std devs; {cell['basis']}):")
        parts = []
        for i, value in enumerate(cell["values"]):
            sd = cell["sds"][i] if cell.get("sds") else None
            parts.append(_with_sd(value, sd))
        lines.append(" ".join(f"{p:<12}" for p in parts[:3]).rstrip())
        lines.append(" ".join(f"{p:<12}" for p in parts[3:]).rstrip())
    clusters = report.get("clusters")
    if clusters and clusters.get("found"):
        names = clusters["names"]
        for k, cluster in enumerate(clusters["clusters"], 1):
            lines.append(
                f"Cluster {k}: {len(cluster['positions'])} sweeps, completeness "
                f"{cluster['completeness']:.1f}%, multiplicity {cluster['multiplicity']:.1f}: "
                + ", ".join(names[p] for p in cluster["positions"])
            )
        if clusters["outliers"]:
            lines.append("Outliers: " + ", ".join(names[p] for p in clusters["outliers"]))
    lines.append(f"Sweeps scaled: {report.get('nScaled', 0)} of {len(report.get('sweeps', []))}")
    for f in report.get("files", []):
        lines.append(f"{f['label']}: {f['path']}")
    lines.append("")
    return "\n".join(lines)


def _table1(heading: str, merging: dict[str, Any]) -> list[str]:
    rows = TABLE1_ROWS + (TABLE1_ANOM_ROWS if merging.get("anomalous") else ())
    lines = [f"{heading:<44}{'Overall':>8}{'Low':>8}{'High':>8}"]
    for key, label, decimals in rows:
        cells = "".join(
            f"{_fmt(merging[col].get(key), decimals):>8}" for col in ("overall", "low", "high")
        )
        lines.append(f"{label:<44}{cells}")
    return lines


def _with_sd(value: float, sd: float | None) -> str:
    """xia2's "11.379(10)" notation: the error in units of the last digit."""
    if sd is None or sd < 1e-6:  # fixed by symmetry (90 degrees) or unknown
        return f"{value:.4f}".rstrip("0").rstrip(".") if value % 1 else f"{value:.1f}"
    decimals = max(0, 1 - int(math.floor(math.log10(sd))))
    decimals = min(decimals, 6)
    error = round(sd * 10**decimals)
    return f"{value:.{decimals}f}({error})"


def write_text(reports: list[dict[str, Any]], work_dir: str) -> str | None:
    """`<work_dir>/processing_report.txt`; returns its path, or None."""
    if not reports:
        return None
    path = os.path.join(work_dir, "processing_report.txt")
    try:
        with open(path, "w") as f:
            f.write("\n".join(render_text(r) for r in reports))
    except OSError as exc:
        print(f"[report] could not write {path}: {exc}")
        return None
    return path
