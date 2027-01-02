import { useEffect } from "react"
import { useRootContext } from "@/contexts/RootContext"
import { usePipelineContext, type DataType } from "@/contexts/pipeline/PipelineContext"
import { serverMessage } from "@/lib/protocol"
import { nodesNotIn, removeNodes, setGraphExperimentType } from "@/lib/pipelineGraph"
import { nodeLabel } from "@/components/pipeline/nodeStyle"

export const DATA_TYPE_LABELS: Record<DataType, string> = { ROTATION: "Rotation", TOF: "Time of flight" }

// Switching the pipeline's data type: the nodes it doesn't run (to remove), and the switch
export function useDataTypeChange() {
  const { pipeline, editPipeline, nodeKinds, scripts, setDataType } = usePipelineContext()
  const removed = (type: DataType) => {
    const kinds = nodeKinds[type]
    return pipeline && kinds ? nodesNotIn(pipeline, kinds) : []
  }
  const change = (type: DataType) => {
    const ids = removed(type).map((n) => n.id)
    editPipeline((p) => {
      const kept = removeNodes(p, ids)
      return { ...kept, ui: { ...kept.ui, experimentType: type } }
    })
    setDataType(type)
  }
  const names = (type: DataType) => removed(type).map((n) => nodeLabel(n, scripts))
  return { names, change }
}

// The graph's nodes, templates and step tabs follow the pipeline's data type
// (Pipeline Graph's dropdown, or an open dataset's)
export function usePipelineDataType() {
  const { serverWS, capabilities } = useRootContext()
  const { dataType, setError } = usePipelineContext()
  const { names, change } = useDataTypeChange()
  const dataset = capabilities.experimentType

  useEffect(() => {
    if (dataset === null) return
    const type: DataType = dataset === "TOF" ? "TOF" : "ROTATION"
    if (type === dataType) return
    const removed = names(type)
    if (removed.length) {
      setError(`Removed ${removed.join(", ")}: not run for ${DATA_TYPE_LABELS[type].toLowerCase()} data.`)
    }
    change(type)
  }, [dataset])

  useEffect(() => {
    setGraphExperimentType(dataType)
    // On connecting, the server sends rotation's
    const ws = serverWS.current
    if (ws?.readyState === WebSocket.OPEN) {
      ws.send(serverMessage("pipeline.node_types", { experimentType: dataType }))
    }
  }, [dataType, dataset])
}
