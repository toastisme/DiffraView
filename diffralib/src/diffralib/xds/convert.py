"""
XDS files <-> DIALS experiments and reflections. Needs DIALS (run by the
driver in the DIALS Python).

XDS pixel coordinates are DIALS' plus half a pixel (Fortran coordinates);
its frame coordinates are DIALS' (measured, README "XDS backend").
"""

from __future__ import annotations

import os

XDS_SHIFT = (0.5, 0.5, 0.0)

# Centroid variance (px^2) given to XDS spots, which have none
SPOT_VARIANCE = 0.25
# Half-size (px) of the box given to XDS spots, which have none
SPOT_HALF_BOX = 3


def load_experiments(path: str):
    from dxtbx.model.experiment_list import ExperimentListFactory

    return ExperimentListFactory.from_json_file(path, check_format=False)


def _shift(xyz, sign: int):
    from dials.array_family import flex

    x, y, z = xyz.parts()
    return flex.vec3_double(
        x + sign * XDS_SHIFT[0], y + sign * XDS_SHIFT[1], z + sign * XDS_SHIFT[2]
    )


def write_spot_xds(reflections, path: str) -> int:
    """Strong (and indexed, with their hkl) spots as SPOT.XDS; the number written."""
    from iotbx.xds import spot_xds

    strong = reflections.select(reflections.get_flags(reflections.flags.strong))
    if len(strong) == 0:
        return 0
    strong.sort("intensity.sum.value", reverse=True)
    miller = None
    if "miller_index" in strong and strong["miller_index"].count((0, 0, 0)) < len(strong):
        miller = strong["miller_index"]
    writer = spot_xds.writer(
        centroids=_shift(strong["xyzobs.px.value"], +1),
        intensities=strong["intensity.sum.value"],
        miller_indices=miller,
    )
    writer.write_file(filename=path)
    return len(strong)


def read_spot_xds(path: str, experiments, indexed: bool = False):
    """
    SPOT.XDS as a DIALS spot table for experiments (one experiment, one
    panel). indexed: keep XDS' indices (after IDXREF); spots it did not index
    get id -1.
    """
    from dials.array_family import flex
    from iotbx.xds import spot_xds

    handle = spot_xds.reader()
    handle.read_file(path)
    n = len(handle.centroid)
    table = flex.reflection_table()
    table["id"] = flex.int(n, 0)
    table["panel"] = flex.size_t(n, 0)
    table["imageset_id"] = flex.int(n, 0)
    xyz = _shift(flex.vec3_double(handle.centroid), -1)
    table["xyzobs.px.value"] = xyz
    table["xyzobs.px.variance"] = flex.vec3_double(n, (SPOT_VARIANCE,) * 3)
    table["intensity.sum.value"] = flex.double(handle.intensity)
    table["intensity.sum.variance"] = flex.abs(flex.double(handle.intensity))
    x, y, z = xyz.parts()
    h = SPOT_HALF_BOX
    z0 = flex.floor(z)
    table["bbox"] = flex.int6(
        (flex.floor(x) - h).iround(),
        (flex.floor(x) + h + 1).iround(),
        (flex.floor(y) - h).iround(),
        (flex.floor(y) + h + 1).iround(),
        z0.iround(),
        (z0 + 1).iround(),
    )
    table.set_flags(flex.bool(n, True), table.flags.strong)
    if indexed:
        try:
            miller = flex.miller_index(handle.miller_index)
        except AttributeError:
            miller = flex.miller_index(n, (0, 0, 0))
        table["miller_index"] = miller
        unindexed = miller == (0, 0, 0)
        table["id"].set_selected(unindexed, -1)
        table.set_flags(~unindexed, table.flags.indexed)
    _set_identifiers(table, experiments)
    table.centroid_px_to_mm(experiments)
    table.map_centroids_to_reciprocal_space(experiments)
    if indexed:
        table.calculate_entering_flags(experiments)
        _predict(table, experiments)
    return table


def _predict(table, experiments) -> None:
    """xyzcal.mm/.px of the indexed spots, as dials.index writes them."""
    from dials.algorithms.refinement.prediction.managed_predictors import (
        ExperimentsPredictorFactory,
    )
    from dials.array_family import flex

    sel = table.get_flags(table.flags.indexed)
    indexed = table.select(sel)
    ExperimentsPredictorFactory.from_experiments(experiments)(indexed)
    x, y, phi = indexed["xyzcal.mm"].parts()
    px = experiments[0].detector[0].millimeter_to_pixel(flex.vec2_double(x, y))
    z = experiments[0].scan.get_array_index_from_angle(phi, deg=False)
    table["xyzcal.mm"] = flex.vec3_double(len(table))
    table["xyzcal.px"] = flex.vec3_double(len(table))
    table["xyzcal.mm"].set_selected(sel, indexed["xyzcal.mm"])
    table["xyzcal.px"].set_selected(sel, flex.vec3_double(*px.parts(), z))


def _set_identifiers(table, experiments) -> None:
    """Map id 0 to the experiment's identifier (dials.import sets one; else neither has one)."""
    if experiments[0].identifier:
        table.experiment_identifiers()[0] = experiments[0].identifier


def experiments_from_xds(xds_file: str, experiments):
    """
    The input experiment with the geometry and crystal XDS refined (from
    XPARM.XDS, GXPARM.XDS or INTEGRATE.HKL), keeping its images and scan.
    """
    import dxtbx
    from dxtbx.model import Experiment, ExperimentList
    from dxtbx.serialize.xds import to_crystal

    models = dxtbx.load(xds_file)
    original = experiments[0]
    detector = models.get_detector()
    for panel, old in zip(detector, original.detector):
        panel.set_px_mm_strategy(old.get_px_mm_strategy())
        panel.set_trusted_range(old.get_trusted_range())
        panel.set_thickness(old.get_thickness())
        panel.set_material(old.get_material())
        panel.set_mu(old.get_mu())
        panel.set_gain(old.get_gain())
    experiment = Experiment(
        imageset=original.imageset,
        beam=models.get_beam(),
        detector=detector,
        goniometer=models.get_goniometer(),
        scan=original.scan,
        crystal=to_crystal(xds_file),
        identifier=original.identifier,
    )
    return ExperimentList([experiment])


def read_integrate_hkl(path: str, experiments, output: str) -> int:
    """INTEGRATE.HKL as a DIALS integrated table written to output; the number of reflections."""
    from types import SimpleNamespace

    from dials.array_family import flex
    from dials.command_line.import_xds import IntegrateHKLImporter

    tmp = output + ".unshifted"
    params = SimpleNamespace(output=SimpleNamespace(reflections=tmp))
    IntegrateHKLImporter(path, experiments)(params, None)
    table = flex.reflection_table.from_file(tmp)
    os.remove(tmp)
    table["xyzcal.px"] = _shift(table["xyzcal.px"], -1)
    table["xyzobs.px.value"] = _shift(table["xyzobs.px.value"], -1)
    table["imageset_id"] = flex.int(len(table), 0)
    _set_identifiers(table, experiments)
    table.centroid_px_to_mm(experiments)
    table["xyzcal.mm"] = _cal_mm(table["xyzcal.px"], experiments[0])
    table.map_centroids_to_reciprocal_space(experiments)
    table.as_file(output)
    return len(table)


def _cal_mm(cal, experiment):
    from dials.array_family import flex

    x, y, z = cal.parts()
    mm = experiment.detector[0].pixel_to_millimeter(flex.vec2_double(x, y))
    mx, my = mm.parts()
    phi = flex.double(experiment.scan.get_angle_from_array_index(v, deg=False) for v in z)
    return flex.vec3_double(mx, my, phi)


def read_xds_ascii(path: str) -> tuple[dict[str, str], dict[str, list[float]]]:
    """An XDS_ASCII-format file (XDS_ASCII.HKL, XSCALE.HKL): its header keywords and columns."""
    header: dict[str, str] = {}
    items: dict[int, str] = {}
    rows: list[list[float]] = []
    with open(path) as f:
        for line in f:
            if line.startswith("!"):
                if line.startswith("!ITEM_"):
                    name, number = line[6:].strip().split("=")
                    items[int(number) - 1] = name
                elif "=" in line and not line.startswith("! "):
                    key, _, value = line[1:].partition("=")
                    header.setdefault(key.strip(), value.strip())
                if line.startswith("!END_OF_DATA"):
                    break
                continue
            if line.strip():
                rows.append([float(v) for v in line.split()])
    columns = {name: [row[i] for row in rows] for i, name in items.items()}
    return header, columns


def read_xscale_hkl(path: str, experiments, output: str) -> int:
    """
    XSCALE's unmerged scaled intensities as a DIALS scaled table written to
    output (rejected reflections, with sigma < 0, left out); the number kept.
    """
    from dials.array_family import flex

    _header, columns = read_xds_ascii(path)
    keep = [i for i, s in enumerate(columns["SIGMA(IOBS)"]) if s > 0]

    def column(name):
        return flex.double([columns[name][i] for i in keep])

    table = flex.reflection_table()
    table["miller_index"] = flex.miller_index(
        [(int(columns["H"][i]), int(columns["K"][i]), int(columns["L"][i])) for i in keep]
    )
    intensity, sigma = column("IOBS"), column("SIGMA(IOBS)")
    for name in ("scale", "prf", "sum"):
        table[f"intensity.{name}.value"] = intensity
        table[f"intensity.{name}.variance"] = sigma * sigma
    n = len(table)
    table["inverse_scale_factor"] = flex.double(n, 1.0)
    table["inverse_scale_factor_variance"] = flex.double(n, 0.0)
    table["partiality"] = flex.double(n, 1.0)
    xyz = flex.vec3_double(column("XD"), column("YD"), column("ZD"))
    table["xyzobs.px.value"] = _shift(xyz, -1)
    table["xyzobs.px.variance"] = flex.vec3_double(n, (SPOT_VARIANCE, SPOT_VARIANCE, 0.25))
    table["xyzcal.px"] = _shift(xyz, -1)
    table["id"] = flex.int(n, 0)
    table["imageset_id"] = flex.int(n, 0)
    table["panel"] = flex.size_t(n, 0)
    table.set_flags(flex.bool(n, True), table.flags.integrated_prf)
    table.set_flags(flex.bool(n, True), table.flags.integrated_sum)
    table.set_flags(flex.bool(n, True), table.flags.scaled)
    _set_identifiers(table, experiments)
    table.centroid_px_to_mm(experiments)
    table["xyzcal.mm"] = _cal_mm(table["xyzcal.px"], experiments[0])
    table.map_centroids_to_reciprocal_space(experiments)
    table.compute_d(experiments)
    table.as_file(output)
    return n
