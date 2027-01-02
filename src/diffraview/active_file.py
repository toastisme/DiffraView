from __future__ import annotations

import asyncio
import json

from os import remove
from os.path import basename, commonpath, dirname, isfile, join, realpath
from typing import Dict
from diffralib.params import command_line

from . import utils
from .algorithm_status import AlgorithmStatus
from .app_types import SoftwareBackend, Status
from .backends import available_backends, get_backend
from .backends.dials.mask import generate_mask, remove_mask
from .backends.dials.report import generate_report
from .model import ExperimentModel, ImageModel, ReflectionModel
from .modes import create_mode
from .processing import manifest
from .processing.backend import Backend
from .processing.steps import (
    KEEP_CURRENT_FILES,
    STEP_INPUT_FROM,
    STEP_INPUT_OPTIONS,
    STEP_WORKFLOW_STATE,
    SUCCEEDING_STEPS,
    StepId,
    StepInputs,
    StepOutputs,
    create_workflow,
)


def _inside(path: str, folder: str) -> bool:
    try:
        return commonpath([path, folder]) == folder
    except ValueError:  # Another drive (Windows)
        return False


class ActiveFile(ExperimentModel, ReflectionModel, ImageModel):
    """
    Manages all data relating to a file imported in the via the GUI
    """

    def __init__(
        self,
        file_dir: str | None,
        filenames: list[str] | None,
        file_key: str,
        software_backend: str,
        processing_dir: str,
    ) -> None:
        self.workflow_state = None
        self.processing_dir = processing_dir  # Where processing files are stored
        self.steps = create_workflow()
        self.descriptions = {}  # User-edited, by experiment index
        self.source = None  # The run the folder was made from (e.g. xia2)
        # Mask used to find spots ({"file", "polygons"}) and polygons drawn since
        self.mask = None
        self.mask_polygons = []
        self.mask_drawing = False  # A polygon is being drawn
        self.processed_by = None  # The app and pipeline that made the folder, if not DiffraView
        self.pipeline_backends = {}  # Backend of each node of the folder's pipeline
        # No new images given so ActiveFile must be processing folder
        if filenames is None:
            self._load_recorded_steps()
        self.file_dir = self.get_file_dir(file_dir)  # Where images are stored
        self.filenames = self.get_filenames(filenames)
        self.file_key = file_key
        # Backend for steps run without naming one
        self.software_backend = SoftwareBackend(software_backend)
        self._backends = {}
        self.experiment_type = None
        self.file_paths = [join(self.file_dir, filename) for filename in self.filenames]
        self.current_expt_file = None
        self.current_refl_file = None
        self.refl_indexed_map = None
        self.fmt_instance = None
        self.reflection_table_raw = None
        # Set once the experiment type is known, after import
        self.mode = None
        self.active_process = None
        self.last_algorithm_status = None
        self.last_algorithm_output = None
        self.current_experiment_viewer_expt_id = 0
        self.last_experiment_viewer_debug_settings = None
        self.command_history = {}

        if filenames is None:
            self.setup_state()

    def get_file_dir(self, file_dir: str | None) -> str:
        if file_dir is not None:
            return file_dir
        expt_json = self.get_expt_json(self.require_step_output(StepId.IMPORT, "expt"))
        return dirname(expt_json["imageset"][0]["template"])

    def get_filenames(self, filenames: list[str] | None) -> list[str]:
        if filenames is not None:
            return filenames
        expt_json = self.get_expt_json(self.require_step_output(StepId.IMPORT, "expt"))
        return [basename(i["template"]) for i in expt_json["imageset"]]

    def backend_for(self, name: SoftwareBackend | None = None) -> Backend:
        name = SoftwareBackend(name) if name else self.software_backend
        if name not in self._backends:
            self._backends[name] = get_backend(name)
        return self._backends[name]

    def step_output(self, step_id: StepId, kind: str) -> str | None:
        """Absolute path of the expt or refl file step_id produced, if any."""
        outputs = self.steps[step_id].outputs
        filename = getattr(outputs, kind) if outputs is not None else None
        return join(self.processing_dir, filename) if filename else None

    def require_step_output(self, step_id: StepId, kind: str) -> str:
        path = self.step_output(step_id, kind)
        if path is None:
            raise FileNotFoundError(f"No {kind} file from {step_id.value}")
        return path

    def set_step_outputs(self, step_id: StepId, outputs: StepOutputs) -> None:
        """Set outputs of a step DiffraView ran itself (reindex) and make them current."""
        self.steps[step_id].outputs = outputs
        self.steps[step_id].run = None
        self.steps[step_id].backend = self.steps[step_id].backend or SoftwareBackend.DIALS
        self.current_expt_file = self.step_output(step_id, "expt")
        self.current_refl_file = self.step_output(step_id, "refl")
        self._save_manifest()

    def reset_after_index(self) -> None:
        """Forget the steps after reindex, so reindexing reads the latest indexed files."""
        self._reset_steps(SUCCEEDING_STEPS[StepId.REINDEX])
        self._set_current_files()
        self._update_workflow_state(StepId.INDEX)
        self._save_manifest()

    def _load_recorded_steps(self):
        recorded = manifest.load(self.processing_dir)
        if recorded is not None:
            self.steps.update(recorded)
            self.descriptions = manifest.load_descriptions(self.processing_dir)
            self.source = manifest.load_source(self.processing_dir)
            self.mask = manifest.load_mask(self.processing_dir)
            self.processed_by = manifest.load_processed_by(self.processing_dir)
            self.pipeline_backends = manifest.load_pipeline_backends(self.processing_dir)
            if self.mask is not None:
                self.mask_polygons = list(self.mask["polygons"])
            self._forget_steps_without_inputs()
            return
        legacy = manifest.recover_legacy(self.processing_dir)
        assert legacy is not None, "No filenames given and no output files found"
        for step_id, step_outputs in legacy.items():
            self.steps[step_id].backend = SoftwareBackend.DIALS
            self.steps[step_id].outputs = step_outputs

    def _forget_steps_without_inputs(self):
        """
        Forget results of steps none of whose input steps have any (e.g. export
        kept in manifests written before re-running a step also reset it).
        """
        for step_id, step in self.steps.items():
            sources = self._input_sources(step_id)
            if step.outputs and sources and not any(self.steps[s].outputs for s in sources):
                step.clear_result()

    @staticmethod
    def _input_sources(step_id: StepId) -> tuple[StepId, ...]:
        if step_id in STEP_INPUT_OPTIONS:
            return STEP_INPUT_OPTIONS[step_id]
        return (STEP_INPUT_FROM[step_id],) if step_id in STEP_INPUT_FROM else ()

    def default_input_source(self, step_id: StepId) -> StepId:
        """The last of step_id's input steps with results, else its usual one."""
        with_outputs = [s for s in self._input_sources(step_id) if self.steps[s].outputs]
        return with_outputs[-1] if with_outputs else STEP_INPUT_FROM[step_id]

    def _save_manifest(self):
        manifest.save(
            self.processing_dir,
            self.steps,
            self.descriptions,
            self.source,
            self.mask,
            experiment_type=self.experiment_type,
        )

    async def store_mask(self) -> None:
        """Mask the drawn polygons when finding spots."""
        mask_file = await generate_mask(
            self.require_step_output(StepId.IMPORT, "expt"),
            self.mask_polygons,
            self.processing_dir,
        )
        self.mask = {"file": mask_file, "polygons": list(self.mask_polygons)}
        self._save_manifest()

    def latest_outputs(self) -> tuple[str | None, str | None]:
        """The furthest step's expt and refl, incl. symmetry and scaling's
        (unlike the current files), e.g. for the latest crystal model."""
        for step_id in reversed(list(self.steps)):
            expt = self.step_output(step_id, "expt")
            if expt and isfile(expt):
                refl = self.step_output(step_id, "refl")
                return expt, refl if refl and isfile(refl) else None
        return self.current_expt_file, self.current_refl_file

    async def generate_report(self) -> str:
        """dials.report of the latest files (scaled if scaled); returns the HTML file's path."""
        expt, refl = self.latest_outputs()
        if expt is None:
            raise RuntimeError("Nothing to report on yet")
        return await generate_report(expt, refl, self.processing_dir)

    def clear_mask(self) -> None:
        self.mask_polygons = []
        self.mask_drawing = False
        if self.mask is not None:
            remove_mask(self.processing_dir)
            self.mask = None
            self._save_manifest()

    def mask_state(self) -> dict:
        """Experiment viewer params for the mask buttons."""
        return {
            "maskDrawing": self.mask_drawing,
            "maskStored": self.mask is not None,
            "maskStorable": bool(self.mask_polygons)
            and (self.mask is None or self.mask_polygons != self.mask["polygons"]),
        }

    def set_description(self, idx, instrument=None, experiment=None):
        super().set_description(idx, instrument=instrument, experiment=experiment)
        self._save_manifest()

    def _set_current_files(self):
        """Current files are the latest outputs along the workflow."""
        self.current_expt_file = None
        self.current_refl_file = None
        for step_id in self.steps:
            if step_id in KEEP_CURRENT_FILES:
                continue
            self.current_expt_file = (
                self.step_output(step_id, "expt") or self.current_expt_file
            )
            self.current_refl_file = (
                self.step_output(step_id, "refl") or self.current_refl_file
            )

    def integrated_step(self) -> StepId:
        """Step with the integrated reflections: integrate, or its reindexing."""
        if self.steps[StepId.APPLY_SYMMETRY].outputs:
            return StepId.APPLY_SYMMETRY
        return StepId.INTEGRATE

    def symmetry_params(self) -> dict:
        """Integrate tab params: the space group of the integrated files, and of
        those with symmetry applied."""
        return {
            # {step: space group} of each step export can read that has run
            "exportSpaceGroups": {
                step_id.value: self.get_space_group(self.step_output(step_id, "expt"))
                for step_id in STEP_INPUT_OPTIONS[StepId.EXPORT]
                if self.step_output(step_id, "expt") is not None
            },
        }

    def symmetry_candidates(self) -> list:
        """dials.symmetry's subgroups, if it has run."""
        return self.get_symmetry_table() if self.steps[StepId.SYMMETRY].outputs else []

    def setup_state(self):
        """Restore state from the recorded steps of a processing folder."""
        last_step = self.get_last_successful_step()
        assert last_step is not None
        self._set_current_files()
        self._on_experiment_type_known()
        self._load_command_history()
        # The furthest step that has a state: a pipeline may end with steps after
        # integrate (cosym, scale, export) that have none
        done = [step_id for step_id, step in self.steps.items() if step.outputs]
        for step_id in reversed(done):
            if step_id in STEP_WORKFLOW_STATE:
                self._update_workflow_state(step_id)
                break

    def completed_steps(self) -> list[str]:
        """Steps that succeeded, for the tabs and graph nodes shown as done
        (export and merge write no .expt/.refl)."""
        return [
            step_id.value
            for step_id, step in self.steps.items()
            if step.status != Status.Failed
            and (
                step.outputs is not None
                or step.backend is not None
                or (step.run is not None and step.run.succeeded)
            )
        ]

    def _on_experiment_type_known(self):
        self.experiment_type = self._get_experiment_type()
        self.mode = create_mode(self.experiment_type, self)

    def _update_workflow_state(self, step_id: StepId):
        if step_id in STEP_WORKFLOW_STATE:
            self.workflow_state = STEP_WORKFLOW_STATE[step_id]

    def _post_process_algorithm(self, step_id: StepId, algorithm_args: Dict[str, str]):

        self._reset_steps(SUCCEEDING_STEPS.get(step_id, []))

        if step_id == StepId.IMPORT:
            self._on_experiment_type_known()
        self.mode.on_step_finished(step_id, algorithm_args)

    def _delete_unused_files(self, files: list[str]) -> None:
        """Delete files no recorded step still uses, if in the processing folder."""
        folder = realpath(self.processing_dir)
        in_use = {
            f
            for step in self.steps.values()
            if step.outputs is not None
            for f in step.outputs.files()
        }
        for filename in files:
            path = realpath(join(self.processing_dir, filename))
            # Not a cohort's joint files, which are in the folder above
            if not _inside(path, folder):
                continue
            if filename not in in_use and isfile(path):
                remove(path)

    def _reset_steps(self, step_ids: list[StepId]) -> None:
        """Forget the results of step_ids and delete their files."""
        files = []
        for step_id in step_ids:
            step = self.steps[step_id]
            if step.outputs is not None:
                files += step.outputs.files()
            backend = self.backend_for(step.backend)
            files += backend.log_files(step_id, self.experiment_type)
            report = backend.report_file(step_id, self.experiment_type)
            files += [report] if report else []
            step.clear_result()
        self._delete_unused_files(files)

    def capabilities(self) -> dict:
        """What the GUI can show and run for this dataset (see protocol.py)."""
        return {
            "backend": self.software_backend.value,
            "experimentType": self.experiment_type.value,
            "features": sorted(self.mode.features),
            "viewers": list(self.mode.viewers),
            "backends": {
                name.value: [
                    step.value
                    for step in StepId
                    if self.backend_for(name).supports(step, self.experiment_type)
                ]
                for name in available_backends()
            },
            "stepBackends": {
                step.value: name.value for step, name in self.step_backends().items()
            },
            # Parameters of backends whose steps have a form of their own (not DIALS)
            "backendParams": {
                name.value: {
                    step.value: self.backend_for(name).param_definitions(
                        step, self.experiment_type, ()
                    )
                    for step in StepId
                    if self.backend_for(name).supports(step, self.experiment_type)
                }
                for name in available_backends()
                if name != SoftwareBackend.DIALS
            },
        }

    def step_backends(self) -> dict[StepId, SoftwareBackend]:
        """Backend each step last ran with, else the one its pipeline node names."""
        backends = dict(self.pipeline_backends)
        for step_id, step in self.steps.items():
            if step.backend is not None:
                backends[step_id] = step.backend
        return backends

    def backend_args(self) -> dict[str, dict]:
        """Recorded args of steps last run by a backend other than DIALS."""
        return {
            step_id.value: self.safe_args(step_id)
            for step_id, backend in self.step_backends().items()
            if backend != SoftwareBackend.DIALS and self.steps[step_id].args
        }

    def get_last_successful_step(self) -> StepId | None:
        """Furthest step along the workflow with results."""
        done = [step_id for step_id, step in self.steps.items() if step.outputs]
        return done[-1] if done else None

    def step_inputs(
        self, step_id: StepId, source: StepId | None = None
    ) -> StepInputs | None:
        """Files step_id reads (from source if given), or None if not available."""
        if step_id == StepId.IMPORT:
            if not all(isfile(p) for p in self.file_paths):
                return None
            return StepInputs(images=list(self.file_paths))
        source = source or self.default_input_source(step_id)
        expt = self.step_output(source, "expt")
        refl = self.step_output(source, "refl")
        if expt is None or not isfile(expt) or (refl is not None and not isfile(refl)):
            return None
        return StepInputs(expt=expt, refl=refl)

    def can_run(self, step_id: StepId) -> bool:
        return self.step_inputs(step_id) is not None

    def _fail(self, step_id: StepId, log: str) -> None:
        self.last_algorithm_status = AlgorithmStatus.failed
        self.steps[step_id].status = Status.Failed
        self.steps[step_id].log = log

    async def run(
        self,
        step_id: StepId,
        backend_name: SoftwareBackend | None = None,
        input_from: StepId | None = None,
        space_group: str = "",
        options: dict | None = None,
    ) -> None:
        """Run a step; the result is in last_algorithm_status. space_group:
        the known one, for cosym; options: a xia2 step's (Backend.run_step)."""
        step = self.steps[step_id]
        try:
            backend = self.backend_for(backend_name)
        except (NotImplementedError, ValueError):
            self._fail(step_id, f"{backend_name} is not available")
            return
        if not backend.supports(step_id, self.experiment_type):
            self._fail(step_id, f"{backend.name.value} cannot run {step_id.value}")
            return
        if input_from is not None and input_from not in STEP_INPUT_OPTIONS.get(
            step_id, ()
        ):
            self._fail(step_id, f"{step_id.value} cannot read {input_from.value}")
            return
        inputs = self.step_inputs(step_id, input_from)
        if inputs is None:
            self._fail(step_id, "Unable to run algorithm")
            return

        step.status = Status.Loading
        try:
            result = await backend.run_step(
                step_id,
                inputs,
                step.args,
                self.processing_dir,
                self.experiment_type,
                space_group=space_group,
                options=self._extra_options(step_id, options),
            )
        except asyncio.CancelledError:
            self.last_algorithm_status = AlgorithmStatus.cancelled
            step.status = Status.Default
            raise
        except Exception as e:
            self._fail(step_id, str(e))
            return

        print(f"Ran command {result.command}")
        step.log = utils.get_formatted_text(result.output)
        if not result.success:
            self._fail(step_id, step.log)
            self.last_algorithm_output = step.log
            return

        old_files = step.outputs.files() if step.outputs else []
        step.backend = backend.name
        step.outputs = result.outputs
        step.command = result.command
        step.run = None
        self._delete_unused_files(old_files)

        self._update_workflow_state(step_id)
        self.last_algorithm_status = AlgorithmStatus.finished
        step.status = Status.Default
        if result.outputs is not None and step_id not in KEEP_CURRENT_FILES:
            self.current_expt_file = (
                self.step_output(step_id, "expt") or self.current_expt_file
            )
            self.current_refl_file = (
                self.step_output(step_id, "refl") or self.current_refl_file
            )
        self._post_process_algorithm(step_id, step.args)
        self._save_manifest()

    def _extra_options(self, step_id: StepId, options: dict | None) -> dict | None:
        """options, with Resolution Cutoff's second scale: the scale step's run."""
        if step_id != StepId.ESTIMATE_RESOLUTION:
            return options
        scale = self.steps[StepId.SCALE]
        inputs = self.step_inputs(StepId.SCALE)
        if scale.backend != SoftwareBackend.DIALS or inputs is None:
            return options
        argv = ["dials.scale", inputs.expt, inputs.refl, *command_line(scale.args)]
        return {**(options or {}), "rescale": argv}

    def safe_args(self, step_id: StepId) -> dict:
        """step_id's recorded args, without any its backend would refuse to run."""
        step = self.steps[step_id]
        try:
            backend = self.backend_for(step.backend)
        except (NotImplementedError, ValueError):
            return {}
        if not backend.supports(step_id, self.experiment_type):
            return {}
        args = {}
        for key, value in step.args.items():
            try:
                backend.check_args(step_id, {key: value}, self.experiment_type)
            except ValueError:
                continue
            args[key] = value
        return args

    def update_arg(self, step_id: StepId, param_name: str, param_value: str) -> None:
        self.steps[step_id].args[param_name] = param_value

    def set_args(self, step_id: StepId, args: Dict[str, str]) -> None:
        # Keep the last find_spots scan_range unless a new one is given
        old_args = self.steps[step_id].args
        if step_id == StepId.FIND_SPOTS and "scan_range" in old_args:
            args.setdefault("scan_range", old_args["scan_range"])
        self.steps[step_id].args = args

    async def cancel_active_process(self):
        if self.active_process is not None:
            self.active_process.terminate()
            await self.active_process.communicate()
        self.active_process = None
        self.last_algorithm_status = AlgorithmStatus.cancelled

        # reflection table does not exist
        # save as separate reflection file that is appended after find spots

        # send new data to viewers

    def _step_folder(self, step) -> str:
        """Where step's logs and report are: a cohort's own folder for its joint steps."""
        cohort = step.cohort
        if cohort is not None and cohort.folder:
            return join(self.processing_dir, cohort.folder)
        return self.processing_dir

    def failed_steps(self) -> list[StepId]:
        """Steps whose recorded run failed."""
        return [
            step_id
            for step_id, step in self.steps.items()
            if step.run is not None and not step.run.succeeded
        ]

    def get_algorithm_log(self, step_id: StepId):
        step = self.steps[step_id]
        log = ""
        # A failed run has no backend; its node names the program
        backend = step.backend or self.step_backends().get(step_id)
        for log_file in self.backend_for(backend).log_files(
            step_id, self.experiment_type
        ):
            log_file_path = join(self._step_folder(step), log_file)
            if isfile(log_file_path):
                with open(log_file_path, "r") as g:
                    log += utils.get_formatted_text(g.read())
        return log + step.log

    def step_report(self, step_id: StepId) -> str | None:
        """Path of the HTML report of step_id's results, if it has one."""
        step = self.steps[step_id]
        if step.outputs is None:
            return None
        name = self.backend_for(step.backend).report_file(step_id, self.experiment_type)
        path = join(self._step_folder(step), name) if name else None
        return path if path is not None and isfile(path) else None

    def add_log_notes(self, step_id: StepId, notes: list[str]) -> None:
        """Lines at the head of the step's log, and its first log file (kept
        when the folder is reopened)."""
        step = self.steps[step_id]
        head = "\n".join(notes) + "\n\n"
        step.log = utils.get_formatted_text("\n".join(notes) + "\n") + step.log
        for log_file in self.backend_for(step.backend).log_files(step_id, self.experiment_type):
            path = join(self._step_folder(step), log_file)
            if isfile(path):
                with open(path) as f:
                    text = f.read()
                with open(path, "w") as f:
                    f.write(head + text)
                break

    def get_step_log(self, step_id: StepId) -> str:
        """
        The log a tab shows for a step: its output if run in this session,
        else its log files (e.g. in a reopened folder).
        """
        return self.steps[step_id].log or self.get_algorithm_log(step_id)

    def _load_command_history(self):
        # Written before diffraview_state.json replaced it
        command_history_path = join(self.processing_dir, "command_history.log")
        if isfile(command_history_path):
            with open(command_history_path, "r") as g:
                self.command_history = json.load(g)
