import { useEffect } from "react"
import { useRootContext } from "@/contexts/RootContext"
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"
import { serverMessage } from "@/lib/protocol"
import { setGraphExperimentType } from "@/lib/pipelineGraph"

// The graph's nodes and templates follow the imported data (TOF or rotation)
export function usePipelineDataType() {
  const { serverWS, capabilities } = useRootContext()
  const { setDataType } = usePipelineContext()
  const experimentType = capabilities.experimentType

  useEffect(() => {
    setGraphExperimentType(experimentType)
    setDataType(experimentType === "TOF" ? "TOF" : "ROTATION")
    // On connecting, the server sends the open dataset's
    const ws = serverWS.current
    if (ws?.readyState === WebSocket.OPEN) {
      ws.send(serverMessage("pipeline.node_types", { experimentType }))
    }
  }, [experimentType])
}
