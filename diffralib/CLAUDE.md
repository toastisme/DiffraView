## Overview
Shared step, pipeline and run record structures for DiffraView (this repository, `..`) and DiffraProc (/home/davidm/diffraction/gui/diffraproc). Its own package inside the DiffraView repo (moved from the separate diffralib repo, which is no longer used). See README.md.

## Layout
- `src/diffralib/`: `kinds.py` (ExperimentType, DataKind, Stage, ArtefactType, StepKind), `spec.py` (StepSpec, SpecRegistry), `pipeline.py` (Node, Edge, Pipeline; `PARAMS_SLOT` edges let an analysis script set a later step's params), `scripts.py` + `script_runner.py` (analysis scripts: declarations read without running them, run in their own process; README "Scripts"), `params.py` (PHIL text <-> flat params), `record.py` (diffraview_state.json v2; reads v1), `registry.py`, `catalogue.py` (node types an editor offers), `backend.py` (Backend: build commands, collect results; apps run them), `typescript.py` (generates DiffraView's `client/src/lib/diffralib.ts`).
- `src/diffralib/dials/`: DIALS specs, `backend.py` (DIALSBackend), `params.py` (parameter checks), DiffraView's default pipelines (node ids = DiffraView step ids), legacy folder recovery.
- `src/diffralib/xds/`: XDS specs and backend (`backend.py` builds `python -m diffralib.xds.driver`), `driver.py` (XDS.INP, images, running xds_par; CORRECT after integrate), `scale.py` (scale: pointless, CORRECT, XSCALE, CC1/2 cut), `convert.py` (XDS ↔ DIALS files, incl. XSCALE.HKL; imports DIALS inside its functions), `inp.py` (keyword parameters; scale's `OPTIONS`). README "XDS".
- `src/diffralib/ccp4/`: CCP4 export (pointless, aimless, ctruncate, freerflag): `tools.py` (finding CCP4, its environment, running a program), `driver.py`, `backend.py`, `specs.py`, `params.py`. README "CCP4".
- `src/diffralib/driver_backend.py`: base of the XDS and Mantid backends (one driver command per step).
- `src/diffralib/mantid/`: Mantid specs and backend (TOF SXD only), `driver.py` (DIALS Python: converts, runs Mantid's Python), `mantid_script.py` (Mantid's Python; no diffralib imports), `convert.py` (peaks JSON ↔ DIALS files), `params.py`. README "Mantid".
- `recipe/`: noarch conda package.

## Working rules
- No dependencies: never import dials, libtbx, numpy or torch here, except `dials/params.py`, `xds/convert.py`/`xds/driver.py` and `mantid/convert.py`/`mantid/driver.py`, which import DIALS inside their functions (the drivers run in the DIALS Python). `mantid/mantid_script.py` runs in Mantid's Python and must not import diffralib.
- Python must stay valid on 3.11. Test with the DIALS python: `PYTHONPATH=src /home/davidm/diffraction/dials/conda_base/bin/python -m pytest`.
- After changing an enum, a `to_json` or `SHAPES`, regenerate the client's file: `python -m diffralib.typescript ../client/src/lib/diffralib.ts`.
- The user does all commits, tags and pushes.
