import { useEffect, useRef } from "react"
import { ClipLoader } from "react-spinners"
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"
import { processingSpec } from "@/lib/pipelineGraph"
import { Card, CardContent } from "@/components/ui/card"
import { useTheme } from "@/hooks/useTheme"
import { implementationLabel, nodeLabel } from "./nodeStyle"

// A pipeline node with no step tab of its own (e.g. TOF symmetry, scaling,
// export): what it runs, and the followed run's results and log for it
export function PipelineNodeTab({ nodeId, note }: { nodeId: string; note?: string }) {
  const { pipeline, stepResults, nodeLogs, runningNode, datasets } = usePipelineContext()
  const { isDark } = useTheme()
  const logRef = useRef<HTMLPreElement>(null)
  const node = pipeline?.nodes.find((n) => n.id === nodeId)
  const log = nodeLogs[nodeId] ?? ""

  useEffect(() => {
    if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight
  }, [log])

  if (!node) return null
  const spec = processingSpec(node.kind, node.implementation)
  const running = runningNode === nodeId
  const result = [...stepResults].reverse().find((r) => r.node === nodeId)
  const status = running ? "Running" : result === undefined ? "Not run" : result.ok ? "Done" : "Failed"
  const metrics = Object.entries(result?.output_metrics ?? {})
  const outputs = Object.values(result?.output_files ?? {})

  return (
    <Card className="h-full flex flex-col" data-testid={`node-tab-${nodeId}`}>
      <CardContent className="pt-4 flex flex-col gap-3 text-sm min-h-0 flex-1">
        <div className="flex items-center gap-3">
          <h2 className="text-base font-semibold">{nodeLabel(node)}</h2>
          <span className="text-xs text-muted-foreground">
            {implementationLabel(node.implementation)}{spec?.program ? `: ${spec.program}` : ""}
          </span>
          <span
            className={`ml-auto flex items-center gap-1.5 text-xs ${status === "Failed" ? "text-red-500" : ""}`}
            data-testid={`node-tab-status-${nodeId}`}
          >
            {running && <ClipLoader color={isDark ? "#ffffff" : "#0f172a"} size={12} />}
            {status}{datasets.count > 1 && datasets.name ? ` (${datasets.name})` : ""}
          </span>
        </div>
        {note && <p className="text-xs text-muted-foreground">{note}</p>}
        {metrics.length > 0 && (
          <div className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-0.5 text-xs">
            {metrics.map(([key, value]) => (
              <span key={key} className="contents">
                <span className="text-muted-foreground">{key}</span>
                <span>{Number.isInteger(value) ? value : value.toFixed(3)}</span>
              </span>
            ))}
          </div>
        )}
        {outputs.length > 0 && (
          <div className="text-xs">
            <span className="text-muted-foreground">Output: </span>
            {outputs.map((path) => path.split(/[\\/]/).pop()).join(", ")}
          </div>
        )}
        <pre
          ref={logRef}
          className="flex-1 min-h-0 overflow-auto rounded-sm border border-border bg-muted/40 p-2 text-xs whitespace-pre-wrap"
        >
          {log || (running ? "Waiting for output…" : "No log for this run.")}
        </pre>
      </CardContent>
    </Card>
  )
}
