"""Pipeline runs (state target `pipeline`; README "Pipelines")."""

from __future__ import annotations

import asyncio
import contextlib
import glob
import json
import logging
import os
import posixpath
import shutil
import subprocess

from diffralib import record as lib_record
from diffralib.kinds import ExperimentType

from ..backends.dials.phil import PHIL_TABS, params_from_args
from ..backends.dials.xia2 import xia2_log, xia2_summary
from ..dialogs import select_paths, select_save_path
from ..execution import runs
from ..execution.hosts import LOCAL, LocalHost, get_host
from ..pipeline.graph_chain import (
    GRAPH_TYPE_KEY,
    GRAPH_TYPES,
    TEMPLATE_TYPES,
    add_symmetry_node,
    check_pipeline,
    graph_pipeline,
    graph_type,
    list_scripts,
    load_template,
    node_kinds,
    node_types,
    pipeline_from_record,
    pipeline_templates,
    read_graph,
)
from ..pipeline.import_step import imported_expt_path
from ..pipeline.pipeline_runner import plan_datasets
from ..pipeline.pipeline_walker import RECORDED_PARAMS
from ..pipeline.processing_inputs import ProcessingInputs
from ..pipeline.remote import remote_config, ssh_executor
from ..pipeline.run_spec import RunSpec, resume_entries, spec_path
from ..processing.backend import extra_result
from ..processing.folders import default_root, image_files, new_processing_dir
from ..processing.steps import EXTRA_STEP_IDS, StepId
from ..router import Run, command

logger = logging.getLogger(__name__)

PIPELINE = "pipeline"

# Pipeline Setup's switches (SweepPrepOptions fields, wire name -> field)
SWEEP_PREP_FIELDS = {
    "detectBlanks": "detect_blanks",
    "removeBlanks": "remove_blanks",
    "estimateGain": "estimate_gain",
    "searchBeamCentre": "search_beam_centre",
    "checkIndexingSymmetry": "check_indexing_symmetry",
}


def data_type(value: str | None) -> ExperimentType:
    """The pipeline's experiment type: TOF, or rotation (anything else, or nothing)."""
    return ExperimentType.TOF if value == ExperimentType.TOF.value else ExperimentType.ROTATION


def backend_params(experiment_type: ExperimentType) -> dict:
    """Parameters of each backend with forms of its own (as capabilities'
    `backendParams`), for the step tabs before import."""
    from ..app_types import ExperimentType as AppExperimentType
    from ..app_types import SoftwareBackend
    from ..backends import available_backends, get_backend

    app_type = AppExperimentType(experiment_type.value)
    result = {}
    for name in available_backends():
        if name == SoftwareBackend.DIALS:
            continue
        backend = get_backend(name)
        result[name.value] = {
            step.value: backend.param_definitions(step, app_type, ())
            for step in StepId
            if backend.supports(step, app_type)
        }
    return result


def without_files(image_dirs: list[str], excluded: set[str]) -> list[str]:
    """image_dirs without excluded (e.g. a TOF vanadium run); a folder holding
    one becomes its other image files."""
    if not excluded:
        return image_dirs
    result = []
    for path in image_dirs:
        if os.path.isdir(path) and any(os.path.dirname(e) == os.path.abspath(path) for e in excluded):
            result += [f for f in image_files(path) if os.path.abspath(f) not in excluded]
        elif os.path.abspath(path) not in excluded:
            result.append(path)
    return result


def spec_from_payload(
    msg: dict,
    run_id: str,
    local: bool,
    params_provider: str | None,
    experiment_type: ExperimentType = ExperimentType.ROTATION,
) -> RunSpec:
    """The RunSpec of a pipeline.run payload. ValueError, for the user, if it
    can't run."""
    if msg.get("pipeline"):
        pipeline = check_pipeline(
            read_graph(msg["pipeline"]), check_installed=local, experiment_type=experiment_type
        )
    else:
        pipeline = graph_pipeline(
            msg.get("nodes") or [], msg.get("edges") or [], check_installed=local
        )
    image_dirs = [d for d in (msg.get("imageDirs") or []) if d]
    if not image_dirs:
        raise ValueError("No images to process.")
    # Each run gets its own folder in the processing folder (beside the images by default)
    root = (msg.get("workDir") or "").strip()
    if not root:
        if not local:
            raise ValueError("Choose a processing folder on the remote host.")
        root = default_root(image_dirs)
    work_dir = new_processing_dir(root) if local else new_processing_dir(
        root, lambda _path: False, posixpath.join
    )
    inputs, problems = ProcessingInputs.from_wire(msg.get("processingInputs")).validate(
        check_files=local
    )
    if problems:
        raise ValueError("\n".join(problems))
    if local:
        image_dirs = without_files(image_dirs, inputs.correction_files())
        if not image_dirs:
            raise ValueError("No images to process besides the incident and empty runs.")
    models = {n: path for n, path in (msg.get("models") or {}).items() if pipeline.has_node(n)}
    if models and not params_provider:
        raise ValueError("Model predictions need a plugin that provides them.")
    sweep_prep = {name: bool(msg[key]) for key, name in SWEEP_PREP_FIELDS.items() if key in msg}
    return RunSpec(
        run_id=run_id,
        work_dir=work_dir,
        image_dirs=image_dirs,
        pipeline=pipeline.to_json(),
        phil_overrides={
            n: text for n, text in (msg.get("philOverrides") or {}).items() if pipeline.has_node(n)
        },
        resolution_cutoff=msg.get("resolutionCutoff") is not False,
        small_molecule=bool(msg.get("smallMolecule")),
        sweep_prep=sweep_prep,
        inputs=None if inputs.is_default else inputs.to_wire(),
        models=models,
        params_provider=params_provider if models else None,
        predict_samples=max(1, int(msg.get("predictSamples") or 1)),
        experiment_type=experiment_type.value,
        extras_as_nodes=True,
    )


def resume_spec(host, spec: RunSpec, run_id: str) -> None:
    """Makes spec resume run_id where it stopped: same folder, skipping the
    nodes that succeeded and are unchanged (run_spec.resume_entries).
    ValueError, for the user, if it can't (blocking)."""
    entry = runs.load_runs().get(run_id)
    if entry is None or entry["host"] != host.name:
        raise ValueError("The run to resume is not listed for this host.")
    if entry.get("state") == runs.RUNNING:
        raise ValueError("The run to resume is still running.")
    old_text = host.read_file(spec_path(entry["runDir"], host.paths))
    status = runs.read_status(host, entry)
    if not old_text or status is None:
        raise ValueError("The run to resume has no spec or status file.")
    old = RunSpec.from_json(json.loads(old_text))
    if old.image_dirs != spec.image_dirs or old.experiment_type != spec.experiment_type:
        raise ValueError("The images have changed since that run: start from the beginning.")
    if host.paths.dirname(old.work_dir) != host.paths.dirname(spec.work_dir):
        raise ValueError(
            "The processing folder has changed since that run: start from the beginning."
        )
    spec.work_dir = old.work_dir
    spec.resume = resume_entries(old, status, spec.load_pipeline(), spec.phil_overrides)


def _open_files_of_plans(file_manager, spec: RunSpec) -> list:
    """(plan, open file) for each dataset of spec whose images an open file has imported."""
    imported = {}
    # The selected file last, so it's the one used if several have the images
    files = sorted(file_manager.active_files.values(), key=lambda f: f is file_manager.selected_file)
    for active_file in files:
        expt = active_file.step_output(StepId.IMPORT, "expt")
        if expt and os.path.isfile(expt):
            imported[frozenset(_image_paths(active_file.file_paths))] = active_file
    if not imported:
        return []
    found = []
    for plan in plan_datasets(spec.image_dirs, spec.work_dir):
        images = []
        for path in plan.image_paths:
            folder = os.path.dirname(path)
            if path.endswith("*") and os.path.isdir(folder):
                images += image_files(folder)
            else:
                images.append(path)
        active_file = imported.get(frozenset(map(os.path.abspath, images)))
        if active_file is not None:
            found.append((plan, active_file))
    return found


def _image_paths(paths: list[str]) -> list[str]:
    """Absolute paths of the images, a folder's image template (e.g.
    centroid_####.cbf, as a reopened folder has) as its files."""
    found = []
    for path in paths:
        if "#" in os.path.basename(path):
            found += sorted(glob.glob(path.replace("#", "[0-9]")))
        else:
            found.append(path)
    return [os.path.abspath(p) for p in found]


def reuse_imports(file_manager, spec: RunSpec) -> None:
    """Datasets whose images an open file has imported start from a copy of
    its imported.expt (spec.resume), so the run doesn't import them again."""
    pipeline = spec.load_pipeline()
    if not pipeline.has_node("import") or pipeline.node("import").implementation != "dials":
        return
    for plan, active_file in _open_files_of_plans(file_manager, spec):
        if "import" in spec.resume.get(plan.name, {}):
            continue
        os.makedirs(plan.output_dir, exist_ok=True)
        target = imported_expt_path(plan.output_dir, plan.name)
        shutil.copyfile(active_file.step_output(StepId.IMPORT, "expt"), target)
        log_path = os.path.join(active_file.processing_dir, "dials.import.log")
        log = ""
        if os.path.isfile(log_path):
            with open(log_path, errors="replace") as f:
                log = f.read()
            shutil.copyfile(log_path, os.path.join(plan.output_dir, "dials.import.log"))
        spec.resume.setdefault(plan.name, {})["import"] = {
            "step": "import",
            "node": "import",
            "dataset": plan.name,
            "output_files": {"imported.expt": target},
            "output_metrics": {},
            "log_text": f"Imported in {active_file.processing_dir}; not imported again.\n\n{log}",
            "ok": True,
        }


# Steps of the Details view a run can start from: node id -> engine step name
_DETAILS_STEPS = {
    StepId.IMPORT: "import",
    StepId.ESTIMATE_GAIN: "estimate_gain",
    StepId.FIND_SPOTS: "spotfinder",
    StepId.DETECT_BLANKS: "detect_blanks",
    StepId.SEARCH_BEAM_POSITION: "search_beam_position",
    StepId.INDEX: "indexer",
    StepId.CHECK_INDEXING_SYMMETRY: "check_indexing_symmetry",
    StepId.REFINE: "refiner",
    StepId.INTEGRATE: "integrator",
}
# The engine's file labels of each step's expt and refl
_DETAILS_LABELS = {
    StepId.IMPORT: ("imported.expt", None),
    StepId.ESTIMATE_GAIN: ("imported.expt", None),
    StepId.FIND_SPOTS: ("imported.expt", "strong.refl"),
    StepId.DETECT_BLANKS: ("imported.expt", "strong.refl"),
    StepId.SEARCH_BEAM_POSITION: ("imported.expt", "strong.refl"),
    StepId.CHECK_INDEXING_SYMMETRY: ("indexed.expt", "indexed.refl"),
    StepId.INDEX: ("indexed.expt", "indexed.refl"),
    StepId.REFINE: ("refined.expt", "refined.refl"),
    StepId.INTEGRATE: ("integrated.expt", "integrated.refl"),
}


def details_steps(pipeline, active_file) -> list[StepId]:
    """The first nodes of pipeline that active_file has results of, from the
    same program, each reading only from the ones before it."""
    done: list[StepId] = []
    for node_id in pipeline.order():
        step_id = next((s for s in _DETAILS_STEPS if s.value == node_id), None)
        if step_id is None:
            break
        step = active_file.steps[step_id]
        # Refine reads reindex's files if it ran
        if step_id == StepId.INDEX and active_file.steps[StepId.REINDEX].outputs is not None:
            step = active_file.steps[StepId.REINDEX]
        sources = {e.source for e in pipeline.inputs_of(node_id)}
        if (
            step.outputs is None
            or step.backend is None
            or step.backend.value.lower() != pipeline.node(node_id).implementation
            or not sources <= {s.value for s in done}
        ):
            break
        done.append(step_id)
    return done


def details_offer(file_manager, spec: RunSpec) -> dict | None:
    """{node, done} if a run could start after steps run in the Details view
    (not only the import, and not every node), else None."""
    pipeline = spec.load_pipeline()
    for _plan, active_file in _open_files_of_plans(file_manager, spec):
        done = details_steps(pipeline, active_file)
        rest = [n for n in pipeline.order() if n not in {s.value for s in done}]
        ran_here = any(active_file.steps[s].run is None for s in done if s != StepId.IMPORT)
        if len(done) > 1 and rest and ran_here:
            return {"node": rest[0], "done": [s.value for s in done]}
    return None


def reuse_details_steps(file_manager, spec: RunSpec) -> None:
    """Datasets an open file has processed start after its results of the
    pipeline's first nodes (details_steps), copied into the run's folder."""
    pipeline = spec.load_pipeline()
    for plan, active_file in _open_files_of_plans(file_manager, spec):
        os.makedirs(plan.output_dir, exist_ok=True)
        copied: dict[str, str] = {}
        entries = spec.resume.setdefault(plan.name, {})
        for step_id in details_steps(pipeline, active_file):
            if step_id == StepId.INDEX and active_file.steps[StepId.REINDEX].outputs is not None:
                source = StepId.REINDEX
            else:
                source = step_id
            files = {}
            for kind, label in zip(("expt", "refl"), _DETAILS_LABELS[step_id]):
                path = active_file.step_output(source, kind)
                if step_id == StepId.FIND_SPOTS and kind == "expt" and path is None:
                    path = active_file.step_output(StepId.IMPORT, "expt")
                if label is None or path is None:
                    continue
                if path not in copied:
                    target = os.path.join(plan.output_dir, f"{plan.name}_{step_id.value}_{label}")
                    shutil.copyfile(path, target)
                    copied[path] = target
                files[label] = copied[path]
            log = active_file.get_step_log(source)
            entries[step_id.value] = {
                "step": _DETAILS_STEPS[step_id],
                "node": step_id.value,
                "dataset": plan.name,
                "output_files": files,
                "output_metrics": extra_result(active_file.processing_dir, source)["metrics"],
                "log_text": f"Run in {active_file.processing_dir}; not run again.\n\n{log}",
                "ok": True,
                RECORDED_PARAMS: dict(active_file.steps[source].args),
            }


def _empty_state() -> dict:
    return {
        "run": None,
        "datasets": {"index": 0, "count": 1, "name": None},
        "activeStep": None,
        "stepResults": [],
        "log": "",
        "summary": None,
        "error": None,
    }


class PipelineHandlers:
    _pipeline_watcher: runs.RunWatcher | None = None
    # The followed run's dataset opened by _show_run_step
    _live_file_key: str | None = None
    # What the followed run last showed (_shown_images)
    _live_shown: tuple | None = None
    # The mask drawn before the run (polygons, stored), kept in each step's dataset
    _run_mask: tuple[list, bool] | None = None
    _pipeline_watch_task: asyncio.Task | None = None

    async def _pipeline_state(self, params: dict) -> None:
        await self.update_state(PIPELINE, params)

    async def _pipeline_error(self, error: str) -> None:
        await self._pipeline_state({"error": error, "summaryLoading": False})

    def resend_pipeline_state(self) -> None:
        """A reconnected client gets the followed run's state again."""
        if self._pipeline_watcher is not None:
            self.run_in_background(self._pipeline_state(dict(self._pipeline_watcher.state)))

    async def follow_folder_run(self, folder: str) -> None:
        """An opened folder's pipeline run (its log, report and node logs), unless
        a run is going on."""
        watcher = self._pipeline_watcher
        if watcher is not None and watcher.state.get("run", {}).get("state") == runs.RUNNING:
            await self._pipeline_state({"summaryLoading": False})
            return
        entry = await asyncio.get_running_loop().run_in_executor(None, runs.folder_run, folder)
        if entry is None:
            await self._pipeline_state({"summaryLoading": False})
            return
        self._follow(LocalHost(), entry, focus_dir=folder, summary_loading=True)
        await self._send_runs()

    async def show_xia2_report(self, run_dir: str, folders: list[tuple[str, str]]) -> None:
        """A loaded xia2 run's Pipeline Report, unless a run is going on."""
        watcher = self._pipeline_watcher
        if watcher is not None and watcher.state.get("run", {}).get("state") == runs.RUNNING:
            await self._pipeline_state({"summaryLoading": False})
            return
        try:
            summary = await asyncio.to_thread(xia2_summary, run_dir, folders)
        except Exception as e:  # noqa: BLE001 - the folders are still open
            logger.warning("No Pipeline Report for %s: %s", run_dir, e)
            summary = None
        log = await asyncio.to_thread(xia2_log, folders)
        self._stop_following()
        await self._pipeline_state({"summary": summary, "log": log, "summaryLoading": False})

    def _follow(
        self,
        host,
        entry: dict,
        show_steps: bool = False,
        focus_dir: str | None = None,
        summary_loading: bool = False,
    ) -> None:
        self._stop_following()
        self._live_file_key = None
        self._live_shown = None
        current = self.file_manager.selected_file
        self._run_mask = None
        if show_steps and current is not None and current.mask_polygons:
            self._run_mask = (list(current.mask_polygons), current.mask is not None)
        on_step = self._show_run_step if show_steps else None
        watcher = runs.RunWatcher(
            host, entry, self._pipeline_state, on_step, focus_dir, summary_loading
        )
        self._pipeline_watcher = watcher
        self._pipeline_watch_task = asyncio.create_task(self._watch(watcher))

    async def _watch(self, watcher: runs.RunWatcher) -> None:
        try:
            await watcher.watch()
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - e.g. ssh failing mid-run
            await self._pipeline_error(f"Lost track of the run: {e}")
        await self._store_run_mask()
        await self._send_runs()

    async def _show_run_step(self, folder: str, node: str) -> None:
        """A running pipeline's dataset in the viewers, as each of its steps finishes."""
        manager = self.file_manager
        key = self._live_file_key
        if key is not None and manager.get_current_file_key() != key:
            return  # Another file was opened since
        if not os.path.isfile(os.path.join(folder, lib_record.RECORD_FILENAME)):
            return
        try:
            before = self._live_shown if key is not None else _shown_images(manager)
            self._live_file_key = manager.replace_active_processing_folder(
                key, folder, "DIALS", file_key=key or os.path.basename(folder)
            )
            manager.add_additional_data_to_processing_reflections()
            if self._run_mask is not None and not manager.selected_file.mask_polygons:
                manager.selected_file.mask_polygons = list(self._run_mask[0])
            # The images already shown (the last step's, or the file imported
            # before the run): updated in place
            shown = _shown_images(manager)
            reload_images = before is None or shown is None or before != shown
            self._live_shown = shown
            if reload_images:
                await self.clear_experiment()
            await self.load_active_state(restore_pipeline=False, reload_images=reload_images)
        except Exception as e:  # noqa: BLE001 - the run goes on
            logger.warning("Could not show %s of %s: %s", node, folder, e)

    async def _store_run_mask(self) -> None:
        """Stores the carried-over mask in the run's dataset once the run has stopped writing it."""
        mask, self._run_mask = self._run_mask, None
        active_file = self.file_manager.selected_file
        key = self._live_file_key
        if mask is None or not mask[1] or key is None or active_file is None:
            return
        if active_file.file_key != key or active_file.mask is not None:
            return
        if not active_file.steps[StepId.IMPORT].outputs:
            return
        try:
            active_file.mask_polygons = list(mask[0])
            await active_file.store_mask()
            await self.send_mask_state()
        except Exception as e:  # noqa: BLE001
            logger.warning("Could not store the mask in %s: %s", active_file.processing_dir, e)

    def _stop_following(self) -> None:
        if self._pipeline_watch_task is not None:
            self._pipeline_watch_task.cancel()
        self._pipeline_watch_task = None
        self._pipeline_watcher = None

    def _followed_run_id(self) -> str | None:
        watcher = self._pipeline_watcher
        return watcher.entry["runId"] if watcher is not None else None

    async def _send_runs(self) -> None:
        listed = [runs.run_summary(e) for e in runs.load_runs().values()]
        followed = self._followed_run_id()
        for run in listed:
            run["followed"] = run["runId"] == followed
        listed.sort(key=lambda r: r.get("startedAt") or 0, reverse=True)
        await self._pipeline_state({"runs": listed})

    @command("pipeline.run")
    async def run_pipeline(self, msg):
        loop = asyncio.get_running_loop()
        try:
            host = get_host(msg.get("host"))
            local = isinstance(host, LocalHost)
            spec = spec_from_payload(
                msg,
                runs.new_run_id(),
                local,
                self.plugin_manager.params_provider,
                data_type(msg.get("experimentType")),
            )
            if msg.get("resumeRun"):
                await loop.run_in_executor(None, resume_spec, host, spec, msg["resumeRun"])
            if local:
                details = msg.get("detailsSteps")
                if details == "ask":
                    offer = await loop.run_in_executor(None, details_offer, self.file_manager, spec)
                    if offer is not None:
                        await self._pipeline_state({"detailsResume": offer})
                        return
                elif details == "reuse":
                    await loop.run_in_executor(
                        None, reuse_details_steps, self.file_manager, spec
                    )
                await loop.run_in_executor(None, reuse_imports, self.file_manager, spec)
            graph = None
            if "nodes" in msg:
                graph = {"nodes": msg["nodes"], "edges": msg.get("edges", [])}
            entry = await loop.run_in_executor(None, runs.launch, host, spec, graph)
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as e:
            await self._pipeline_error(str(e))
            return
        self._follow(host, entry, show_steps=local)
        await self._send_runs()

    @command("pipeline.cancel", run=Run.INLINE)
    async def cancel_pipeline(self, msg):
        run_id = msg.get("runId") or self._followed_run_id()
        entry = runs.load_runs().get(run_id or "")
        if entry is None:
            return
        host = get_host(entry["host"])
        stopped = await asyncio.get_running_loop().run_in_executor(None, runs.stop, host, entry)
        watcher = self._pipeline_watcher
        if watcher is not None and watcher.entry["runId"] == run_id:
            watcher.stopped = True
        elif stopped or entry.get("state") == runs.RUNNING:
            runs.update_run(run_id, state=runs.STOPPED)
            await self._send_runs()

    @command("pipeline.list_runs")
    async def list_pipeline_runs(self, msg):
        await asyncio.get_running_loop().run_in_executor(None, _refresh_local_runs)
        await self._send_runs()

    @command("pipeline.attach")
    async def attach_pipeline_run(self, msg):
        entry = runs.load_runs().get(msg.get("runId", ""))
        if entry is None:
            await self._pipeline_error(f"No run {msg.get('runId')!r}.")
            return
        try:
            host = get_host(entry["host"])
        except ValueError as e:
            await self._pipeline_error(str(e))
            return
        self._follow(host, entry)
        await self._send_runs()

    @command("pipeline.detach", run=Run.INLINE)
    async def detach_pipeline_run(self, msg):
        self._stop_following()
        await self._pipeline_state(_empty_state())
        await self._send_runs()

    @command("pipeline.forget")
    async def forget_pipeline_run(self, msg):
        run_id = msg.get("runId")
        if run_id and run_id == self._followed_run_id():
            self._stop_following()
            await self._pipeline_state(_empty_state())
        runs.forget_run(run_id)
        await self._send_runs()

    @command("pipeline.list_hosts")
    async def list_pipeline_hosts(self, msg):
        await self._send_hosts()

    async def _send_hosts(self) -> None:
        hosts = [{"name": LOCAL, "slurm": False}] + [
            {"name": h.name, "slurm": bool(h.slurm)} for h in remote_config.load_hosts().values()
        ]
        await self._pipeline_state({"hosts": hosts})

    @command("pipeline.add_host")
    async def add_pipeline_host(self, msg):
        name = (msg.get("name") or "").strip()
        hostname = (msg.get("hostname") or "").strip()
        try:
            if not name or not hostname or name == LOCAL:
                raise ValueError("A host needs a name (not 'local') and a hostname.")
            host = remote_config.RemoteHost(
                name=name,
                hostname=hostname,
                user=msg.get("user") or None,
                port=int(msg["port"]) if msg.get("port") else None,
                ssh_key_path=msg.get("sshKeyPath") or None,
                remote_python=msg.get("remotePython") or "python3",
                remote_setup=msg.get("remoteSetup") or None,
                slurm=msg.get("slurm") or None,
            )
            await asyncio.get_running_loop().run_in_executor(None, _check_host, host)
            remote_config.add_host(host)
        except (ValueError, RuntimeError, OSError) as e:
            await self._pipeline_error(str(e))
            return
        await self._send_hosts()
        await self._pipeline_state({"hostAdded": name})

    @command("pipeline.list_scripts")
    async def list_pipeline_scripts(self, msg):
        await self._pipeline_state({"scripts": list_scripts()})

    def _dataset_type(self) -> ExperimentType | None:
        """The open dataset's pipeline data type, if one is open."""
        current = self.file_manager.selected_file
        if current is None or current.experiment_type is None:
            return None
        return data_type(current.experiment_type.value)

    def _check_graph_type(self, pipeline) -> None:
        """Records the graph's data type in its ui; ValueError if the open
        dataset is of another type."""
        experiment_type = graph_type(pipeline)
        dataset = self._dataset_type()
        if dataset is not None and dataset != experiment_type:
            raise ValueError(
                f"This pipeline is for {experiment_type.value.lower()} data, "
                f"but the open dataset is {dataset.value.lower()} data."
            )
        pipeline.ui[GRAPH_TYPE_KEY] = experiment_type.value

    @command("pipeline.node_types")
    async def list_pipeline_node_types(self, msg):
        """The nodes for msg's experimentType (the graph's; else the open
        dataset's) and the templates (those for the open dataset's type, if any)."""
        loop = asyncio.get_running_loop()
        dataset = self._dataset_type()
        if "experimentType" in msg:
            experiment_type = data_type(msg.get("experimentType"))
        else:
            experiment_type = dataset or ExperimentType.ROTATION
        types = await loop.run_in_executor(None, node_types, True, experiment_type)
        templates = await loop.run_in_executor(None, pipeline_templates, True, dataset)
        params = await loop.run_in_executor(None, backend_params, experiment_type)
        await self._pipeline_state(
            {
                "nodeTypes": types,
                "backendParams": params,
                "templates": templates,
                "nodeTypesFor": experiment_type.value,
                # What each data type runs, for changing the graph's type
                "nodeKinds": {
                    t.value: sorted(f"{kind}:{program}" for kind, program in node_kinds(t))
                    for t in GRAPH_TYPES
                },
            }
        )

    @command("pipeline.load_template", status=PIPELINE)
    async def load_pipeline_template(self, msg):
        try:
            template_id = str(msg.get("id"))
            pipeline = load_template(template_id)
            pipeline.ui[GRAPH_TYPE_KEY] = TEMPLATE_TYPES.get(
                template_id, ExperimentType.ROTATION
            ).value
            self._check_graph_type(pipeline)
        except (OSError, ValueError) as e:
            await self._pipeline_error(str(e))
            return
        await self._pipeline_state({"graph": pipeline.to_json(), "graphPath": None})

    @command("pipeline.load_graph", run=Run.TASK, status=PIPELINE)
    async def load_pipeline_graph(self, msg):
        paths = select_paths(msg, "Open Pipeline", wildcard="Pipeline (*.json)|*.json")
        if not paths:
            return
        try:
            pipeline = await asyncio.get_running_loop().run_in_executor(
                None, _read_graph_file, paths[0]
            )
        except (OSError, ValueError) as e:
            await self._pipeline_error(f"Could not open {paths[0]}: {e}")
            return
        try:
            self._check_graph_type(pipeline)
        except ValueError as e:
            await self._pipeline_error(str(e))
            return
        if graph_type(pipeline) == ExperimentType.ROTATION:
            add_symmetry_node(pipeline)
        inputs = _saved_inputs(pipeline.ui.pop(SAVED_INPUTS, None))
        await self._pipeline_state(
            {"graph": pipeline.to_json(), "graphPath": paths[0], "graphInputs": inputs or None}
        )

    @command("pipeline.save_graph", run=Run.TASK, status=PIPELINE)
    async def save_pipeline_graph(self, msg):
        try:
            pipeline = read_graph(msg.get("pipeline") or {})
        except ValueError as e:
            await self._pipeline_error(str(e))
            return
        inputs = _saved_inputs(msg.get("inputs"))
        if inputs:
            pipeline.ui[SAVED_INPUTS] = inputs
        else:
            pipeline.ui.pop(SAVED_INPUTS, None)
        path = select_save_path(msg, "Save Pipeline", "pipeline.json", "Pipeline (*.json)|*.json")
        if path is None:
            return
        try:
            await asyncio.get_running_loop().run_in_executor(
                None, _write_graph_file, path, pipeline
            )
        except OSError as e:
            await self._pipeline_error(f"Could not save {path}: {e}")
            return
        await self._pipeline_state({"graphPath": path})

    @command("pipeline.apply_params")
    async def apply_pipeline_params(self, msg):
        """Fills the step tabs from a pipeline's node params; then
        `paramsApplied` (msg's seq), after which the tabs edit the nodes.
        Before import, the tabs are those of msg's experimentType."""
        from ..app_types import ExperimentType as AppExperimentType

        selected = self.file_manager.selected_file
        if selected is not None and (
            selected.mode is None or "pipeline" not in selected.mode.features
        ):
            return
        try:
            pipeline = read_graph(msg.get("pipeline") or {})
        except ValueError as e:
            await self._pipeline_error(str(e))
            return
        if selected is not None:
            backend_args = dict(selected.backend_args() or {})
            experiment_type = self.file_manager.get_experiment_type()
        else:
            backend_args = {}
            experiment_type = AppExperimentType(data_type(msg.get("experimentType")).value)
        for node in pipeline.nodes:
            if node.id in {s.value for s in EXTRA_STEP_IDS} and node.implementation == "dials":
                await self.update_state(node.id, {"args": dict(node.params)})
                continue
            if node.id not in PHIL_TABS or not node.params:
                continue
            args = {k: v.split("\n") if "\n" in v else v for k, v in node.params.items()}
            if node.implementation != "dials":
                backend_args[node.id] = dict(node.params)
                continue
            try:
                params = params_from_args(node.id, args, self.file_manager, experiment_type)
            except KeyError:
                continue
            await self.update_state(self.step_target(StepId(node.id)), params)
        await self.update_state("root", {"backendArgs": backend_args})
        await self._pipeline_state({"paramsApplied": msg.get("seq")})

    async def send_record_pipeline(self) -> None:
        """The opened folder's pipeline, for the graph and step tabs (modes
        with pipelines, folders where a step after import ran)."""
        selected = self.file_manager.selected_file
        if selected is None or "pipeline" not in selected.mode.features:
            return
        record = await asyncio.get_running_loop().run_in_executor(
            None, lib_record.load, selected.processing_dir
        )
        pipeline = pipeline_from_record(record)
        if pipeline is not None:
            await self._pipeline_state({"recordPipeline": pipeline.to_json()})

    @command("pipeline.browse", run=Run.TASK, status=PIPELINE)
    async def browse_for_pipeline(self, msg):
        paths = select_paths(
            msg,
            msg.get("title") or "Select",
            directory=bool(msg.get("directory")),
            multiple=bool(msg.get("multiple")),
        )
        if msg.get("field") == "workDir" and paths:
            # One processing folder for imports and runs
            self.processing_dir = paths[0]
            await self.update_state("root", {"processingDir": paths[0]})
        await self._pipeline_state({"browsed": {"field": msg.get("field"), "paths": paths}})


def _shown_images(manager) -> tuple | None:
    """(image templates, experiments, images) of the selected file, to tell
    whether a run's step shows the same images."""
    active_file = manager.selected_file
    if active_file is None:
        return None
    try:
        expt = active_file.current_expt_file or active_file.step_output(StepId.IMPORT, "expt")
        with open(expt) as f:
            imagesets = json.load(f).get("imageset") or []
        templates = tuple(i.get("template") or tuple(i.get("images") or ()) for i in imagesets)
        return (templates, manager.get_num_experiments(), manager.get_num_images())
    except Exception:  # noqa: BLE001 - not comparable: reloaded
        return None


# Pipeline Setup's images, processing folder and host, if saved with a pipeline
SAVED_INPUTS = "inputs"


def _saved_inputs(value) -> dict:
    """The valid parts of saved inputs ({images, processingFolder, host})."""
    if not isinstance(value, dict):
        return {}
    inputs = {}
    images = value.get("images")
    if isinstance(images, list) and images and all(isinstance(p, str) for p in images):
        inputs["images"] = images
    for key in ("processingFolder", "host"):
        if isinstance(value.get(key), str) and value[key].strip():
            inputs[key] = value[key].strip()
    return inputs


def _read_graph_file(path: str):
    with open(path) as f:
        return read_graph(json.load(f))


def _write_graph_file(path: str, pipeline) -> None:
    with open(path, "w") as f:
        json.dump(pipeline.to_json(), f, indent=2)


def _check_host(host: remote_config.RemoteHost) -> None:
    if host.local:
        return
    ssh_executor.check_connection(host)
    ssh_executor.check_remote_env(host)


def _refresh_local_runs() -> None:
    """Runs on this machine listed as running whose process has ended."""
    for run_id, entry in runs.load_runs().items():
        if entry.get("state") != runs.RUNNING:
            continue
        with contextlib.suppress(ValueError):
            host = get_host(entry["host"])
            if not isinstance(host, LocalHost):
                continue
            status = runs.read_status(host, entry)
            if status is None:
                continue
            if status["status"] != runs.RUNNING:
                state = {"finished": runs.FINISHED, "stopped": runs.STOPPED}.get(
                    status["status"], runs.FAILED
                )
                runs.update_run(run_id, state=state)
            elif not host.is_running(int(status.get("pid") or 0)):
                runs.update_run(run_id, state=runs.FAILED)
