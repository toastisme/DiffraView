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
import { PipelineNodeTab } from "@/components/pipeline/PipelineNodeTab"
import { nodeLabel } from "@/components/pipeline/nodeStyle"
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"
import { DONE_FILL, DONE_TAB_CLASS, useCompletedNodes } from "@/components/pipeline/useCompletedNodes"
import { StepTabMenu } from "@/components/pipeline/StepTabMenu"
import { isScript, order } from "@/lib/pipelineGraph"
import type { PipelineNode } from "@/lib/diffralib"
import { ToFLaueFindSpotsTab } from "@/components/tof_laue/ToFLaueFindSpotsTab"
import { ToFLaueIndexTab } from "@/components/tof_laue/ToFLaueIndexTab"
import { ToFLaueRefineTab } from "@/components/tof_laue/ToFLaueRefineTab"
import { ToFLaueIntegrateTab } from "@/components/tof_laue/ToFLaueIntegrateTab"
import { ToFLaueLaterStepTab } from "@/components/tof_laue/ToFLaueLaterStepTab"
import type { LaterStep } from "@/components/tof_laue/tofLaueLaterSteps"
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome"
import {
  IconDefinition, faImages, faDotCircle, faAreaChart, faTh, faAdjust, faCode, faCubes, faWaveSquare,
  faScaleBalanced, faFileExport,
} from '@fortawesome/free-solid-svg-icons';
import { TabLoadingIndicator } from "@/components/ui/TabLoadingIndicator"
import { useRootContext } from "@/contexts/RootContext"
import { useImportContext } from "@/contexts/ImportContext";
import { useToFLaueFindSpotsContext } from "@/contexts/tof_laue/ToFLaueFindSpotsContext";
import { useToFLaueIndexContext } from "@/contexts/tof_laue/ToFLaueIndexContext";
import { useToFLaueRefineContext } from "@/contexts/tof_laue/ToFLaueRefineContext";
import { useToFLaueIntegrateContext } from "@/contexts/tof_laue/ToFLaueIntegrateContext"
import { useToFLaueLaterStepContext } from "@/contexts/tof_laue/ToFLaueLaterStepContexts"
import { ToFLauePipelineSync } from "./ToFLauePipelineSync";
import { Status, DefaultAlgorithmContextType } from "@/types";

type StepTabName = "find_spots" | "index" | "refine" | "integrate" | LaterStep;

const ToFLaueCosymTab = () => <ToFLaueLaterStepTab step="cosym" />;
const ToFLaueLambdaNormTab = () => <ToFLaueLaterStepTab step="lambda_norm" />;
const ToFLaueScaleTab = () => <ToFLaueLaterStepTab step="scale" />;
const ToFLaueExportTab = () => <ToFLaueLaterStepTab step="export_scaled" />;

// Tabs after Import, in order; kind: the pipeline nodes each is the tab of
const STEP_TABS: { step: StepTabName; kind: string; value: string; label: string; icon: IconDefinition; Tab: ComponentType }[] = [
  { step: "find_spots", kind: "find_spots", value: "find-spots", label: "Find Spots", icon: faDotCircle, Tab: ToFLaueFindSpotsTab },
  { step: "index", kind: "index", value: "index", label: "Index", icon: faTh, Tab: ToFLaueIndexTab },
  { step: "refine", kind: "refine", value: "refine", label: "Refine", icon: faAdjust, Tab: ToFLaueRefineTab },
  { step: "integrate", kind: "integrate", value: "integrate", label: "Integrate", icon: faAreaChart, Tab: ToFLaueIntegrateTab },
  { step: "cosym", kind: "cosym", value: "cosym", label: "Symmetry", icon: faCubes, Tab: ToFLaueCosymTab },
  { step: "lambda_norm", kind: "lambda_norm", value: "lambda-norm", label: "Wavelength Normalisation", icon: faWaveSquare, Tab: ToFLaueLambdaNormTab },
  { step: "scale", kind: "scale", value: "scale", label: "Scale", icon: faScaleBalanced, Tab: ToFLaueScaleTab },
  { step: "export_scaled", kind: "export", value: "export", label: "Export", icon: faFileExport, Tab: ToFLaueExportTab },
];

type PipelineTab =
  | { kind: "step"; tab: (typeof STEP_TABS)[number] }
  | { kind: "script"; value: string; nodeId: string; label: string }
  | { kind: "node"; value: string; node: PipelineNode };

// The tab a pipeline node has here
function tabValueOf(node: PipelineNode): string | null {
  if (node.kind === "import") return "import"
  if (isScript(node)) return `script-${node.id}`
  const step = STEP_TABS.find((t) => t.kind === node.kind)
  return step ? step.value : `node-${node.id}`
}

function triggerClassName(status: Status, inFill = false) {
  return status === Status.Loading ? "border border-foreground flex-1"
    : status === Status.Failed ? "border border-red-500 flex-1"
    : inFill ? `${DONE_TAB_CLASS} flex-1` : "flex-1";
}

export function ToFLaueAlgorithmTabs() {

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
  // Tabs for the steps some backend can run
  const steps: string[] = Object.values(capabilities.backends).flat();
  const preImport = capabilities.experimentType === null;
  const shown = (step: string) => preImport || steps.includes(step);

  // With a pipeline, a tab per node in its order; else the four step tabs
  const nodes = new Map((pipeline?.nodes ?? []).map((n) => [n.id, n]));
  const usePipeline = pipeline !== null && (preImport || capabilities.features.includes("pipeline"));
  const tabs: PipelineTab[] = [];
  const tabValues = new Set<string>(["import"]);
  if (usePipeline) {
    for (const id of order(pipeline)) {
      const node = nodes.get(id)!;
      const value = tabValueOf(node);
      if (value === null || tabValues.has(value)) continue;
      const step = STEP_TABS.find((t) => t.value === value);
      if (isScript(node)) {
        tabs.push({ kind: "script", value, nodeId: id, label: nodeLabel(node, scripts) });
      } else if (step !== undefined) {
        if (!shown(step.step)) continue;
        tabs.push({ kind: "step", tab: step });
      } else {
        tabs.push({ kind: "node", value, node });
      }
      tabValues.add(value);
    }
  } else {
    for (const tab of STEP_TABS.filter(({ step }) => shown(step))) {
      tabs.push({ kind: "step", tab });
      tabValues.add(tab.value);
    }
  }
  const tabValue = (t: PipelineTab) => (t.kind === "step" ? t.tab.value : t.value);
  // The tab of the node the followed run is running
  const running = runningNode ? nodes.get(runningNode) : undefined;
  const runningTab = running ? tabValueOf(running) : null;

  const cancelActiveTask = () => {
    serverWS.current?.send(serverMessage(runningNode ? "pipeline.cancel" : "session.cancel"));
  };

  const states: Record<StepTabName, DefaultAlgorithmContextType> = {
    find_spots: useToFLaueFindSpotsContext(),
    index: useToFLaueIndexContext(),
    refine: useToFLaueRefineContext(),
    integrate: useToFLaueIntegrateContext(),
    cosym: useToFLaueLaterStepContext("cosym"),
    lambda_norm: useToFLaueLaterStepContext("lambda_norm"),
    scale: useToFLaueLaterStepContext("scale"),
    export_scaled: useToFLaueLaterStepContext("export_scaled"),
  };

  // Each tab's node, for its right-click menu
  const tabNode = new Map<string, string>();
  for (const node of pipeline?.nodes ?? []) {
    const value = tabValueOf(node);
    if (value && !tabNode.has(value)) tabNode.set(value, node.id);
  }

  // Tabs of the nodes the followed run failed: failed until run again here
  const failedTabs = new Map<string, string>();
  for (const id of failedNodes) {
    const node = nodes.get(id);
    const value = node && tabValueOf(node);
    if (value) failedTabs.set(value, id);
  }
  const completedNodes = useCompletedNodes();
  const tabDone = (value: string, step: string) => {
    const node = tabNode.get(value);
    return (node !== undefined && completedNodes.has(node)) || completedSteps.includes(step);
  };
  // Filled up to the last done tab
  const doneValues = [
    ["import", tabDone("import", "import")] as const,
    ...tabs.map((t) => [tabValue(t), tabDone(tabValue(t), t.kind === "step" ? t.tab.step : t.kind === "script" ? t.nodeId : t.node.id)] as const),
  ];
  const fillCount = doneValues.reduce((n, [, done], i) => (done ? i + 1 : n), 0);
  const inFill = new Set(doneValues.slice(0, fillCount).map(([v]) => v));
  const tabStatus = (value: string, own: Status) =>
    runningTab === value ? Status.Loading
      : own === Status.Default && failedTabs.has(value) ? Status.Failed : own;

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
    const value = node && tabValueOf(node);
    if (usePipeline && value && tabValues.has(value)) setActiveTab(value);
  }, [selectedNodeId]);

  useEffect(() => {
    if (!usePipeline) return;
    const selected = selectedNodeId ? nodes.get(selectedNodeId) : undefined;
    if (selected && tabValueOf(selected) === activeTab) return;
    const node = pipeline?.nodes.find((n) => tabValueOf(n) === activeTab);
    if (node) setSelectedNodeId(node.id);
  }, [activeTab]);


  return (
    <Tabs className="h-full flex flex-col" defaultValue="import" value={activeTab} onValueChange={(value) => setActiveTab(value)}>
      <ToFLauePipelineSync />
      <ScrollableTabsList className="flex gap-2 xl:gap-10 w-full" fillCount={fillCount} fillColor={DONE_FILL}>
        <StepTabMenu nodeId={tabNode.get("import")}>
          <ProgressTabTrigger value="import" progress={importProgress} loading={importStatus === Status.Loading || runningTab === "import"} className={triggerClassName(tabStatus("import", importStatus), inFill.has("import"))}>
            <TabLoadingIndicator loading={importStatus === Status.Loading || runningTab === "import"} />
            <FontAwesomeIcon icon={faImages} style={{ marginRight: '5px', marginTop: "0px" }} />Import
          </ProgressTabTrigger>
        </StepTabMenu>
        {tabs.map((t) => {
          if (t.kind === "script") {
            return (
              <StepTabMenu key={t.value} nodeId={t.nodeId}>
              <ProgressTabTrigger value={t.value} progress={0} loading={runningTab === t.value} className={triggerClassName(tabStatus(t.value, Status.Default), inFill.has(t.value))}>
                <TabLoadingIndicator loading={runningTab === t.value} onCancel={cancelActiveTask} />
                <FontAwesomeIcon icon={faCode} style={{ marginRight: '5px', marginTop: "0px" }} />{t.label}
              </ProgressTabTrigger>
              </StepTabMenu>
            );
          }
          if (t.kind === "node") {
            const loading = runningTab === t.value;
            return (
              <StepTabMenu key={t.value} nodeId={t.node.id}>
              <ProgressTabTrigger value={t.value} progress={0} loading={loading} className={triggerClassName(tabStatus(t.value, Status.Default), inFill.has(t.value))} data-testid={`tab-${t.value}`}>
                <TabLoadingIndicator loading={loading} onCancel={cancelActiveTask} />
                <FontAwesomeIcon icon={faCode} style={{ marginRight: '5px', marginTop: "0px" }} />{nodeLabel(t.node)}
              </ProgressTabTrigger>
              </StepTabMenu>
            );
          }
          const { step, value, label, icon } = t.tab;
          const loading = states[step].status === Status.Loading || runningTab === value;
          return (
            <StepTabMenu key={value} nodeId={tabNode.get(value)}>
            <ProgressTabTrigger value={value} progress={states[step].progress} loading={loading} disabled={!usePipeline && !states[step].enabled && runningTab !== value} className={triggerClassName(loading ? Status.Loading : tabStatus(value, states[step].status), inFill.has(value))} data-testid={`tab-${value}`}>
              <TabLoadingIndicator loading={loading} onCancel={cancelActiveTask} />
              <FontAwesomeIcon icon={icon} style={{ marginRight: '5px', marginTop: "0px" }} />{label}
            </ProgressTabTrigger>
            </StepTabMenu>
          );
        })}
      </ScrollableTabsList>
      <div className="pt-2 flex-1 min-h-0 grid grid-rows-1 grid-cols-1 min-w-0">
      <TabsContent className="mt-0 h-full" value="import" >
        <ImportTab/>
      </TabsContent>
      {tabs.map((t) => (
        <TabsContent key={tabValue(t)} className="mt-0 h-full" value={tabValue(t)}>
          {t.kind === "step" ? <t.tab.Tab/>
            : t.kind === "script" ? <ScriptTab nodeId={t.nodeId}/>
            : <PipelineNodeTab nodeId={t.node.id}/>}
        </TabsContent>
      ))}
      </div>
    </Tabs>
  )
}
