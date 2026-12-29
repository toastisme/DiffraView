"""
Export of scaled data -- xia2's final outputs (Modules/Scaler/DialsScaler.py,
`_scale_finish_chunk_*`, and CommonScaler's `_scale_finish`), run by the
"DIALS Export" node after scaling.

Defaults, as xia2 writes them for a single-wavelength run, into `DataFiles/`
beside the scaled data:

- `<project>_<crystal>_scaled_unmerged.mtz` -- `dials.export intensity=scale
  partiality_threshold=0.4 combine_partials=True`, and the same as a
  `.sca` (scalepack "no merge original index").
- `<project>_<crystal>_free.mtz` -- merged, French-Wilson truncated, with
  5% R-free flags; plus `<project>_<crystal>_scaled.sca` (merged, I+/I-).
- `<project>_<crystal>_scaled_unmerged.mmcif.bz2` -- `dials.export
  format=mmcif pdb_version=v5`.
- `<sweep>_integrated.mtz` for every sweep (`intensity=profile+sum`).

With `small_molecule = True` (xia2's `small_molecule=true`): no truncation or
R-free flags, so the merged file is `<project>_<crystal>_scaled.mtz`, and
SHELX `shelxt.hkl`/`shelxt.ins` are written too.

Deliberate differences from xia2:
- xia2 merges with `dials.merge truncate=False`, then truncates with CCP4's
  ctruncate and adds R-free flags with CCP4's freerflag. Here one
  `dials.merge truncate=True r_free_flags.generate=True` does both, so the
  pipeline does not need CCP4.
- The integrated MTZ files are of DiffraProc's integrated data, which is in
  P1 (symmetry is determined after integration), where xia2 integrates in the
  chosen lattice.
- SHELX files come from `dials.export format=shelx` (as xia2's own
  `ExportShelx`), not xia2's hand-written `.ins` generator.

Every format is a switch in this step's PHIL scope (see `EXPORT_PHIL`), set
from a node's "Load Params" `.phil` file. Torch-free; the worker is
module-level so it pickles under spawn.
"""

from __future__ import annotations

import os
from concurrent.futures import Future, ProcessPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from .dials_utils import merge_phil_text, run_dials_command
from .step import DataProcessingStep, StepResult

EXPORT_PHIL = """
small_molecule = False
  .type = bool
  .help = "xia2's small-molecule mode: no truncation or R-free flags in the"
          "merged MTZ, and SHELX .hkl/.ins are written."
project_name = AUTOMATIC
  .type = str
crystal_name = DEFAULT
  .type = str
dataset_name = NATIVE
  .type = str
partiality_threshold = 0.4
  .type = float
unmerged_mtz = True
  .type = bool
merged_mtz = True
  .type = bool
sca = True
  .type = bool
  .help = "Scalepack .sca files, from the unmerged and the merged MTZ."
mmcif = True
  .type = bool
mmcif_compress = *bz2 gz xz none
  .type = choice
pdb_version = *v5 v5_next
  .type = choice
free_r_fraction = 0.05
  .type = float
integrated_mtz = True
  .type = bool
  .help = "One <sweep>_integrated.mtz per sweep (profile+sum intensities)."
shelx = None
  .type = bool
  .help = "SHELX .hkl/.ins. None follows small_molecule."
shelx_composition = CH
  .type = str
output_dir = DataFiles
  .type = str
  .help = "Where the exported files go, relative to the scaled data's folder."
"""


def export_phil_scope() -> Any:
    from libtbx.phil import parse

    return parse(EXPORT_PHIL)


@dataclass
class ExportOptions:
    """The PHIL params as plain data, so they pickle to the worker."""

    small_molecule: bool = False
    project_name: str = "AUTOMATIC"
    crystal_name: str = "DEFAULT"
    dataset_name: str = "NATIVE"
    partiality_threshold: float = 0.4
    unmerged_mtz: bool = True
    merged_mtz: bool = True
    sca: bool = True
    mmcif: bool = True
    mmcif_compress: str = "bz2"
    pdb_version: str = "v5"
    free_r_fraction: float = 0.05
    integrated_mtz: bool = True
    shelx: bool | None = None
    shelx_composition: str = "CH"
    output_dir: str = "DataFiles"

    @classmethod
    def from_params(cls, params: Any) -> ExportOptions:
        if params is None:
            return cls()
        if isinstance(params, ExportOptions):
            return params
        return cls(**{f: getattr(params, f) for f in cls.__dataclass_fields__})

    @property
    def write_shelx(self) -> bool:
        return self.small_molecule if self.shelx is None else bool(self.shelx)

    @property
    def prefix(self) -> str:
        return f"{self.project_name}_{self.crystal_name}"


@dataclass
class ExportDataset:
    """What one export covers: one scaled.expt/refl (a dataset's, or a
    per-image cohort's) and the integrated data of each sweep in it."""

    name: str
    scaled_expt: str = ""
    scaled_refl: str = ""
    # (sweep name, integrated.expt, integrated.refl), for <sweep>_integrated.mtz.
    integrated: list[tuple[str, str, str]] = field(default_factory=list)


def _write_unmerged_sca(mtz_path: str, sca_path: str) -> None:
    """xia2's convert_unmerged_mtz_to_sca."""
    from iotbx import mtz
    from iotbx.scalepack import no_merge_original_index

    for ma in mtz.object(mtz_path).as_miller_arrays(merge_equivalents=False, anomalous=False):
        if ma.info().labels == ["I", "SIGI"]:
            no_merge_original_index.writer(ma, file_name=sca_path)
            return
    raise KeyError(f"no I/SIGI columns in {mtz_path}")


def _write_merged_sca(mtz_path: str, sca_path: str) -> None:
    """xia2's convert_merged_mtz_to_sca: I(+)/I(-) (dials.merge is anomalous)."""
    from iotbx import mtz
    from iotbx.scalepack.merge import write as merge_scalepack_write

    for ma in mtz.object(mtz_path).as_miller_arrays(merge_equivalents=False, anomalous=True):
        if ma.info().labels == ["I(+)", "SIGI(+)", "I(-)", "SIGI(-)"]:
            merge_scalepack_write(miller_array=ma, file_name=sca_path)
            return
    raise KeyError(f"no I(+)/SIGI(+)/I(-)/SIGI(-) columns in {mtz_path}")


def _run_export(
    scaled_expt: str,
    scaled_refl: str,
    integrated: list[tuple[str, str, str]],
    work_dir: str,
    opts: ExportOptions,
) -> StepResult:
    """Every export `opts` asks for. One failure does not stop the others;
    the result's files are the ones written, and `export_failed` counts the
    ones that were not."""
    out_dir = os.path.join(work_dir, opts.output_dir)
    os.makedirs(out_dir, exist_ok=True)
    files: dict[str, str] = {}
    log: list[str] = []
    failures: list[str] = []
    data = [f"experiments={scaled_expt}", f"reflections={scaled_refl}"]
    # dials.export keeps these under mtz.* but applies them to mmCIF too.
    partials = [f"partiality_threshold={opts.partiality_threshold}", "combine_partials=True"]

    def run(what: str, args: list[str], expect: str | None) -> bool:
        ok, stdout, stderr = run_dials_command(args, work_dir)
        ok = ok and (expect is None or os.path.exists(expect))
        log.append(f"===== {what}: {'ok' if ok else 'FAILED'}\n$ {' '.join(args)}")
        if not ok:
            log.append((stdout + stderr).strip()[-3000:])
            failures.append(what)
        return ok

    def convert(what: str, fn: Any, src: str, dst: str, label: str) -> None:
        try:
            fn(src, dst)
            files[label] = dst
            log.append(f"===== {what}: ok -> {dst}")
        except Exception as exc:  # noqa: BLE001 - a conversion failure is one failed export
            log.append(f"===== {what}: FAILED ({exc})")
            failures.append(what)

    if opts.unmerged_mtz or opts.sca:
        path = os.path.join(out_dir, f"{opts.prefix}_scaled_unmerged.mtz")
        args = [
            "dials.export",
            *data,
            "format=mtz",
            "intensity=scale",
            *[f"mtz.{p}" for p in partials],
            f"mtz.hklout={path}",
            f"mtz.crystal_name={opts.crystal_name}",
            f"mtz.project_name={opts.project_name}",
            "output.log=dials.export.unmerged_mtz.log",
        ]
        if run("unmerged MTZ", args, path):
            files["scaled_unmerged.mtz"] = path
            if opts.sca:
                sca = os.path.join(out_dir, f"{opts.prefix}_scaled_unmerged.sca")
                convert("unmerged .sca", _write_unmerged_sca, path, sca, "scaled_unmerged.sca")

    if opts.merged_mtz or opts.sca:
        mx = not opts.small_molecule
        path = os.path.join(out_dir, f"{opts.prefix}_{'free' if mx else 'scaled'}.mtz")
        args = [
            "dials.merge",
            scaled_expt,
            scaled_refl,
            f"truncate={mx}",
            f"r_free_flags.generate={mx}",
            f"r_free_flags.fraction={opts.free_r_fraction}",
            f"partiality_threshold={opts.partiality_threshold}",
            f"output.mtz={path}",
            f"output.project_name={opts.project_name}",
            f"output.crystal_names={opts.crystal_name}",
            f"output.dataset_names={opts.dataset_name}",
            "output.html=dials.merge.html",
        ]
        if run("merged MTZ" + (" (truncated, R-free flags)" if mx else ""), args, path):
            files["merged.mtz"] = path
            if opts.sca:
                sca = os.path.join(out_dir, f"{opts.prefix}_scaled.sca")
                convert("merged .sca", _write_merged_sca, path, sca, "scaled.sca")

    if opts.mmcif:
        stem = os.path.join(out_dir, f"{opts.prefix}_scaled_unmerged.mmcif")
        compress = (
            [] if opts.mmcif_compress == "none" else [f"mmcif.compress={opts.mmcif_compress}"]
        )
        expect = stem if not compress else f"{stem}.{opts.mmcif_compress}"
        args = [
            "dials.export",
            *data,
            "format=mmcif",
            "intensity=scale",
            *[f"mtz.{p}" for p in partials],
            f"mmcif.hklout={stem}",
            *compress,
            f"mmcif.pdb_version={opts.pdb_version}",
            "output.log=dials.export.mmcif.log",
        ]
        if run("mmCIF", args, expect):
            files["scaled_unmerged.mmcif"] = expect

    if opts.write_shelx:
        hkl = os.path.join(out_dir, "shelxt.hkl")
        ins = os.path.join(out_dir, "shelxt.ins")
        args = [
            "dials.export",
            *data,
            "format=shelx",
            "intensity=scale",
            f"shelx.hklout={hkl}",
            f"shelx.ins={ins}",
            f"small_molecule.composition={opts.shelx_composition}",
            "output.log=dials.export.shelx.log",
        ]
        if run("SHELX", args, hkl):
            files["shelxt.hkl"] = hkl
            if os.path.exists(ins):
                files["shelxt.ins"] = ins

    integrated_mtz: list[str] = []
    if opts.integrated_mtz:
        for sweep, expt, refl in integrated:
            path = os.path.join(out_dir, f"{sweep}_integrated.mtz")
            args = [
                "dials.export",
                f"experiments={expt}",
                f"reflections={refl}",
                "format=mtz",
                "intensity=profile+sum",
                f"mtz.hklout={path}",
                f"mtz.crystal_name={opts.crystal_name}",
                f"mtz.project_name={opts.project_name}",
                "output.log=dials.export.integrated.log",
            ]
            if run(f"integrated MTZ ({sweep})", args, path):
                integrated_mtz.append(path)

    head = f"[export] wrote {len(files) + len(integrated_mtz)} file(s) to {out_dir}"
    if failures:
        head += f"; failed: {', '.join(failures)}"
    with open(os.path.join(work_dir, "dials.export.log"), "w") as f:
        f.write(head + "\n\n" + "\n".join(log) + "\n")
    return StepResult(
        step="exporter",
        output_files=files,
        output_metrics={"export_failed": float(len(failures))},
        output_descriptors={"integrated_mtz": integrated_mtz, "export_dir": out_dir},
        log_text=head + "\n\n" + "\n".join(log),
    )


class ExporterStep(DataProcessingStep):
    """The "DIALS Export" node: MTZ/.sca/mmCIF(/SHELX) files from the scaled
    data, xia2's defaults (see the module docstring). No tunable params, so
    never optimised; `parse_params` takes a one-off `.phil` over EXPORT_PHIL.

    small_molecule: the pipeline's "Small Molecule" switch. It sets the
    default of the PHIL `small_molecule`; a node `.phil` that sets it wins."""

    def __init__(self, work_dir: str, small_molecule: bool = False):
        self._work_dir = os.path.abspath(work_dir)
        self._small_molecule = small_molecule

    @property
    def name(self) -> str:
        return "exporter"

    @property
    def input_files(self) -> set[str]:
        return {"scaled.expt", "scaled.refl"}

    @property
    def output_files(self) -> set[str]:
        return {
            "scaled_unmerged.mtz",
            "scaled_unmerged.sca",
            "merged.mtz",
            "scaled.sca",
            "scaled_unmerged.mmcif",
        }

    @property
    def output_metrics(self) -> set[str]:
        return {"export_failed"}

    @property
    def output_descriptors(self) -> set[str]:
        return {"integrated_mtz", "export_dir"}

    def default_params(self) -> Any:
        return ExportOptions(small_molecule=self._small_molecule)

    def parse_params(self, phil_text: str) -> Any:
        base = f"small_molecule = {self._small_molecule}\n"
        return ExportOptions.from_params(merge_phil_text(export_phil_scope(), base + phil_text))

    def submit_to_pool(
        self,
        pool: ProcessPoolExecutor,
        dataset: ExportDataset,
        params: Any = None,
        upstream: StepResult | None = None,
    ) -> Future[StepResult]:
        expt = dataset.scaled_expt
        refl = dataset.scaled_refl
        if upstream is not None:
            expt = upstream.output_files.get("scaled.expt", expt)
            refl = upstream.output_files.get("scaled.refl", refl)
        if not expt or not refl:
            fut: Future[StepResult] = Future()
            fut.set_result(StepResult(step="exporter", log_text="No scaled data to export."))
            return fut
        work_dir = os.path.dirname(os.path.abspath(expt)) or self._work_dir
        return pool.submit(
            _run_export,
            expt,
            refl,
            list(dataset.integrated),
            work_dir,
            ExportOptions.from_params(params if params is not None else self.default_params()),
        )
