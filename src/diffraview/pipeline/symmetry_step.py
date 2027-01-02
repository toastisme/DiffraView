"""
Symmetry determination between integration and scaling, plus the post-scale
systematic-absences check -- what xia2's DIALS route does in its scaler's
prepare/finish phases (see xia2's Modules/Scaler/DialsScaler.py).

DIALS indexes, refines and integrates in P1. Without this step those P1
reflections went straight into `dials.scale`, so the merging statistics were
P1 statistics, and a per-image cohort's sweeps -- each indexed on its own --
were scaled together in whatever (possibly different) basis each one happened
to get.

- One experiment: `dials.symmetry` finds the Laue group and reindexes into it.
- Several experiments (a per-image cohort, or a folder imported as several
  sweeps): `dials.cosym` finds the Laue group *and* a consistent indexing
  across every sweep, which is item 2 of the xia2 comparison. It also drops
  sweeps whose cell cannot be mapped onto the others' (a wrong indexing
  solution), which a plain chain would have merged in.
- After scaling: `dials.symmetry laue_group=None` scores screw axes to pick the
  space group within the Laue group. In small-molecule mode it also runs
  DIALS's extended test (`systematic_absences.small_molecule=True`), which
  scores glide planes and can pick a centrosymmetric group (P 1 21/c 1 on the
  i19 Ni_dppe data, which the screw-axis test reports as P 1 21 1). That is
  xia2.multiplex's choice; single-sweep xia2 skips the check for small
  molecules and stays in the Laue group's lowest group, but a DiffraProc
  cohort scale is a multi-sweep scale like multiplex's.

Fixed-params on purpose (no `.rl.phil`): these are decisions, not tunables.
Training reaches `_run_symmetry` through `ScalerStep(determine_symmetry=True)`
(see `scaler_step._run_symmetry_then_scale`), with the Laue group fixed from
the defaults pass so it cannot change from one trial to the next.
"""

from __future__ import annotations

import json
import os
from concurrent.futures import Future, ProcessPoolExecutor
from dataclasses import dataclass
from typing import Any

from .dataset_discovery import dataset_output_dir
from .dials_utils import run_dials_command
from .scaler_step import _resolve_single_or_multi_paths
from .step import DataProcessingStep, StepResult


@dataclass
class SymmetryOutcome:
    """What the pipeline needs back from the symmetry step."""

    ok: bool
    expt: str = ""
    refl: str = ""
    program: str = ""
    laue_group: str = ""
    space_group: str = ""
    unit_cell: tuple[float, ...] | None = None
    likelihood: float | None = None
    confidence: float | None = None
    # Per output experiment, in order: the dataset name it came from.
    dataset_names: tuple[str, ...] = ()
    excluded: tuple[str, ...] = ()

    @classmethod
    def from_result(cls, result: StepResult) -> SymmetryOutcome:
        d = result.output_descriptors
        return cls(
            ok=bool(result.output_files),
            expt=result.output_files.get("symmetrized.expt", ""),
            refl=result.output_files.get("symmetrized.refl", ""),
            program=d.get("program", ""),
            laue_group=d.get("laue_group", ""),
            space_group=d.get("space_group", ""),
            unit_cell=tuple(d["unit_cell"]) if d.get("unit_cell") else None,
            likelihood=result.output_metrics.get("laue_group_likelihood"),
            confidence=result.output_metrics.get("laue_group_confidence"),
            dataset_names=tuple(d.get("dataset_names", ())),
            excluded=tuple(d.get("excluded", ())),
        )

    def summary_line(self) -> str:
        if not self.ok:
            return "[symmetry] failed; scaling in P1 as before"
        cell = ", ".join(f"{v:.3f}" for v in self.unit_cell) if self.unit_cell else "?"
        prob = f" (likelihood {self.likelihood:.2f}" if self.likelihood is not None else ""
        if prob and self.confidence is not None:
            prob += f", confidence {self.confidence:.2f}"
        prob += ")" if prob else ""
        line = f"[symmetry] {self.program}: Laue group {self.laue_group}{prob}; cell {cell}"
        if self.excluded:
            line += f"; excluded {len(self.excluded)}: {', '.join(self.excluded)}"
        return line


def _identifiers(expt_path: str) -> list[str]:
    from dxtbx.model.experiment_list import ExperimentListFactory

    experiments = ExperimentListFactory.from_json_file(expt_path, check_format=False)
    return [e.identifier for e in experiments]


def _best_subgroup(json_path: str) -> dict[str, Any]:
    """The highest-likelihood Patterson group from cosym's/symmetry's json."""
    try:
        with open(json_path) as f:
            scores = json.load(f).get("subgroup_scores") or []
        return max(scores, key=lambda s: s.get("likelihood", 0.0)) if scores else {}
    except (OSError, ValueError):
        return {}


def _crystal_symmetry(expt_path: str) -> tuple[str, str, tuple[float, ...], list[str]]:
    """(space group, Laue group, cell, identifiers) of an .expt's first crystal."""
    from dxtbx.model.experiment_list import ExperimentListFactory

    experiments = ExperimentListFactory.from_json_file(expt_path, check_format=False)
    sg = experiments[0].crystal.get_space_group()
    laue = sg.build_derived_patterson_group().info()
    cell = tuple(float(v) for v in experiments[0].crystal.get_unit_cell().parameters())
    return str(sg.info()), str(laue), cell, [e.identifier for e in experiments]


def _run_symmetry(
    expts: list[str],
    refls: list[str],
    names: list[str],
    work_dir: str,
    tag: str,
    laue_group: str | None = None,
    determine_single: bool = True,
    reference: str = "",
    args: tuple[str, ...] = (),
) -> StepResult:
    """
    Module-level so it pickles under spawn. names[i] is the dataset expts[i]
    came from; it is how cosym's surviving experiments map back to datasets.

    laue_group: use this Laue group (e.g. "P 1 2/m 1") instead of
        determining one. cosym is then given its acentric space group, so
        it still makes the sweeps' indexing consistent and still drops
        sweeps that do not fit, but no longer chooses the group.
    determine_single: whether to let dials.symmetry *choose* a Laue group
        from a single experiment. Training passes False: one narrow wedge
        is too little data to decide symmetry from, so a lone sweep with no
        known group stays in P1 (returned as a failed result).
    reference: a reference reflection file or model (xia2's
        reference_reflection_file) cosym makes every sweep's indexing
        consistent with; ignored by dials.symmetry (one sweep).
    args: the node's own params (name=value), after the fixed ones.
    """
    os.makedirs(work_dir, exist_ok=True)
    name_by_id: dict[str, str] = {}
    n_experiments = 0
    for expt, name in zip(expts, names):
        ids = _identifiers(expt)
        n_experiments += len(ids)
        for ident in ids:
            name_by_id[ident] = name

    program = "dials.cosym" if n_experiments > 1 else "dials.symmetry"
    if program == "dials.symmetry" and not laue_group and not determine_single:
        return StepResult(
            step="symmetry",
            log_text="single experiment and no known Laue group: not determining symmetry",
        )
    fixed: list[str] = []
    if laue_group:
        if program == "dials.cosym":
            from cctbx import sgtbx

            acentric = sgtbx.space_group_info(laue_group).group().build_derived_acentric_group()
            fixed = [f"space_group={acentric.info()}"]
        else:
            fixed = [f"laue_group={laue_group}", "systematic_absences.check=False"]
    if reference and program == "dials.cosym":
        fixed.append(f"reference={reference}")
    out_expt = os.path.join(work_dir, f"{tag}_symmetrized.expt")
    out_refl = os.path.join(work_dir, f"{tag}_symmetrized.refl")
    out_json = os.path.join(work_dir, f"{tag}_{program.split('.')[1]}.json")
    out_html = os.path.join(work_dir, f"{tag}_{program.split('.')[1]}.html")
    success, stdout, stderr = run_dials_command(
        [
            program,
            *expts,
            *refls,
            *fixed,
            *args,
            f"output.experiments={out_expt}",
            f"output.reflections={out_refl}",
            f"output.json={out_json}",
            f"output.html={out_html}",
        ],
        work_dir,
    )
    log = stdout + stderr
    if not success or not os.path.exists(out_expt):
        return StepResult(step="symmetry", log_text=log)

    space_group, laue_group, cell, kept_ids = _crystal_symmetry(out_expt)
    kept_names = [name_by_id.get(i, "") for i in kept_ids]
    excluded = sorted(set(names) - set(kept_names))
    best = _best_subgroup(out_json)
    metrics = {"n_excluded": float(len(excluded))}
    if "likelihood" in best:
        metrics["laue_group_likelihood"] = float(best["likelihood"])
    if "confidence" in best:
        metrics["laue_group_confidence"] = float(best["confidence"])
    return StepResult(
        step="symmetry",
        output_files={"symmetrized.expt": out_expt, "symmetrized.refl": out_refl},
        output_metrics=metrics,
        output_descriptors={
            "program": program,
            "space_group": space_group,
            "laue_group": laue_group,
            "unit_cell": list(cell),
            "dataset_names": kept_names,
            "excluded": excluded,
        },
        log_text=log,
    )


def _run_absences(
    scaled_expt: str,
    scaled_refl: str,
    work_dir: str,
    tag: str,
    small_molecule: bool = False,
    extra_args: tuple[str, ...] = (),
) -> StepResult:
    """
    dials.symmetry in absences-only mode on scaled data: keeps the Laue group,
    scores screw axes (and, with `small_molecule`, glide planes too -- see the
    module docstring), and writes the data in the chosen space group (and its
    standard setting, which can reindex). Writes new files; the dials.scale
    output is left untouched.
    """
    out_expt = os.path.join(work_dir, f"{tag}_scaled_spacegroup.expt")
    out_refl = os.path.join(work_dir, f"{tag}_scaled_spacegroup.refl")
    success, stdout, stderr = run_dials_command(
        [
            "dials.symmetry",
            scaled_expt,
            scaled_refl,
            "laue_group=None",
            *(["systematic_absences.small_molecule=True"] if small_molecule else []),
            f"output.experiments={out_expt}",
            f"output.reflections={out_refl}",
            f"output.html={os.path.join(work_dir, f'{tag}_absences.html')}",
            *extra_args,
        ],
        work_dir,
    )
    log = stdout + stderr
    if not success or not os.path.exists(out_expt):
        return StepResult(step="absences", log_text=log)
    space_group, _laue, _cell, _ids = _crystal_symmetry(out_expt)
    return StepResult(
        step="absences",
        output_files={"scaled.expt": out_expt, "scaled.refl": out_refl},
        output_descriptors={"space_group": space_group},
        log_text=log,
    )


class SymmetryStep(DataProcessingStep):
    """Laue group + consistent indexing (dials.symmetry / dials.cosym).

    A cohort step like ScalerStep: in per-image mode every sweep of a folder
    goes into one dials.cosym. No tunable params.
    """

    def __init__(
        self,
        work_dir: str,
        laue_group: str = "",
        reference: str = "",
        small_molecule: bool = False,
        args: tuple[str, ...] = (),
    ):
        """laue_group: fix the Laue group (the user's space group's, see
        processing_inputs.py) instead of determining it; reference: cosym's
        reference for consistent indexing; small_molecule: the absence check
        also tests glide planes (the pipeline's "Small Molecule" switch);
        args: the symmetry node's params (name=value)."""
        self._work_dir = os.path.abspath(work_dir)
        self._laue_group = laue_group
        self._reference = reference
        self._small_molecule = small_molecule
        self._args = tuple(args)

    @property
    def small_molecule(self) -> bool:
        return self._small_molecule

    @property
    def name(self) -> str:
        return "symmetry"

    @property
    def input_files(self) -> set[str]:
        return {"integrated.expt", "integrated.refl"}

    @property
    def output_files(self) -> set[str]:
        return {"symmetrized.expt", "symmetrized.refl"}

    @property
    def output_descriptors(self) -> set[str]:
        return {"program", "space_group", "laue_group", "unit_cell", "dataset_names", "excluded"}

    @property
    def is_cohort_step(self) -> bool:
        return True

    def default_params(self) -> Any:
        return None

    def submit_to_pool(
        self,
        pool: ProcessPoolExecutor,
        dataset: Any,
        params: Any = None,
        upstream: StepResult | None = None,
    ) -> Future[StepResult]:
        return self.submit_cohort_to_pool(
            pool, [dataset], params, [upstream], trial_tag=getattr(dataset, "name", "")
        )

    def submit_cohort_to_pool(
        self,
        pool: ProcessPoolExecutor,
        datasets: list[Any],
        params: Any = None,
        upstreams: list[StepResult | None] | None = None,
        trial_tag: str = "",
    ) -> Future[StepResult]:
        expts: list[str] = []
        refls: list[str] = []
        names: list[str] = []
        for i, ds in enumerate(datasets):
            up = upstreams[i] if upstreams is not None and i < len(upstreams) else None
            e_list, r_list = _resolve_single_or_multi_paths(ds, up)
            for e_p, r_p in zip(e_list, r_list):
                if e_p and r_p:
                    expts.append(e_p)
                    refls.append(r_p)
                    names.append(getattr(ds, "name", f"wedge_{i}"))
        if not expts:
            fut: Future[StepResult] = Future()
            fut.set_result(
                StepResult(step="symmetry", log_text="No integrated data to determine symmetry.")
            )
            return fut
        tag = trial_tag or "cohort"
        out_dir = dataset_output_dir(self._work_dir, datasets[0] if datasets else None)
        return pool.submit(
            _run_symmetry,
            expts,
            refls,
            names,
            out_dir,
            tag,
            laue_group=self._laue_group or None,
            reference=self._reference,
            args=self._args,
        )

    def submit_absences(
        self, pool: ProcessPoolExecutor, scaled: StepResult, out_dir: str, tag: str
    ) -> Future[StepResult]:
        return pool.submit(
            _run_absences,
            scaled.output_files["scaled.expt"],
            scaled.output_files["scaled.refl"],
            out_dir,
            tag,
            self._small_molecule,
        )
