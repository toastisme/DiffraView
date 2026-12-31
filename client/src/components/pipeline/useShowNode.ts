import { useRootContext } from "@/contexts/RootContext"
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"

// A node's tab in the Details view, or the node in Pipeline Designer
// (picked, so highlighted, and centred). Picking a node opens its Details tab.
export function useShowNode() {
  const { setAlgorithmView } = useRootContext()
  const { setSelectedNodeId, setPipelineTab, requestFocus } = usePipelineContext()
  return {
    showInDetails: (id: string) => {
      setSelectedNodeId(id)
      setAlgorithmView("details")
    },
    showInDesigner: (id: string) => {
      setSelectedNodeId(id)
      setPipelineTab("pipeline_graph")
      setAlgorithmView("pipeline")
      requestFocus(id)
    },
  }
}
