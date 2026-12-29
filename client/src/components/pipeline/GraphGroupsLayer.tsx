import type { PipelineNode } from "@/lib/diffralib"
import { GraphGroup, position } from "@/lib/pipelineGraph"
import { NODE_HEIGHT, NODE_WIDTH } from "./nodeStyle"

const PADDING = 24

interface Props {
  groups: GraphGroup[]
  nodes: PipelineNode[]
  onContextMenu: (groupId: string, screenX: number, screenY: number) => void
}

export function GraphGroupsLayer({ groups, nodes, onContextMenu }: Props) {
  const nodeMap = new Map(nodes.map((n) => [n.id, n]))
  return (
    <>
      {groups.map((group) => {
        const members = group.nodeIds.flatMap((id) => {
          const node = nodeMap.get(id)
          return node ? [position(node)] : []
        })
        if (!members.length) return null
        const minX = Math.min(...members.map((p) => p.x)) - PADDING
        const minY = Math.min(...members.map((p) => p.y)) - PADDING
        const maxX = Math.max(...members.map((p) => p.x + NODE_WIDTH)) + PADDING
        const maxY = Math.max(...members.map((p) => p.y + NODE_HEIGHT)) + PADDING
        return (
          <rect
            key={group.id}
            x={minX} y={minY} width={maxX - minX} height={maxY - minY} rx={14} ry={14}
            fill="rgba(255,255,255,0.03)" stroke="rgba(255,255,255,0.45)" strokeWidth={1.5}
            style={{ cursor: "context-menu" }}
            onContextMenu={(e) => {
              e.preventDefault()
              e.stopPropagation()
              onContextMenu(group.id, e.clientX, e.clientY)
            }}
          />
        )
      })}
    </>
  )
}
