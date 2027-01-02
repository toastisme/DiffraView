// Messages between the client and the server (see src/diffraview/protocol.py).
//
// To the server:  {channel: "server", type, payload}
// From the server: {channel: "gui", type: "state.update", target, params}
//                  or one of the other ServerEvent types below.

import { ParamDefinition } from "@/types";
import type { Pipeline, StepSpec } from "@/lib/diffralib";

export type ServerRequestType =
  | "session.connect" | "session.cancel"
  | "file.browse" | "file.import_images" | "file.open_processing_folder"
  | "file.set_processing_root" | "file.select" | "file.set_description"
  | "file.import_folders" | "file.set_processing_dir"
  | "file.edit_description" | "file.close_all"
  | "plugin.load" | "plugin.unload"
  | "workflow.run" | "workflow.reindex" | "workflow.save_params" | "workflow.load_params"
  | "workflow.get_report" | "workflow.param_definitions"
  | "utils.generate_report"
  | "tof.set_range"
  | "lineplot.update"
  | "profiler.update" | "profiler.set_method"
  | "planner.set_phi" | "planner.clear_user_predicted" | "planner.next_best_orientation"
  | "planner.store" | "planner.clear" | "planner.recalculate" | "planner.set_params"
  | "planner.set_dmin"
  | "reflections.remove"
  | "reflections.select" | "reflections.new_xy" | "reflections.new_z"
  | "reflections.cancel_new" | "reflections.add_new" | "reflections.select_rlp"
  | "reflections.highlight_rlp"
  | "viewer.update_images" | "viewer.select_experiment" | "viewer.debug_image"
  | "viewer.toggle_debug" | "viewer.set_debug_view" | "viewer.toggle_sidebar"
  | "rlv.set_view" | "rlv.mesh.update" | "rlv.mesh.show" | "rlv.mesh.hide"
  | "rlv.mesh.cancel" | "rlv.mesh.ready" | "rlv.mesh.error"
  | "mask.set_active" | "mask.update" | "mask.store" | "mask.clear"
  | "pipeline.run" | "pipeline.cancel" | "pipeline.list_runs" | "pipeline.attach"
  | "pipeline.detach" | "pipeline.forget" | "pipeline.list_hosts" | "pipeline.add_host"
  | "pipeline.list_scripts" | "pipeline.browse"
  | "file.import_inputs" | "pipeline.node_types" | "pipeline.load_template" | "pipeline.load_graph" | "pipeline.save_graph"
  | "pipeline.apply_params";

export function serverMessage(
  type: ServerRequestType,
  payload: Record<string, unknown> = {},
): string {
  return JSON.stringify({ channel: "server", type, payload });
}

// Tabs and viewers whose state the server updates with "state.update"
export type StateTarget =
  | "root" | "import" | "find_spots" | "index" | "refine" | "integrate"
  | "symmetry" | "cosym" | "lambda_norm" | "scale" | "export_scaled" | "experiment_viewer" | "rlv" | "experiment_planner" | "integration_profiler"
  | "plugin" | "utils" | "pipeline" | ExtraStepName;

// The `pipeline` state target (handlers/pipeline.py, execution/runs.py).
// Updates carry only the keys that changed.
export type PipelineRunState = "running" | "finished" | "failed" | "stopped";

export interface PipelineRun {
  runId: string;
  host: string;
  workDir: string;
  imageDirs: string[];
  startedAt: number | null;
  state: PipelineRunState;
  finishedAt: number | null;
  followed?: boolean;
}

export interface PipelineStepResult {
  node: string;  // pipeline node id ("find_spots")
  dataset: string;
  output_files: Record<string, string>;
  output_metrics: Record<string, number>;
  ok: boolean;
  series?: Record<string, unknown>;  // script nodes
  adjusted?: Record<string, unknown>;
}

export interface PipelineState {
  run: PipelineRun | null;  // the run followed
  datasets: { index: number; count: number; name: string | null };
  activeStep: { node: string; dataset: string | null } | null;
  stepResults: PipelineStepResult[];
  log: string;
  nodeLogs: Record<string, string>;  // the active dataset's log of each node
  summary: { rows: Record<string, unknown>[]; csvPath: string | null; host: string } | null;
  error: string | null;
  runs?: PipelineRun[];
  hosts?: { name: string; slurm: boolean }[];
  hostAdded?: string;
  scripts?: Record<string, unknown>[];
  browsed?: { field: string; paths: string[] };
  nodeTypes?: PipelineNodeType[];
  templates?: PipelineTemplate[];
  graph?: Pipeline;  // a loaded graph file
  graphPath?: string;
  recordPipeline?: Pipeline;  // the opened folder's pipeline
  paramsApplied?: number;  // pipeline.apply_params's seq, done
}

// pipeline.node_types: a node the engine can run
export interface PipelineNodeType extends StepSpec {
  nodeId: string;
  available: boolean;
}

// A built-in pipeline (pipeline/templates/); reason says why it can't run here
export interface PipelineTemplate {
  id: string;
  name: string;
  description: string;
  available: boolean;
  reason: string | null;
}

// Steps a backend can run (StepId in processing/steps.py)
export type StepName =
  | "import" | "find_spots" | "index" | "refine_bravais_settings" | "reindex"
  | "refine" | "integrate" | "symmetry" | "apply_symmetry" | "cosym" | "lambda_norm"
  | "scale" | "export_scaled" | "merge" | "export" | ExtraStepName;

// The xia2 steps around the main ones, each with its own tab (pipeline/extra_steps.py)
export const EXTRA_STEPS = [
  "estimate_gain", "detect_blanks", "search_beam_position", "check_indexing_symmetry",
  "cluster", "estimate_resolution", "space_group", "two_theta_refine",
] as const;
export type ExtraStepName = (typeof EXTRA_STEPS)[number];

// Viewer tabs a mode can provide (ExperimentMode.viewers)
export type ViewerName =
  | "experiment_viewer" | "rlv" | "experiment_planner" | "integration_profiler"
  // the graph, while a plugin's actions page fills the algorithm panel
  | "pipeline_graph"
  // a plugin's viewer tab (manifest `viewerTabs`)
  | `plugin:${string}`;

// The app and pipeline that made an opened folder, if not DiffraView
// (manifest.load_processed_by)
export interface ProcessedBy {
  app: string;
  dataset: string | null;
  steps: { step: string; implementation: string; status: "succeeded" | "failed" | "not_run"; cohort: string | null }[];
}

// The datasets a step (e.g. DiffraProc's scaling) processed together
export interface Cohort {
  name: string;
  datasets: string[];
  folder: string | null;
}

// What the loaded dataset supports, sent after import or opening a folder
export interface Capabilities {
  backend: string;
  experimentType: string | null;
  features: string[];
  viewers: ViewerName[];
  backends: Record<string, StepName[]>;
  // Backend each step last ran with, or its pipeline node names (e.g. DiffraProc's)
  stepBackends: Partial<Record<StepName, string>>;
  // Parameter forms of backends other than DIALS: backend -> step -> parameters
  backendParams: Record<string, Partial<Record<StepName, ParamDefinition[]>>>;
}

// Algorithm tab (value) -> the step its Run button runs
export const TAB_STEPS: Record<string, StepName> = {
  "import": "import", "find-spots": "find_spots", "index": "index",
  "refine": "refine", "integrate": "integrate", "scale": "scale",
};

// Before anything is loaded: only Import (later steps depend on the data) and
// the viewers every mode has
export const DEFAULT_CAPABILITIES: Capabilities = {
  backend: "DIALS",
  experimentType: null,
  features: [],
  viewers: ["experiment_viewer", "rlv"],
  backends: { DIALS: ["import"] },
  stepBackends: {},
  backendParams: {},
};

// Close code for a window replaced by DiffraView opened in another one
export const REPLACED_CLOSE_CODE = 4001;

export type ServerEvent =
  | { type: "state.update"; target: StateTarget; params: Record<string, any> }
  | ({ type: "session.capabilities" } & Capabilities)
  | { type: "session.error"; error: string }
  | { type: "session.lost_connection" }
  | { type: "session.clear_experiment" };
