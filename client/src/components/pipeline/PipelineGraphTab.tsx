import { Workflow } from "lucide-react"
import { TabsTrigger } from "@/components/ui/tabs"
import { GraphCanvas } from "./GraphCanvas"

export function PipelineGraphTrigger() {
  return (
    <TabsTrigger value="pipeline_graph" className="flex-1" data-testid="pipeline-graph-tab">
      <Workflow className="size-4 mr-1.5" />
      Pipeline
    </TabsTrigger>
  )
}

export function PipelineGraphPanel() {
  return <GraphCanvas />
}
