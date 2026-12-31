import { ComponentType } from "react"
import { ViewerName } from "@/lib/protocol"
import { ExperimentViewerPanel, ExperimentViewerTrigger } from "./ExperimentViewerTab"
import { RLVPanel, RLVTrigger } from "./RLVTab"
import { ExperimentPlannerPanel, ExperimentPlannerTrigger } from "./ExperimentPlannerTab"
import { IntegrationProfilerPanel, IntegrationProfilerTrigger } from "./IntegrationProfilerTab"
import { Capabilities } from "@/lib/protocol"

export interface ViewerTab {
  id: ViewerName;
  // Tab button, showing the viewer's status and progress
  Trigger: ComponentType<{ onClose?: () => void }>;
  // Viewer contents; always mounted, as the embedded viewers must stay
  // connected to the server
  Panel: ComponentType;
}

// All viewers, in tab order. Each mode lists the ones it shows
// (ExperimentMode.viewers, sent in session.capabilities). The pipeline's
// graph and output are in the algorithm panel (PipelineAlgorithmTabs).
export const VIEWER_TABS: ViewerTab[] = [
  { id: "experiment_viewer", Trigger: ExperimentViewerTrigger, Panel: ExperimentViewerPanel },
  { id: "rlv", Trigger: RLVTrigger, Panel: RLVPanel },
  { id: "experiment_planner", Trigger: ExperimentPlannerTrigger, Panel: ExperimentPlannerPanel },
  { id: "integration_profiler", Trigger: IntegrationProfilerTrigger, Panel: IntegrationProfilerPanel },
];

// Hidden until opened from the Utils menu; their tabs can be closed
export const OPTIONAL_VIEWERS: { id: ViewerName; label: string }[] = [
  { id: "experiment_planner", label: "Experiment Planner" },
  { id: "integration_profiler", label: "Integration Profiler" },
];

export const isOptionalViewer = (id: ViewerName) => OPTIONAL_VIEWERS.some((v) => v.id === id)

export function showsViewer(id: ViewerName, capabilities: Capabilities, openViewers: ViewerName[]): boolean {
  return capabilities.viewers.includes(id) && (!isOptionalViewer(id) || openViewers.includes(id))
}
