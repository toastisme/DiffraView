import { useEffect } from "react"
import { Tabs, TabsContent, TabsList } from "@/components/ui/tabs"
import { useRootContext } from "@/contexts/RootContext"
import { ViewerName } from "@/lib/protocol"
import { showsViewer, VIEWER_TABS } from "./viewers/registry"
import { usePluginContext } from "@/contexts/PluginContext"
import { pluginTabId, PluginViewerPanel, PluginViewerTrigger } from "./viewers/PluginViewerTab"

// Viewer tabs. Which ones are shown depends on the loaded dataset's mode
// (showsViewer); see viewers/registry.ts to add one. A loaded plugin's
// viewerTabs follow DiffraView's own.
export function StateTabs() {

  const { activeStateTab, setActiveStateTab, capabilities } = useRootContext();
  const { pluginViewerTabs } = usePluginContext();

  const available = VIEWER_TABS.filter((tab) => showsViewer(tab.id, capabilities));
  const offered = (id: ViewerName) =>
    showsViewer(id, capabilities) || pluginViewerTabs.some((tab) => pluginTabId(tab) === id);

  // Fall back to the first viewer if the active one is no longer offered
  useEffect(() => {
    if (!offered(activeStateTab)) {
      setActiveStateTab(available[0]?.id ?? "experiment_viewer");
    }
  }, [capabilities, pluginViewerTabs]);

  const panels = [
    ...VIEWER_TABS.map(({ id, Panel }) => ({ id, panel: <Panel /> })),
    ...pluginViewerTabs.map((tab) => ({ id: pluginTabId(tab), panel: <PluginViewerPanel tab={tab} /> })),
  ];

  return (
    <Tabs
      className="h-full flex flex-col"
      value={activeStateTab}
      onValueChange={(value) => setActiveStateTab(value as ViewerName)}>
      <TabsList className="flex gap-2 xl:gap-5 w-full">
        {available.map(({ id, Trigger }) => <Trigger key={id} />)}
        {pluginViewerTabs.map((tab) => <PluginViewerTrigger key={tab.id} tab={tab} />)}
      </TabsList>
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
