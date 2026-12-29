import type { PipelineNode } from "@/lib/diffralib"
import { scriptName, SCRIPT_PREFIX, updateNode } from "@/lib/pipelineGraph"
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"
import { Card, CardContent } from "@/components/ui/card"
import { KIND_LABELS, nodeLabel } from "./nodeStyle"
import { ReportChart } from "./ReportChart"

interface Series {
  x: number[]
  y: (number | null)[]
  x_label?: string
}

const selectClass = "rounded-md border border-input bg-background px-2 py-1 text-xs"

// A script node (custom_scripts/): its script and params, what it may set
// and its last results
export function ScriptTab({ nodeId }: { nodeId: string }) {
  const { pipeline, editPipeline, scripts, stepResults, running } = usePipelineContext()
  const node = pipeline?.nodes.find((n) => n.id === nodeId)
  if (!pipeline || !node) return null

  const name = scriptName(node)
  const script = scripts.find((s) => s.name === name)
  const edit = (patch: Partial<PipelineNode>) => editPipeline((p) => updateNode(p, nodeId, patch))
  const setValue = (key: string, value: string) => edit({ params: { ...node.params, [key]: value } })
  const targets = pipeline.edges.filter((e) => e.source === nodeId).map((e) => e.target)
  const targetKinds = new Set<string>(pipeline.nodes.filter((n) => targets.includes(n.id)).map((n) => n.kind))
  const lastResult = [...stepResults].reverse().find((r) => r.node === nodeId)
  const adjusted = (lastResult?.adjusted ?? {}) as Record<string, Record<string, unknown[]>>
  const series = (lastResult?.series ?? {}) as Record<string, Series>

  return (
    <Card className="h-full overflow-y-auto" data-testid={`script-tab-${nodeId}`}>
      <CardContent className="pt-4 space-y-4 text-sm">
        <h2 className="text-base font-semibold">{nodeLabel(node, scripts)}</h2>

        <div className="space-y-1">
          <p className="font-medium">Script</p>
          <select
            value={name}
            disabled={running}
            onChange={(e) => edit({ implementation: `${SCRIPT_PREFIX}${e.target.value}`, params: {} })}
            className={`w-full ${selectClass}`}
          >
            {scripts.map((s) => <option key={s.name} value={s.name}>{s.label}</option>)}
            {!script && <option value={name}>{name} (not found)</option>}
          </select>
          {script?.description && <p className="text-xs text-muted-foreground">{script.description}</p>}
        </div>

        {script && Object.keys(script.params).length > 0 && (
          <div className="space-y-1">
            <p className="font-medium">Params</p>
            {Object.entries(script.params).map(([key, param]) => {
              const value = node.params[key] ?? String(param.default)
              return (
                <label key={key} className="flex items-center justify-between gap-2 text-xs border-t border-border pt-1" title={param.help}>
                  <span className="text-muted-foreground">{key}</span>
                  {param.choices.length > 0 || param.type === "bool" ? (
                    <select value={value} disabled={running} onChange={(e) => setValue(key, e.target.value)} className={`w-1/2 ${selectClass}`}>
                      {(param.choices.length > 0 ? param.choices : ["true", "false"]).map((c) => (
                        <option key={c} value={c}>{c}</option>
                      ))}
                    </select>
                  ) : (
                    <input
                      key={`${name}:${value}`}
                      defaultValue={value}
                      disabled={running}
                      onBlur={(e) => e.target.value !== value && setValue(key, e.target.value)}
                      onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
                      className={`w-1/2 ${selectClass}`}
                    />
                  )}
                </label>
              )
            })}
          </div>
        )}

        {script && Object.keys(script.adjusts).length > 0 && (
          <div className="space-y-1">
            <p className="font-medium">May Set</p>
            {Object.entries(script.adjusts).map(([kind, names]) => (
              <p key={kind} className="text-xs">
                {KIND_LABELS[kind] ?? kind}: {names.join(", ")}
                {!targetKinds.has(kind) && (
                  <span className="text-muted-foreground"> (link this node to a {KIND_LABELS[kind] ?? kind} node to apply)</span>
                )}
              </p>
            ))}
          </div>
        )}

        <div className="space-y-1">
          <p className="font-medium">Metrics</p>
          {!script || script.metrics.length === 0 ? (
            <p className="text-xs text-muted-foreground">This script reports no metrics.</p>
          ) : (
            <ul className="space-y-0.5">
              {script.metrics.map((metric) => {
                const value = lastResult?.output_metrics[metric]
                return (
                  <li key={metric} className="flex items-center justify-between gap-2 text-xs border-t border-border pt-1">
                    <span className="text-muted-foreground">{metric}</span>
                    <span>{typeof value === "number" ? value.toFixed(3) : "—"}</span>
                  </li>
                )
              })}
            </ul>
          )}
        </div>

        {Object.keys(adjusted).length > 0 && (
          <div className="space-y-1">
            <p className="font-medium">Set Params</p>
            <ul className="space-y-0.5">
              {Object.entries(adjusted).flatMap(([kind, values]) =>
                Object.entries(values).map(([param, value]) => (
                  <li key={`${kind}.${param}`} className="flex items-center justify-between gap-2 text-xs border-t border-border pt-1">
                    <span className="text-muted-foreground">{KIND_LABELS[kind] ?? kind}: {param}</span>
                    <span>{Array.isArray(value) ? value.join(", ") : String(value)}</span>
                  </li>
                ))
              )}
            </ul>
          </div>
        )}

        {Object.entries(series).map(([title, s]) => (
          <ReportChart
            key={title}
            title={title}
            points={s.x.map((x, i) => ({ x, y: s.y[i] }))}
            formatX={(x) => String(Math.round(x))}
            xLabel={s.x_label ?? ""}
          />
        ))}
      </CardContent>
    </Card>
  )
}
