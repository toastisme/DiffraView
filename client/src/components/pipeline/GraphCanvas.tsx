import { useCallback, useEffect, useRef, useState } from "react"
import type { Pipeline, PipelineNode } from "@/lib/diffralib"
import {
  addNode, connect, groups as pipelineGroups, IMPORT, isScript, links, moveNodes, newPipeline, position,
  removeLink, removeNode, replaceNode, SCRIPT_PREFIX, setGroups, specLookup, updateNode, uniqueId,
} from "@/lib/pipelineGraph"
import { AnnotationOverlay } from "./AnnotationOverlay"
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"
import { usePluginContext } from "@/contexts/PluginContext"
import { useShowNode } from "./useShowNode"
import { useCompletedNodes } from "./useCompletedNodes"
import { Button } from "@/components/ui/button"
import { GraphNode } from "./GraphNode"
import { GraphEdges, PendingConnection } from "./GraphEdges"
import { GraphGroupsLayer } from "./GraphGroupsLayer"
import { NodePicker, PickerEntry } from "./NodePicker"
import { DataTypeSelect } from "./DataTypeSelect"
import {
  implementationLabel, kindColor, NODE_HEADER_HEIGHT, NODE_HEIGHT, NODE_PORT_ROW_HEIGHT, NODE_WIDTH,
  nodeLabel, PORT_OFFSET_X, programLabel,
} from "./nodeStyle"

const GRID_SIZE = 24

interface Menu {
  screenX: number
  screenY: number
}

interface PickerState extends Menu {
  canvasX: number
  canvasY: number
  source: string | null
}

const menuClass = "absolute z-50 min-w-44 rounded-md border border-border bg-card shadow-xl py-1"
const itemClass =
  "flex w-full items-center gap-2.5 px-3 py-1.5 text-sm text-foreground hover:bg-muted transition-colors text-left"

// The pipeline as an editable graph (README "Pipelines")
export function GraphCanvas() {
  const {
    pipeline, setPipeline, editPipeline, nodeTypes, scripts, selectedNodeId, setSelectedNodeId,
    activeStep, running, annotations, focusNode,
  } = usePipelineContext()
  const { activePlugin } = usePluginContext()
  const { showInDetails } = useShowNode()

  const containerRef = useRef<HTMLDivElement>(null)
  const [pan, setPan] = useState({ x: 40, y: 80 })
  const [zoom, setZoom] = useState(1)

  // Centres on a requested node, once the canvas is shown (next frame)
  useEffect(() => {
    const node = focusNode && pipeline?.nodes.find((n) => n.id === focusNode.id)
    if (!node) return
    const frame = requestAnimationFrame(() => {
      const el = containerRef.current
      if (!el) return
      const { width, height } = el.getBoundingClientRect()
      const { x, y } = position(node)
      setPan({ x: width / 2 - (x + NODE_WIDTH / 2) * zoom, y: height / 2 - (y + NODE_HEIGHT / 2) * zoom })
    })
    return () => cancelAnimationFrame(frame)
  }, [focusNode])
  const [pending, setPending] = useState<PendingConnection | null>(null)
  const [picker, setPicker] = useState<PickerState | null>(null)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [nodeMenu, setNodeMenu] = useState<(Menu & { nodeId: string }) | null>(null)
  const [linkMenu, setLinkMenu] = useState<(Menu & { source: string; target: string }) | null>(null)
  const [groupMenu, setGroupMenu] = useState<(Menu & { groupId: string }) | null>(null)
  const [replacing, setReplacing] = useState<(Menu & { nodeId: string }) | null>(null)
  const [canvasMenu, setCanvasMenu] = useState<(Menu & { canvasX: number; canvasY: number }) | null>(null)
  const [dragRect, setDragRect] = useState<{ x0: number; y0: number; x1: number; y1: number } | null>(null)
  const panStart = useRef<{ mx: number; my: number; px: number; py: number } | null>(null)
  const dragRectRef = useRef(dragRect)
  dragRectRef.current = dragRect

  const specOf = specLookup(scripts)
  const nodes = pipeline?.nodes ?? []
  const runningNodeIds = new Set(running && activeStep ? [activeStep.node] : [])
  const completedNodeIds = useCompletedNodes()

  const closeMenus = () => {
    setPicker(null)
    setReplacing(null)
    setNodeMenu(null)
    setLinkMenu(null)
    setGroupMenu(null)
    setCanvasMenu(null)
  }

  const toCanvas = useCallback((clientX: number, clientY: number) => {
    const rect = containerRef.current?.getBoundingClientRect()
    if (!rect) return { x: 0, y: 0 }
    return { x: (clientX - rect.left - pan.x) / zoom, y: (clientY - rect.top - pan.y) / zoom }
  }, [pan, zoom])

  const toMenu = (clientX: number, clientY: number): Menu => {
    const rect = containerRef.current?.getBoundingClientRect()
    return { screenX: clientX - (rect?.left ?? 0), screenY: clientY - (rect?.top ?? 0) }
  }

  const snap = (v: number) => Math.round(v / GRID_SIZE) * GRID_SIZE

  useEffect(() => {
    if (selectedNodeId && !nodes.some((n) => n.id === selectedNodeId)) setSelectedNodeId(null)
  }, [nodes, selectedNodeId, setSelectedNodeId])

  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (panStart.current) {
        const s = panStart.current
        setPan({ x: s.px + e.clientX - s.mx, y: s.py + e.clientY - s.my })
      } else if (dragRectRef.current) {
        const c = toCanvas(e.clientX, e.clientY)
        setDragRect({ ...dragRectRef.current, x1: c.x, y1: c.y })
      } else if (pending && !picker) {
        const c = toCanvas(e.clientX, e.clientY)
        setPending({ ...pending, currentX: c.x, currentY: c.y })
      }
    }
    const onUp = (e: MouseEvent) => {
      panStart.current = null
      if (pending && !containerRef.current?.contains(e.target as Node)) setPending(null)
    }
    window.addEventListener("mousemove", onMove)
    window.addEventListener("mouseup", onUp)
    return () => {
      window.removeEventListener("mousemove", onMove)
      window.removeEventListener("mouseup", onUp)
    }
  }, [pending, picker, toCanvas])

  // A node made from a picker entry
  const makeNode = (p: Pipeline, key: string, x: number, y: number): PipelineNode | null => {
    if (key.startsWith(SCRIPT_PREFIX)) {
      const name = key.slice(SCRIPT_PREFIX.length)
      return { id: uniqueId(p, name), kind: "analysis", implementation: key, params: {}, label: "", ui: { x, y } }
    }
    const type = nodeTypes.find((t) => `${t.implementation}:${t.kind}` === key)
    if (!type) return null
    return { id: type.nodeId, kind: type.kind, implementation: type.implementation, params: {}, label: "", ui: { x, y } }
  }

  const withNode = (p: Pipeline, key: string, x: number, y: number, source: string | null) => {
    const node = makeNode(p, key, x, y)
    if (!node) return null
    const added = addNode(p, node)
    return source === null ? added : connect(added, source, node.id, specOf)
  }

  const pickerEntries = (source: string | null): PickerEntry[] => {
    if (!pipeline) return []
    const entries: PickerEntry[] = [
      ...nodeTypes.map((t) => ({
        key: `${t.implementation}:${t.kind}`,
        kind: t.kind,
        label: programLabel(t.label, t.implementation),
        disabled: !t.available
          ? `${implementationLabel(t.implementation)} is not installed`
          : nodes.some((n) => n.id === t.nodeId)
            ? "Already in the pipeline"
            : undefined,
      })),
      ...scripts.map((s) => ({ key: `${SCRIPT_PREFIX}${s.name}`, kind: "analysis", label: s.label })),
    ]
    if (source === null) return entries
    return entries.filter((e) => !e.disabled && withNode(pipeline, e.key, 0, 0, source) !== null)
  }

  // Other programs for a node's step, and why each can't replace it
  const replacementEntries = (nodeId: string): PickerEntry[] => {
    const node = nodes.find((n) => n.id === nodeId)
    if (!pipeline || !node) return []
    return nodeTypes
      .filter((t) => t.kind === node.kind && t.implementation !== node.implementation)
      .map((t) => ({
        key: t.implementation,
        kind: t.kind,
        label: programLabel(t.label, t.implementation),
        disabled: !t.available
          ? `${implementationLabel(t.implementation)} is not installed`
          : t.kind === "scale" && t.implementation !== "dials" && nodes.some((n) => n.kind === "symmetry")
            ? `${implementationLabel(t.implementation)} Scaling finds the symmetry itself: remove the Symmetry node first`
            : replaceNode(pipeline, nodeId, t.implementation, specOf) === null
              ? "Doesn't fit the nodes it reads from or that read from it"
              : undefined,
      }))
  }

  const canReplace = (nodeId: string) => {
    const node = nodes.find((n) => n.id === nodeId)
    return !!node && node.kind !== "import" && !isScript(node)
      && nodeTypes.some((t) => t.kind === node.kind && t.implementation !== node.implementation)
  }

  const onPickerSelect = (key: string) => {
    if (!picker || running) return
    editPipeline((p) => withNode(p, key, picker.canvasX, picker.canvasY, picker.source))
    setPicker(null)
    setPending(null)
  }

  const onCanvasMouseDown = (e: React.MouseEvent) => {
    if (e.button === 1 || (e.button === 0 && e.altKey)) {
      panStart.current = { mx: e.clientX, my: e.clientY, px: pan.x, py: pan.y }
      e.preventDefault()
      return
    }
    if (e.button !== 0) return
    closeMenus()
    setSelected(new Set())
    if (!pending) {
      const c = toCanvas(e.clientX, e.clientY)
      setDragRect({ x0: c.x, y0: c.y, x1: c.x, y1: c.y })
    }
  }

  const onCanvasMouseUp = (e: React.MouseEvent) => {
    if (e.button !== 0) return
    const r = dragRectRef.current
    if (r) {
      setDragRect(null)
      if (Math.abs(r.x1 - r.x0) > 4 || Math.abs(r.y1 - r.y0) > 4) {
        const [minX, maxX] = [Math.min(r.x0, r.x1), Math.max(r.x0, r.x1)]
        const [minY, maxY] = [Math.min(r.y0, r.y1), Math.max(r.y0, r.y1)]
        setSelected(new Set(nodes.filter((n) => {
          const { x, y } = position(n)
          return x + NODE_WIDTH > minX && x < maxX && y + NODE_HEIGHT > minY && y < maxY
        }).map((n) => n.id)))
      }
      return
    }
    if (!pending || picker || running) return
    const c = toCanvas(e.clientX, e.clientY)
    setPicker({
      ...toMenu(e.clientX, e.clientY),
      canvasX: snap(c.x - PORT_OFFSET_X),
      canvasY: snap(c.y - NODE_HEADER_HEIGHT - NODE_PORT_ROW_HEIGHT / 2),
      source: pending.source,
    })
  }

  const onCanvasContextMenu = (e: React.MouseEvent) => {
    e.preventDefault()
    setPending(null)
    if (running || !pipeline) return
    const c = toCanvas(e.clientX, e.clientY)
    closeMenus()
    setCanvasMenu({
      ...toMenu(e.clientX, e.clientY),
      canvasX: snap(c.x - NODE_WIDTH / 2),
      canvasY: snap(c.y - NODE_HEIGHT / 2),
    })
  }

  const onWheel = (e: React.WheelEvent) => {
    const rect = containerRef.current?.getBoundingClientRect()
    if (!rect) return
    const factor = e.deltaY < 0 ? 1.1 : 0.9
    const mx = e.clientX - rect.left
    const my = e.clientY - rect.top
    const next = Math.max(0.2, Math.min(3, zoom * factor))
    setPan((p) => ({ x: mx - (mx - p.x) * (next / zoom), y: my - (my - p.y) * (next / zoom) }))
    setZoom(next)
  }

  const onNodeDragMove = (id: string, dx: number, dy: number) => {
    if (running) return
    const ids = selected.has(id) && selected.size > 1 ? selected : new Set([id])
    editPipeline((p) => moveNodes(p, ids, dx, dy))
  }

  const onCompleteConnection = (target: string) => {
    if (!pending || running) return
    const source = pending.source
    editPipeline((p) => connect(p, source, target, specOf))
    setPending(null)
  }

  const canAccept = (node: PipelineNode) =>
    !!pipeline && !!pending && connect(pipeline, pending.source, node.id, specOf) !== null

  const subtitle = (node: PipelineNode) =>
    node.kind === "import" ? "" : isScript(node) ? "Script" : implementationLabel(node.implementation)

  if (!pipeline) {
    return (
      <div className="dark relative w-full h-full flex items-center justify-center rounded-lg border border-border bg-card text-card-foreground">
        <DataTypeSelect />
        <div className="flex flex-col items-center gap-3 text-muted-foreground">
          <p className="text-sm">No pipeline. Load one in the Pipeline tab, or start a new one.</p>
          <Button variant="outline" size="sm" onClick={() => setPipeline(newPipeline())} data-testid="graph-new-pipeline">
            New pipeline
          </Button>
        </div>
      </div>
    )
  }

  const graphGroups = pipelineGroups(pipeline)
  const rect = dragRect && {
    x: Math.min(dragRect.x0, dragRect.x1),
    y: Math.min(dragRect.y0, dragRect.y1),
    w: Math.abs(dragRect.x1 - dragRect.x0),
    h: Math.abs(dragRect.y1 - dragRect.y0),
  }

  return (
    <div
      ref={containerRef}
      className="dark relative w-full h-full overflow-hidden rounded-lg border border-border bg-card text-card-foreground"
      data-testid="pipeline-graph"
      onContextMenu={onCanvasContextMenu}
      onMouseDown={onCanvasMouseDown}
      onMouseUp={onCanvasMouseUp}
      onWheel={onWheel}
    >
      <svg className="absolute inset-0 w-full h-full" style={{ overflow: "visible" }}>
        <g transform={`translate(${pan.x}, ${pan.y}) scale(${zoom})`}>
          <GraphGroupsLayer
            groups={graphGroups}
            nodes={nodes}
            onContextMenu={(groupId, x, y) => !running && setGroupMenu({ ...toMenu(x, y), groupId })}
          />
          <GraphEdges
            links={links(pipeline)}
            nodes={nodes}
            colorOf={(n) => kindColor(n.kind)}
            pending={pending}
            runningNodeIds={runningNodeIds}
            onContextMenu={(source, target, x, y) => {
              if (running) return
              closeMenus()
              setLinkMenu({ ...toMenu(x, y), source, target })
            }}
          />
          <AnnotationOverlay nodes={nodes} annotations={annotations} />
          {nodes.map((node) => (
            <GraphNode
              key={node.id}
              node={node}
              label={nodeLabel(node, scripts)}
              subtitle={subtitle(node)}
              color={kindColor(node.kind)}
              connecting={!!pending}
              canAccept={canAccept(node)}
              locked={running}
              isSelected={selected.has(node.id)}
              isActive={selectedNodeId === node.id}
              isRunning={runningNodeIds.has(node.id)}
              isCompleted={completedNodeIds.has(node.id)}
              zoom={zoom}
              onDragMove={onNodeDragMove}
              onStartConnection={(source, x, y) =>
                setPending({ source, startX: x, startY: y, currentX: x, currentY: y })
              }
              onCompleteConnection={onCompleteConnection}
              onDelete={(id) => editPipeline((p) => removeNode(p, id))}
              onContextMenu={(nodeId, x, y) => {
                closeMenus()
                setNodeMenu({ ...toMenu(x, y), nodeId })
              }}
              onRename={(id, label) => editPipeline((p) => updateNode(p, id, { label: label.trim() }))}
              onSelect={(id) => {
                closeMenus()
                setSelectedNodeId(id)
              }}
            />
          ))}
          {rect && (rect.w > 2 || rect.h > 2) && (
            <rect
              x={rect.x} y={rect.y} width={rect.w} height={rect.h}
              fill="rgba(96, 165, 250, 0.08)" stroke="#60a5fa" strokeWidth={1 / zoom}
              strokeDasharray={`${4 / zoom} ${2 / zoom}`} style={{ pointerEvents: "none" }}
            />
          )}
        </g>
      </svg>

      <DataTypeSelect />

      {nodeMenu && (
        <div className={menuClass} style={{ left: nodeMenu.screenX, top: nodeMenu.screenY }} onMouseDown={(e) => e.stopPropagation()}>
          {activePlugin === null && (
            <button
              className={itemClass}
              onClick={() => {
                showInDetails(nodeMenu.nodeId)
                setNodeMenu(null)
              }}
              data-testid="show-node-in-details"
            >
              Show Tab in Details
            </button>
          )}
          {!running && selected.has(nodeMenu.nodeId) && selected.size >= 2 && (
            <button
              className={itemClass}
              onClick={() => {
                const ids = [...selected]
                editPipeline((p) => setGroups(p, [
                  ...pipelineGroups(p).filter((g) => !g.nodeIds.some((n) => ids.includes(n))),
                  { id: `group_${Date.now()}`, nodeIds: ids },
                ]))
                setSelected(new Set())
                setNodeMenu(null)
              }}
            >
              Group {selected.size} selected nodes
            </button>
          )}
          {!running && canReplace(nodeMenu.nodeId) && (
            <button
              className={itemClass}
              data-testid="change-node"
              onClick={() => {
                setReplacing(nodeMenu)
                setNodeMenu(null)
              }}
            >
              Change node…
            </button>
          )}
          {!running && nodeMenu.nodeId !== IMPORT && (
            <button
              className={`${itemClass} text-destructive`}
              onClick={() => {
                editPipeline((p) => removeNode(p, nodeMenu.nodeId))
                setNodeMenu(null)
              }}
            >
              Remove node
            </button>
          )}
          {!running && nodeMenu.nodeId === IMPORT && !(selected.has(nodeMenu.nodeId) && selected.size >= 2) && (
            <p className="px-3 py-1.5 text-xs text-muted-foreground">Import can't be removed</p>
          )}
        </div>
      )}

      {linkMenu && (
        <div className={menuClass} style={{ left: linkMenu.screenX, top: linkMenu.screenY }} onMouseDown={(e) => e.stopPropagation()}>
          <button
            className={`${itemClass} text-destructive`}
            data-testid="remove-link"
            onClick={() => {
              editPipeline((p) => removeLink(p, linkMenu.source, linkMenu.target))
              setLinkMenu(null)
            }}
          >
            Remove link
          </button>
        </div>
      )}

      {groupMenu && (
        <div className={menuClass} style={{ left: groupMenu.screenX, top: groupMenu.screenY }} onMouseDown={(e) => e.stopPropagation()}>
          <button
            className={itemClass}
            onClick={() => {
              editPipeline((p) => setGroups(p, pipelineGroups(p).filter((g) => g.id !== groupMenu.groupId)))
              setGroupMenu(null)
            }}
          >
            Ungroup
          </button>
        </div>
      )}

      {canvasMenu && (
        <div className={menuClass} style={{ left: canvasMenu.screenX, top: canvasMenu.screenY }} onMouseDown={(e) => e.stopPropagation()}>
          <button
            className={itemClass}
            data-testid="add-node"
            onClick={() => {
              setCanvasMenu(null)
              setPicker({ ...canvasMenu, source: null })
            }}
          >
            Add node
          </button>
          {nodes.length > 1 && (
            <>
              <div className="my-1 h-px bg-border mx-2" />
              <button
                className={`${itemClass} text-destructive`}
                onClick={() => {
                  editPipeline((p) => ({
                    ...p,
                    nodes: p.nodes.filter((n) => n.id === IMPORT),
                    edges: [],
                    ui: { ...p.ui, groups: [] },
                  }))
                  setCanvasMenu(null)
                }}
              >
                Remove all nodes
              </button>
            </>
          )}
        </div>
      )}

      {picker && (
        <NodePicker
          x={picker.screenX}
          y={picker.screenY}
          label={picker.source ? "Add connected node" : "Add node"}
          entries={pickerEntries(picker.source)}
          onSelect={onPickerSelect}
          onClose={() => {
            setPicker(null)
            setPending(null)
          }}
        />
      )}

      {replacing && (
        <NodePicker
          x={replacing.screenX}
          y={replacing.screenY}
          label={`Change ${nodeLabel(nodes.find((n) => n.id === replacing.nodeId)!, scripts)} to`}
          entries={replacementEntries(replacing.nodeId)}
          emptyText="No other program runs this step"
          onSelect={(implementation) => {
            if (!running) editPipeline((p) => replaceNode(p, replacing.nodeId, implementation, specOf))
            setReplacing(null)
          }}
          onClose={() => setReplacing(null)}
        />
      )}

      {nodes.length <= 1 && !picker && (
        <div className="absolute inset-x-0 bottom-12 text-center text-sm text-muted-foreground pointer-events-none">
          Drag from Import's output, or right-click, to add a node
        </div>
      )}
      {running && (
        <div className="absolute top-3 left-1/2 -translate-x-1/2 text-xs bg-card border border-border rounded px-2.5 py-1 pointer-events-none">
          The pipeline can't be edited while it runs
        </div>
      )}
      {selected.size > 0 && !running && (
        <div className="absolute top-3 left-1/2 -translate-x-1/2 text-xs text-blue-400 bg-card border border-border rounded px-2.5 py-1 pointer-events-none">
          {selected.size} node{selected.size > 1 ? "s" : ""} selected — right-click to group
        </div>
      )}
      <div className="absolute bottom-3 right-3 text-xs text-muted-foreground bg-card border border-border rounded px-2 py-1">
        {Math.round(zoom * 100)}%
      </div>
    </div>
  )
}
