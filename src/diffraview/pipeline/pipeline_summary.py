"""
Per-dataset summary of a finished pipeline run: the Pipeline Output table
(`PipelineOutputTab.tsx`) and `<work_dir>/pipeline_summary.csv`.

Torch-free; DIALS/dxtbx are imported lazily inside the functions, like
`dataset_discovery.read_expt_scalars`.

Merging statistics are computed **per dataset** from that dataset's own
reflections in the scaled output. In per-image mode `dials.scale` runs once on
the whole cohort, and the per-dataset numbers `scaler_step` stores
(`per_dataset_metrics`) are RL credit-assignment blends of cohort and wedge
values -- fine as a reward, wrong as a reported statistic. A small wedge
often has no symmetry-equivalent reflections, so Rmerge/Rmeas/Rpim/CC1/2 are
undefined for it; those cells are then None (shown as "—") while resolution,
completeness and I/sigma are still computed from the merged reflections.

"Solved" = indexed *and* at least one reflection survived scaling. dials.scale
can exclude a whole sweep, which leaves it indexed but with no scaled data.

Every field is filled independently: a missing or unreadable file blanks the
columns it feeds, never the row.
"""

from __future__ import annotations

import csv
import os
from collections.abc import Iterable
from typing import Any

from .pipeline_runner import ChainResult, PerImageResult, PlannedDataset
from .step import StepResult

# (wire key, CSV/table header), in table order. The frontend's column list in
# PipelineOutputTab.tsx must match these keys.
COLUMNS: list[tuple[str, str]] = [
    ("imageset", "imageset"),
    ("solved", "solved"),
    ("dMin", "high res limit"),
    ("dMax", "low res limit"),
    ("completeness", "completeness"),
    ("rMerge", "Rmerge"),
    ("rMeas", "Rmeas"),
    ("rPim", "Rpim"),
    ("ccHalf", "CC1/2"),
    ("iOverSigma", "I/sigma"),
    ("a", "a"),
    ("aErr", "a error"),
    ("b", "b"),
    ("bErr", "b error"),
    ("c", "c"),
    ("cErr", "c error"),
    ("alpha", "alpha"),
    ("alphaErr", "alpha error"),
    ("beta", "beta"),
    ("betaErr", "beta error"),
    ("gamma", "gamma"),
    ("gammaErr", "gamma error"),
    ("cellVolume", "cell volume"),
    ("spaceGroup", "space group"),
    ("numIndexed", "num spots indexed"),
    ("numUnindexed", "num spots unindexed"),
    ("pctIndexed", "% spots indexed"),
    ("dataLocation", "data location"),
    ("outputLocation", "output location"),
]

_CELL_KEYS = ("a", "b", "c", "alpha", "beta", "gamma")


def _empty_row(dataset: str, data_location: str, output_location: str) -> dict[str, Any]:
    row: dict[str, Any] = {key: None for key, _ in COLUMNS}
    row.update(
        dataset=dataset,
        solved=False,
        dataLocation=data_location,
        outputLocation=output_location,
    )
    return row


def _output(result: Any, label: str) -> str | None:
    path = result.output_files.get(label) if result is not None else None
    return path if path and os.path.exists(path) else None


class _Cache:
    """Loads each experiment/reflection file once per summary (a cohort's
    scaled.refl is shared by every dataset in it)."""

    def __init__(self) -> None:
        self._expts: dict[str, Any] = {}
        self._refls: dict[str, Any] = {}

    def experiments(self, path: str) -> Any:
        if path not in self._expts:
            from dxtbx.model.experiment_list import ExperimentListFactory

            self._expts[path] = ExperimentListFactory.from_json_file(path, check_format=False)
        return self._expts[path]

    def reflections(self, path: str) -> Any:
        if path not in self._refls:
            from dials.array_family import flex

            self._refls[path] = flex.reflection_table.from_file(path)
        return self._refls[path]


def _matching_experiment_ids(experiments: Any, data_location: str | None) -> list[int]:
    """Indices of `experiments` that came from `data_location`, matched on the
    image file's basename; all of them when there's nothing to match on
    (single-dataset mode)."""
    if data_location is None:
        return list(range(len(experiments)))
    target = os.path.basename(data_location)
    ids = []
    for i, expt in enumerate(experiments):
        try:
            paths = expt.imageset.paths()
        except Exception:  # noqa: BLE001
            continue
        if any(os.path.basename(p) == target for p in paths):
            ids.append(i)
    return ids


def _group_key(experiments: Any, i: int) -> Any:
    """Experiment i's row: its imageset (paths and image range), or the
    experiment itself if it has none."""
    imageset = experiments[i].imageset
    if imageset is None:
        return ("experiment", i)
    try:
        paths = tuple(imageset.paths())
    except Exception:  # noqa: BLE001
        paths = ()
    scan = experiments[i].scan
    return (paths, tuple(scan.get_image_range()) if scan is not None else None)


def _groups(experiments: Any) -> list[tuple[Any, list[int]]]:
    """(key, experiment indices) per imageset (else per experiment), in order."""
    groups: dict[Any, list[int]] = {}
    for i in range(len(experiments)):
        groups.setdefault(_group_key(experiments, i), []).append(i)
    return list(groups.items())


def _ids_for(experiments: Any, key: Any) -> list[int]:
    return [i for i in range(len(experiments)) if _group_key(experiments, i) == key]


def _fill_spots(
    row: dict[str, Any], indexed_expt: str, indexed_refl: str, key: Any, n_groups: int, cache: _Cache
) -> None:
    table = cache.reflections(indexed_refl)
    experiments = cache.experiments(indexed_expt)
    indexed = table.get_flags(table.flags.indexed)
    ids = _ids_for(experiments, key)
    imagesets = experiments.imagesets()
    imageset_ids = sorted(
        {imagesets.index(experiments[i].imageset) for i in ids if experiments[i].imageset is not None}
    )
    if "imageset_id" in table and imageset_ids:
        mine = table["imageset_id"] == imageset_ids[0]
        for k in imageset_ids[1:]:
            mine |= table["imageset_id"] == k
    elif n_groups == 1:
        mine = None
    else:
        # Without imageset ids, unindexed spots can't be placed
        from dials.array_family import flex

        mine = flex.bool(len(table), False)
        for i in ids:
            mine |= table["id"] == i
    n_total = len(table) if mine is None else mine.count(True)
    n_indexed = indexed.count(True) if mine is None else (indexed & mine).count(True)
    row["numIndexed"] = n_indexed
    row["numUnindexed"] = n_total - n_indexed
    row["pctIndexed"] = 100.0 * n_indexed / n_total if n_total else None


def _fill_cell(row: dict[str, Any], crystal: Any) -> None:
    unit_cell = crystal.get_unit_cell()
    for key, value in zip(_CELL_KEYS, unit_cell.parameters(), strict=True):
        row[key] = float(value)
    sds = crystal.get_cell_parameter_sd()
    if sds:
        for key, value in zip(_CELL_KEYS, sds, strict=True):
            row[f"{key}Err"] = float(value)
    row["cellVolume"] = float(unit_cell.volume())
    row["spaceGroup"] = str(crystal.get_space_group().info())


def _fill_merging_stats(row: dict[str, Any], table: Any, experiments: Any) -> bool:
    """Returns True if any scaled reflection was usable."""
    from dials.algorithms.scaling.scaling_library import (
        merging_stats_from_scaled_array,
        scaled_data_as_miller_array,
    )

    array = scaled_data_as_miller_array([table], experiments, anomalous_flag=False)
    if array.size() == 0:
        return False

    merged = array.merge_equivalents().array()
    d_max, d_min = array.d_max_min()
    row["dMax"], row["dMin"] = float(d_max), float(d_min)
    row["completeness"] = 100.0 * float(merged.completeness())
    sigmas = merged.sigmas()
    if sigmas is not None and len(sigmas):
        from scitbx.array_family import flex

        positive = sigmas > 0
        if positive.count(True):
            row["iOverSigma"] = float(
                flex.mean(merged.data().select(positive) / sigmas.select(positive))
            )

    # Full statistics need symmetry-equivalent observations; without them
    # Rmerge and friends are undefined and stay None. Fewer bins first-try
    # failures on small wedges ("too few reflections per bin").
    for n_bins in (20, 1):
        try:
            stats, _anom = merging_stats_from_scaled_array(array, n_bins=n_bins, anomalous=False)
        except Exception as exc:  # noqa: BLE001
            # Shown under the table for the combined row, e.g. DIALS's "Dataset
            # contains no equivalent reflections, merging statistics cannot
            # be calculated."
            row["statsNote"] = str(exc)
            continue
        row.pop("statsNote", None)
        overall = stats.overall
        row["dMax"], row["dMin"] = float(overall.d_max), float(overall.d_min)
        row["completeness"] = 100.0 * float(overall.completeness)
        row["rMerge"] = float(overall.r_merge)
        row["rMeas"] = float(overall.r_meas)
        row["rPim"] = float(overall.r_pim)
        row["ccHalf"] = float(overall.cc_one_half)
        row["iOverSigma"] = float(overall.i_over_sigma_mean)
        break
    return True


def summarize_chain(
    dataset: str,
    chain: ChainResult,
    data_location: str,
    output_location: str,
    match_location: str | None = None,
    cache: _Cache | None = None,
    scaling_pending: bool = False,
) -> list[dict[str, Any]]:
    """
    One dataset's chain's table rows: one per imageset in its imported.expt
    (per experiment if it has no imagesets), matched in later steps' files by
    image paths and range. `match_location` is the image file used to pick
    this dataset's experiments out of a shared (cohort) scaled output; None
    takes every experiment in it.

    `scaling_pending`: the cohort scale hasn't run yet (a live row), so an
    indexed dataset's `solved` is None -- unknown -- rather than False.
    """
    cache = cache or _Cache()
    base = next(
        (
            path
            for path in (
                _output(chain.import_result, "imported.expt"),
                _output(chain.indexer_result, "indexed.expt"),
            )
            if path
        ),
        None,
    )
    try:
        groups = _groups(cache.experiments(base)) if base else []
    except Exception as exc:  # noqa: BLE001
        print(f"[summary] {dataset}: cannot read {base}: {exc}")
        groups = []
    if not groups:
        row = _empty_row(dataset, data_location, output_location)
        row["imageset"] = 0
        return [row]
    return [
        _summarize_group(
            dataset, chain, k, key, len(groups), data_location, output_location,
            match_location, cache, scaling_pending,
        )
        for k, (key, _ids) in enumerate(groups)
    ]


def _summarize_group(
    dataset: str,
    chain: ChainResult,
    imageset: int,
    key: Any,
    n_groups: int,
    data_location: str,
    output_location: str,
    match_location: str | None,
    cache: _Cache,
    scaling_pending: bool,
) -> dict[str, Any]:
    paths = key[0] if key[0] != "experiment" else ()
    location = paths[0] if n_groups > 1 and paths else data_location
    row = _empty_row(dataset, location, output_location)
    row["imageset"] = imageset

    indexed_expt = _output(chain.indexer_result, "indexed.expt")
    indexed_refl = _output(chain.indexer_result, "indexed.refl")
    has_indexed = False
    if indexed_expt and indexed_refl:
        try:
            has_indexed = bool(_ids_for(cache.experiments(indexed_expt), key))
            _fill_spots(row, indexed_expt, indexed_refl, key, n_groups, cache)
        except Exception as exc:  # noqa: BLE001
            print(f"[summary] {dataset}: spot counts unavailable: {exc}")

    crystal = None
    scaled_expt = _output(chain.scaler_result, "scaled.expt")
    scaled_refl = _output(chain.scaler_result, "scaled.refl")
    scaled = False
    if has_indexed and scaled_expt and scaled_refl:
        try:
            from dials.array_family import flex
            from dxtbx.model.experiment_list import ExperimentList

            experiments = cache.experiments(scaled_expt)
            ids = _ids_for(experiments, key)
            if match_location is not None:
                ids = [i for i in ids if i in _matching_experiment_ids(experiments, match_location)]
            if ids:
                table = cache.reflections(scaled_refl)
                selection = flex.bool(len(table), False)
                for i in ids:
                    selection |= table["id"] == i
                subset = ExperimentList([experiments[i] for i in ids])
                scaled = _fill_merging_stats(row, table.select(selection), subset)
                crystal = experiments[ids[0]].crystal
        except Exception as exc:  # noqa: BLE001
            print(f"[summary] {dataset}: merging statistics unavailable: {exc}")
    row["solved"] = has_indexed and scaled
    if scaling_pending and has_indexed and not scaled:
        row["solved"] = None

    if crystal is None:
        for result, label in (
            (chain.refiner_result, "refined.expt"),
            (chain.indexer_result, "indexed.expt"),
        ):
            path = _output(result, label)
            if path:
                try:
                    experiments = cache.experiments(path)
                    ids = _ids_for(experiments, key)
                    if ids:
                        crystal = experiments[ids[0]].crystal
                        break
                except Exception as exc:  # noqa: BLE001
                    print(f"[summary] {dataset}: cannot read {path}: {exc}")
    if crystal is not None:
        try:
            _fill_cell(row, crystal)
        except Exception as exc:  # noqa: BLE001
            print(f"[summary] {dataset}: cell unavailable: {exc}")
    return row


COMBINED_DATASET = "combined"


def summarize_cohort(
    cohort: StepResult | None,
    rows: list[dict[str, Any]],
    data_location: str,
    output_location: str,
    group: str | None = None,
) -> dict[str, Any] | None:
    """
    The "All (scaled together)" row for one input folder: merging statistics
    over every reflection in that folder's joint dials.scale -- the numbers
    for the folder as a whole, which per-dataset rows can't give (a single
    small wedge rarely has symmetry equivalents). `rows` are that folder's
    dataset rows. None if there was no cohort scale.

    Cell columns stay blank: each sweep keeps its own crystal model, so there
    is no single refined cell. `solved` is the count of solved datasets;
    `statsNote` says why stats are missing when DIALS can't compute them.
    `group` is the folder's cohort label (None for a single folder), which
    the table uses to name the row.
    """
    if cohort is None:
        return None
    row = _empty_row(COMBINED_DATASET, data_location, output_location)
    row["group"] = group
    row["groupName"] = os.path.basename(data_location.rstrip("/")) if group else None
    row["solved"] = sum(1 for r in rows if r.get("solved"))
    row["nDatasets"] = len(rows)
    for key in ("numIndexed", "numUnindexed"):
        values = [r[key] for r in rows if r.get(key) is not None]
        row[key] = sum(values) if values else None
    if row["numIndexed"] is not None and row["numUnindexed"] is not None:
        total = row["numIndexed"] + row["numUnindexed"]
        row["pctIndexed"] = 100.0 * row["numIndexed"] / total if total else None

    scaled_expt = _output(cohort, "scaled.expt")
    scaled_refl = _output(cohort, "scaled.refl")
    if not (scaled_expt and scaled_refl):
        row["statsNote"] = "Scaling these datasets together failed; see dials.scale.log."
        return row
    row["outputLocation"] = scaled_expt
    try:
        cache = _Cache()
        experiments = cache.experiments(scaled_expt)
        row["spaceGroup"] = str(experiments[0].crystal.get_space_group().info())
        if not _fill_merging_stats(row, cache.reflections(scaled_refl), experiments):
            row["statsNote"] = "dials.scale excluded every reflection."
    except Exception as exc:  # noqa: BLE001
        row["statsNote"] = f"Merging statistics unavailable: {exc}"
    return row


def summarize_cohorts(result: PerImageResult, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One summarize_cohort row per input folder that had a joint scale."""
    out = []
    for cohort, cohort_result in result.cohort_scaler_results.items():
        names = {name for name, plan in result.plans.items() if plan.cohort == cohort}
        group_rows = [r for r in rows if r.get("dataset") in names]
        plan = next((p for p in result.plans.values() if p.cohort == cohort), None)
        if plan is None:
            continue
        folder = os.path.dirname(plan.data_location) if result.per_image else plan.data_location
        combined = summarize_cohort(cohort_result, group_rows, folder, plan.group_dir, cohort)
        if combined is not None:
            out.append(combined)
    return out


def summarize_per_image(result: PerImageResult, work_dir: str) -> list[dict[str, Any]]:
    """Rows for run_pipeline_datasets' datasets, in plan order."""
    cache = _Cache()
    rows = []
    for name, chain in result.datasets:
        data_path = result.data_paths.get(name, "")
        plan = result.plans.get(name)
        dataset_rows = summarize_chain(
            name,
            chain,
            data_location=data_path,
            output_location=plan.output_dir if plan else os.path.join(work_dir, name),
            # Only a per-image dataset shares a scaled.expt with others; a
            # folder-mode dataset's own scale output is all its own.
            match_location=(data_path or None) if result.per_image else None,
            cache=cache,
        )
        for row in dataset_rows:
            row["group"] = plan.cohort if plan else None
        rows.extend(dataset_rows)
    return rows


def summarize_live_rows(
    index: int,
    plan: PlannedDataset,
    chain: ChainResult,
    per_image: bool,
    scaling_pending: bool,
) -> list[dict[str, Any]]:
    """
    One dataset's rows so far (pipeline/run.py, after each of its steps),
    tagged with its `index`. `scaling_pending`: its folder's cohort scale is
    still to come. Never raises: falls back to a bare row so the table still
    gains the dataset.
    """
    try:
        rows = summarize_chain(
            plan.name,
            chain,
            data_location=plan.data_location,
            output_location=plan.output_dir,
            match_location=plan.data_location if per_image else None,
            scaling_pending=scaling_pending,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[summary] {plan.name}: {exc}")
        rows = [_empty_row(plan.name, plan.data_location, plan.output_dir)]
    for row in rows:
        row["index"] = index
        row["group"] = plan.cohort
    return rows


def summarize_single(
    chain: ChainResult, image_paths: Iterable[str], work_dir: str, dataset: str = "dataset"
) -> list[dict[str, Any]]:
    """The one row for a run_import_find_index_chain run (all images as one dataset)."""
    paths = list(image_paths)
    data_location = paths[0] if len(paths) == 1 else ", ".join(paths)
    return summarize_chain(dataset, chain, data_location, work_dir)


def write_csv(rows: list[dict[str, Any]], path: str) -> None:
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["dataset", *(header for _key, header in COLUMNS), "notes"])
        for row in rows:
            cells = []
            for key in ("dataset", *(key for key, _ in COLUMNS), "statsNote"):
                value = row.get(key)
                if key == "dataset" and value == COMBINED_DATASET and row.get("groupName"):
                    # One combined row per folder: say which.
                    cells.append(f"{COMBINED_DATASET}: {row['groupName']}")
                elif key == "solved" and row.get("dataset") == COMBINED_DATASET:
                    cells.append(f"{value}/{row.get('nDatasets', '')}")
                elif value is None and key == "solved":
                    cells.append("pending")  # live row, cohort not scaled yet
                elif value is None:
                    cells.append("")
                elif isinstance(value, bool):
                    cells.append("yes" if value else "no")
                else:
                    cells.append(value)
            writer.writerow(cells)


def write_summary(rows: list[dict[str, Any]], work_dir: str) -> str | None:
    """Writes `<work_dir>/pipeline_summary.csv`; returns its path, or None on failure."""
    path = os.path.join(work_dir, "pipeline_summary.csv")
    try:
        write_csv(rows, path)
    except OSError as exc:
        print(f"[summary] could not write {path}: {exc}")
        return None
    return path


def summarize_run(
    work_dir: str,
    per_image_result: PerImageResult | None = None,
    chain_result: ChainResult | None = None,
    image_paths: Iterable[str] = (),
) -> dict[str, Any]:
    """
    The `pipeline_summary` wire payload ({"rows", "combinedGroups", "csvPath"},
    camelCase) for a finished run, also written to
    `<work_dir>/pipeline_summary.csv`. Shared by graph_server.py and
    remote_runner.py so the two paths can't drift. Never raises: a summary
    failure must not turn a finished run into a failed one.

    `combinedGroups` has one "scaled together" row per input folder;
    `combined` is still sent (the lone group's row, for a single folder) so a
    viewer reading an older remote status file and this one agree.
    """
    image_paths = list(image_paths)
    combined_groups: list[dict[str, Any]] = []
    try:
        if per_image_result is not None:
            rows = summarize_per_image(per_image_result, work_dir)
            combined_groups = summarize_cohorts(per_image_result, rows)
        elif chain_result is not None:
            rows = summarize_single(chain_result, image_paths, work_dir)
        else:
            rows = []
    except Exception:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        rows = []
    csv_rows = rows + combined_groups
    # The xia2-style report under the table (processing_report.py); it never
    # raises either.
    from .processing_report import build_reports, write_text

    reports = build_reports(per_image_result, chain_result, image_paths)
    return {
        "rows": rows,
        "combined": combined_groups[0] if len(combined_groups) == 1 else None,
        "combinedGroups": combined_groups,
        "csvPath": write_summary(csv_rows, work_dir) if csv_rows else None,
        "reports": reports,
        "reportPath": write_text(reports, work_dir),
    }
