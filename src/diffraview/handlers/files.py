"""Opening image files and processing folders."""

import asyncio
import os
from os.path import basename

from ..processing.steps import SUCCEEDING_STEPS, StepId
from ..protocol import CAPABILITIES, CLEAR_EXPERIMENT
from ..app_types import Status
from ..backends.dials.xia2 import is_xia2_run, load_xia2_run
from ..dialogs import select_paths
from ..processing.folders import image_files
from ..router import Run, command

# Last steps after which a folder has indexed, or integrated, results
_INDEXED = frozenset({StepId.INDEX, *SUCCEEDING_STEPS[StepId.INDEX]})
_INTEGRATED = frozenset({StepId.INTEGRATE, *SUCCEEDING_STEPS[StepId.INTEGRATE]})


class FileHandlers:
    @command("file.browse")
    async def run_browse_file(self, msg):
        filenames = select_paths(msg, "Select a file")
        if len(filenames) == 1:
            integrate_params = {msg["update_param"]: filenames[0]}
            await self.update_state("integrate", integrate_params)

    @command("file.import_images", run=Run.TASK, status="import")
    async def run_browse_files_for_import(self, msg):
        filenames = select_paths(msg, "Select files", multiple=True)
        if filenames:
            msg["filenames"] = filenames
            await self.execute_step(StepId.IMPORT, msg)
        else:
            await self.update_state("import", {"browseImagesEnabled": True})

    @command("file.import_folders", run=Run.TASK, status="import")
    async def run_browse_folders_for_import(self, msg):
        """Each folder's images imported as one file (a dataset, as in a pipeline)."""
        folders = select_paths(msg, "Select image folders", directory=True, multiple=True)
        imported = []
        for folder in folders:
            filenames = await asyncio.to_thread(image_files, folder)
            if not filenames:
                await self.update_state(
                    "import", {"status": Status.Failed.value, "log": f"No images in {folder}"}
                )
                continue
            await self.execute_step(StepId.IMPORT, {**msg, "filenames": filenames})
            imported.append(folder)
        if imported:
            await self.update_state("pipeline", {"imageInputs": imported})
        else:
            await self.update_state("import", {"browseImagesEnabled": True})

    @command("file.import_inputs", run=Run.TASK, status="import")
    async def import_inputs(self, msg):
        """
        Pipeline Setup's Images (files and/or folders) imported into processingDir,
        once both are set: one file per folder, as a run's datasets.
        """
        self.processing_dir = (msg.get("processingDir") or "").strip() or self.processing_dir
        if not self.processing_dir:
            await self.update_state(
                "import",
                {"status": Status.Failed.value, "log": "Choose a processing folder to import."},
            )
            return
        paths = list(msg.get("paths") or [])
        await self.show_import_loading()
        groups: dict[str, list[str]] = {}
        for path in paths:
            if os.path.isdir(path):
                groups[path] = await asyncio.to_thread(image_files, path)
            else:
                groups.setdefault(os.path.dirname(path), []).append(path)
        imported = False
        self._announce_import_inputs = False
        try:
            for folder, filenames in groups.items():
                if not filenames:
                    await self.update_state(
                        "import", {"status": Status.Failed.value, "log": f"No images in {folder}"}
                    )
                    continue
                if await self.execute_step(StepId.IMPORT, {**msg, "filenames": filenames}):
                    imported = True
        finally:
            self._announce_import_inputs = True
        if imported:
            await self.update_state("pipeline", {"imageInputs": paths})
        else:
            await self.stop_viewer_loading()

    @command("file.close_all", run=Run.INLINE)
    async def close_all_files(self, msg=None):
        """File > Close All: no dataset open, as before any import."""
        task = self.active_task
        if task is not None and not task.done():
            if task is not self.restore_task:
                await self.update_state("root", {"userMessage": "Stop the running step before closing."})
                return
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self.file_manager.close_all()
        # Viewers still connecting (a reloaded page) are empty
        if self.all_connections_established():
            await self.clear_experiment()
        else:
            await self.notify(CLEAR_EXPERIMENT)
        await self.update_state("root", {"openFileKeys": []})

    @command("file.set_processing_dir", run=Run.INLINE)
    async def set_processing_dir(self, msg):
        """The processing folder typed in Pipeline Setup (blank: beside the images)."""
        self.processing_dir = (msg.get("path") or "").strip() or None

    @command("file.set_processing_root")
    async def run_browse_for_processing_folder(self, msg):
        folders = select_paths(msg, "Select a folder for processing", directory=True)
        if folders:
            self.processing_dir = folders[0]
            await self.update_state("root", {"processingDir": folders[0]})
        await self.update_state("import", {"browseImagesEnabled": True})

    @command(
        "file.open_processing_folder",
        run=Run.TASK,
        status="import",
    )
    async def run_browse_processing_folder_for_import(self, msg):
        folders = select_paths(msg, "Select a folder for processing", directory=True)
        if folders:
            msg["folder"] = folders[0]
            await self.run_dials_import_processing_folder(msg)
        else:
            await self.update_state("import", {"browseImagesEnabled": True})

    @command("file.select", run=Run.TASK)
    async def update_active_file(self, msg):

        assert "name" in msg
        active_file = msg["name"]
        if active_file == self.file_manager.selected_file.file_key:
            return
        self.file_manager.set_active_file(active_file)
        await self.clear_experiment()
        await self.load_active_state()

    @command("file.set_description")
    async def update_experiment_description(self, msg):
        assert "expt_id" in msg, (
            "No expt_id found when trying to update experiment description"
        )
        expt_id = int(msg["expt_id"])
        await self.update_state(
            "import",
            {
                "instrumentName": self.file_manager.get_instrument_name(idx=expt_id),
                "experimentDescription": (
                    self.file_manager.get_experiment_description(idx=expt_id)
                ),
            },
        )

        current_expt_id = self.file_manager.get_current_experiment_viewer_expt_id()
        if current_expt_id != expt_id:
            self.file_manager.update_current_experiment_viewer_expt_id(expt_id)
            if "in_debug_mode" in msg and msg["in_debug_mode"]:
                await self.update_experiment_viewer_debug_image(
                    {"idx": None, "threshold_algorithm": None, "algorithm_params": None}
                )

    @command("file.edit_description")
    async def edit_experiment_description(self, msg):
        """Edit the descriptions of the experiment selected in the viewer."""
        expt_id = self.file_manager.get_current_experiment_viewer_expt_id()
        self.file_manager.set_description(
            expt_id,
            instrument=msg.get("instrument"),
            experiment=msg.get("experiment"),
        )
        await self.update_state(
            "import",
            {
                "instrumentName": self.file_manager.get_instrument_name(idx=expt_id),
                "experimentDescription": (
                    self.file_manager.get_experiment_description(idx=expt_id)
                ),
            },
        )

    async def clear_experiment(self):
        await self.notify(CLEAR_EXPERIMENT)
        await self.send_viewer("experiment_viewer", "experiment.clear")
        await self.send_viewer("rlv", "experiment.clear")
        await self.send_viewer("experiment_planner", "experiment.clear")
        await self.send_viewer("shoebox_viewer", "shoebox.clear")

    async def show_import_loading(self, log: str | None = None):
        """Import and the experiment viewer show loading at once, as an
        import's first images take a while."""
        await self.update_state(
            "import", {"status": Status.Loading.value, **({"log": log} if log else {})}
        )
        await self.update_state("experiment_viewer", {"status": Status.Loading.value})
        await self.send_viewer("experiment_viewer", "images.loading")

    async def stop_viewer_loading(self):
        """An import failed or stopped: the viewer stops loading (the failure goes to import)."""
        await self.send_viewer("experiment_viewer", "experiment.clear")
        await self.update_state("experiment_viewer", {"status": Status.Default.value, "progress": 0})

    async def run_dials_import_processing_folder(self, msg):
        await self.clear_experiment()
        software_backend = msg.get("backend", "DIALS")

        folder = msg["folder"]
        # Shown at once, as reading (and for xia2, copying) the files takes a while
        await self.show_import_loading(f"Opening {folder}")
        xia2 = is_xia2_run(folder)
        # Its pipeline report comes after the viewers load
        await self._pipeline_state({"summaryLoading": True})
        try:
            if xia2:
                # Copied into new DiffraView folders, so xia2's files are not changed
                root = self.processing_dir or folder
                folders = await asyncio.to_thread(load_xia2_run, folder, root)
                for sweep_name, processing_folder in folders:
                    self.file_manager.add_active_processing_folder(
                        processing_folder,
                        software_backend,
                        file_key=f"{basename(folder)}_{sweep_name}",
                    )
                    self.file_manager.add_additional_data_to_processing_reflections()
            else:
                self.file_manager.add_active_processing_folder(folder, software_backend)
                self.file_manager.add_additional_data_to_processing_reflections()
            await self.load_active_state()
            if xia2:
                await self.show_xia2_report(folder, folders)
            else:
                # The pipeline run that made it: its log, report and node logs
                await self.follow_folder_run(folder)
        except BaseException:
            await self.stop_viewer_loading()
            await self._pipeline_state({"summaryLoading": False})
            raise

    async def load_active_state(self, restore_pipeline: bool = True, reload_images: bool = True):
        """restore_pipeline False (a run being followed): the pipeline and the
        tabs keep what is being edited, not the folder's recorded ones.
        reload_images False (the same images, a run's next step): the viewers
        keep their images and view, and get the new reflections."""

        if self.file_manager.selected_file is None:
            return

        last_step = self.file_manager.get_last_successful_step()
        assert last_step is not None, (
            "Setting up state from last successful step but step is None"
        )
        await self.notify(CAPABILITIES, **self.file_manager.get_capabilities())
        if restore_pipeline:
            await self.send_record_pipeline()

        root_params = {}
        import_params = {}
        find_spots_params = {}
        index_params = {}
        refine_params = {}
        integrate_params = {}
        rlv_params = {"enabled": True}
        experiment_planner_params = {}
        integration_profiler_params = {}
        experiment_viewer_params = {
            "hasObservedReflections": False,
            "hasIntegratedReflections": False,
        }

        refl_data = None
        reflection_table = None

        import_params["instrumentName"] = self.file_manager.get_instrument_name()
        import_params["experimentDescription"] = (
            self.file_manager.get_experiment_description()
        )
        import_params["log"] = self.file_manager.get_algorithm_log(
            StepId.IMPORT
        )
        import_params["status"] = Status.Default.value
        import_params["processedBy"] = self.file_manager.selected_file.processed_by

        root_params["backendArgs"] = self.file_manager.selected_file.backend_args()
        root_params["openFileKeys"] = self.file_manager.get_open_file_keys()
        root_params["currentFileKey"] = self.file_manager.get_current_file_key()
        root_params["completedSteps"] = self.file_manager.selected_file.completed_steps()
        root_params["numExperiments"] = self.file_manager.get_num_experiments()
        root_params["experimentNames"] = self.file_manager.get_experiment_names()

        mode_params = self.file_manager.get_restored_mode_params()
        find_spots_params.update(mode_params.get("find_spots", {}))
        integrate_params.update(mode_params.get("integrate", {}))
        # Then each tab as its step last ran (maybe in DiffraProc), e.g. its TOF range
        tab_params = self.file_manager.get_restored_tab_params() if restore_pipeline else {}
        find_spots_params.update(tab_params.get("find_spots", {}))
        index_params.update(tab_params.get("index", {}))
        refine_params.update(tab_params.get("refine", {}))
        integrate_params.update(tab_params.get("integrate", {}))
        # Tabs only some modes have (e.g. scale)
        for tab, params in tab_params.items():
            if tab not in ("find_spots", "index", "refine", "integrate"):
                target = self.step_target(StepId(tab))
                mode_params[target] = {**mode_params.get(target, {}), **params}
        find_spots_params["enabled"] = True

        if last_step not in (StepId.IMPORT, StepId.ESTIMATE_GAIN):
            find_spots_params["log"] = self.file_manager.get_algorithm_log(
                StepId.FIND_SPOTS
            )
            rlv_params["enabled"] = True
            index_params["enabled"] = True
            if last_step in _INTEGRATED:
                if self.file_manager.last_integration_using_calculated():
                    integration_type = "calculated"
                else:
                    integration_type = "observed"

                self.file_manager.add_idxs_to_integrated_reflections()

                integrated_refl_data = (
                    self.file_manager.get_integrated_reflections_per_panel(
                        integration_type=integration_type
                    )
                )
                integrated_refl_table = (
                    self.file_manager.get_integrated_reflections_msgpack(
                        integration_type=integration_type
                    )
                )
                integrate_params["log"] = self.file_manager.get_algorithm_log(
                    StepId.INTEGRATE
                )
                if integration_type == "calculated":
                    root_params["calculatedReflectionTable"] = integrated_refl_data
                    root_params["calculatedReflectionTableMsgpack"] = (
                        integrated_refl_table
                    )
                    refined_reflections_file_path = (
                        self.file_manager.require_step_output(StepId.REFINE, "refl")
                    )
                    refl_data = self.file_manager.get_reflections_per_panel(
                        refl_file=refined_reflections_file_path
                    )
                    reflection_table = self.file_manager.get_reflection_table_msgpack(
                        refl_file=refined_reflections_file_path
                    )
                    root_params["reflectionTable"] = refl_data
                    root_params["reflectionTableMsgpack"] = reflection_table
                else:
                    root_params["reflectionTable"] = integrated_refl_data
                    root_params["reflectionTableMsgpack"] = integrated_refl_table
                    refl_data = integrated_refl_data
                    reflection_table = integrated_refl_table

                import_params["reflectionsSummary"] = (
                    self.file_manager.get_integrated_reflections_summary(
                        integration_type=integration_type
                    )
                )

                experiment_viewer_params["hasIntegratedReflections"] = (
                    integrated_refl_data is not None
                    and sum(len(v) for v in integrated_refl_data.values()) > 0
                )

            else:
                import_params["reflectionsSummary"] = (
                    self.file_manager.get_reflections_summary()
                )
                if self.file_manager.reflection_table_missing_idx():
                    self.file_manager.add_additional_data_to_reflections()
                refl_data = self.file_manager.get_reflections_per_panel()
                reflection_table = self.file_manager.get_reflection_table_msgpack()

                root_params["reflectionTable"] = refl_data
                root_params["reflectionTableMsgpack"] = reflection_table

            experiment_viewer_params["hasObservedReflections"] = (
                refl_data is not None and sum(len(v) for v in refl_data.values()) > 0
            )

        if last_step in _INDEXED:
            index_params["log"] = self.file_manager.get_algorithm_log(
                StepId.INDEX
            )
            refine_params["log"] = self.file_manager.get_algorithm_log(
                StepId.REFINE
            )
            import_params["crystalSummary"] = self.file_manager.get_crystal_summary()
            index_params["crystalIDs"] = list(
                range(len(import_params["crystalSummary"]))
            )
            index_params["detectSymmetryEnabled"] = True
            experiment_planner_params["enabled"] = True
            refine_params["enabled"] = True
            if last_step not in (
                StepId.INDEX,
                StepId.REFINE_BRAVAIS_SETTINGS,
                StepId.REINDEX,
            ):
                integration_profiler_params["enabled"] = True
                integrate_params["enabled"] = True

        step_params = {
            StepId.FIND_SPOTS: find_spots_params,
            StepId.INDEX: index_params,
            StepId.REFINE: refine_params,
            StepId.INTEGRATE: integrate_params,
        }
        for step_id in self.file_manager.selected_file.failed_steps():
            params = step_params.get(step_id)
            if params is None:
                params = mode_params.setdefault(self.step_target(step_id), {})
            params["log"] = self.file_manager.get_algorithm_log(step_id)
            params["status"] = Status.Failed.value

        if not reload_images:
            # In place: tables this step doesn't have are emptied
            for table in ("reflectionTable", "calculatedReflectionTable"):
                if table not in root_params:
                    await self.update_state("root", {table: {}})
        await self.update_state("root", root_params)
        await self.update_state("import", import_params)
        await self.update_state("find_spots", find_spots_params)
        await self.update_state("index", index_params)
        await self.update_state("refine", refine_params)
        await self.update_state("integrate", integrate_params)
        # Tabs only some modes have (e.g. rotation's scale)
        for target, params in mode_params.items():
            if target not in ("find_spots", "integrate"):
                await self.update_state(target, params)
        await self.update_state("rlv", rlv_params)
        await self.update_state("experiment_planner", experiment_planner_params)
        await self.update_state("integration_profiler", integration_profiler_params)

        # The viewer drops an unfinished polygon when the experiment is sent
        self.file_manager.selected_file.mask_drawing = False
        experiment_viewer_params.update(self.file_manager.selected_file.mask_state())
        if reload_images:
            experiment_viewer_params["status"] = Status.Loading.value
        await self.update_state("experiment_viewer", experiment_viewer_params)

        # With the latest (e.g. scaled) crystal models, as the reflections' indices
        expt = self.file_manager.get_viewer_expt_json()
        if reload_images:
            await self.send_viewer("experiment_viewer", "images.loading")
            await self.send_experiment_viewer_settings()
            await self.send_viewer("experiment_viewer", "experiment.update", {"expt": expt})

            # The image range first, so the viewer only draws reflections in it
            await self.announce_image_range()

            mask_polygons = self.file_manager.selected_file.mask_polygons
            if mask_polygons:
                await self.send_viewer(
                    "experiment_viewer", "mask.set_polygons", {"polygons": mask_polygons}
                )

            # Send refl data before images as images take the longest
            await self.send_viewer("rlv", "experiment.new", expt)
        else:
            # The latest crystals for the hover, without rebuilding the view
            await self._send_latest_crystals()
            # Clears the rlv's reflections too
            await self.send_viewer("rlv", "experiment.update", expt)
            if refl_data is None:
                await self.send_viewer("experiment_viewer", "reflections.clear")

        if refl_data is not None:
            await self.send_viewer(
                "experiment_viewer",
                "reflections.update",
                {"refl_msgpack": reflection_table},
            )
            await self.send_viewer("rlv", "experiment.update", expt)
            await self.send_viewer(
                "rlv",
                "reflections.update",
                {"refl_msgpack": reflection_table},
            )

        if "calculatedReflectionTable" in root_params:
            await self.send_viewer(
                "rlv",
                "reflections.update_calculated",
                {"refl_msgpack": root_params["calculatedReflectionTableMsgpack"]},
            )

            await self.send_viewer(
                "experiment_viewer",
                "reflections.update_calculated",
                {"refl_msgpack": root_params["calculatedReflectionTableMsgpack"]},
            )

        if not reload_images:
            return
        # Send images one panel at a time
        await self.send_images(report_progress=True, announce=False)

        await self.update_state(
            "experiment_viewer", {"status": Status.Default.value, "progress": 0}
        )
