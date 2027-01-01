# DiffraLib

The step, pipeline and run record structures shared by
[DiffraView](..) (interactive processing and the pipeline engine) and
DiffraProc (parameter optimisation, which also uses DiffraView's engine).
It lives in the DiffraView repository as its own package, so it keeps no
dependencies and can be installed and tested on its own. A folder processed by either can be opened, edited and re-run
in the other.

Pure Python with no dependencies (no DIALS, numpy or torch), so both apps and
their tests can import it anywhere; only checking DIALS parameters
(`dials/params.py`) imports DIALS, when first used. Running steps stays in
each app: DiffraView runs one step at a time with streamed logs and cancel,
DiffraProc runs many datasets in process pools with optimisers attached.

```
pip install -e diffralib           # from the diffraview checkout, into the DIALS environment
cd diffralib && python -m pytest
```

`recipe/` builds the noarch conda package (`conda build recipe -c conda-forge`).

## Data: DIALS types, any program

Steps exchange DIALS `.expt`/`.refl` files, so steps from different programs
can follow each other. Data are typed by what they are, not by file name:

```python
ArtefactType(DataKind.REFLECTIONS, Stage.INDEXED)   # "indexed reflections"
```

`DataKind`: images, experiments, reflections, solutions (candidate lattices or
space groups), hkl (MTZ/.sca/mmCIF/.hkl written for other programs), mask,
report. `Stage`: imported, strong, indexed, refined, integrated, symmetrised,
scaled, merged.

A backend for another program (XDS, Mantid, an ML model) converts its outputs
to these types. Its native files can be kept next to them
(`Artefact.native`, e.g. `{"xds": "xds/SPOT.XDS"}`), so two steps of that
program in a row can skip converting back and forth.

## Steps

`StepKind` is what a step does (`find_spots`, `index`, ..., plus the steps
xia2 runs around them such as `detect_blanks` and `estimate_resolution`).
The implementation is the program that does it: `"dials"`, `"xds"`,
`"mantid"` or `"ml:<model>"`.

A `StepSpec` (`spec.py`) says what one implementation of one kind reads and
writes for which experiment types:

- `inputs`: named slots, each accepting one or more artefact types (DIALS
  integration reads refined or indexed data), some optional (a mask)
- `outputs`: named slots of one type; `passthrough` marks an input passed on
  unchanged (spot finding passes on its experiments)
- `cardinality`: `per_dataset`, or `cohort` for steps that process many
  datasets together (scaling in DiffraProc)
- `program`, `metrics`, `descriptors` and `label`, for display and records

`registry.default_registry()` holds the DIALS specs (`dials/specs.py`).
Backends register theirs with `default_registry().register(spec)`. Two specs
for the same kind and implementation must cover different experiment types
(DIALS integration is `dials.integrate` for rotation and stills,
`dials.tof_integrate` for TOF and Laue).
TOF and Laue data also have `cosym` (`dials.cosym`, `symmetrized` outputs),
`lambda_norm` (`dials.lambda_norm`, wavelength normalisation) and `scale`
(`dials.scale`, several runs only).

## Pipelines

A `Pipeline` (`pipeline.py`) is a graph of `Node`s (id, kind, implementation,
params, label, app-specific `ui` such as canvas position) joined by `Edge`s
from an output slot to an input slot. Implementations can be mixed freely: an
edge is valid when the source's output type is one the target slot accepts,
whichever programs run the two nodes.
A pipeline's own `ui` holds a graph editor's state for the whole graph (node
groups); saved graphs are pipeline JSON. `links()` gives each connected pair
of nodes once, as a graph view draws them.

- Several edges into one slot are alternatives, the first being the default
  (DiffraView's scale reads integrate's files, or apply_symmetry's when asked).
- `problems(registry, experiment_type)` lists, as sentences, why a pipeline
  can't run: unknown or unsupported implementations, type mismatches, inputs
  with no source, cycles. `check()` raises with them.
- `catalogue.node_types(registry, experiment_type, kinds)`: the node types
  an editor offers, one per spec that can run for the experiment type
  (DIALS first within a kind), labelled by the spec's `label`;
  `IMPLEMENTATION_LABELS` names the programs.
- `order()`, `upstream(node)` and `downstream(node)` (the results a re-run
  invalidates).
- `Pipeline.chain(nodes, registry, experiment_type)` connects each node's
  inputs to the latest earlier node with a matching output, as DiffraProc's
  linear chains do.
- `params` are flat `{PHIL path: value}` strings (DiffraView's step args).
  `params.py` converts PHIL text (DiffraProc's per-node `.phil` files) to and
  from them without libtbx; checking values against a program's PHIL is the
  backend's job.
- `inputs` are pipeline-wide settings (known space group and cell, resolution
  limits, ...).

`dials/pipelines.py` has DiffraView's workflow per experiment type, with
DiffraView's step ids as node ids; `default_pipeline(type, {"find_spots":
"xds"})` swaps in another implementation, and `add_default_node(pipeline,
"reindex")` adds one of its nodes to another app's pipeline, connected as in
the workflow. TOF and Laue workflows run `cosym`, `lambda_norm`, `scale` and
`export_scaled` after integration in place of `symmetry`, `apply_symmetry` and
`export` (`_NOT_STEP_BY_STEP`); their `export_scaled` also reads the earlier
steps' files, as one run can't be scaled. DiffraView's input and reset tables
(`STEP_INPUT_FROM`, `STEP_INPUT_OPTIONS`, `SUCCEEDING_STEPS`) follow from its
edges (`tests/test_pipeline.py` checks this).

## Scripts

An app can ship analysis scripts in a folder of its own (DiffraView:
`custom_scripts/`, added to by pull request, not by users). `scripts.py`
reads and runs them; a script is a node of kind `analysis` with
implementation `script:<NAME>`.

A script is a Python file with these module-level literals, read from its
source without running it (`read_declaration`), and a `run` function:

```python
NAME = "radiation_damage"         # [a-z][a-z0-9_]*
LABEL = "Radiation Damage"
DESCRIPTION = "..."
INPUTS = {"experiments": "imported experiments", "reflections": "strong reflections"}
PARAMS = {"threshold": {"type": "float", "default": 0.7, "help": "..."}}
METRICS = ["decay", "cutoff_image"]
ADJUSTS = {"scale": ["exclude_images"]}   # step kind -> params it may set

def run(inputs, params, work_dir):
    return {"metrics": {...}, "series": {name: {"x", "y", "x_label", "y_label"}},
            "params": {"scale": {"exclude_images": ["0:7:25"]}}, "summary": "..."}
```

- `INPUTS` maps input slots to artefact types (as `ArtefactType` values);
  `register` adds a `StepSpec` with them, so `auto_connect` finds the files.
  `adjusts` on the spec is `ADJUSTS`.
- `PARAMS` types are `float`, `int`, `bool` and `choice` (with `choices`).
  `check_params` fills in defaults and types the values.
- `run_script` runs the script in its own process
  (`python -m diffralib.script_runner`, the app's Python, cwd `work_dir`,
  output to the log) and checks its result: metrics are numbers, series are
  equal-length number lists. `check_adjustments` allows only declared params
  and checks their values with `dials.params.check_args`.
- A script sets a later step's params through an edge from slot `params` to
  slot `params` (`PARAMS_SLOT`). Such an edge carries no data, so it doesn't
  stop its target running when the script fails (`is_data_edge`).
  `problems()` reports one into a step kind the script doesn't adjust.

## Run record

Each dataset's processing folder holds `diffraview_state.json` (`record.py`):

```json
{
  "version": 2,
  "experiment_type": "ROTATION",
  "origin": {"app": "diffraproc", "dataset": "0001_x", "work_dir": "/work"},
  "pipeline": {"nodes": [], "edges": []},
  "runs": {
    "<node id>": {
      "kind": "find_spots", "implementation": "dials", "status": "succeeded",
      "params": {}, "command": ["dials.find_spots", "..."],
      "artefacts": {"reflections": {"type": {"kind": "reflections", "stage": "strong"}, "path": "strong.refl"}},
      "metrics": {"num_spots": 1234}, "log": "dials.find_spots.log",
      "cohort": {"name": "A", "datasets": ["0000_x", "0001_x"], "folder": "../cohort_A"}
    }
  }
}
```

- `pipeline` is what to run. `runs` is what each node's last run did.
- Paths are relative to the folder when inside it. A cohort step's files can
  be outside it: a dataset is still opened on its own, and its scaling
  statistics name the cohort they came from.
- Other top-level keys are app state, kept as they are (`Record.extras`;
  DiffraView's descriptions, source and mask).
- Version 1 records (DiffraView's before this library, and DiffraProc's
  `diffraview_manifest.py`) are read as runs with no pipeline.
  `dials/legacy.py` recovers runs from DIALS file names in folders with no
  record.

## Backends

A backend (`backend.py`) is one program's steps. It builds the commands that
run a step and reads back what they wrote; the app runs them, as DiffraView
and DiffraProc run commands differently.

```python
backend = DIALSBackend()
backend.check_params(StepKind.INDEX, params, experiment_type)   # ValueError if unsafe
invocation = backend.build(StepKind.INDEX, StepInputs({"experiments": ..., "reflections": ...}),
                           params, work_dir, experiment_type, node="index")
result = run(backend, invocation, execute)   # execute(argv, cwd) -> (stdout, stderr)
result.artefacts["reflections"].path         # "indexed.refl"
```

- An `Invocation` is one or more `Command`s run in order in the work dir
  (e.g. `dials.apply_mask` before `dials.tof_integrate`). A command's
  `writes` must exist for the next to run; `temporary` files are removed
  afterwards. `run()` does this for synchronous apps; async apps follow the
  same steps with `missing_output` and `remove_temporary`.
- `collect` turns the program's output into `StepResult.artefacts` keyed by
  the spec's output slots: pass-through slots point at the input, optional
  outputs only if written. A converting backend (XDS, Mantid) has its
  command write the DIALS files and keeps its own in `Artefact.native`.
  Both subclass `DriverBackend` (`driver_backend.py`): one
  `python -m <driver> <kind> --dir ... --out-reflections ...` command per
  step, and the counts it prints (`output_metrics`).
- `log_file(s)`/`report_file` name the files a step writes besides its
  outputs. A second node of a kind (DiffraView's `export_scaled`) gets
  `dials.<node>.log`.
- `dials/params.py` checks parameters against the program's PHIL before
  anything runs: DIALS evaluates numeric values as Python, so values are
  matched against their type and never evaluated, and parameters that write
  or load files are refused (DiffraView's README, "Parameter checks").
  `param_definitions` lists the rest for searching.

## XDS

`xds/` runs find_spots (`XYCORR INIT COLSPOT`), index (`XYCORR IDXREF`),
integrate (`XYCORR INIT DEFPIX INTEGRATE`, then `CORRECT`) and scale
(`CORRECT`, then XSCALE) with XDS, for rotation data with one experiment and
a single-panel detector. Each step is one command,
`python -m diffralib.xds.driver <kind> ...`, run with the DIALS Python. It
writes `XDS.INP` from the input `.expt` (`dials.util.xds`), runs `xds_par`
in `xds_<step>/` and writes DIALS files back (`xds_strong.refl`,
`xds_indexed.expt/.refl`, `xds_integrated.expt/.refl`), so DIALS steps can
come before and after it.

- XDS pixel coordinates are DIALS' + 0.5 in x and y; frames are the same
  (measured on DIALS and XDS spot lists of the same images). Spots read back
  have no shoeboxes; their bounding box is ±3 px around the centroid.
- `SILICON=` is set from the sensor's attenuation (`panel.get_mu()`):
  `dials.util.xds` leaves it out for non-silicon sensors (e.g. CdTe), and
  XDS's parallax correction is then wrong by a few pixels.
- XDS has one crystal and beam model, so scan-varying ones are written at
  the middle of the scan.
- The indexed or integrated `.expt` keeps the input's imageset, scan and
  identifier, with XDS's beam, detector geometry and crystal.
- Images: CBF are used in place; DECTRIS master HDF5 files through the
  Neggia plugin (`LIB=`; found from `XDS_NEGGIA_LIB`, next to the xds binary,
  `~/xds` or `/usr/local/lib`); other NeXus files (e.g. DLS NXmx, which
  Neggia can't read) are converted to CBF once with `dxtbx.dlsnxs2cbf`.
- Parameters are XDS.INP keywords, from a list per step (`inp.PARAMS`), with
  values of letters, numbers, spaces and `.+-`. File, template and `JOB=`
  keywords are refused: `LIB=` loads a shared library.

Scale follows xia2's `3dii` pipeline, so XDS integrates without DIALS
refinement before it:

- Integrate ends with `CORRECT` in the integration's space group (P1 unless
  known), as xia2 does, giving `XDS_ASCII.HKL` (the spec's optional `hkl`
  output). If CORRECT fails, integration still succeeds and the log says why
  XDS scaling can't follow.
- Scale (`xds/scale.py`) copies integrate's files to `xds_scale/` and reads
  `XDS_ASCII.HKL` (its required `hkl` input, `--hkl`). The space group is the
  `SPACE_GROUP_NUMBER`/`UNIT_CELL_CONSTANTS` given, else pointless's choice
  (option `symmetry=pointless`, the default, when CCP4 is installed), else
  CORRECT's own (`SPACE_GROUP_NUMBER=0`, also with `symmetry=correct`).
  CORRECT then runs in that space group, XSCALE merges its output into
  `XSCALE.HKL` (the `hkl` output), and that is converted to
  `xds_scaled.expt/.refl` (intensities already scaled: inverse scale factors
  1), so DIALS export or merge can follow.
- Option `cc_half=0.3`: `dials.estimate_resolution` on the scaled files and,
  if the limit lies inside the data, XSCALE again to it (xia2's CC1/2
  cutoff). `INCLUDE_RESOLUTION_RANGE` and `FRIEDEL'S_LAW` are keywords.
- The summary ends with `Merging statistics: {json}` from XSCALE.LP (rmerge,
  rmeas and cc_half as fractions, completeness in %, as the DIALS scaler's),
  read by `output_metrics`.

## CCP4

`ccp4/` runs export as xia2 ends its XDS pipelines: the scaled data as an
unmerged MTZ (pointless `COPY` of `XSCALE.HKL` when the `hkl` input is given,
else `dials.export` of the scaled `.expt/.refl`), aimless `ONLYMERGE` (it is
already scaled), ctruncate and freerflag, into `ccp4_export/merged.mtz`.
One command, `python -m diffralib.ccp4.driver export ...`, with the DIALS
Python.

- CCP4 is `$CCP4`, else the CCP4 whose `aimless` is on the PATH, else the
  newest `/opt/xtal/ccp4-*` or `/opt/ccp4-*`; `ccp4/tools.py` sets the
  environment CCP4's setup script would (`CLIBD`, `CCP4_SCR`, ...). The
  backend is available when pointless, aimless, ctruncate and freerflag are.
- Options: `anomalous=true` (aimless `ANOMALOUS ON`, ctruncate `-colano`),
  `small_molecule=true` (also SHELX `merged.hkl/.ins` from `dials.export`),
  `freerfrac` (default 0.05).
- The summary ends with aimless's overall statistics as `Merging statistics:
  {json}` (cc_half_high and completeness_high from the outer shell).

## Mantid

`mantid/` runs find_spots (`FindSXPeaks`), index (`FindUBUsingFFT`, or
`FindUBUsingLatticeParameters` if all six cell values are given, then
`IndexPeaks`), refine (`OptimizeCrystalPlacement`), integrate
(`IntegratePeaksMD`) and export (`SaveReflections`) with Mantid, for ISIS
SXD time-of-flight data only (one or more runs, 11 panels of 64×64 pixels
each). Not for Laue or rotation data.

Mantid has its own Python (3.13, without DIALS), so a step is two
processes: `python -m diffralib.mantid.driver <kind> ...` in the DIALS
Python writes the input reflections as `peaks_in.json`, runs
`mantid_script.py` (no DiffraLib imports) with Mantid's Python in
`mantid_<step>/`, and converts its `peaks_out.json` to `mantid_strong.refl`,
`mantid_indexed.expt/.refl`, `mantid_refined.expt/.refl` or
`mantid_integrated.expt/.refl`. The script is run with absolute paths and
without `PYTHONPATH`, `PYTHONHOME` or `LD_LIBRARY_PATH`, which would load
DIALS' libraries. It turns off Mantid's instrument downloads, version check
and usage reports at startup.

- Mantid's Python: `DIFFRALIB_MANTID_PYTHON`, `~/mantidworkbench/bin/python`,
  `/opt/mantidworkbench*/bin/python`, `C:\MantidInstall\bin\python.exe` or
  `mantidpython` on the `PATH`, if it has `site-packages/mantid`.
- Runs: each experiment's image file is one run, loaded, cropped to
  `TofMin`–`TofMax`, normalised by proton charge and, with
  `DetectorCalibration`, given that instrument parameter file
  (`LoadParameterFile`). A peak's `run` is its experiment (`imageset_id`, else
  `id`).
- Pixels are matched by spectrum, not geometry: pixel (fast, slow) of panel
  p is Mantid's workspace index `p*4100 + fast*64 + slow`, as dxtbx reads the
  NeXus file. Mantid's SXD instrument and DIALS' geometry differ by up to
  ~10 mm (bank 1 is flipped), so positions would not match.
- A pixel's centre is its index + 0.5, and a time of flight's frame is
  interpolated over the scan's times of flight + 0.5, as `dials.find_spots`
  does (Mantid's peaks were within ~0.3 px of DIALS' spots on the SXD NaCl
  run).
- `FindSXPeaks` gives a peak's brightest pixel and bin. The script replaces
  these with background-subtracted, intensity-weighted centroids over ±2 px
  and ±1% in time of flight (variances: spread² / n) and drops duplicate
  peaks; on pixel positions `dials.refine`'s outlier rejection fails with a
  singular matrix. Its threshold is mean + `NStd` × std of each bank.
- Indexing is per run. With `GlobalB` (and the cell), one cell is then
  fitted to all runs' indexed peaks (least squares over the six cell values,
  each run's U from `CalculateUMatrix`): SXD files have no goniometer angles,
  so Mantid's `FindGlobalBMatrix`, which gives every run one reference UB,
  indexed few peaks of the other runs. It returns hkl per peak. Each run's
  DIALS crystal is A from a least-squares fit of hkl to the peaks'
  reciprocal lattice points (`map_centroids_to_reciprocal_space`), negated
  with hkl if det(A) < 0 (Mantid's Q is -(s1 - s0)), in P1; predictions are
  from DIALS' TOF predictor.
- Refine fits each run's sample position and goniometer tilt to its indexed
  peaks and saves the peaks (with that instrument) as `refined_<i>.nxs`.
  DIALS files can't hold Mantid's instrument, so the driver writes
  `mantid_refined.refl.mantid.json` beside the reflections (their sha256 and
  the `.nxs` files); integrate predicts from those when it reads that
  unchanged file, else from the reflections' hkl.
- Corrections are applied to each whole run (every spectrum and time bin)
  before integrating, as Mantid's SXD scripts do, not per shoebox as
  `dials.tof_integrate` does: the empty run (if given) is subtracted, the
  vanadium run (less the empty run, `Rebunch` and `SmoothData` by
  `VanadiumRebunch`/`VanadiumSmoothPoints`, divided by its spherical
  absorption) divides it in wavelength, and the sample's spherical
  absorption divides that. The spheres are `dials.tof_integrate`'s:
  radius (mm), number density (atoms/Å³), scattering and absorption cross
  sections (barn), set as a material of those cross sections
  (`SetSample`; within ~1% of the transmission from a chemical formula).
- Integration predicts peaks from each run's UB (`PeakSource=Predicted`,
  or integrates the indexed peaks), normalises by bin width in k, converts
  to Q (with the Lorentz correction if `LorentzCorrection`) and integrates
  spheres or ellipsoids. `PeakRadius` and the background radii default to
  the NaCl values of Mantid's scripts; larger cells need smaller ones (e.g.
  0.155, 0.16 and 0.2 Å⁻¹ for gly-ala). Peaks with sigma > 0 are written;
  they have no shoeboxes.
- Export writes the reflections' scaled, else profile, else summed
  intensities with `SaveReflections` (`SHELX`, `Jana`, `GSAS` or
  `Fullprof`; `params.EXPORT_FILES`) in the first crystal's cell, one batch
  per run.
- Parameters (`params.PARAMS`) are Mantid algorithm properties: numbers
  (matched, never evaluated), True/False, choices, and files (absolute paths
  to existing `.nxs`/`.raw` runs or an `.xml` calibration). A sphere's four
  values are given together or not at all.

## TypeScript

DiffraView's `client/src/lib/diffralib.ts` has the enums, the JSON shapes
above, every registered spec (`stepSpecs`) and `implementationLabels`.
Regenerate it after changing any of them (from `diffralib/`):

```
python -m diffralib.typescript ../client/src/lib/diffralib.ts
```

`tests/test_typescript.py` fails if it is out of date (skipped where there is
no client, as in the conda package's tests) or a shape no longer matches
`to_json()`.
