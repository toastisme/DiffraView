import { serverMessage } from "@/lib/protocol";
import {
  Tabs,
  TabsContent,
} from "@/components/ui/tabs"
import { ScrollableTabsList } from "@/components/ui/ScrollableTabsList"
import { ProgressTabTrigger } from "@/components/ui/ProgressTabTrigger"
import { ComponentType, useEffect } from "react"
import { ImportTab } from "@/components/ImportTab"
import { ScriptTab } from "@/components/pipeline/ScriptTab"
import { RotationPipelineSync } from "./RotationPipelineSync"
import { nodeLabel, nodeTabValue } from "@/components/pipeline/nodeStyle"
import { DONE_FILL, DONE_TAB_CLASS, useCompletedNodes } from "@/components/pipeline/useCompletedNodes";
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"
import { StepTabMenu } from "@/components/pipeline/StepTabMenu"
import { isScript, order } from "@/lib/pipelineGraph"
import { RotationFindSpotsTab } from "@/components/rotation/RotationFindSpotsTab"
import { RotationIndexTab } from "@/components/rotation/RotationIndexTab"
import { RotationRefineTab } from "@/components/rotation/RotationRefineTab"
import { RotationIntegrateTab } from "@/components/rotation/RotationIntegrateTab"
import { RotationScaleTab } from "@/components/rotation/RotationScaleTab"
import { RotationExportTab } from "@/components/rotation/RotationExportTab"
import { RotationSymmetryTab } from "@/components/rotation/RotationSymmetryTab"
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome"
import { IconDefinition, faImages, faDotCircle, faAreaChart, faTh, faAdjust, faScaleBalanced, faCode, faSave, faShapes, faGaugeHigh, faEyeSlash, faCrosshairs, faCheckDouble, faSitemap, faRulerHorizontal, faCubes, faBullseye } from '@fortawesome/free-solid-svg-icons';
import { RotationExtraStepTab } from "@/components/rotation/RotationExtraStepTab"
import { useRotationExtraStepContext } from "@/contexts/rotation/RotationExtraStepContexts"
import { ExtraStepName } from "@/lib/protocol"
import { TabLoadingIndicator } from "@/components/ui/TabLoadingIndicator"
import { useRootContext } from "@/contexts/RootContext"
import { useImportContext } from "@/contexts/ImportContext";
import { useRotationFindSpotsContext } from "@/contexts/rotation/RotationFindSpotsContext";
import { useRotationIndexContext } from "@/contexts/rotation/RotationIndexContext";
import { useRotationRefineContext } from "@/contexts/rotation/RotationRefineContext";
import { useRotationIntegrateContext } from "@/contexts/rotation/RotationIntegrateContext"
import { useRotationScaleContext } from "@/contexts/rotation/RotationScaleContext"
import { useRotationExportContext } from "@/contexts/rotation/RotationExportContext"
import { useRotationSymmetryContext } from "@/contexts/rotation/RotationSymmetryContext"
import { Status, DefaultAlgorithmContextType } from "@/types";

type StepTabName = "find_spots" | "index" | "refine" | "integrate" | "symmetry" | "scale" | "export_scaled" | ExtraStepName;

const extraTab = (step: ExtraStepName): ComponentType => {
  const Tab = () => <RotationExtraStepTab step={step} />;
  return Tab;
};

// Step tabs, shown in the pipeline's order (one per pipeline node)
const STEP_TABS: { step: StepTabName; value: string; label: string; icon: IconDefinition; Tab: ComponentType }[] = [
  { step: "estimate_gain", value: "estimate-gain", label: "Estimate Gain", icon: faGaugeHigh, Tab: extraTab("estimate_gain") },
  { step: "find_spots", value: "find-spots", label: "Find Spots", icon: faDotCircle, Tab: RotationFindSpotsTab },
  { step: "detect_blanks", value: "detect-blanks", label: "Blank Images", icon: faEyeSlash, Tab: extraTab("detect_blanks") },
  { step: "search_beam_position", value: "search-beam-position", label: "Beam Position", icon: faCrosshairs, Tab: extraTab("search_beam_position") },
  { step: "index", value: "index", label: "Index", icon: faTh, Tab: RotationIndexTab },
  { step: "check_indexing_symmetry", value: "check-indexing-symmetry", label: "Check Indexing", icon: faCheckDouble, Tab: extraTab("check_indexing_symmetry") },
  { step: "refine", value: "refine", label: "Refine", icon: faAdjust, Tab: RotationRefineTab },
  { step: "integrate", value: "integrate", label: "Integrate", icon: faAreaChart, Tab: RotationIntegrateTab },
  { step: "symmetry", value: "symmetry", label: "Symmetry", icon: faShapes, Tab: RotationSymmetryTab },
  { step: "cluster", value: "cluster", label: "Cluster Sweeps", icon: faSitemap, Tab: extraTab("cluster") },
  { step: "scale", value: "scale", label: "Scale", icon: faScaleBalanced, Tab: RotationScaleTab },
  { step: "estimate_resolution", value: "estimate-resolution", label: "Resolution Cutoff", icon: faRulerHorizontal, Tab: extraTab("estimate_resolution") },
  { step: "space_group", value: "space-group", label: "Space Group", icon: faCubes, Tab: extraTab("space_group") },
  { step: "two_theta_refine", value: "two-theta-refine", label: "Refine Cell (2θ)", icon: faBullseye, Tab: extraTab("two_theta_refine") },
  { step: "export_scaled", value: "export", label: "Export", icon: faSave, Tab: RotationExportTab },
];

type PipelineTab =
  | { kind: "step"; tab: (typeof STEP_TABS)[number] }
  | { kind: "script"; value: string; nodeId: string; label: string };

const FIXED_TABS = ["import"];

// Steps whose results mark a tab done, besides its own
const ALSO_DONE: Record<string, string[]> = { symmetry: ["apply_symmetry"], export: ["merge"] };

function triggerClassName(status: Status, inFill = false) {
  return status === Status.Loading ? "border border-foreground flex-1"
    : status === Status.Failed ? "border border-red-500 flex-1"
    : inFill ? `${DONE_TAB_CLASS} flex-1` : "flex-1";
}

export function RotationAlgorithmTabs() {

  const {
    activeAlgorithmTab: activeTab,
    setActiveAlgorithmTab: setActiveTab,
    serverWS,
    capabilities,
    completedSteps,
  } = useRootContext()

  const {
    status: importStatus,
    progress: importProgress,
  } = useImportContext();
  const { pipeline, scripts, selectedNodeId, setSelectedNodeId, runningNode, failedNodes, clearFailedNode } = usePipelineContext();
  // Tabs for the steps some backend can run (the pipeline node picks which);
  // before import every node's, disabled until there is data
  const steps: string[] = Object.values(capabilities.backends).flat();
  const shown = (step: string) => capabilities.experimentType === null || steps.includes(step);

  // The pipeline's nodes' tabs, in its order (none without a pipeline)
  const nodes = new Map((pipeline?.nodes ?? []).map((n) => [n.id, n]));
  const tabs: PipelineTab[] = [];
  const tabValues = new Set<string>(FIXED_TABS);
  for (const id of pipeline ? order(pipeline) : []) {
    const node = nodes.get(id)!;
    const value = nodeTabValue(node);
    if (value === null || tabValues.has(value)) continue;
    if (isScript(node)) {
      tabs.push({ kind: "script", value, nodeId: id, label: nodeLabel(node, scripts) });
      tabValues.add(value);
      continue;
    }
    const tab = STEP_TABS.find((t) => t.value === value);
    if (tab !== undefined && shown(tab.step)) {
      tabs.push({ kind: "step", tab });
      tabValues.add(value);
    }
  }
  // Symmetry follows Integrate in pipelines without a symmetry node
  const symmetryTab = STEP_TABS.find((t) => t.step === "symmetry")!;
  const integrateAt = tabs.findIndex((t) => t.kind === "step" && t.tab.step === "integrate");
  if (integrateAt >= 0 && !tabValues.has(symmetryTab.value) && shown(symmetryTab.step)) {
    tabs.splice(integrateAt + 1, 0, { kind: "step", tab: symmetryTab });
    tabValues.add(symmetryTab.value);
  }
  const tabValue = (t: PipelineTab) => (t.kind === "step" ? t.tab.value : t.value);
  // The tab of the node the followed run is running
  const running = runningNode ? nodes.get(runningNode) : undefined;
  const runningTab = running ? nodeTabValue(running) : null;

  // Each tab's node, for its right-click menu
  const tabNode = new Map<string, string>();
  for (const node of pipeline?.nodes ?? []) {
    const value = nodeTabValue(node);
    if (value && !tabNode.has(value)) tabNode.set(value, node.id);
  }

  // Tabs of the nodes the followed run failed: failed until run again here
  const failedTabs = new Map<string, string>();
  for (const id of failedNodes) {
    const node = nodes.get(id);
    const value = node && nodeTabValue(node);
    if (value) failedTabs.set(value, id);
  }
  const completedNodes = useCompletedNodes();
  const tabDone = (value: string, step: string) => {
    const node = tabNode.get(value);
    return (node !== undefined && completedNodes.has(node))
      || [step, ...(ALSO_DONE[value] ?? [])].some((s) => completedSteps.includes(s));
  };
  // Filled up to the last done tab
  const doneValues = [
    ["import", tabDone("import", "import")] as const,
    ...tabs.map((t) => [tabValue(t), t.kind === "step" ? tabDone(t.tab.value, t.tab.step) : tabDone(t.value, t.nodeId)] as const),
  ];
  const fillCount = doneValues.reduce((n, [, done], i) => (done ? i + 1 : n), 0);
  const inFill = new Set(doneValues.slice(0, fillCount).map(([v]) => v));
  const tabStatus = (value: string, own: Status) =>
    runningTab === value ? Status.Loading
      : own === Status.Default && failedTabs.has(value) ? Status.Failed : own;

  const cancelActiveTask = () => {
    serverWS.current?.send(serverMessage(runningNode ? "pipeline.cancel" : "session.cancel"));
  };

  const states: Record<StepTabName, DefaultAlgorithmContextType> = {
    find_spots: useRotationFindSpotsContext(),
    index: useRotationIndexContext(),
    refine: useRotationRefineContext(),
    integrate: useRotationIntegrateContext(),
    symmetry: useRotationSymmetryContext(),
    scale: useRotationScaleContext(),
    export_scaled: useRotationExportContext(),
    estimate_gain: useRotationExtraStepContext("estimate_gain"),
    detect_blanks: useRotationExtraStepContext("detect_blanks"),
    search_beam_position: useRotationExtraStepContext("search_beam_position"),
    check_indexing_symmetry: useRotationExtraStepContext("check_indexing_symmetry"),
    cluster: useRotationExtraStepContext("cluster"),
    estimate_resolution: useRotationExtraStepContext("estimate_resolution"),
    space_group: useRotationExtraStepContext("space_group"),
    two_theta_refine: useRotationExtraStepContext("two_theta_refine"),
  };

  // Running a failed node's step from its tab clears its failure
  const ownLoading = [
    ...(importStatus === Status.Loading ? ["import"] : []),
    ...tabs.flatMap((t) => t.kind === "step" && states[t.tab.step].status === Status.Loading ? [t.tab.value] : []),
  ].join();
  useEffect(() => {
    for (const value of ownLoading.split(",")) {
      const id = failedTabs.get(value);
      if (id) clearFailedNode(id);
    }
  }, [ownLoading]);

  // Back to Import if the open tab's node went, or no backend can run its step
  useEffect(() => {
    if (!tabValues.has(activeTab)) {
      setActiveTab("import");
    }
  }, [capabilities, pipeline]);

  // A node picked in the graph opens its tab, and a tab picks its node
  useEffect(() => {
    const node = selectedNodeId ? nodes.get(selectedNodeId) : undefined;
    const value = node && nodeTabValue(node);
    if (!node || !value || !tabValues.has(value)) return;
    setActiveTab(value);
  }, [selectedNodeId]);

  useEffect(() => {
    const selected = selectedNodeId ? nodes.get(selectedNodeId) : undefined;
    if (selected && nodeTabValue(selected) === activeTab) return;
    const node = pipeline?.nodes.find((n) => nodeTabValue(n) === activeTab);
    if (node) setSelectedNodeId(node.id);
  }, [activeTab]);


  return (
    <Tabs className="h-full flex flex-col" defaultValue="import" value={activeTab} onValueChange={(value) => setActiveTab(value)}>
      <RotationPipelineSync />
      <ScrollableTabsList className="flex gap-2 xl:gap-10 w-full" fillCount={fillCount} fillColor={DONE_FILL}>
        <StepTabMenu nodeId={tabNode.get("import")}>
          <ProgressTabTrigger value="import" progress={importProgress} loading={importStatus === Status.Loading || runningTab === "import"} className={triggerClassName(tabStatus("import", importStatus), inFill.has("import"))}>
            <TabLoadingIndicator loading={importStatus === Status.Loading || runningTab === "import"} />
            <FontAwesomeIcon icon={faImages} style={{ marginRight: '5px', marginTop: "0px" }} />Import
          </ProgressTabTrigger>
        </StepTabMenu>
        {tabs.map((t) => t.kind === "script" ? (
          <StepTabMenu key={t.value} nodeId={t.nodeId}>
          <ProgressTabTrigger value={t.value} progress={0} loading={runningTab === t.value} className={triggerClassName(tabStatus(t.value, Status.Default), inFill.has(t.value))}>
            <TabLoadingIndicator loading={runningTab === t.value} onCancel={cancelActiveTask} />
            <FontAwesomeIcon icon={faCode} style={{ marginRight: '5px', marginTop: "0px" }} />{t.label}
          </ProgressTabTrigger>
          </StepTabMenu>
        ) : (
          <StepTabMenu key={t.tab.value} nodeId={tabNode.get(t.tab.value)}>
          <ProgressTabTrigger value={t.tab.value} progress={states[t.tab.step].progress} loading={states[t.tab.step].status === Status.Loading || runningTab === t.tab.value} className={triggerClassName(tabStatus(t.tab.value, states[t.tab.step].status), inFill.has(t.tab.value))} data-testid={`tab-${t.tab.value}`}>
            <TabLoadingIndicator loading={states[t.tab.step].status === Status.Loading || runningTab === t.tab.value} onCancel={cancelActiveTask} />
            <FontAwesomeIcon icon={t.tab.icon} style={{ marginRight: '5px', marginTop: "0px" }} />{t.tab.label}
          </ProgressTabTrigger>
          </StepTabMenu>
        ))}
      </ScrollableTabsList>
      <div className="pt-2 flex-1 min-h-0 grid grid-rows-1 grid-cols-1 min-w-0">
      <TabsContent className="mt-0 h-full" value="import" >
        <ImportTab/>
      </TabsContent>
      {tabs.map((t) => (
        <TabsContent key={tabValue(t)} className="mt-0 h-full" value={tabValue(t)}>
          {t.kind === "step" ? <t.tab.Tab/> : <ScriptTab nodeId={t.nodeId}/>}
        </TabsContent>
      ))}
      </div>
    </Tabs>
  )
}
