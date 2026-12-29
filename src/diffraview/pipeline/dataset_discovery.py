"""
Turning an images directory into a list of datasets, and reading the scalar
facts off an imported.expt.

Deliberately **torch-free and training-free**. Both `pipeline_runner.py` and
the remote pipeline path are documented as having no ML dependency at all (a
pipeline-only remote host is explicitly allowed not to have torch installed),
so the per-image dataset discovery convention lives here where both pipeline
execution and `training_session.py` / `*_training.py` can import it directly.

The only heavyweight import is dxtbx, and that is lazy and confined to
`read_expt_scalars`.
"""

from __future__ import annotations

import glob
import os
from collections.abc import Sequence

# Extensions never treated as input images. A blocklist rather than a list of
# image formats, because dxtbx reads many formats and some (numbered frames,
# `.0001`) have no fixed extension. Three kinds:
# - DIALS *outputs*: a bare glob happily re-imports them when images_dir points
#   at a previous work_dir. See discover_image_files.
# - Files DiffraProc's own export, two_theta_refine and summary write
#   (reflection files, SHELX input, cells, CSVs), for the same reason.
# - Things that sit beside the images in a data folder: scripts, notes,
#   tables (the i19 rotations folder holds a .py and two .csv files), plots.
# `.gz`/`.bz2` stay in: compressed CBFs are images.
EXCLUDED_EXTENSIONS = {
    # DIALS outputs
    ".expt",
    ".refl",
    ".json",
    ".log",
    ".phil",
    ".html",
    ".pickle",
    ".pt",
    ".txt",
    ".mask",
    # reflection/structure files (dials.export, xia2, two_theta_refine)
    ".mtz",
    ".sca",
    ".hkl",
    ".ins",
    ".res",
    ".cif",
    ".mmcif",
    ".p4p",
    # scripts, notes, tables, documents, plots
    ".py",
    ".pyc",
    ".sh",
    ".ipynb",
    ".csv",
    ".tsv",
    ".md",
    ".rst",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
}

HDF5_EXTENSIONS = {".h5", ".hdf5"}


def _is_master(path: str) -> bool:
    """A NeXus `.nxs` file, or an Eiger `*_master.h5`."""
    lower = os.path.basename(path).lower()
    return lower.endswith(".nxs") or any(lower.endswith(f"_master{e}") for e in HDF5_EXTENSIONS)


def discover_image_files(images_dir: str) -> list[tuple[str, str]]:
    """One (dataset_name, path) per image file in `images_dir`.

    Each file is a small rotation sweep and is treated as its own dataset --
    imported individually, split individually, scored individually.

    The name carries an index prefix because every DIALS worker names its
    outputs `f"{dataset_name}_..."` (imported.expt, strong.refl, indexed.*), so
    two files with the same basename from different paths would silently
    overwrite each other's results. Characters outside `[A-Za-z0-9_.-]` are
    replaced for the same reason: these names become filename fragments, and
    (on the per-image pipeline path) directory names too.

    DIALS output extensions are excluded -- a bare glob happily re-imports
    `strong.refl` and `dials.find_spots.log` if the user points images_dir at a
    previous work_dir, which fails in a confusing place much later -- and so
    are other files that are plainly not images (scripts, tables, notes,
    reflection files; see EXCLUDED_EXTENSIONS), hidden files and `~` backups.
    Each would otherwise become a dataset whose import fails, counted in every
    "solved n/N" total.

    HDF5 data is imported through its master file only. When the directory
    holds any NeXus `.nxs` or Eiger `*_master.h5` file, every other `.h5`/
    `.hdf5` is taken to be what those masters link to externally (frames in
    `_000001.h5`/`_data_000001.h5`, metadata in `_meta.h5`) and skipped:
    importing one on its own either fails or re-imports frames a master
    already covers. A directory with no master files keeps its `.h5` files.

    This is still a *candidate* list -- some file may not be importable for
    other reasons, which nothing short of running dials.import can tell --
    so both callers drop a dataset whose import fails rather than treat it as
    fatal.
    """
    candidates = sorted(glob.glob(os.path.join(images_dir.rstrip("/"), "*")))
    candidates = [
        p
        for p in candidates
        if os.path.isfile(p)
        and not os.path.basename(p).startswith(".")
        and not p.endswith("~")
        and os.path.splitext(p)[1].lower() not in EXCLUDED_EXTENSIONS
    ]
    if any(_is_master(p) for p in candidates):
        candidates = [
            p
            for p in candidates
            if _is_master(p) or os.path.splitext(p)[1].lower() not in HDF5_EXTENSIONS
        ]
    out: list[tuple[str, str]] = []
    for path in candidates:
        out.append((f"{len(out):04d}_{_safe(os.path.basename(path))}", path))
    if not out:
        raise ValueError(f"No image files found in images directory: {images_dir}")
    return out


def _safe(text: str) -> str:
    return "".join(c if (c.isalnum() or c in "_.-") else "_" for c in text)


def normalize_image_dirs(images_dirs: str | Sequence[str]) -> list[str]:
    """Accept one directory or a list; drop blanks and duplicates, keep order.

    Every caller used to take a single `images_dir`; accepting both shapes
    here keeps an older call site (or an older remote_runner command line)
    working unchanged.
    """
    dirs = [images_dirs] if isinstance(images_dirs, str) else list(images_dirs)
    out: list[str] = []
    for d in dirs:
        d = d.strip().rstrip("/") if d else ""
        if d and d not in out:
            out.append(d)
    if not out:
        raise ValueError("No image directories given.")
    return out


def _dedupe(names: list[str]) -> list[str]:
    """Suffix `_2`, `_3`, ... onto repeats -- only reachable when sanitising
    makes two different paths identical (`a b` vs `a_b`)."""
    out: list[str] = []
    for base in names:
        name, k = base, 2
        while name in out:
            name, k = f"{base}_{k}", k + 1
        out.append(name)
    return out


def output_subdirs(images_dirs: str | Sequence[str]) -> list[str]:
    """One output subdirectory per input folder, mirroring the input layout.

    Training writes everything for an input folder under
    `<training output>/<subdir>/`, so a folder's files stay together (and are
    easy to scale together by hand) rather than thousands sharing one
    directory. The subdir is the folder's path *relative to the deepest
    directory all inputs share*:

        .../data/A/rotations, .../data/B/rotations  ->  A/rotations, B/rotations
        .../data/folder_a, .../data/folder_b         ->  folder_a, folder_b
        one folder .../data/rotations                ->  rotations

    Not just the folder's own name: inputs that share a name (every one called
    `rotations`) must not collide -- and must not be told apart by position
    either (`rotations_2`), because then reordering or adding an input
    re-points an existing output folder at different data, and the import /
    step-result reuse in it would hand back the wrong files. A path relative
    to the shared root is unique, readable and order-independent.

    An input that *is* the shared root (one folder nested in another) uses its
    own name. Each component is sanitised (it becomes a path); `_dedupe`
    covers the one way that can still collide.
    """
    dirs = normalize_image_dirs(images_dirs)
    if len(dirs) == 1:
        return [_safe(os.path.basename(dirs[0]))[:64] or "images"]
    absolute = [os.path.abspath(d) for d in dirs]
    root = os.path.commonpath(absolute)
    rels = []
    for d in absolute:
        rel = os.path.relpath(d, root)
        parts = [os.path.basename(root) or "images"] if rel == "." else rel.split(os.sep)
        rels.append("/".join(_safe(part)[:64] or "_" for part in parts))
    return _dedupe(rels)


def output_subdir_by_dataset(
    images_dirs: str | Sequence[str], discovered: Sequence[tuple[str, str, str | None]]
) -> dict[str, str]:
    """dataset name -> its input folder's `output_subdirs` entry, for the
    `(name, path, cohort)` triples `discover_image_dirs` returned."""
    dirs = normalize_image_dirs(images_dirs)
    by_folder = dict(zip(dirs, output_subdirs(dirs)))
    return {name: by_folder[os.path.dirname(path)] for name, path, _cohort in discovered}


def dataset_output_dir(work_dir: str, dataset: object) -> str:
    """Where a dataset's files go: `work_dir/<dataset.output_subdir>/`
    (created), or `work_dir` itself for a dataset without one -- which is
    every pipeline-run dataset, whose `work_dir` is already per dataset."""
    sub = getattr(dataset, "output_subdir", None)
    path = os.path.join(work_dir, sub) if sub else work_dir
    os.makedirs(path, exist_ok=True)
    return path


def dataset_path(work_dir: str, dataset: object, filename: str) -> str:
    """`filename` inside `dataset_output_dir(work_dir, dataset)`."""
    return os.path.join(dataset_output_dir(work_dir, dataset), filename)


def cohort_labels(images_dirs: str | Sequence[str]) -> list[str | None]:
    """One cohort label per directory, or `[None]` for a single directory.

    A folder's images are assumed related -- the same crystal or crystal
    form, so they can be scaled together -- and each folder is one cohort for
    a cohort step (`ScalerStep`). The label is the folder's output
    subdirectory (`output_subdirs`) with "/" flattened to "_", so a cohort,
    its output folder and its `cohort_<label>_...` files read the same. A
    single directory gets
    `None` rather than a label so its cohort filenames and baseline cache are
    exactly what they were before multiple directories existed.
    """
    dirs = normalize_image_dirs(images_dirs)
    if len(dirs) == 1:
        return [None]
    # The output subdir, flattened: a label lands in filenames
    # (`cohort_<label>_scaled.expt`), so it can't contain "/".
    return _dedupe([sub.replace("/", "_") for sub in output_subdirs(dirs)])


def discover_image_dirs(
    images_dirs: str | Sequence[str],
) -> list[tuple[str, str, str | None]]:
    """`discover_image_files` over several directories: (name, path, cohort).

    The index prefix runs on across directories rather than restarting, so
    dataset names stay unique when two folders hold same-named files (every
    output file is named after its dataset). For a single directory this is
    exactly `discover_image_files` plus a `None` cohort. An empty directory
    is an error naming that directory, not a silently smaller dataset.
    """
    dirs = normalize_image_dirs(images_dirs)
    labels = cohort_labels(dirs)
    out: list[tuple[str, str, str | None]] = []
    for d, label in zip(dirs, labels):
        for _name, path in discover_image_files(d):
            out.append((f"{len(out):04d}_{_safe(os.path.basename(path))}", path, label))
    return out


def read_expt_scalars(imported_expt: str) -> tuple[int, float, float]:
    """Per-dataset n_images / oscillation / wavelength, off the imported.expt.

    JSON only (`check_format=False`), so no image data is touched. These three
    feed SpotFinderStep.build_observation; they used to be a directory-wide
    `len(image_paths)` and two hardcoded 0.0s, which across N genuinely
    different sweeps is a real loss of signal rather than a constant the model
    learns to ignore.
    """
    from dxtbx.model.experiment_list import ExperimentListFactory

    try:
        experiments = ExperimentListFactory.from_json_file(imported_expt, check_format=False)
        experiment = experiments[0]
        n_images = len(experiment.imageset)
        scan = experiment.scan
        oscillation = float(scan.get_oscillation()[1]) if scan is not None else 0.0
        wavelength = float(experiment.beam.get_wavelength()) if experiment.beam else 0.0
        return n_images, oscillation, wavelength
    except Exception as exc:  # noqa: BLE001 - a readable expt is not guaranteed
        print(f"[discover] could not read scalars from {imported_expt}: {exc}")
        return 1, 0.0, 0.0
