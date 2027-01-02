import { useCallback, useState } from "react"
import type { PipelineNode } from "@/lib/diffralib"
import { position } from "@/lib/pipelineGraph"
import {
  NODE_HEADER_HEIGHT, NODE_HEIGHT, NODE_PORT_ROW_HEIGHT, NODE_WIDTH, PORT_OFFSET_X, PORT_RADIUS,
} from "./nodeStyle"
import { DONE_GREEN } from "./useCompletedNodes"

const RUNNING_PULSE_SECONDS = 2.8

export function portCenter(node: PipelineNode, kind: "input" | "output") {
  const { x, y } = position(node)
  return {
    x: kind === "input" ? x + PORT_OFFSET_X : x + NODE_WIDTH - PORT_OFFSET_X,
    y: y + NODE_HEADER_HEIGHT + NODE_PORT_ROW_HEIGHT / 2 + (kind === "output" ? NODE_PORT_ROW_HEIGHT : 0),
  }
}

interface Props {
  node: PipelineNode
  label: string
  subtitle: string
  color: string
  connecting: boolean
  canAccept: boolean
  locked: boolean
  isSelected: boolean
  isActive: boolean
  isRunning: boolean
  isCompleted: boolean
  zoom: number
  onDragMove: (id: string, dx: number, dy: number) => void
  onStartConnection: (id: string, x: number, y: number) => void
  onCompleteConnection: (id: string) => void
  onDelete: (id: string) => void
  onContextMenu: (id: string, screenX: number, screenY: number) => void
  onRename: (id: string, label: string) => void
  onSelect: (id: string) => void
}

export function GraphNode({
  node, label, subtitle, color, connecting, canAccept, locked, isSelected, isActive, isRunning, isCompleted, zoom,
  onDragMove, onStartConnection, onCompleteConnection, onDelete, onContextMenu, onRename, onSelect,
}: Props) {
  const [isEditing, setIsEditing] = useState(false)
  const { x, y } = position(node)
  const removable = node.kind !== "import" && !locked

  const handleMouseDown = useCallback((e: React.MouseEvent) => {
    if (e.button !== 0) return
    e.stopPropagation()
    const start = { x: e.clientX, y: e.clientY }
    let last = { ...start }
    let moved = false
    const onMove = (me: MouseEvent) => {
      if (Math.abs(me.clientX - start.x) > 3 || Math.abs(me.clientY - start.y) > 3) moved = true
      onDragMove(node.id, (me.clientX - last.x) / zoom, (me.clientY - last.y) / zoom)
      last = { x: me.clientX, y: me.clientY }
    }
    const onUp = () => {
      window.removeEventListener("mousemove", onMove)
      window.removeEventListener("mouseup", onUp)
      if (!moved) onSelect(node.id)
    }
    window.addEventListener("mousemove", onMove)
    window.addEventListener("mouseup", onUp)
  }, [node.id, zoom, onDragMove, onSelect])

  const commitRename = (value: string) => {
    onRename(node.id, value)
    setIsEditing(false)
  }

  const inputC = portCenter(node, "input")
  const outputC = portCenter(node, "output")

  return (
    <g
      transform={`translate(${x}, ${y})`}
      data-testid={`graph-node-${node.id}`}
      onContextMenu={(e) => {
        e.preventDefault()
        e.stopPropagation()
        onContextMenu(node.id, e.clientX, e.clientY)
      }}
    >
      {isRunning && (
        <rect
          x={-7} y={-7} width={NODE_WIDTH + 14} height={NODE_HEIGHT + 14} rx={13} ry={13}
          fill="none" stroke={color} style={{ pointerEvents: "none" }}
        >
          <animate attributeName="opacity" values="0.15;0.95;0.15" dur={`${RUNNING_PULSE_SECONDS}s`} repeatCount="indefinite" />
          <animate attributeName="stroke-width" values="2;5.5;2" dur={`${RUNNING_PULSE_SECONDS}s`} repeatCount="indefinite" />
        </rect>
      )}
      {isSelected && (
        <rect
          x={-4} y={-4} width={NODE_WIDTH + 8} height={NODE_HEIGHT + 8} rx={10} ry={10}
          fill="none" stroke="#60a5fa" strokeWidth={2} strokeDasharray="6 3" style={{ pointerEvents: "none" }}
        />
      )}
      {isActive && (
        <rect
          x={-4} y={-4} width={NODE_WIDTH + 8} height={NODE_HEIGHT + 8} rx={10} ry={10}
          fill="none" stroke="white" strokeWidth={2.5} style={{ pointerEvents: "none" }}
        />
      )}

      <rect x={2} y={3} width={NODE_WIDTH} height={NODE_HEIGHT} rx={6} ry={6} fill="rgba(0,0,0,0.4)" />
      <rect
        width={NODE_WIDTH} height={NODE_HEIGHT} rx={6} ry={6}
        fill="hsl(222, 18%, 18%)" stroke="hsl(222, 18%, 30%)" strokeWidth={1.5}
        style={{ cursor: "grab" }} onMouseDown={handleMouseDown}
      />
      <rect
        width={NODE_WIDTH} height={NODE_HEADER_HEIGHT} rx={6} ry={6} fill={color}
        style={{ cursor: "grab" }} onMouseDown={handleMouseDown}
        onDoubleClick={(e) => {
          if (locked) return
          e.stopPropagation()
          setIsEditing(true)
        }}
      />
      <rect y={NODE_HEADER_HEIGHT - 6} width={NODE_WIDTH} height={6} fill={color} onMouseDown={handleMouseDown} />
      {isCompleted && (
        <rect
          width={NODE_WIDTH} height={NODE_HEIGHT} rx={6} ry={6} fill="none" stroke={DONE_GREEN} strokeWidth={2}
          style={{ pointerEvents: "none" }} data-testid={`graph-node-done-${node.id}`}
        />
      )}

      {!isEditing && (
        <text
          x={NODE_WIDTH / 2} y={NODE_HEADER_HEIGHT / 2} dominantBaseline="middle" textAnchor="middle"
          fill="white" fontSize={12} fontWeight={600} style={{ pointerEvents: "none", userSelect: "none" }}
        >
          {label}
        </text>
      )}
      {isEditing && (
        <foreignObject x={4} y={4} width={NODE_WIDTH - 24} height={NODE_HEADER_HEIGHT - 8}>
          <input
            autoFocus
            defaultValue={node.label}
            placeholder={label}
            style={{
              width: "100%", height: "100%", background: "rgba(0,0,0,0.35)", border: "none",
              borderRadius: "4px", color: "white", fontSize: "12px", fontWeight: 600,
              textAlign: "center", outline: "none", padding: "0 4px", fontFamily: "inherit",
            }}
            onBlur={(e) => commitRename(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") commitRename(e.currentTarget.value)
              if (e.key === "Escape") setIsEditing(false)
              e.stopPropagation()
            }}
            onMouseDown={(e) => e.stopPropagation()}
          />
        </foreignObject>
      )}

      {removable && (
        <g
          transform={`translate(${NODE_WIDTH}, 0)`}
          style={{ cursor: "pointer" }}
          data-testid={`graph-node-delete-${node.id}`}
          onMouseDown={(e) => e.stopPropagation()}
          onClick={(e) => {
            e.stopPropagation()
            onDelete(node.id)
          }}
        >
          <circle r={8} fill="hsl(222, 18%, 28%)" stroke="hsl(222, 18%, 40%)" strokeWidth={1} />
          <text dominantBaseline="middle" textAnchor="middle" fill="hsl(215, 16%, 75%)" fontSize={11} fontWeight={700} style={{ userSelect: "none" }}>
            ×
          </text>
        </g>
      )}

      <text
        x={PORT_OFFSET_X + PORT_RADIUS + 6} y={NODE_HEADER_HEIGHT + NODE_PORT_ROW_HEIGHT / 2}
        dominantBaseline="middle" fill="hsl(215, 16%, 65%)" fontSize={11}
        style={{ pointerEvents: "none", userSelect: "none" }}
      >
        {subtitle}
      </text>
      <text
        x={NODE_WIDTH - PORT_OFFSET_X - PORT_RADIUS - 6} y={NODE_HEADER_HEIGHT + NODE_PORT_ROW_HEIGHT * 1.5}
        dominantBaseline="middle" textAnchor="end" fill="hsl(215, 16%, 65%)" fontSize={11}
        style={{ pointerEvents: "none", userSelect: "none" }}
      >
        Output
      </text>

      {node.kind !== "import" && (
        <circle
          cx={inputC.x - x} cy={inputC.y - y} r={PORT_RADIUS}
          fill={canAccept ? color : "hsl(222, 18%, 30%)"}
          stroke={canAccept ? "white" : "hsl(222, 18%, 45%)"} strokeWidth={2}
          style={{ cursor: canAccept ? "crosshair" : connecting ? "not-allowed" : "default" }}
          data-testid={`graph-node-input-${node.id}`}
          onMouseUp={(e) => {
            e.stopPropagation()
            if (canAccept) onCompleteConnection(node.id)
          }}
        />
      )}
      <circle
        cx={outputC.x - x} cy={outputC.y - y} r={PORT_RADIUS} fill={color} stroke="white" strokeWidth={2}
        style={{ cursor: locked ? "default" : "crosshair" }}
        data-testid={`graph-node-output-${node.id}`}
        onMouseDown={(e) => {
          e.stopPropagation()
          e.preventDefault()
          if (!locked) onStartConnection(node.id, outputC.x, outputC.y)
        }}
        onMouseUp={(e) => e.stopPropagation()}
      />
    </g>
  )
}
