import { Network } from "lucide-react"
import { TabsTrigger } from "@/components/ui/tabs"
import { GraphCanvas } from "./GraphCanvas"

// Also a viewer tab while a plugin's actions page fills the algorithm panel
export function PipelineGraphTrigger({ testId = "pipeline-graph-tab" }: { testId?: string }) {
  return (
    <TabsTrigger value="pipeline_graph" className="flex-1" data-testid={testId}>
      <Network className="size-4 mr-1.5" />
      Pipeline Designer
    </TabsTrigger>
  )
}

export function PipelineGraphPanel() {
  return <GraphCanvas />
}
