![Slide26](https://github.com/user-attachments/assets/87813493-9084-4dee-8ab9-f0791ae23317)
DiffraView allows you to process and visualise single-crystal diffraction patterns in the browser (or in a desktop app), providing a common interface to multiple reduction software packages. 

### Status
DiffraView is currently in development and is not yet feature complete.

## Installation

DiffraView needs DIALS 3.32 or later. Until DIALS 3.32 is released, the
installer and conda packages use a development build of DIALS main instead.

| | Windows | Linux | macOS |
|---|:---:|:---:|:---:|
| [Installer](#installing-diffraview-bundled-with-dials), with DIALS included | ✓ | | |
| [Conda](#installing-diffraview-bundled-with-dials), with DIALS included | ✓ | ✓ | |
| [Desktop app](#installing-diffraview-on-top-of-existing-dials-install-linux-macos) using preinstalled DIALS | | AppImage | `.dmg` |
| [From source](#from-source-on-top-of-existing-dials-install) using preinstalled DIALS | | ✓ | ✓ |

Downloads are on the [Releases](https://github.com/toastisme/diffraview/releases) page.

### Installing DiffraView bundled with DIALS
- **Windows installer:** download `DiffraView-<version>-Windows-x86_64.exe`
  and run it. Windows may warn that the installer is unrecognised: choose
  **More info**, then **Run anyway**. Open DiffraView from the Start menu or
  the desktop shortcut. It installs to `%LOCALAPPDATA%\Programs\DiffraView` by
  default. If DiffraView fails to start, the details are in
  `%LOCALAPPDATA%\DiffraView\diffraview.log`.
- **Windows/Linux conda install:**
  ```bash
  conda create -n diffraview \
    -c toastisme/label/dials-main -c conda-forge -c toastisme \
    diffraview diffraview-desktop
  ```
  On Windows, put the command on one line. Once DIALS 3.32 is on conda-forge,
  the `-c toastisme/label/dials-main` channel is no longer needed.

  This adds a DiffraView shortcut to the Start menu (Windows) or the
  applications menu (Linux; with conda's menuinst 2.5.2 the shortcut has no
  icon). Or run DiffraView from the command line, without activating the
  environment:
  ```bash
  conda run -n diffraview diffraview                # desktop app
  conda run -n diffraview diffraview path/to/data   # open a processing folder
  conda run -n diffraview diffraview --browser      # use the web browser instead
  ```
  Leave out `diffraview-desktop` to install only the browser version.

  Don't install the conda package into a DIALS developer install's
  `conda_base`: it would replace the development DIALS with conda-forge's. Use
  the desktop app or install from source instead.

### Installing DiffraView on top of existing DIALS install (Linux, MacOS)
- **Linux:** download `DiffraView-<version>-x86_64.AppImage`, then
  ```bash
  chmod +x DiffraView-*.AppImage
  ./DiffraView-*.AppImage
  ```
- **macOS:** download `DiffraView-<version>-arm64.dmg` (Apple Silicon) or
  `-x64.dmg` (Intel), open it and drag DiffraView to Applications. The app
  isn't notarised, so macOS blocks it the first time: right-click it and choose
  **Open**, or run
  ```bash
  xattr -dr com.apple.quarantine /Applications/DiffraView.app
  ```

The first time it runs, the app asks whether to use the DIALS from a CCP4
installation (found in `/Applications`, `/opt/xtal` and other usual places,
or a `ccp4-<version>` folder you select) or a local DIALS installation (found
in the usual conda locations and developer installs, or a folder you select),
and remembers the answer in `~/.config/diffraview/config`. If that DIALS is
missing Python packages the server needs, the app offers to install them with
pip. For a read-only installation such as CCP4, they go into
`~/.config/diffraview/python-packages/`. If the DIALS is too old, the app says
which version it found. It needs DIALS 3.31 or later.

```bash
conda create -n dials -c toastisme/label/dials-main -c conda-forge dials
```

### From source on top of existing DIALS install
Installs into an existing DIALS environment, which needs DIALS 3.31 or later
(see above). Needs npm and Node.js 20.19+ or 22.12+ (for Vite; `diffraview`
checks this before starting).

```bash
git clone https://github.com/toastisme/diffraview.git
cd diffraview
./install.sh /path/to/dials/conda_base
```

`install.sh` first installs [DiffraLib](diffralib/README.md) from
`diffralib/`, its own package in this repository. For development,
`pip install -e diffralib` keeps it editable.

This adds `diffraview` (desktop app) and `diffraview-browser` to
`~/.local/bin`.

For packaging and release details, see [recipe/README.md](recipe/README.md)
and [installer/README.md](installer/README.md).

## Development

### How the server is organised
Data are always held as DIALS `.expt`/`.refl` files, whichever program
produced them, so each processing step can be run by a different program.

- **Backends** run steps (import, find spots, index, ...) with a processing
  program. Each is a [DiffraLib](diffralib/README.md) backend (for DIALS
  `diffralib.dials.backend`), which builds the step's commands and reads back
  what they wrote; DiffraView runs the commands (`processing/backend.py`,
  `processing/runner.py`) and `backends/` picks the backend. A backend other
  than DIALS converts its inputs from, and its outputs back to, DIALS files.
  Each step has its own program (`session.capabilities.stepBackends`): DIALS,
  or the one a reopened pipeline recorded for it; for rotation data the
  pipeline's step node sets it (there is no menu for it). TOF/Laue steps
  run in the Details view with DIALS unless a reopened folder recorded
  another program (e.g. Mantid). A tab is shown if any available
  program can run its step. A step run by a program other than DIALS shows
  that program's parameters (`capabilities.backendParams`,
  `components/BackendParams.tsx`) instead of the DIALS controls; they are
  sent as the step's `args` and restored on reopening as `backendArgs`.
- **XDS** (if `xds_par` or `xds` is on the `PATH`) runs find spots, index and
  integrate for rotation data (DiffraLib README, "XDS"), so e.g. XDS spot
  finding and indexing, DIALS refinement, XDS integration and DIALS scaling
  can be one pipeline. Its parameters are XDS.INP keywords; its files are in
  `xds_<step>/` and its outputs `xds_*.expt/.refl`. In pipelines it also
  scales (CORRECT and XSCALE), and **CCP4** (if installed) exports (aimless,
  ctruncate, freerflag); these two read XDS's own reflection files, so the
  Scale and Export tabs only run them through the pipeline, not on their own.
- **Mantid** (if a Mantid install with its own Python is found) runs find
  spots, index and integrate for ISIS SXD time-of-flight data (DiffraLib
  README, "Mantid"), e.g. Mantid spot finding and indexing, DIALS refinement
  and Mantid integration. Its parameters are Mantid algorithm properties;
  its files are in `mantid_<step>/` and its outputs `mantid_*.expt/.refl`.
- **Modes** (`src/diffraview/modes/`) hold what depends on the type of
  experiment (TOF, Laue, rotation, ...): the parameters sent to each tab after a
  step, and tools such as the TOF experiment planner. A mode is chosen after
  import from the experiment type.
- Each mode has its own client pipeline, independent of the others.
  ToF Laue data use `client/src/components/tof_laue/` and
  `client/src/contexts/tof_laue/` (`ToFLaue*`), rotation data
  `client/src/components/rotation/` and `client/src/contexts/rotation/`
  (`Rotation*`). Only generic UI (`components/ui/`,
  the Import tab, the viewers) is shared. Before import, the
  `components/pre_import/` tabs show only Import, or with a pipeline the
  tabs of the mode for its data type (Pipeline Graph's dropdown).
  `session.capabilities` (which gives the experiment type) is sent before the
  import step's tab updates, and `RootContext` passes each `state.update` for
  `find_spots`, `index`, `refine`, `integrate` or (rotation only) `scale` to
  the current mode's contexts.
- HTML reports (Scale's `dials.scale.html`, named by the backend's
  `report_file()`) are sent to the step's tab as `report` when requested with
  `workflow.get_report {step}`; `reportAvailable` says whether there is one.
  They load their scripts from CDNs, so plots need a network connection.
- Utils menu (`handlers/utils.py`, state target `utils`, client
  `UtilsContext`):
  - Generate Report runs dials.report on the current `.expt`/`.refl`
    (`utils.generate_report`), writing `dials.report.html` in the processing
    folder, and sends it as `generalReport` (or `generalReportError`).
  - A mode can add its own entries (`UtilsMenuItems`/`UtilsDialogs` in
    `components/modes.tsx`). Rotation's beam position search and 2θ cell
    refinement are step tabs (see "xia2 steps").
    TOF/Laue adds Experiment Planner and Integration Profiler
    (`ToFLaueUtilsMenu`): those viewers' tabs are hidden until opened here,
    and closed from the tab's ✕ on hover (`OPTIONAL_VIEWERS` in
    `components/viewers/registry.ts`, `openViewers` in `RootContext`; their
    panels stay mounted).
- The rotation Export tab (`RotationExportTab`, laid out as TOF's) saves the
  scaled reflections unmerged (`export_scaled`, dials.export, as MTZ or SHELX
  `.hkl`) or merged (`merge`, dials.merge, MTZ only), picked by its
  Reflections choice. Both steps read Scale's files; their state target is
  `export_scaled`, and the pipeline's `export_scaled` and `merge` nodes open
  the tab. Its Phil files, option search and documentation are the chosen
  program's; a reopened folder's or loaded file's params pick it
  (`exportType`).
- Each processing folder records which program ran each step, with what
  arguments, and the files it produced, in `diffraview_state.json`: the run
  record of [DiffraLib](diffralib/README.md) (version 2; version 1 files are still
  read), shared with DiffraProc. It also holds the pipeline the folder follows
  (DiffraView's workflow for its experiment type, or the pipeline of the
  DiffraProc run that made it). Another app's origin and runs are kept as
  recorded (metrics, failed runs, cohort) until DiffraView runs or resets that
  step; a step DiffraView runs is added to the pipeline in its workflow
  position (`add_default_node`) with the params it ran with.
- Reopening a folder fills each tab (Find Spots to Scale) with the params its
  step last ran with, whichever app ran it (`params_from_args` in
  `backends/dials/phil.py`; those the parameter checks refuse are dropped, and
  the mask path is the Use Mask switch). A folder made by another app shows its
  pipeline in the Import tab (`processedBy`, `manifest.load_processed_by`).
  A DiffraProc cohort's joint steps (several datasets scaled together, files in
  the cohort's folder) are recorded with the cohort: the Scale tab says so and
  shows the cohort's log and report, a re-run scales this dataset alone, and
  DiffraView never deletes files outside the processing folder. DiffraView's
  step order (which step reads which, and which results a re-run clears) comes
  from that workflow (`diffralib.dials.pipelines`). Reindexing is recorded as
  its own step (`reindexed.expt`/`.refl`), which Refine then reads in place of
  Index's files; reindexing again (another crystal) builds on the last. The
  record also keeps any instrument and
  experiment descriptions the user edited in the summary bar (by experiment
  index). Without an edit, these come from the format class's
  `get_instrument_name` / `get_experiment_description`, or are "Unknown" if
  the format class doesn't provide them.
- A xia2 run (DIALS pipeline) can be opened like a processing folder
  (`backends/dials/xia2.py`). DiffraView changes the files it opens (it adds
  columns to reflection tables), so each sweep is copied into its own
  `dv_xia2_<sweep>_<date>` folder in the processing folder (or the xia2 run
  if none is set). Opening the run again makes new folders, so different
  workflows can be tried from the same run; each records the run as `source`
  in its manifest.
  - Files come from `xia2.json`: Find Spots from the indexer's spot list,
    Index from its chosen Bravais setting (as after DiffraView's reindexing),
    then the refiner's and integrater's final files. Scale gets the last
    `dials.scale` job in `<crystal>/scale` (its files and report are not in
    `xia2.json`), with the `dials.estimate_resolution` logs, if the crystal has one sweep (its
    sweeps are scaled together). Its first `dials.export` of the scaled data
    to MTZ (`*_scaled_unmerged.mtz`, copied in) is the Export step
    (`export_scaled`; the reflections it saved give the summary's % exported).
  - Each step's arguments come from its job's command in `xia2-debug.txt`, and
    its log joins xia2's numbered job logs (e.g. `9_` and `10_dials.refine`,
    and `dials.search_beam_position` before indexing). The Import log names
    the run and shows `xia2-summary.dat`.
  - A run moved since it was made (`xia2.json`'s `path`): paths under its
    old place in the copied `.expt` files (e.g. images kept in the run) are
    moved to the new one, where that folder exists, and its job logs in
    `xia2-debug.txt` are found where they are now.
  - The Pipeline Report (`xia2_summary`) has a row per sweep (its Open
    dataset opens the sweep's `dv_xia2_*` folder) and a report per crystal,
    from xia2's own files: the crystal's final `DataFiles/<project>_<crystal>_scaled.expt/refl`
    (else its last `dials.scale` job), the `dials.two_theta_refine` cell xia2
    reports, and xia2's deliverables as the output files. A crystal with
    several sweeps also gets a "scaled together" row. Nothing is written to the run.
- Masks: the Mask button under the experiment viewer lets the user draw
  polygons on the panels. Each click adds a point, and clicking the first point
  again closes the polygon; a polygon stays on the panel it was started on.
  The viewer sends the closed polygons (`mask.update`, in fast/slow pixels, and
  whether one is being drawn, so Clear is only shown when there is something
  to clear) to the server, and Store (`mask.store`) writes them as `untrusted` polygons in
  `mask.phil` and runs `dials.generate_mask` on the imported experiment to make
  `pixels.mask`. Find Spots then passes
  `spotfinder.lookup.mask=pixels.mask`, and Integrate
  `integration.lookup.mask=pixels.mask` (DIALS only), unless the tab's Use Mask
  switch, shown while a mask is stored, is off (`use_mask` in the
  `workflow.run` payload; default on). Reflections with masked pixels in their
  foreground are not integrated. `dials.tof_integrate` ignores
  `integration.lookup.mask`, so for TOF/Laue the backend first attaches the
  mask to the input experiments with `dials.apply_mask` (a temporary
  `masked.expt`). The polygons are recorded
  in `diffraview_state.json` and shown again when the folder is reopened.
  Clear removes the polygons and any stored mask. A pipeline run on this
  computer keeps the mask drawn before it: each step's dataset shows the
  polygons, and once the run ends a stored mask is stored again in the run's
  folder. The pipeline's own steps don't use the mask yet.
- Latest crystal models: once symmetry or scaling has run, the viewers show
  their crystals (`latest_outputs()`: the furthest step's expt, e.g.
  `scaled.expt`; also the summary's cell and Generate Report) when that expt
  has the same experiments as the current one (`get_viewer_expt_json`). The
  viewers and the reflection table keep the current files' reflections (row
  indices link them), with Miller indices taken to that setting
  (`latest_setting_ops`: round(A_latest⁻¹ A_current) per experiment, e.g.
  cosym's h,-k,-l). The experiment viewer gets them with
  `experiment.set_crystals` when a step updates it in place.
- Reciprocal space mesh draws image data as an isosurface

### Pipelines
`diffraview.pipeline` runs a whole pipeline on folders of images, without
the GUI: each step a DIALS step class (`*_step.py`) or a DiffraLib backend
(XDS, CCP4: `backend_step.py`),
walked in pipeline order (`pipeline_walker.py`, `pipeline_runner.py`). Each
folder's images are imported together and processed jointly. It adds xia2's
extras (as their own nodes, see "xia2 steps"; symmetry, export formats), the processing report and summary table (a row per imageset of
each dataset's imported.expt, or per experiment without imagesets, matched in
later files by image paths and range; rewritten after each step,
`pipeline/run.py`; the cell's errors shown only when the run was given a unit
cell; the Pipeline Report table adds each row's sweep's outcome, images,
spots per image, lattice, rmsd and mosaicity from the processing report,
matched by data location, whose "Integration status per image" table lists
each sweep by imageset),
and writes
`diffraview_state.json`, so DiffraView opens the folders it makes.

- **Pipelines and graph files** are DiffraLib `Pipeline` JSON
  (`pipeline/graph_chain.py`): the graph editor's positions and groups are
  in each node's and the pipeline's `ui`. Processing nodes have DiffraView's
  step ids (`find_spots`, `index`, `refine`, `integrate`, `symmetry`,
  `scale`, `export_scaled` and the xia2 steps'), so a run's results, logs and record are named
  as the step tabs are. The engine runs an import node, then spot finding
  and any prefix of indexing, refinement, integration, symmetry, scaling and
  export, with any of the xia2 steps in their places, each reading the one before it, by DIALS or another program
  (`pipeline.node_types` lists them, from DiffraLib's specs). Before a run,
  `check_pipeline` checks this and rebuilds the edges between processing
  nodes.
- **Symmetry** (rotation): the `symmetry` node runs dials.symmetry, or
  dials.cosym for several experiments, on the integrated data (the Laue group
  and a consistent indexing; `_SymmetryRunner`, `symmetry_step.py`; the
  node's params are passed on to either). The scale node scales its output;
  the `space_group` node then picks the space group (see "xia2 steps").
  Without a graph (DiffraProc) the scale does that itself, with the
  resolution cutoff and 2θ refinement (`_symmetry_then_scale`, `extras_as_nodes` off). The node may be left out: the P1 data is then
  scaled. If it fails the chain goes on and the scale scales the P1 data,
  saying so at the top of its log. It can't precede an XDS scale, which finds
  the symmetry itself. A graph file without one (from before the node) gets
  one between integrate and a DIALS scale when it is loaded
  (`add_symmetry_node`; not for TOF data). Without a graph (DiffraProc, the
  remote runner's switches) the node is added unless `determine_symmetry` is
  off (`--no-symmetry`), which also removes it from a given graph and sets an
  XDS scale's `symmetry=correct` (default `pointless`).
- Graphs saved by DiffraProc's flow graph (`{nodes, edges, groups}`)
  are still read (`from_legacy_graph`). Inside the engine, steps keep
  DiffraProc's names (`spotfinder`, ...; `processing/manifest.py` maps them), as do
  the run's status file and DiffraProc's training code.
- **A run is its own process:** `python -m diffraview.pipeline.run --spec
  spec.json`. The spec (`pipeline/run_spec.py`) holds the pipeline, the
  images, the run's folder and the options. The process writes
  `.diffraview/<run id>/status.json` in the run's folder after each step,
  and touches a heartbeat file beside it every 30 s. It keeps going if
  DiffraView closes. SIGTERM stops it and its steps (and cancels their Slurm
  jobs) and records it as stopped.
- **Images already imported:** a run on this computer doesn't import a
  dataset again when an open file has imported exactly its images (as
  choosing the images and processing folder does): the file's
  `imported.expt` and `dials.import.log` are copied into the dataset's
  folder and its import passed on as done (`handlers/pipeline.py`
  `reuse_imports`, the spec's `resume`), so the run also has the Import
  tab's options.
- **Resuming a run:** Run Pipeline after a failed or stopped run, with the
  same images, processing folder and host, asks whether to start from the
  beginning (a new `dv_` folder) or resume from the first step that did not
  finish (`ResumeRunDialog.tsx`). Resuming (`pipeline.run`'s `resumeRun`,
  `handlers/pipeline.py` `resume_spec`) runs in the old run's folder and
  passes on the results, read from its status file, of the nodes that
  succeeded and are unchanged since (kind, program, params, .phil and
  inputs) and read only from such nodes (`run_spec.resume_entries`, the
  spec's `resume`; `walk`'s `done`). Any other node runs again, so editing an
  earlier node runs it and what follows it. The record keeps the skipped
  steps' params. Changed processing inputs (e.g. TOF corrections) do not
  rerun the steps before the failed one.
- **xia2 steps** (rotation): separate DIALS programs xia2 runs around the
  main steps are optional nodes and Details tabs of their own, each passing
  its input files on (DiffraLib's specs: pass-through outputs), in this
  order: Estimate Gain (`estimate_gain`, after import; its gain is find
  spots' `gain` unless that is set), Blank Images (`detect_blanks`, after
  find spots; `remove_blanks=True` also drops the blank images' spots),
  Search Beam Position (`search_beam_position`, before index), Check
  Indexing Symmetry (`check_indexing_symmetry`, after index; may reindex),
  Cluster (`cluster`, after symmetry; a report of the sweeps' clusters),
  Resolution Cutoff (`estimate_resolution`, after scale: dials.estimate_resolution, then
  dials.scale again at that d_min unless the Pipeline tab gives one),
  Space Group (`space_group`: the given space group, or the scaled data's
  systematic absences, glide planes too with Small Molecule) and Refine Cell
  (2θ) (`two_theta_refine`: the cell with its esds, `.cif`/`.p4p`). The
  engine runs them with `_ExtraRunner` (DiffraView's runs set the spec's
  `extras_as_nodes`, so the other runners don't run them inline), and a tab
  runs `python -m diffraview.pipeline.extra_steps <spec>` (`processing/backend.py`
  `_run_extra`, stopped with the step), the same functions
  (`pipeline/extra_steps.py`), writing `<step>_result.json` (files, metrics,
  summary) and `dials.<step>.log`. Their outputs are named `<step>_*` in a
  Details folder; the four after scale never become the current files
  (`KEEP_CURRENT_FILES`). `workflow.run` for them sends the Pipeline tab's
  `processingInputs` and `smallMolecule`; Search Beam Position reloads the
  dataset. `xia2_dials` has Blank Images, Resolution Cutoff, Space Group
  and Refine Cell (2θ), which xia2 runs by default.
- **The Pipeline tab's inputs in the Details tabs:** a step run from its
  Details tab does what its node does in a run. The rotation Index tab's
  unit cell and space group and the Scale tab's Anomalous switch are the
  Pipeline tab's (one value in `PipelineContext`); scale and symmetry runs
  send `processingInputs`, and a DIALS scale gets the resolution limits,
  absorption level and reference and the symmetry the Laue group, as their
  nodes do (`handlers/workflow.py` `_with_rotation_inputs`; the tab's args
  win; noted at the top of the log). The TOF Find Spots range is Pipeline Setup's TOF range
  (`ToFLauePipelineSync`), the TOF Index tab's unit cell and space group are
  Pipeline Setup's (as rotation's), and a Mantid step gets Pipeline Setup's
  inputs as keywords (`processingInputs` in its `workflow.run`,
  `tof_steps.mantid_params_from_inputs`; the tab's keywords win, as a
  node's do).
- **After steps run in the Details view:** Run Pipeline sends
  `detailsSteps: "ask"`. If an open file of the run's images has results of
  the pipeline's first nodes beyond the import (same node ids and program,
  each reading only from those before it; reindex's files for index), at
  least one run in the Details view and a node left to run, the server
  answers with `detailsResume {node, done}` and does not start the run;
  the same dialog asks whether to start from the beginning (`"ignore"`) or
  resume from `node` (`"reuse"`: the files are copied into the new run's
  folder and the nodes passed on as done, `reuse_details_steps`, with the
  params they ran with for the record). Params are not compared: resuming
  keeps what was run.
- **The server** (`handlers/pipeline.py`, `execution/runs.py`) starts runs
  and follows one at a time by reading its status file, step logs and
  heartbeat (state target `pipeline`, see "Message protocol"). A run with no
  status file after 30 s failed to start (its output is shown), and one whose
  heartbeat is older than 3 min died. Started runs are listed in
  `pipeline_runs.json` in DiffraView's folder (`$DIFFRAVIEW_HOME`, default
  `~/.diffraview`), so a run can be followed again after a restart.
- **Hosts** (`execution/hosts.py`): a run starts on this machine, or on
  another over SSH, which needs passwordless login (a key, agent or
  `~/.ssh/config`) and DiffraView installed in a DIALS environment there.
  Hosts are listed in `remote_hosts.json` in DiffraView's folder
  (`pipeline/remote/remote_config.py`), e.g.
  ```json
  {"hosts": [
    {"name": "cluster", "hostname": "login.example.org", "user": "me",
     "remote_python": "/opt/dials/conda_base/bin/python",
     "slurm": {"partition": "short", "time": "01:00:00", "mem": "8G"}},
    {"name": "here-on-slurm", "hostname": "localhost", "local": true,
     "slurm": {"partition": "short"}}
  ]}
  ```
  `remote_setup` is a command run first (e.g. activating a conda
  environment). Paths are the host's own; nothing is copied there.
- **Slurm:** a host with `slurm` options submits each processing command
  (each DIALS or XDS program) as a Slurm job with `sbatch --wait`
  (`execution/slurm.py`; `partition`, `account`, `time`, `cpus_per_task`,
  `mem`, `extra_args`), while the run process itself stays on the host. It
  is set for the run process and its steps by `$DIFFRAVIEW_STEP_EXECUTOR`
  (`{"type": "slurm", ...}`; `execution/steps.py`). Setting that for the
  server submits the interactive tabs' commands too (`processing/runner.py`).
  Cancelling cancels the job (`scancel`).
- **Script nodes** run a script from `custom_scripts/` (DiffraLib README,
  "Scripts") on an earlier step's files. They report metrics and plots, and
  can set later steps' params. Scripts are added by pull request.
  - Link a processing node to the script node: the script reads that node's
    files and any earlier ones. A script node passes no data on, so it is a
    side branch. Link it to a later processing node (a params link) to let
    it set that step's params (only those it declares under `ADJUSTS`);
    without the link it only reports.
  - A step's PHIL, lowest to highest precedence: the Pipeline tab's processing
    inputs, params set by scripts, the node's params. A model prediction
    replaces the last two. A script value isn't used if the node sets the
    same parameter, a model predicts the step, or the step isn't run by
    DIALS; the step's log says which values were used and why others
    weren't. If the script fails the step runs with its params unchanged.
  - Each script node writes `script_<node id>/` in the dataset folder (its
    log, request and result) and is recorded in `diffraview_state.json`.
  - `radiation_damage.py` looks for radiation damage through the scan: per
    image it counts strong spots, high-resolution spots (d* above the
    median) or the summed intensity of all spots, smooths it, and reports
    each image's value relative to the start. If that falls below
    `threshold` it asks scaling to exclude the images from there on
    (`exclude_images`), unless fewer than `min_kept` of the scan would be
    left.
- **Model predictions:** a plugin's manifest can name a `paramsProviders`
  function (`"module:function"`). With `models` (node id: model file) in
  `pipeline.run`, the run process calls it with (models by step name,
  output folder, samples) to get the steps' params (DiffraProc, machine
  learning).
- `pipeline/remote/remote_runner.py` is the older command line, with one
  argument per option, used by DiffraProc's remote runs.

- **The GUI** (rotation and TOF data, mode feature `pipeline`; `components/pipeline/`,
  `contexts/pipeline/PipelineContext.tsx`). The algorithm panel has two
  views, picked beside the logo (`AlgorithmViewToggle`):
  - **Pipeline** (`PipelineAlgorithmTabs`): the Pipeline tab
    (`PipelineSetupTab`) starts, loads and saves pipelines, and runs and
    follows them; its Input and Output are the images and processing folder,
    Processing Settings the host, and Input Parameters every other option
    (xia2's, TOF corrections, Mantid, export). Pipeline Graph is the graph
    (`GraphCanvas`): drag from a node's output to link it or to add a node,
    right-click for menus (add node, group, remove a link; a node's Show
    Tab in Details and Change node, which lists the other programs for its
    step, those that don't fit its links disabled (`replaceNode`): the node
    keeps its id and links, drops its params, and its Details tab switches
    to the new program). Right-clicking a Details tab offers Show Step in
    Pipeline, which picks its node in Pipeline Graph and centres on it
    (`pipeline/useShowNode.ts`, `StepTabMenu`); it flashes when a pipeline
    is loaded (`ProgressTabTrigger`'s `flash`, for updates too quick for a
    spinner; any tab with a spinner flashes when it stops, its `loading`).
    Done steps show in the logo's green: the Details tab headings are
    filled up to the last done tab, gaps included (`ScrollableTabsList`'s
    `fillCount`), and done graph nodes are outlined (`pipeline/useCompletedNodes.ts`): the open
    dataset's steps with results (root `completedSteps`, sent on loading a
    dataset and after each step), or with no dataset open the nodes the
    followed run finished. Pipeline Report
    (shown in every mode, disabled until a run has results; its heading
    flashes whenever the table or report changes) is the summary
    table and processing report;
    right-click a row to open its dataset here (switching to Details). The
    Pipeline and Pipeline Graph tabs are shown before import and in modes
    with pipelines.
  - **Data type**: Pipeline Graph's dropdown (`DataTypeSelect`; Rotation or
    Time of flight, `dataType` in `PipelineContext`) says what data the
    pipeline is for. It picks the nodes offered (`pipeline.node_types`), the
    backends' parameter forms, the Pipeline tab's TOF panels, the run's
    `experimentType` and, before import, the Details view's tabs. Templates
    and saved graph files record it (`ui.experimentType`; older files: TOF if
    they have nodes only TOF runs, `graph_type`), and loading one sets it.
    Changing it removes, after asking, the nodes the other type doesn't run
    (`nodeKinds`). An open dataset sets it and locks the dropdown
    (`usePipelineDataType`); a template or file for the other type is then
    refused.
  - **Details**: Import and a tab for each pipeline node, in pipeline order,
    as soon as a pipeline is loaded or a node added (before import too). Every
    node's tab can be opened at any time; its Run button waits until the step
    can run. A script node has a Script tab;
    `export_scaled` and `merge` open the Export tab. Rotation's Symmetry tab
    (`RotationSymmetryTab`; the `symmetry` node's, and after Integrate when the
    pipeline has no such node) runs dials.symmetry on the integrated
    files, and its Candidates table applies one (`apply_symmetry`, reindexing
    them; Scale and Export can then read either). Both steps' state target
    is `symmetry`, and integrating again resets it. Picking a node in the graph picks its tab.
  - **Images and the processing folder, as in Import:** a run's Images are
    image files and/or folders (`plan_datasets`): each folder, or the
    images picked from one folder, is one dataset. Importing sets them to
    what was imported (`imageInputs` state, from `_after_import`, or the
    folders of `file.import_folders`, which imports each folder's images,
    as dxtbx recognises them, as its own file). The processing folder is
    one setting for both views (Import's Processing Folder, the Pipeline tab's
    field; `file.set_processing_dir`, `processing_dir` on the server), and
    the client asks for it before anything is imported or run. Import's
    Browse and Folders only pick the images (`pipeline.browse` field
    `importImages`, which replaces the Pipeline tab's; its Add Images/Add
    Folder add to them). Nothing is imported until a run, which imports
    them itself, or the Import button (Import's Import, the Pipeline tab's
    Import Data; `useImportInputs`,
    `file.import_inputs {paths, processingDir}`: one file per folder, picked
    images grouped by theirs; `imageInputs` sent once, after all of them),
    to run steps in the Details view and set what needs the data. A local
    run starts from that import when its images are the same
    (`reuse_imports`), and the viewers keep their images
    (`_show_run_step`); otherwise the run imports first. Controls that need
    the data (the TOF range, the range and debug image sliders) are greyed
    out with "Import data to enable" until a dataset is open (`NeedsData`).
    Before import the pipeline's data type
    gives the Details tabs, and `pipeline.apply_params {experimentType}`
    fills them for that type. Not for remote hosts, whose folder is on the
    host. The server still accepts a blank folder
    (processing beside the first images) from older clients and scripts.
    Each import and each run makes its own `dv_<date>_<time>` folder in it
    (`processing/folders.py`, made with its parents), so a run never writes
    into an import's folder.
  - **A run shows its dataset as it goes:** after each step of a run on this
    computer (import, find spots, ...), its folder is opened as the current
    file, so the viewers show the images, then the spots, crystal and so on
    (`RunWatcher.on_step` → `_show_run_step`; the run writes the dataset's
    run record after every step). The pipeline being edited and the tabs'
    params are kept, not replaced by the folder's (`load_active_state(
    restore_pipeline=False)`). While a step shows the images already shown
    (the last step's, or those of the file open when the run started: the
    same image templates and numbers of experiments and images,
    `_shown_images`), it sends its reflections and the reciprocal lattice
    viewer's experiment in place (`reload_images=False`), so the viewers keep
    their images, mask and view; a step with no reflections yet (e.g. the
    import) clears those shown (`reflections.clear`, e.g. spots found before
    the run). Other images are reloaded.
    Opening another file stops this for the run.
  - **One set of params:** a step tab edits its node. A pipeline's node
    params fill the tabs first (`pipeline.apply_params`, sent again for each
    dataset); after that (`paramsApplied`) each tab value that differs from
    what was filled is written to the node (`RotationPipelineSync`; values
    with several items joined by newlines). For a non-DIALS node the
    params are the tab's `backendArgs`. Unit cell and space group are Pipeline
    Setup's processing inputs, which the Index tab shows (kept when a
    dataset is reset). Each step tab runs with its node's program, when
    the Details view can run it (not XDS scale or CCP4 export).
  - **Node params at run time:** `run.py` turns each node's params into
    `.phil` lines (DIALS nodes: full paths, `node_phil`; XDS: keywords) put
    before the spec's `philOverrides` for that node.
  - **Reopening:** a folder whose record has steps after import sends its
    pipeline (`recordPipeline`, `pipeline_from_record`: the engine's steps
    up to the last that ran, with their params and programs, and the
    record's script nodes), which replaces the one in the GUI. Runs started
    from DiffraView record `origin.app` `diffraview`, so the Import tab shows
    no other app's pipeline for them; DiffraProc's (and
    `remote_runner.py`'s) record `diffraproc`. The local run that made the
    folder (`.diffraview/<run>/status.json` in it or its parent,
    `runs.folder_run`) is followed as if attached, so the Pipeline tab's log,
    Pipeline Report and each node's log (tabs with no step of their own)
    come back; not while another run is going on. The report is read after
    the viewers load, so its tab shows a spinner until then
    (`pipeline` state `summaryLoading`).
    A run that had already ended keeps its recorded state and time.

#### TOF pipelines
TOF data (mode feature `pipeline` in `TOFMode`; not Laue) has its own chain
(`graph_chain.TOF_CHAIN_STEPS`): import, find spots, index, refine,
integrate (`dials.tof_integrate`), `cosym`, `lambda_norm`, scale and export,
any prefix of it, with `cosym`, `lambda_norm` and scale optional (export
can follow integrate directly). Every step after
import is DiffraLib's DIALS backend for TOF (`backend_step.BackendStep`,
`pipeline/tof_steps.py`), with none of xia2's extras. The run's type is the
RunSpec's `experiment_type`; import fails if the images are another type.
The client sends the pipeline's data type (Pipeline Graph's dropdown, an
open dataset's; `usePipelineDataType`), which also picks the node types.

- The Pipeline tab's **TOF Range** (in Input Parameters; `TOFRangePanel`,
  `processingInputs.tofRange`, µs, within the open dataset's range, so only
  once data is imported): spot finding's `scan_range`, the images of each
  dataset in that range (`tof_steps.tof_scan_range`, from its imported.expt,
  when the step runs), or every Mantid step's `TofMin`/`TofMax`. The Details
  Find Spots tab's range is separate.
- The Pipeline tab's **Integration Corrections** (in Input Parameters; `TOFCorrectionsPanel`,
  `processingInputs.tofCorrections`) are `dials.tof_integrate`'s
  `corrections.*`: Lorentz, the incident spectrum (a vanadium run, less an
  empty run) and spherical absorption of the vanadium and the sample.
  The vanadium and empty runs are left out of the run's images (a folder
  holding them becomes its other images). Input Parameters' cell and space
  group go to `dials.index` (with `joint_indexing=False`), anomalous and
  resolution limits to `dials.scale`.
- **Symmetry** (the `cosym` node, as the SXD benchmark does it): with
  several runs, `dials.cosym` (`lattice_symmetry_max_delta=0.5`, and the
  acentric Laue group of a known space group), then `dials.reindex` to the
  known space group, or else `dials.symmetry laue_group=None
  systematic_absences.check=True` with the data's d_min. `dials.cosym`
  refuses one run, so one run gets `dials.reindex` or `dials.symmetry`
  alone. The outputs are `symmetrized.expt/.refl`.
- The Pipeline tab's **Export** (in Input Parameters; `TOFExportPanel`, `processingInputs.tofExport`,
  shown with an export node; node id `export_scaled`, as for rotation):
  `dials.export`'s format (SHELX `exported.hkl`, the default, or
  `exported.mtz`), intensity and the `mtz.partiality_threshold` /
  `mtz.min_isigi` filters (blank: DIALS' defaults), on the latest of
  scaled, `lambda_norm`, symmetrized and integrated reflections
  (`tof_steps.run_export`). The file is the step's `hkl` artefact, its log
  `dials.export_scaled.log`.
- `lambda_norm` (`dials.lambda_norm`) needs enough reflections to bin by
  wavelength, and `dials.scale` needs more than one run.
- **Mantid** (ISIS SXD only; DiffraLib README "Mantid"): find spots, index,
  refine and integrate can be Mantid nodes (`tof_steps.mantid_params_from_inputs`
  maps the Pipeline tab's inputs), and so can export. Templates: `tof_mantid`
  (Mantid to integrate, then DIALS' cosym, `lambda_norm`, scale and export)
  and `tof_mantid_only` (Mantid's `SaveReflections` straight after
  integrate; no scaling). Neither is offered without Mantid.
  - The same Integration Corrections go to a Mantid integrate node (vanadium
    and empty runs, Lorentz, the two spheres), but Mantid applies them to
    each whole run before integrating, not per shoebox; the panel says so.
  - The Pipeline tab's **Mantid** panel (`TOFMantidPanel`,
    `processingInputs.tofMantid`, shown with any Mantid node): a detector
    calibration file (`LoadParameterFile` on every run), Calibrate Panels
    (Mantid index fits the banks to the run with most indexed peaks; later
    Mantid steps load it), Index Runs (each alone, or one cell for all; both
    need the cell to calibrate or share it) and the vanadium's Rebunch and
    SmoothData. Mantid's default SXD geometry is off for some banks (on
    gly-ala bank 4 indexed 25 of 224 spots), so give a calibration or
    calibrate the panels.
  - The cell goes to Mantid index (`a`...`gamma`) and the space group's
    centring to `ReflectionCondition`. Export formats are SHELX, Jana, GSAS
    and Fullprof (`MinIntensOverSigma` from Min I/σ); MTZ is DIALS only.
  - A node's own params (`PeakRadius` etc.) are Mantid's properties, as
    `name=value` lines. Its default spheres are for NaCl; larger cells need
    smaller ones (gly-ala: 0.155, 0.16, 0.2 Å⁻¹).
- With a pipeline, the Details view has a tab per node, in order: find
  spots, index, refine and integrate keep their TOF tabs, synced with
  their nodes as rotation's are ("One set of params";
  `tof_laue/ToFLauePipelineSync.tsx`, args built in `tofLaueStepArgs.ts`;
  not find spots' TOF range, nor integrate's wavelength range when it is
  the whole range). Unit cell and space group are Input Parameters', and
  the Integrate tab's corrections are Integration Corrections': the tab
  follows them, except once they are edited in it (from opening Apply
  Corrections until the Pipeline tab's change, another dataset opens or a
  run starts), when they go to the Pipeline tab. Nodes with no step tab
  get a `PipelineNodeTab` (program, status, metrics, outputs and the node's
  log for the followed run, `nodeLogs` in the `pipeline` state).
- Symmetry, Wavelength Normalisation, Scale and Export are step tabs too
  (`tof_laue/ToFLaueLaterStepTab.tsx`, fields in `tofLaueLaterSteps.ts`,
  state in `ToFLaueLaterStepContexts.tsx`), with or without a pipeline.
  Each runs its step alone on the open dataset (`workflow.run` with
  `cosym`, `lambda_norm`, `scale` or `export_scaled`, state targets of the
  same names), saves and loads `.phil` files and links to the DIALS
  program's documentation. The step-by-step TOF workflow is DiffraLib's
  (`default_pipeline`): integrate, then these four in place of rotation's
  symmetry, apply_symmetry and export. Symmetry runs the same commands as
  the pipeline's node (`tof_steps.symmetry_commands`, with the Pipeline
  tab's space group; `processing/backend.py` `_run_symmetry`), logged to
  `cosym.log`. Export reads the latest of scaled, `lambda_norm`,
  symmetrized or integrated files and asks where to save. Their outputs
  never become the current files (`KEEP_CURRENT_FILES`): the viewers show
  the latest crystals (above). Fields that are the Pipeline tab's (the
  space group; Scale's anomalous and resolution limits; all of Export's)
  edit it, so pipeline runs and the tab agree; the others are node params
  as for the other tabs.

### Message protocol
The client and server exchange JSON over a WebSocket
(`src/diffraview/protocol.py`, `client/src/lib/protocol.ts`).

- Client to server: `{"channel": "server", "type": "workflow.run", "payload": {"step": "find_spots", "backend": "DIALS", "args": {...}}}`.
  Types are grouped by namespace (`session.`, `file.`, `workflow.`, `planner.`,
  `rlv.`, ...); each is handled by a method decorated with `@command` in
  `src/diffraview/handlers/`.
- Server to client: `{"channel": "gui", "type": "state.update", "target": "find_spots", "params": {...}}`
  updates the state of a tab or viewer. Other types are `session.error`,
  `session.clear_experiment`, `session.lost_connection` and
  `session.capabilities`.
- `session.capabilities`, sent once a dataset is loaded, lists the programs
  available and the steps each can run, and the mode's viewers and features.
  The client uses it to choose which algorithm tabs and viewer tabs to show.
- The embedded viewers send the same `{"channel": "server", "type", "payload"}`
  messages, and the server sends them `{"channel": "<viewer>", "type", "payload"}`
  (`send_viewer`), or msgpack `{"type", "payload"}` for image and mesh data
  (`send_binary`).
- Pipeline runs use `pipeline.*` and the `pipeline` state target
  (`handlers/pipeline.py`, `PipelineState` in `protocol.ts`):
  - `pipeline.run {pipeline | nodes, edges, imageDirs (image files and/or
    folders), workDir (the processing folder; the run gets its own
    `dv_<time>` folder in it), host,
    philOverrides, processingInputs,
    smallMolecule, models, predictSamples,
    experimentType, resumeRun, detailsSteps}` starts a run and follows it
    (`resumeRun`: a failed or stopped run's id, see "Resuming a run";
    `detailsSteps`: `ask`, `reuse` or `ignore`, see "After steps run in the
    Details view"); `philOverrides` and
    `models` are keyed by node id. `experimentType` (`ROTATION`, `TOF`;
    default `ROTATION`) picks the chain (see "TOF pipelines").
    `pipeline.cancel {runId}` stops it (default: the followed run).
  - `pipeline.node_types {experimentType}` (`nodeTypes`: StepSpec JSON with
    `nodeId` and `available`, for that type, default the open dataset's;
    `backendParams`, as `session.capabilities`', for that type;
    `templates`: `[{id, name, description, available, reason,
    experimentType}]`, a template for another type than the open
    dataset's unavailable; `nodeTypesFor`; `nodeKinds`: `{type:
    ["kind:program"]}` of each type),
    `pipeline.load_template {id}` (`graph`, `graphPath` null),
    `pipeline.load_graph {paths}` (`graph`, `graphPath`, `graphInputs`) and
    `pipeline.save_graph {pipeline, inputs, paths}` (`graphPath`).
  - Saved inputs: Save Pipeline asks whether to include the Pipeline tab's
    images, processing folder and host (`inputs`
    `{images, processingFolder, host}`, kept in the file's `ui.inputs`).
    Loading a file with them sends `graphInputs` (taken out of `graph`) and
    asks whether to use them, as they are then imported; otherwise Pipeline
    Setup's are kept.
  - Templates: Load Pipeline's menu lists the built-in pipelines in
    `pipeline/templates/` (listed in `graph_chain.TEMPLATES`), then From
    file… for a file dialog. xia2 DIALS is xia2's `dials` pipeline (DIALS from
    spot finding to export); xia2 XDS (3dii) is xia2's `3dii` pipeline: XDS
    spot finding, indexing, integration (no DIALS refinement; integrate ends
    with CORRECT) and scaling (pointless's space group, CORRECT in it,
    XSCALE, the CC1/2 cutoff), then CCP4's aimless, ctruncate and freerflag
    (DiffraLib README, "XDS" and "CCP4"). A template node's `ui.fallback` is
    the program it loads with when its own isn't here: without CCP4 the
    export is DIALS'. xia2 DIALS has a Symmetry node before its scale, and
    the Pipeline tab's options default to xia2's (the resolution cutoff sets
    the XDS scale's `cc_half`). A
    template whose programs aren't installed is shown disabled with the
    reason. TOF (DIALS) is the TOF chain below.
  - `pipeline.list_runs`, `pipeline.attach {runId}`, `pipeline.detach` and
    `pipeline.forget {runId}` list started runs, follow one, stop following,
    and remove one from the list.
  - `pipeline.list_hosts`, `pipeline.add_host {name, hostname, user, port,
    sshKeyPath, remotePython, remoteSetup, slurm}`, `pipeline.list_scripts`
    (each with its `spec`), `pipeline.browse {field, title, directory,
    multiple}`. The client asks for node
    types, scripts, hosts and runs on connecting.
  - `pipeline.apply_params {pipeline, seq}` fills the step tabs from the
    nodes' params (`state.update` per tab, `root` `backendArgs`), then
    `paramsApplied: seq`.
  - The followed run's state is `{run, datasets, activeStep, stepResults,
    log, nodeLogs, summary, error}` (steps named by `node`; `nodeLogs` the
    active (or opened folder's) dataset's log of each node, its last 2000 lines); an update carries only what changed, and a
    reconnecting client is sent all of it. Other updates are `runs`, `hosts`,
    `hostAdded`, `scripts`, `nodeTypes`, `graph`, `graphPath`, `browsed`,
    `recordPipeline` (sent when a folder is opened) and
    `paramsApplied`.
- Each connection sends `session.connect {id}` (`gui` or the viewer's name).
  The GUI also sends `restore: true`: once the viewers are connected too, the
  server sends the open dataset again (`load_active_state`), so a reloaded
  page shows it and the pipeline's data type stays locked to it. File > Close
  All (`file.close_all`) closes every open dataset (their folders are kept),
  e.g. to build a pipeline for another data type; it cancels a restore in
  progress but not a running step.
  If another window connects with the same id, for example a second browser
  tab, the server sends to the new one and closes the old one with code 4001.
  The old window then shows a message saying it was opened elsewhere.

### Parameter checks
DIALS evaluates numeric parameter values as Python expressions (e.g.
`gain=__import__('os').getpid()` runs), and its `output.*` parameters write
files anywhere. So nothing from the client reaches a DIALS program unchecked:

- WebSocket connections are only accepted from pages served from this machine
  (`localhost`, `127.0.0.1`, `[::1]` on any port) or the packaged Electron app
  (`file://`), and from clients sending no `Origin` (not browsers, e.g. the
  tests); `static_files.origin_allowed`.
- The `args` of `workflow.run` are checked before
  the step's `_prepare_*` hook adds DiffraView's own (masks, export files):
  `Backend.check_args`, for DIALS `diffralib.dials.params`. Each name must
  be one of the program's parameters (from its `phil_scope`), given in full or
  as a unique dotted suffix as DIALS allows. `output.*`, path-typed and mask
  lookup parameters are refused, except input files listed in `_INPUT_PATHS`
  (which must exist). Values are matched against the parameter's type with
  regular expressions (numbers, whole numbers, lists of them, True/False,
  choices, plain text, space groups), never evaluated, and characters that
  would change the Phil (newlines, braces, quotes, `=`, `$`, ...) are refused.
  A rejected parameter fails the step with the reason in its log. A
  parameter that DIALS lets repeat (e.g. `spotfinder.filter.untrusted.circle`)
  can be given a list of values, each checked and passed as its own
  `name=value`; any other parameter can only be given once. Parameters naming
  files DIALS writes or loads (`_FILE_SUFFIXES`) are refused. XDS
  parameters are checked by `diffralib.xds.inp` (a keyword list per step;
  `LIB=`, file and `JOB=` keywords are refused), Mantid's by
  `diffralib.mantid.params` (numbers, True/False, choices, and existing
  vanadium/empty run files).

### Advanced options
Parameters a tab has no control for are added through a search box, in
every rotation and TOF/Laue algorithm tab (mode feature `param_search`). It
offers the parameters of the program the tab runs (e.g. `dials.tof_integrate`),
except those the tab sets itself and the mode's `hidden_params()` (e.g. the TOF
range sliders' `spotfinder.scan_range` and `wavelength_range`, stills and
cluster options, and the other polychromatic type's spot finding options).
Before import, the pipeline's data type (`experimentType` in
`workflow.param_definitions`) picks the program and mode.
Typing part of a name suggests matching parameters, Tab or Enter picks one, or type `name=value`. Its value is then checked as the server would (`paramValueError`), with True/False and choices
suggested, and the option is kept editable.
Options are a list of `{path, value}`, so repeatable parameters can be added
more than once; Run sends a repeated path as a list, Save writes each as a
`path = value` line, and Load returns them as the same list (unknown keys are
kept and shown as invalid).

### Plugins
A plugin is a folder with a `diffraview-plugin.json` manifest and built web
pages, loaded from the Plugins menu or with `--plugin DIR`
(`plugin_manager.py`). DiffraView serves the folder on port 50030 and shows
its pages in iframes. Manifest entries, all paths in the folder:

- `name`; at least one of `viewerEntry`, `actionsEntry` and `viewerTabs`.
- `actionsEntry`: replaces the algorithm panel while the plugin is picked in
  the Plugins menu; the pipeline graph is then a viewer tab. `viewerEntry`
  likewise replaces the viewer tabs; without it DiffraView's viewers stay.
- `viewerTabs`: `[{"id", "label", "entry"}]`, tabs added after DiffraView's
  viewer tabs while the plugin is loaded (tab id `plugin:<id>`).
- `logo`, `logoLight`, `server` and `paramsProviders`: see CLAUDE.md and
  "Pipelines" (model predictions).

Plugin pages can't reach DiffraView's WebSocket; they and DiffraView
exchange `{"channel": "diffraview_plugin", "command", ...}` by `postMessage`
(`hooks/usePluginHostRequests.ts`, `usePluginIframeTheme.ts`). DiffraView
accepts messages only from the plugin's origin and posts only to its
iframes.

- To the plugin: `update_theme {theme}`; `pipeline.graph {pipeline,
  pipelineLoads, selectedNode, nodeTypes, running, setup: {imageDirs,
  workDir, host, processingInputs}}` (`pipelineLoads` counts the pipelines
  loaded, made or reopened, not edits), `pipeline.status {run, activeStep, datasets, error}`
  and `pipeline.results {stepResults, summary}`, each sent when it changes.
- From the plugin: `pipeline.hello` (send the three `pipeline.*` messages
  now; a page sends it once loaded), `pipeline.select_node {node}`,
  `pipeline.annotate {nodes: {id: {optimised, model, metricLinks: {node:
  [metric]}}}}` (drawn on the graph under each optimised node: its model,
  and dashed links to the nodes whose metrics it is scored on; replaced by
  each message, cleared when the pipeline is replaced),
  `pipeline.set_plugin_data {data}` (kept in the pipeline as
  `ui.plugins[<plugin name>]`, so saved and loaded with its file; `null`
  removes it; a plugin restores its state from it when `pipelineLoads`
  changes),
  `pipeline.run {models, predictSamples}` (runs the pipeline with Pipeline
  Setup's inputs and the plugin's model predictions), `pipeline.cancel` and
  `open_processing_folder {folder}` (switches back to DiffraView and opens
  the folder).

### Adding a viewer, mode or backend
- **Viewer tab**: add a `Trigger` and `Panel` in
  `client/src/components/viewers/` and register them in `registry.ts`, then
  list the viewer in the `viewers` of the modes that show it.
- **Mode**: subclass `ExperimentMode`, provide `_<step>_output_params` for
  each step and the methods the base leaves to each mode,
  set `viewers` and `features`, and return it from `create_mode`.
  Handlers for mode-only tools declare `@command(..., requires="<feature>")`;
  add `optional=True` to ignore the message, rather than report an error,
  for modes without the feature.
  On the client, copy a mode's `components/<mode>/` and `contexts/<mode>/`
  folders (its `<Mode>AlgorithmTabs`, tabs, `<Mode>ReflectionTable` and the
  `<Mode>Mode.tsx` providers and state hook), then add the mode to
  `client/src/lib/modes.ts`, `components/modes.tsx`, `AppProviders.tsx` and
  the `modeStates` in `RootContext.tsx`.
- **Backend**: implement `diffralib.backend.Backend` (`supports`, `build`,
  `collect`, `log_file(s)`, `check_params`) in DiffraLib, wrap it in
  DiffraView's `Backend` in `get_backend`, and add it to
  `available_backends`.

## Roadmap
- [x] Complete reduction workflow for neutron time-of-flight Laue data using DIALS
- [x] Desktop Electron app
- [ ] Complete reduction workflow for X-ray rotation data using DIALS (in development)
- [ ] Complete reduction workflow for X-ray rotation data using XDS (in development)
- [ ] Complete reduction workflow for neutron time-of-flight Laue data using Mantid (in development)
- [ ] Deployment in CCP4 Cloud
- [ ] Shared sessions between multiple users


