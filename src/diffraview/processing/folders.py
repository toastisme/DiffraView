"""Processing folders: each import and each pipeline run gets its own."""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import datetime


def new_processing_dir(
    root: str,
    exists: Callable[[str], bool] = os.path.isdir,
    join: Callable[..., str] = os.path.join,
) -> str:
    """root/dv_<date>_<time>, numbered if taken in the same second (not made)."""
    name = f"dv_{datetime.now().astimezone().strftime('%Y-%m-%d_%H-%M-%S')}"
    path, count = join(root, name), 1
    while exists(path):
        count += 1
        path = join(root, f"{name}_{count}")
    return path


def default_root(images: list[str], is_file: Callable[[str], bool] = os.path.isfile) -> str:
    """Where processing goes when no folder is chosen: beside the first images."""
    first = images[0].rstrip("/\\")
    return os.path.dirname(first) if is_file(first) else first


def image_files(folder: str) -> list[str]:
    """The image files in folder (not its subfolders), sorted."""
    from dxtbx.format.Registry import get_format_class_for_file

    images = []
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if name.startswith(".") or not os.path.isfile(path):
            continue
        format_class = get_format_class_for_file(path)
        # XDS.INP is read by dxtbx but isn't an image
        if format_class is not None and "XDS" not in format_class.__name__:
            images.append(path)
    return images
