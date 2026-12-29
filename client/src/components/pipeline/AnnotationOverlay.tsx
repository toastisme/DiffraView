import { PipelineNode } from "@/lib/diffralib"
import { NodeAnnotation } from "@/contexts/pipeline/PipelineContext"
import { position } from "@/lib/pipelineGraph"
import { NODE_HEIGHT, NODE_WIDTH } from "./nodeStyle"

// A plugin's notes on nodes (pipeline.annotate, README "Plugins"): under each
// optimised node a box naming its model, with a dashed link to each node
// whose metrics it is scored on.

export const ANNOTATION_COLOR = "#13eac9"
const MODEL_WIDTH = 140
const MODEL_HEIGHT = 28
const MODEL_GAP = 38
const CHAR_WIDTH = 5.6

interface Point {
  x: number
  y: number
}

function linkPath(from: Point, to: Point): { d: string; mid: Point } {
  const dx = Math.max(60, Math.abs(to.x - from.x) * 0.5)
  const dy = Math.max(50, Math.abs(to.y - from.y) * 0.6)
  const c1 = { x: from.x + dx, y: from.y }
  const c2 = { x: to.x, y: to.y + dy }
  return {
    d: `M ${from.x} ${from.y} C ${c1.x} ${c1.y}, ${c2.x} ${c2.y}, ${to.x} ${to.y}`,
    mid: { x: (from.x + 3 * c1.x + 3 * c2.x + to.x) / 8, y: (from.y + 3 * c1.y + 3 * c2.y + to.y) / 8 },
  }
}

function Label({ x, y, text }: { x: number; y: number; text: string }) {
  const width = text.length * CHAR_WIDTH + 10
  return (
    <g style={{ pointerEvents: "none" }}>
      <rect x={x - width / 2} y={y - 9} width={width} height={18} rx={4}
        fill="hsl(222, 20%, 11%)" stroke={ANNOTATION_COLOR} strokeOpacity={0.5} />
      <text x={x} y={y} textAnchor="middle" dominantBaseline="central" fontSize={10}
        fontFamily="ui-monospace, monospace" fill={ANNOTATION_COLOR}>
        {text}
      </text>
    </g>
  )
}

export function AnnotationOverlay({ nodes, annotations }: {
  nodes: PipelineNode[]
  annotations: Record<string, NodeAnnotation>
}) {
  const byId = new Map(nodes.map((n) => [n.id, n]))
  return (
    <g data-testid="annotation-overlay">
      {Object.entries(annotations).map(([id, note]) => {
        const node = byId.get(id)
        if (!node || !note.optimised) return null
        const { x, y } = position(node)
        const boxX = x + (NODE_WIDTH - MODEL_WIDTH) / 2
        const boxY = y + NODE_HEIGHT + MODEL_GAP
        const stemTop = { x: x + NODE_WIDTH / 2, y: y + NODE_HEIGHT }
        const linkStart = { x: boxX + MODEL_WIDTH, y: boxY + MODEL_HEIGHT / 2 }
        const links = Object.entries(note.metricLinks ?? {}).filter(([t, m]) => byId.has(t) && m.length)
        const own = links.find(([t]) => t === id)?.[1] ?? []
        return (
          <g key={id}>
            <rect x={x - 5} y={y - 5} width={NODE_WIDTH + 10} height={NODE_HEIGHT + 10} rx={11}
              fill="none" stroke={ANNOTATION_COLOR} strokeWidth={1.5} strokeOpacity={0.8} />
            <path d={`M ${stemTop.x} ${stemTop.y} L ${stemTop.x} ${boxY}`} stroke={ANNOTATION_COLOR} strokeWidth={2} />
            <circle cx={stemTop.x} cy={stemTop.y} r={3.5} fill={ANNOTATION_COLOR} />
            {links.filter(([t]) => t !== id).map(([targetId, metrics]) => {
              const target = position(byId.get(targetId)!)
              const end = { x: target.x + NODE_WIDTH / 2, y: target.y + NODE_HEIGHT }
              const { d, mid } = linkPath(linkStart, end)
              return (
                <g key={targetId}>
                  <path d={d} fill="none" stroke={ANNOTATION_COLOR} strokeOpacity={0.85} strokeWidth={1.75}
                    strokeDasharray="7 5" strokeLinecap="round" />
                  <circle cx={end.x} cy={end.y} r={3.5} fill={ANNOTATION_COLOR} />
                  <Label x={mid.x} y={mid.y} text={metrics.join(", ")} />
                </g>
              )
            })}
            <rect x={boxX} y={boxY} width={MODEL_WIDTH} height={MODEL_HEIGHT} rx={6}
              fill="hsl(222, 20%, 13%)" stroke={ANNOTATION_COLOR} strokeWidth={1.5} />
            <text x={boxX + MODEL_WIDTH / 2} y={boxY + MODEL_HEIGHT / 2} textAnchor="middle"
              dominantBaseline="central" fontSize={11} fontWeight={600} fill={ANNOTATION_COLOR}
              style={{ pointerEvents: "none", userSelect: "none" }}>
              {note.model || "Model"}
            </text>
            {own.length > 0 && <Label x={stemTop.x} y={(stemTop.y + boxY) / 2} text={own.join(", ")} />}
          </g>
        )
      })}
    </g>
  )
}
