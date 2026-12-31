import { useEffect } from "react"
import { Tabs, TabsContent } from "@/components/ui/tabs"
import { ScrollableTabsList } from "@/components/ui/ScrollableTabsList"
import { useRootContext } from "@/contexts/RootContext"
import { ViewerName } from "@/lib/protocol"
import { isOptionalViewer, showsViewer, VIEWER_TABS } from "./viewers/registry"
import { usePluginContext } from "@/contexts/PluginContext"
import { pluginTabId, PluginViewerPanel, PluginViewerTrigger } from "./viewers/PluginViewerTab"
import { PipelineGraphPanel, PipelineGraphTrigger } from "./pipeline/PipelineGraphTab"

// Viewer tabs. Which ones are shown depends on the loaded dataset's mode
// (showsViewer); see viewers/registry.ts to add one. A loaded plugin's
// viewerTabs follow DiffraView's own, and while its actions page replaces the
// algorithm panel the pipeline graph is a viewer tab.
export function StateTabs() {

  const { activeStateTab, setActiveStateTab, capabilities, openViewers, closeViewer } = useRootContext();
  const { pluginViewerTabs, activePlugin } = usePluginContext();
  const graphTab = activePlugin !== null
    && (capabilities.experimentType === null || capabilities.features.includes("pipeline"));

  const available = VIEWER_TABS.filter((tab) => showsViewer(tab.id, capabilities, openViewers));
  const offered = (id: ViewerName) =>
    showsViewer(id, capabilities, openViewers) || pluginViewerTabs.some((tab) => pluginTabId(tab) === id)
    || (graphTab && id === "pipeline_graph");

  // Fall back to the first viewer if the active one is no longer offered
  useEffect(() => {
    if (!offered(activeStateTab)) {
      setActiveStateTab(available[0]?.id ?? "experiment_viewer");
    }
  }, [capabilities, pluginViewerTabs, graphTab, openViewers]);

  const panels = [
    ...VIEWER_TABS.map(({ id, Panel }) => ({ id, panel: <Panel /> })),
    ...(graphTab ? [{ id: "pipeline_graph", panel: <PipelineGraphPanel /> }] : []),
    ...pluginViewerTabs.map((tab) => ({ id: pluginTabId(tab), panel: <PluginViewerPanel tab={tab} /> })),
  ];

  return (
    <Tabs
      className="h-full flex flex-col"
      value={activeStateTab}
      onValueChange={(value) => setActiveStateTab(value as ViewerName)}>
      <ScrollableTabsList className="flex gap-2 xl:gap-5 w-full">
        {available.map(({ id, Trigger }) => (
          <Trigger key={id} onClose={isOptionalViewer(id) ? () => closeViewer(id) : undefined} />
        ))}
        {graphTab && <PipelineGraphTrigger testId="pipeline-graph-viewer-tab" />}
        {pluginViewerTabs.map((tab) => <PluginViewerTrigger key={tab.id} tab={tab} />)}
      </ScrollableTabsList>
      <div className="pt-2 flex-1 min-h-0 grid grid-rows-1 grid-cols-1 min-w-0 overflow-hidden">
        {panels.map(({ id, panel }) => (
          <TabsContent
            key={id}
            value={id}
            forceMount={true}
            className="mt-0 h-full [grid-row:1] [grid-column:1] overflow-hidden">
            <div
              style={{ visibility: activeStateTab === id ? 'visible' : 'hidden', position: 'relative', overflow: 'hidden' }}
              className="h-full w-full">
              {panel}
            </div>
          </TabsContent>
        ))}
      </div>
    </Tabs>
  )
}
