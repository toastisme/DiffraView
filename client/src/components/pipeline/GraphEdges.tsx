import type { PipelineNode } from "@/lib/diffralib"
import { portCenter } from "./GraphNode"

export interface PendingConnection {
  source: string
  startX: number
  startY: number
  currentX: number
  currentY: number
}

function bezierPath(x1: number, y1: number, x2: number, y2: number): string {
  const dx = Math.abs(x2 - x1) * 0.6 + 40
  return `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`
}

interface Props {
  links: { source: string; target: string; params: boolean }[]
  nodes: PipelineNode[]
  colorOf: (node: PipelineNode) => string
  pending: PendingConnection | null
  runningNodeIds: Set<string>
  onContextMenu: (source: string, target: string, screenX: number, screenY: number) => void
}

// One line per linked pair of nodes; a script setting params is dashed
export function GraphEdges({ links, nodes, colorOf, pending, runningNodeIds, onContextMenu }: Props) {
  const nodeMap = new Map(nodes.map((n) => [n.id, n]))

  return (
    <>
      <defs>
        <filter id="glow">
          <feGaussianBlur stdDeviation="2" result="blur" />
          <feMerge>
            <feMergeNode in="blur" />
            <feMergeNode in="SourceGraphic" />
          </feMerge>
        </filter>
      </defs>

      {links.map((link) => {
        const from = nodeMap.get(link.source)
        const to = nodeMap.get(link.target)
        if (!from || !to) return null
        const start = portCenter(from, "output")
        const end = portCenter(to, "input")
        const d = bezierPath(start.x, start.y, end.x, end.y)
        return (
          <g
            key={`${link.source}-${link.target}`}
            data-testid={`graph-link-${link.source}-${link.target}`}
            onContextMenu={(e) => {
              e.preventDefault()
              e.stopPropagation()
              onContextMenu(link.source, link.target, e.clientX, e.clientY)
            }}
          >
            <path d={d} fill="none" stroke="rgba(0,0,0,0.5)" strokeWidth={5} strokeLinecap="round" />
            <path
              d={d} fill="none" stroke={colorOf(from)} strokeWidth={2.5} strokeLinecap="round"
              strokeDasharray={link.params ? "6 4" : undefined} filter="url(#glow)"
            />
            <path d={d} fill="none" stroke="transparent" strokeWidth={12} style={{ cursor: "context-menu" }} />
            {runningNodeIds.has(link.target) && !link.params && (
              <path
                d={d} fill="none" stroke="white" strokeOpacity={0.9} strokeWidth={2.5}
                strokeLinecap="round" strokeDasharray="6 14" style={{ pointerEvents: "none" }}
              >
                <animate attributeName="stroke-dashoffset" values="20;0" dur="2s" repeatCount="indefinite" />
              </path>
            )}
          </g>
        )
      })}

      {pending && (
        <g style={{ pointerEvents: "none" }}>
          <path
            d={bezierPath(pending.startX, pending.startY, pending.currentX, pending.currentY)}
            fill="none" stroke="rgba(255,255,255,0.15)" strokeWidth={5} strokeLinecap="round"
          />
          <path
            d={bezierPath(pending.startX, pending.startY, pending.currentX, pending.currentY)}
            fill="none" stroke="rgba(255,255,255,0.75)" strokeWidth={2.5} strokeLinecap="round"
            strokeDasharray="8 4"
          />
          <circle cx={pending.currentX} cy={pending.currentY} r={5} fill="white" />
        </g>
      )}
    </>
  )
}
