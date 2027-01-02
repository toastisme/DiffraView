import { Network } from "lucide-react"
import { ProgressTabTrigger } from "@/components/ui/ProgressTabTrigger"
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"
import { GraphCanvas } from "./GraphCanvas"

// Also a viewer tab while a plugin's actions page fills the algorithm panel
export function PipelineGraphTrigger({ testId = "pipeline-graph-tab" }: { testId?: string }) {
  const { tabFlash } = usePipelineContext()
  return (
    <ProgressTabTrigger value="pipeline_graph" progress={0} flash={tabFlash} className="flex-1" data-testid={testId}>
      <Network className="size-4 mr-1.5" />
      Pipeline Graph
    </ProgressTabTrigger>
  )
}

export function PipelineGraphPanel() {
  return <GraphCanvas />
}
