"""
Radiation damage from the spots found on each image of a rotation scan
(README "Custom scripts"). Damage lowers the intensity of high-resolution
reflections first, so the number of spots beyond the scan's median
resolution, smoothed over a few images, is followed relative to the start
of the scan. Where it falls below `threshold`, the rest of the scan is
suggested for exclusion from scaling (dials.scale exclude_images), unless
that would leave less than `min_kept` of it.
"""

NAME = "radiation_damage"
LABEL = "Radiation Damage"
DESCRIPTION = "Spot statistics per image; excludes images after the decay from scaling."
INPUTS = {"experiments": "imported experiments", "reflections": "strong reflections"}
PARAMS = {
    "measure": {
        "type": "choice",
        "default": "high_resolution_spots",
        "choices": ["high_resolution_spots", "spots", "intensity"],
        "help": "What is followed through the scan",
    },
    "window": {"type": "int", "default": 0, "help": "Images to smooth over (0: 10% of the scan)"},
    "threshold": {
        "type": "float",
        "default": 0.7,
        "help": "Images after the measure falls below this fraction of its start are excluded",
    },
    "min_kept": {
        "type": "float",
        "default": 0.5,
        "help": "Fraction of the scan that must be kept to suggest an exclusion",
    },
}
METRICS = ["decay", "cutoff_image", "images_excluded"]
ADJUSTS = {"scale": ["exclude_images"]}


def analyse(values, window, threshold, min_kept):
    """
    values: the measure per image of a scan. Returns (relative smoothed
    values, decay at the end, index of the first image to exclude or None).
    """
    import numpy as np

    values = np.asarray(values, dtype=float)
    n = len(values)
    window = max(1, min(n, window or max(3, round(0.1 * n))))
    smoothed = np.convolve(values, np.ones(window) / window, mode="same")
    # Edges average over fewer images
    counts = np.convolve(np.ones(n), np.ones(window), mode="same")
    smoothed = smoothed * window / counts
    start = smoothed[:window].mean()
    if start <= 0:
        return np.zeros(n), 0.0, None
    relative = smoothed / start
    below = np.flatnonzero(relative < threshold)
    cutoff = int(below[0]) if len(below) else None
    if cutoff is not None and cutoff < min_kept * n:
        cutoff = None
    return relative, float(1 - relative[-window:].mean()), cutoff


def run(inputs, params, work_dir):
    import numpy as np
    from dials.array_family import flex
    from dxtbx.model.experiment_list import ExperimentListFactory

    experiments = ExperimentListFactory.from_json_file(inputs["experiments"], check_format=False)
    reflections = flex.reflection_table.from_file(inputs["reflections"])
    reflections.centroid_px_to_mm(experiments)
    reflections.map_centroids_to_reciprocal_space(experiments)
    d_star = reflections["rlp"].norms().as_numpy_array()

    metrics, series, excludes, lines = {}, {}, [], []
    for index, experiment in enumerate(experiments):
        if experiment.scan is None or experiment.scan.is_still():
            continue
        first, last = experiment.scan.get_image_range()
        n_images = last - first + 1
        selection = (reflections["id"] == index).as_numpy_array()
        frames = reflections["xyzobs.px.value"].parts()[2].as_numpy_array()[selection]
        images = np.clip(np.floor(frames).astype(int), 0, n_images - 1)
        high = d_star[selection] > np.median(d_star[selection]) if selection.any() else np.zeros(0)
        intensity = reflections["intensity.sum.value"].as_numpy_array()[selection]
        per_image = {
            "spots": np.bincount(images, minlength=n_images),
            "high_resolution_spots": np.bincount(images, weights=high, minlength=n_images),
            "intensity": np.bincount(images, weights=intensity, minlength=n_images),
        }
        relative, decay, cutoff = analyse(
            per_image[params["measure"]], params["window"], params["threshold"], params["min_kept"]
        )
        numbers = list(range(first, last + 1))
        label = f"experiment {index}" if len(experiments) > 1 else ""
        series[f"relative {params['measure']} {label}".strip()] = {
            "x": numbers,
            "y": [round(float(v), 4) for v in relative],
            "x_label": "image",
            "y_label": f"{params['measure']} / start",
        }
        series[f"spots {label}".strip()] = {
            "x": numbers,
            "y": [int(v) for v in per_image["spots"]],
            "x_label": "image",
            "y_label": "spots",
        }
        if index == 0:
            metrics["decay"] = round(decay, 4)
        if cutoff is not None:
            excludes.append(f"{index}:{first + cutoff}:{last}")
            metrics["cutoff_image"] = first + cutoff
            metrics["images_excluded"] = metrics.get("images_excluded", 0) + n_images - cutoff
        lines.append(
            f"experiment {index}: {params['measure']} "
            f"{'fell' if decay >= 0 else 'rose'} by {abs(100 * decay):.0f}% over "
            f"images {first}-{last}"
            + (f"; images {first + cutoff}-{last} excluded" if cutoff is not None else "")
        )
        print(lines[-1])
    result = {"metrics": metrics, "series": series, "summary": "; ".join(lines)}
    if excludes:
        result["params"] = {"scale": {"exclude_images": excludes}}
    return result
