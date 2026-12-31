import { ReactNode } from "react"
import { Tabs, TabsContent } from "@/components/ui/tabs"
import { ScrollableTabsList } from "@/components/ui/ScrollableTabsList"
import { useRootContext } from "@/contexts/RootContext"
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"
import { PipelineSetupTab, PipelineSetupTrigger } from "./PipelineSetupTab"
import { PipelineGraphPanel, PipelineGraphTrigger } from "./PipelineGraphTab"
import { PipelineOutputPanel, PipelineOutputTrigger } from "./PipelineOutputTab"

// The algorithm panel's Pipeline view. Setup and the graph before import and
// in modes with pipelines; the output always. Kept mounted, so the graph
// keeps its view.
export function PipelineAlgorithmTabs() {
  const { capabilities } = useRootContext()
  const hasPipeline = capabilities.experimentType === null || capabilities.features.includes("pipeline")
  const { pipelineTab: tab, setPipelineTab: setTab, summary } = usePipelineContext()
  // Pipeline Report is disabled until there is a report
  const hasReport = !!summary?.rows?.length
  const value = !hasPipeline ? "pipeline_output" : tab === "pipeline_output" && !hasReport ? "pipeline-setup" : tab

  const panels: { id: string; panel: ReactNode }[] = [
    ...(hasPipeline
      ? [
          { id: "pipeline-setup", panel: <PipelineSetupTab /> },
          { id: "pipeline_graph", panel: <PipelineGraphPanel /> },
        ]
      : []),
    { id: "pipeline_output", panel: <PipelineOutputPanel /> },
  ]

  return (
    <Tabs className="h-full flex flex-col" value={value} onValueChange={setTab}>
      <ScrollableTabsList className="flex gap-2 xl:gap-10 w-full">
        {hasPipeline && <PipelineSetupTrigger />}
        {hasPipeline && <PipelineGraphTrigger />}
        <PipelineOutputTrigger />
      </ScrollableTabsList>
      <div className="pt-2 flex-1 min-h-0 grid grid-rows-1 grid-cols-1 min-w-0 overflow-hidden">
        {panels.map(({ id, panel }) => (
          <TabsContent key={id} value={id} forceMount className="mt-0 h-full min-h-0 [grid-row:1] [grid-column:1] overflow-hidden">
            <div style={{ visibility: value === id ? "visible" : "hidden" }} className="h-full w-full relative">
              {panel}
            </div>
          </TabsContent>
        ))}
      </div>
    </Tabs>
  )
}
