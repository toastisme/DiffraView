"""Beam centres of an experiment list (the Search Beam Position tab)."""

from __future__ import annotations

from dxtbx.serialize import load


def beam_centres(expt_file: str) -> list[dict]:
    """Where each beam meets its detector (one entry per beam and detector pair)."""
    experiments = load.experiment_list(expt_file, check_format=False)
    centres = []
    seen = set()
    for i, expt in enumerate(experiments):
        key = (id(expt.beam), id(expt.detector))
        if key in seen:
            continue
        seen.add(key)
        centre = {"experiment": i}
        try:
            panel, (x_mm, y_mm) = expt.detector.get_ray_intersection(expt.beam.get_s0())
        except RuntimeError:  # the beam misses the detector
            centres.append(centre)
            continue
        x, y = expt.detector[panel].millimeter_to_pixel((x_mm, y_mm))
        centre.update(panel=panel, x=x, y=y, xMm=x_mm, yMm=y_mm)
        centres.append(centre)
    return centres
