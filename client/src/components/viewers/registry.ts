import { ComponentType } from "react"
import { ViewerName } from "@/lib/protocol"
import { ExperimentViewerPanel, ExperimentViewerTrigger } from "./ExperimentViewerTab"
import { RLVPanel, RLVTrigger } from "./RLVTab"
import { ExperimentPlannerPanel, ExperimentPlannerTrigger } from "./ExperimentPlannerTab"
import { IntegrationProfilerPanel, IntegrationProfilerTrigger } from "./IntegrationProfilerTab"
import { PipelineGraphPanel, PipelineGraphTrigger } from "../pipeline/PipelineGraphTab"
import { PipelineOutputPanel, PipelineOutputTrigger } from "../pipeline/PipelineOutputTab"
import { Capabilities } from "@/lib/protocol"

export interface ViewerTab {
  id: ViewerName;
  // Tab button, showing the viewer's status and progress
  Trigger: ComponentType;
  // Viewer contents; always mounted, as the embedded viewers must stay
  // connected to the server
  Panel: ComponentType;
}

// All viewers, in tab order. Each mode lists the ones it shows
// (ExperimentMode.viewers, sent in session.capabilities); the pipeline
// tabs are shown by showsViewer.
export const VIEWER_TABS: ViewerTab[] = [
  { id: "experiment_viewer", Trigger: ExperimentViewerTrigger, Panel: ExperimentViewerPanel },
  { id: "rlv", Trigger: RLVTrigger, Panel: RLVPanel },
  { id: "experiment_planner", Trigger: ExperimentPlannerTrigger, Panel: ExperimentPlannerPanel },
  { id: "integration_profiler", Trigger: IntegrationProfilerTrigger, Panel: IntegrationProfilerPanel },
  { id: "pipeline_graph", Trigger: PipelineGraphTrigger, Panel: PipelineGraphPanel },
  { id: "pipeline_output", Trigger: PipelineOutputTrigger, Panel: PipelineOutputPanel },
];

// The graph before import and in modes with pipelines; the output always
export function showsViewer(id: ViewerName, capabilities: Capabilities): boolean {
  if (id === "pipeline_output") return true
  if (id === "pipeline_graph") {
    return capabilities.experimentType === null || capabilities.features.includes("pipeline")
  }
  return capabilities.viewers.includes(id)
}
