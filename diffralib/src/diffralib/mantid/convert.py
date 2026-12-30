"""
DIALS files <-> Mantid peaks (README "Mantid"), for ISIS SXD data, one
experiment per run. A peak's pixel is its spectrum (workspace index): dxtbx
reads pixel (fast, slow) of panel p from spectrum p * 4100 + fast * 64 + slow,
as Mantid does, so no geometry is converted (the two programs' SXD
geometries differ by up to ~10 mm). Observed frame z = the TOF bin's index +
0.5, as dials.find_spots. A peak's run is its experiment's index.
Runs in the DIALS Python; DIALS is imported inside functions.
"""

from __future__ import annotations

import json

BANK_STRIDE = 4100
SIZE = 64
N_PANELS = 11
HALF_BOX = 2  # bounding box half width of a converted spot (px, frames)


def load_experiments(path):
    from dxtbx.model.experiment_list import ExperimentListFactory

    return ExperimentListFactory.from_json_file(path, check_format=False)


def run_files(experiments) -> list[str]:
    """The run file of each ISIS SXD experiment (one per run); ValueError otherwise."""
    if not len(experiments):
        raise ValueError("No experiments")
    files = []
    for expt in experiments:
        detector = expt.detector
        if len(detector) != N_PANELS or any(p.get_image_size() != (SIZE, SIZE) for p in detector):
            raise ValueError("Mantid steps only run ISIS SXD data (11 panels of 64 x 64)")
        if expt.scan is None or not expt.scan.has_property("time_of_flight"):
            raise ValueError("Mantid steps need time-of-flight data")
        files.append(expt.imageset.paths()[0])
    if len(set(files)) != len(files):
        raise ValueError("Mantid steps need one experiment per run file")
    return files


def check_sxd(experiments) -> str:
    """The run file of a single ISIS SXD experiment; ValueError otherwise."""
    if len(experiments) != 1:
        raise ValueError("Mantid steps need exactly one experiment")
    return run_files(experiments)[0]


def _tofs(experiments, i=0):
    import numpy as np

    return np.array(experiments[i].scan.get_property("time_of_flight"))


def spectrum_index(panel: int, x: float, y: float) -> int:
    fast = min(max(int(x), 0), SIZE - 1)
    slow = min(max(int(y), 0), SIZE - 1)
    return panel * BANK_STRIDE + fast * SIZE + slow


def pixel(wi: int) -> tuple[int, float, float]:
    """(panel, x, y) of the centre of spectrum wi's pixel."""
    panel, k = divmod(int(wi), BANK_STRIDE)
    fast, slow = divmod(k, SIZE)
    return panel, fast + 0.5, slow + 0.5


def z_from_tof(tof, tofs):
    import numpy as np

    return np.interp(tof, tofs, np.arange(len(tofs))) + 0.5


def tof_from_z(z, tofs):
    import numpy as np

    return np.interp(np.asarray(z) - 0.5, np.arange(len(tofs)), tofs)


def runs_of(reflections) -> list[int]:
    """Each reflection's run (experiment): imageset_id, as unindexed spots have id -1."""
    column = "imageset_id" if "imageset_id" in reflections else "id"
    return [int(v) for v in reflections[column]]


def _intensities(reflections):
    """(rows, intensity name) to export: scaled, else profile-fitted, else summed."""
    if "intensity.scale.value" in reflections:
        name, flag = "scale", reflections.flags.scaled
    elif reflections.get_flags(reflections.flags.integrated_prf).count(True):
        name, flag = "prf", reflections.flags.integrated_prf
    else:
        name, flag = "sum", reflections.flags.integrated_sum
    variance = reflections[f"intensity.{name}.variance"]
    sel = reflections.get_flags(flag) & (variance > 0) & (reflections["id"] >= 0)
    return sel, name


def write_peaks(
    reflections, experiments, path: str, with_hkl: bool = False, for_export: bool = False
) -> int:
    """
    Peaks JSON of reflections, in table order (i), each with its run. with_hkl:
    indexed ones only; for_export: the intensities to export, at their
    calculated positions. Every peak carries its hkl (0 0 0 if unindexed).
    """
    import numpy as np

    if with_hkl:
        indexed = reflections.get_flags(reflections.flags.indexed) & (
            reflections["miller_index"] != (0, 0, 0)
        )
        reflections = reflections.select(indexed & (reflections["id"] >= 0))
    intensity = variance = None
    if for_export:
        sel, name = _intensities(reflections)
        reflections = reflections.select(sel)
        intensity = reflections[f"intensity.{name}.value"]
        variance = reflections[f"intensity.{name}.variance"]
    column = "xyzcal.px" if for_export and "xyzcal.px" in reflections else "xyzobs.px.value"
    x, y, z = reflections[column].parts()
    runs = runs_of(reflections)
    tofs = {}
    panels = reflections["panel"]
    has_hkl = "miller_index" in reflections
    peaks = []
    for i in range(len(reflections)):
        run = runs[i]
        if run not in tofs:
            tofs[run] = _tofs(experiments, run)
        peak = {
            "i": i,
            "run": run,
            "wi": spectrum_index(panels[i], x[i], y[i]),
            "tof": float(tof_from_z(z[i], tofs[run])),
            "hkl": [float(v) for v in reflections["miller_index"][i]] if has_hkl else [0.0] * 3,
        }
        if intensity is not None:
            peak["intensity"] = float(intensity[i])
            peak["sigma"] = float(np.sqrt(variance[i]))
        peaks.append(peak)
    with open(path, "w") as f:
        json.dump(peaks, f)
    return len(peaks)


def _tof_columns(reflections, experiments) -> None:
    """L1, wavelength and s0 from the observed TOF, as dials.find_spots."""
    from dials.array_family import flex
    from dxtbx.model.tof_helpers import wavelength_from_tof

    n = len(reflections)
    reflections["L1"] = flex.double(n)
    reflections["wavelength"] = flex.double(n)
    reflections["s0"] = flex.vec3_double(n)
    reflections.centroid_px_to_mm(experiments)
    runs = flex.int(runs_of(reflections))
    for run, expt in enumerate(experiments):
        L0 = expt.beam.get_sample_to_source_distance() * 1e-3
        unit_s0 = expt.beam.get_unit_s0()
        for p in range(len(expt.detector)):
            sel = (reflections["panel"] == p) & (runs == run)
            if not sel.count(True):
                continue
            x, y, tof = reflections["xyzobs.mm.value"].select(sel).parts()
            L1 = expt.detector[p].get_lab_coord(flex.vec2_double(x, y)).norms()
            wavelengths = wavelength_from_tof(L0 + L1 * 1e-3, tof * 1e-6)
            reflections["wavelength"].set_selected(sel, wavelengths)
            reflections["s0"].set_selected(
                sel,
                flex.vec3_double(
                    unit_s0[0] / wavelengths, unit_s0[1] / wavelengths, unit_s0[2] / wavelengths
                ),
            )
            reflections["L1"].set_selected(sel, L1)
    ids = reflections["id"]
    reflections["id"] = runs
    reflections.map_centroids_to_reciprocal_space(experiments)
    reflections["id"] = ids


def _identifiers(table, experiments) -> None:
    for i, expt in enumerate(experiments):
        if expt.identifier:
            table.experiment_identifiers()[i] = expt.identifier


def _table(peaks, experiments):
    """Reflection table of peaks at their pixel centres and TOF frames."""
    from dials.array_family import flex

    tofs = {}
    table = flex.reflection_table()
    runs = [int(p.get("run", 0)) for p in peaks]
    table["id"] = flex.int(runs)
    table["imageset_id"] = flex.int(runs)
    panels, xyz, variance, bbox = flex.size_t(), flex.vec3_double(), flex.vec3_double(), flex.int6()
    for p, run in zip(peaks, runs):
        if run not in tofs:
            tofs[run] = _tofs(experiments, run)
        n_frames = len(tofs[run])
        panel, x, y = pixel(p["wi"])
        if "fast" in p:
            # Centroid in pixel index units; DIALS' pixel i spans [i, i + 1)
            x, y = p["fast"] + 0.5, p["slow"] + 0.5
        z = float(z_from_tof(p["tof"], tofs[run]))
        panels.append(panel)
        xyz.append((x, y, z))
        if "variance" in p:
            frame = max(int(z), 1)
            dtof = float(tofs[run][min(frame, n_frames - 1)] - tofs[run][frame - 1]) or 1.0
            var_x, var_y, var_tof = p["variance"]
            variance.append((max(var_x, 1e-4), max(var_y, 1e-4), max(var_tof / dtof**2, 1e-4)))
        else:
            variance.append((1 / 12, 1 / 12, 1 / 12))
        x0, y0, z0 = int(x), int(y), int(z)
        bbox.append(
            (
                max(x0 - HALF_BOX, 0),
                min(x0 + HALF_BOX + 1, SIZE),
                max(y0 - HALF_BOX, 0),
                min(y0 + HALF_BOX + 1, SIZE),
                max(z0 - HALF_BOX, 0),
                min(z0 + HALF_BOX + 1, n_frames),
            )
        )
    table["panel"] = panels
    table["xyzobs.px.value"] = xyz
    table["xyzobs.px.variance"] = variance
    table["bbox"] = bbox
    intensity = flex.double([float(p.get("intensity") or 0.0) for p in peaks])
    table["intensity.sum.value"] = intensity
    table["intensity.sum.variance"] = flex.double(
        [float(p.get("sigma") or 0.0) ** 2 for p in peaks]
    )
    _identifiers(table, experiments)
    return table


def read_found(peaks_file, experiments, out_refl) -> int:
    """Mantid's found peaks as a DIALS strong.refl."""
    with open(peaks_file) as f:
        peaks = json.load(f)["peaks"]
    table = _table(peaks, experiments)
    table.set_flags(table["id"] >= 0, table.flags.strong)
    _tof_columns(table, experiments)
    table.as_file(out_refl)
    return len(table)


def _crystal(rlps, hkls):
    """Crystal whose A maps hkl to rlp (least squares), right-handed."""
    import numpy as np
    from dxtbx.model import Crystal

    A = np.linalg.lstsq(hkls, rlps, rcond=None)[0].T
    sign = 1.0
    if np.linalg.det(A) < 0:
        # Mantid's Q is -(DIALS' s1 - s0): flip hkl to keep the basis right-handed
        A, sign = -A, -1.0
    real = np.linalg.inv(A)
    crystal = Crystal(tuple(real[0]), tuple(real[1]), tuple(real[2]), space_group_symbol="P 1")
    return crystal, sign


def read_indexed(peaks_file, strong, experiments, out_expt, out_refl) -> tuple[int, int, str]:
    """
    Mantid's hkl for the spots written by write_peaks (index or refine), as
    indexed files: each run's crystal fitted to its indexed spots' rlps.
    """
    import numpy as np
    from dials.array_family import flex

    with open(peaks_file) as f:
        out = json.load(f)
    peaks = sorted(out["peaks"], key=lambda p: p["i"])
    if [p["i"] for p in peaks] != list(range(len(strong))):
        raise ValueError(f"Mantid returned {len(peaks)} peaks for {len(strong)} spots")
    hkl = np.array([p["hkl"] for p in peaks])
    runs = np.array(runs_of(strong))
    if "imageset_id" not in strong:
        strong["imageset_id"] = flex.int(runs.tolist())
    indexed = np.abs(hkl).sum(axis=1) > 0
    if "rlp" not in strong:
        _tof_columns(strong, experiments)
    rlp = np.array(strong["rlp"])
    cells = []
    for run, expt in enumerate(experiments):
        sel = indexed & (runs == run)
        if sel.sum() < 3:
            indexed[runs == run] = False
            cells.append(f"run {run}: not indexed ({int(sel.sum())} spots)")
            continue
        crystal, sign = _crystal(rlp[sel], hkl[sel])
        expt.crystal = crystal
        hkl[runs == run] *= sign
        cells.append(" ".join(f"{v:.3f}" for v in crystal.get_unit_cell().parameters()))
    if indexed.sum() < 3:
        raise ValueError(f"Only {int(indexed.sum())} spots indexed")
    hkl = hkl.round().astype(int)
    strong["miller_index"] = flex.miller_index([tuple(int(v) for v in h) for h in hkl])
    sel = flex.bool(indexed.tolist())
    strong["id"] = flex.int([int(r) if i else -1 for r, i in zip(runs, indexed)])
    strong.set_flags(sel, strong.flags.indexed)
    strong["entering"] = flex.bool(len(strong), False)
    _identifiers(strong, experiments)
    unindexed = [e for e in experiments if e.crystal is None]
    if unindexed:
        raise ValueError(f"{len(unindexed)} of {len(experiments)} runs not indexed: " + "; ".join(cells))
    strong = _predict(strong, experiments)
    experiments.as_file(out_expt)
    strong.as_file(out_refl)
    return int(indexed.sum()), len(strong), "\n".join(cells)


def _predict(reflections, experiments):
    """xyzcal, wavelength_cal and s0_cal of the indexed reflections (DIALS' model)."""
    from dials.algorithms.refinement.prediction.managed_predictors import (
        ExperimentsPredictorFactory,
    )
    from dials.array_family import flex

    sel = reflections["id"] >= 0
    indexed = reflections.select(sel)
    predictor = ExperimentsPredictorFactory.from_experiments(experiments)
    indexed = predictor(indexed)
    for column in ("xyzcal.mm", "xyzcal.px", "wavelength_cal", "s0_cal"):
        if column not in indexed:
            continue
        if column not in reflections:
            n = len(reflections)
            empty = flex.double(n) if column == "wavelength_cal" else flex.vec3_double(n)
            reflections[column] = empty
        reflections[column].set_selected(sel, indexed[column])
    return reflections


def read_integrated(peaks_file, experiments, out_expt, out_refl) -> int:
    """Mantid's integrated peaks (with sigma) as DIALS integrated files."""
    from dials.array_family import flex
    from dxtbx.model.tof_helpers import wavelength_from_tof

    with open(peaks_file) as f:
        peaks = [p for p in json.load(f)["peaks"] if (p.get("sigma") or 0) > 0]
    table = _table(peaks, experiments)
    table["miller_index"] = flex.miller_index(
        [tuple(round(v) for v in p["hkl"]) for p in peaks]
    )
    table["xyzcal.px"] = table["xyzobs.px.value"]
    table.centroid_px_to_mm(experiments)
    x, y, tof = table["xyzobs.mm.value"].parts()
    table["xyzcal.mm"] = table["xyzobs.mm.value"]
    del table["xyzobs.mm.value"]
    del table["xyzobs.mm.variance"]
    n = len(table)
    s1, L1 = flex.vec3_double(n), flex.double(n)
    wavelength, s0, d = flex.double(n), flex.vec3_double(n), flex.double(n)
    for run, expt in enumerate(experiments):
        L0 = expt.beam.get_sample_to_source_distance() * 1e-3
        unit_s0 = expt.beam.get_unit_s0()
        in_run = table["id"] == run
        if not in_run.count(True):
            continue
        for p in range(len(expt.detector)):
            sel = in_run & (table["panel"] == p)
            if not sel.count(True):
                continue
            lab = expt.detector[p].get_lab_coord(flex.vec2_double(x.select(sel), y.select(sel)))
            s1.set_selected(sel, lab)
            L1.set_selected(sel, lab.norms())
        w = wavelength_from_tof(L0 + L1.select(in_run) * 1e-3, tof.select(in_run) * 1e-6)
        wavelength.set_selected(in_run, w)
        s0.set_selected(in_run, flex.vec3_double(unit_s0[0] / w, unit_s0[1] / w, unit_s0[2] / w))
        d.set_selected(in_run, expt.crystal.get_unit_cell().d(table["miller_index"].select(in_run)))
    table["L1"] = L1
    table["s1"] = s1
    table["tof_cal"] = tof
    table["wavelength_cal"] = wavelength
    table["s0_cal"] = s0
    table["d"] = d
    table["partiality"] = flex.double(n, 1.0)
    table["entering"] = flex.bool(n, False)
    table.set_flags(flex.bool(n, True), table.flags.integrated_sum)
    table.set_flags(flex.bool(n, True), table.flags.predicted)
    experiments.as_file(out_expt)
    table.as_file(out_refl)
    return n
