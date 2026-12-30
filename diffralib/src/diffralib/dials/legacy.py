"""Runs of a folder with no record, found from DIALS' default file names."""

from __future__ import annotations

from os.path import isfile, join

from ..record import Artefact, Record, Run
from ..kinds import Stage, StepKind, experiments, reflections
from . import pipelines as p
from .specs import DIALS

_CANDIDATES = [
    (p.IMPORT, StepKind.IMPORT, ("imported.expt", Stage.IMPORTED), None),
    (p.FIND_SPOTS, StepKind.FIND_SPOTS, ("imported.expt", Stage.IMPORTED), ("strong.refl", Stage.STRONG)),
    (p.INDEX, StepKind.INDEX, ("indexed.expt", Stage.INDEXED), ("indexed.refl", Stage.INDEXED)),
    (p.REFINE, StepKind.REFINE, ("refined.expt", Stage.REFINED), ("refined.refl", Stage.REFINED)),
    (p.INTEGRATE, StepKind.INTEGRATE, ("integrated.expt", Stage.INTEGRATED), ("integrated.refl", Stage.INTEGRATED)),
    (p.EXPORT, StepKind.EXPORT, ("integrated.expt", Stage.INTEGRATED), ("integrated.refl", Stage.INTEGRATED)),
]


def recover(folder: str) -> Record | None:
    """
    Steps in workflow order whose files exist, stopping at the first gap.
    Reindexed files stand in for indexed ones. None if nothing was imported.
    """

    def exists(name: str) -> bool:
        return isfile(join(folder, name))

    record = Record()
    for node_id, kind, expt, refl in _CANDIDATES:
        if node_id == p.INDEX and exists("reindexed.expt") and exists("reindexed.refl"):
            expt = ("reindexed.expt", expt[1])
            refl = ("reindexed.refl", refl[1])
        if not exists(expt[0]) or (refl is not None and not exists(refl[0])):
            break
        artefacts = {"experiments": Artefact(experiments(expt[1]), expt[0])}
        if refl is not None:
            artefacts["reflections"] = Artefact(reflections(refl[1]), refl[0])
        record.set_run(Run(node_id, kind, DIALS, artefacts=artefacts))
    return record if record.runs else None
