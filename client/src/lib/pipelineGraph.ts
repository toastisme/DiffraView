// Editing a DiffraLib Pipeline as a graph (README "Pipelines"). Pure
// functions: each returns a new Pipeline. Nodes keep their canvas position
// in ui.x/ui.y and the pipeline its groups in ui.groups.
import type { ArtefactType, ExperimentType, Pipeline, PipelineEdge, PipelineNode, StepSpec } from "@/lib/diffralib"
import { stepSpecs } from "@/lib/diffralib"

export const PARAMS_SLOT = "params"
export const IMPORT = "import"
export const SCRIPT_PREFIX = "script:"
// The data the graph's specs are for: the imported data's (rotation before import)
let experimentType: ExperimentType = "ROTATION"
export function setGraphExperimentType(value: string | null) {
  experimentType = value === "TOF" ? "TOF" : "ROTATION"
}

// A custom_scripts/ declaration (pipeline.list_scripts), with its spec
export interface ScriptDeclaration {
  name: string
  label: string
  description: string
  inputs: Record<string, string>
  params: Record<string, { type: string; default: unknown; help: string; choices: string[] }>
  metrics: string[]
  adjusts: Record<string, string[]>
  spec: StepSpec
}

export interface GraphGroup {
  id: string
  nodeIds: string[]
}

export type SpecOf = (node: PipelineNode) => StepSpec | undefined

export function isScript(node: PipelineNode): boolean {
  return node.implementation.startsWith(SCRIPT_PREFIX)
}

export function scriptName(node: PipelineNode): string {
  return node.implementation.slice(SCRIPT_PREFIX.length)
}

export function newPipeline(): Pipeline {
  return {
    schema_version: 1,
    name: "",
    nodes: [{ id: IMPORT, kind: "import", implementation: "dials", params: {}, label: "", ui: { x: 0, y: 0 } }],
    edges: [],
    inputs: {},
    ui: {},
  }
}

export function position(node: PipelineNode): { x: number; y: number } {
  return { x: Number(node.ui?.x ?? 0), y: Number(node.ui?.y ?? 0) }
}

export function groups(pipeline: Pipeline): GraphGroup[] {
  return (pipeline.ui?.groups as GraphGroup[] | undefined) ?? []
}

export function setGroups(pipeline: Pipeline, value: GraphGroup[]): Pipeline {
  return { ...pipeline, ui: { ...pipeline.ui, groups: value } }
}

// The registered spec of a processing node, for the graph's data
export function processingSpec(kind: string, implementation: string): StepSpec | undefined {
  return stepSpecs.find(
    (s) => s.kind === kind && s.implementation === implementation && s.experiment_types.includes(experimentType)
  )
}

export function specLookup(scripts: ScriptDeclaration[]): SpecOf {
  return (node) =>
    isScript(node)
      ? scripts.find((s) => s.name === scriptName(node))?.spec
      : processingSpec(node.kind, node.implementation)
}

function sameType(a: ArtefactType, b: ArtefactType): boolean {
  return a.kind === b.kind && a.stage === b.stage
}

const isData = (e: PipelineEdge) => e.source_slot !== PARAMS_SLOT

// (source, target, params) of each pair of connected nodes, once
export function links(pipeline: Pipeline): { source: string; target: string; params: boolean }[] {
  const seen = new Map<string, { source: string; target: string; params: boolean }>()
  for (const e of pipeline.edges) {
    const key = `${e.source}\u0000${e.target}`
    if (!seen.has(key)) seen.set(key, { source: e.source, target: e.target, params: !isData(e) })
  }
  return [...seen.values()]
}

// Nodes id reads data from, directly or not
export function upstream(pipeline: Pipeline, id: string): string[] {
  const seen = new Set<string>()
  const todo = [id]
  while (todo.length) {
    const current = todo.pop()!
    for (const e of pipeline.edges) {
      if (e.target === current && isData(e) && !seen.has(e.source)) {
        seen.add(e.source)
        todo.push(e.source)
      }
    }
  }
  return order(pipeline).filter((n) => seen.has(n))
}

// Node ids with every node after the nodes it reads from (display order otherwise)
export function order(pipeline: Pipeline): string[] {
  const pending = new Map(
    pipeline.nodes.map((n) => [n.id, new Set(pipeline.edges.filter((e) => e.target === n.id).map((e) => e.source))])
  )
  const result: string[] = []
  while (pending.size) {
    const ready = [...pending.entries()].find(([, deps]) => [...deps].every((d) => !pending.has(d)))
    if (!ready) {
      result.push(...pending.keys())
      break
    }
    result.push(ready[0])
    pending.delete(ready[0])
  }
  return result
}

export function addNode(pipeline: Pipeline, node: PipelineNode): Pipeline {
  return { ...pipeline, nodes: [...pipeline.nodes, node] }
}

export function updateNode(pipeline: Pipeline, id: string, patch: Partial<PipelineNode>): Pipeline {
  return { ...pipeline, nodes: pipeline.nodes.map((n) => (n.id === id ? { ...n, ...patch } : n)) }
}

export function removeNode(pipeline: Pipeline, id: string): Pipeline {
  const kept = groups(pipeline)
    .map((g) => ({ ...g, nodeIds: g.nodeIds.filter((n) => n !== id) }))
    .filter((g) => g.nodeIds.length >= 2)
  return setGroups(
    {
      ...pipeline,
      nodes: pipeline.nodes.filter((n) => n.id !== id),
      edges: pipeline.edges.filter((e) => e.source !== id && e.target !== id),
    },
    kept
  )
}

export function removeLink(pipeline: Pipeline, source: string, target: string): Pipeline {
  return { ...pipeline, edges: pipeline.edges.filter((e) => !(e.source === source && e.target === target)) }
}

export function moveNodes(pipeline: Pipeline, ids: Set<string>, dx: number, dy: number): Pipeline {
  return {
    ...pipeline,
    nodes: pipeline.nodes.map((n) => {
      if (!ids.has(n.id)) return n
      const { x, y } = position(n)
      return { ...n, ui: { ...n.ui, x: x + dx, y: y + dy } }
    }),
  }
}

export function uniqueId(pipeline: Pipeline, base: string): string {
  let id = base
  for (let n = 2; pipeline.nodes.some((node) => node.id === id); n++) id = `${base}_${n}`
  return id
}

// Data edges into each unconnected input of target from the latest
// candidate with an output it accepts (as diffralib's Pipeline.auto_connect)
function autoConnect(pipeline: Pipeline, target: string, candidates: string[], specOf: SpecOf): PipelineEdge[] {
  const node = pipeline.nodes.find((n) => n.id === target)
  const spec = node && specOf(node)
  if (!spec) return []
  const added: PipelineEdge[] = []
  for (const [slotName, slot] of Object.entries(spec.inputs)) {
    if (pipeline.edges.some((e) => e.target === target && e.target_slot === slotName)) continue
    for (const sourceId of [...candidates].reverse()) {
      const source = pipeline.nodes.find((n) => n.id === sourceId)
      const sourceSpec = source && specOf(source)
      if (!sourceSpec) continue
      const output = Object.entries(sourceSpec.outputs).find(([, out]) =>
        slot.accepts.some((t) => sameType(t, out.type))
      )
      if (output) {
        added.push({ source: sourceId, source_slot: output[0], target, target_slot: slotName })
        break
      }
    }
  }
  return added
}

// Connects source to target: a script sets target's params; anything else
// feeds target's inputs from source or what it reads. null if nothing fits
// or a required input would be left unfed (e.g. index straight from import).
export function connect(pipeline: Pipeline, source: string, target: string, specOf: SpecOf): Pipeline | null {
  if (source === target) return null
  const sourceNode = pipeline.nodes.find((n) => n.id === source)
  const targetNode = pipeline.nodes.find((n) => n.id === target)
  if (!sourceNode || !targetNode || targetNode.kind === "import") return null
  if (isScript(sourceNode)) {
    const adjusts = specOf(sourceNode)?.adjusts ?? {}
    if (isScript(targetNode) || !(targetNode.kind in adjusts)) return null
    if (pipeline.edges.some((e) => e.source === source && e.target === target)) return null
    return {
      ...pipeline,
      edges: [...pipeline.edges, { source, source_slot: PARAMS_SLOT, target, target_slot: PARAMS_SLOT }],
    }
  }
  if (upstream(pipeline, source).includes(target)) return null
  const added = autoConnect(pipeline, target, [...upstream(pipeline, source), source], specOf)
  if (!added.some((e) => e.source === source)) return null
  const edges = [...pipeline.edges, ...added]
  const inputs = Object.entries(specOf(targetNode)?.inputs ?? {})
  const fed = (slot: string) => edges.some((e) => e.target === target && e.target_slot === slot)
  if (inputs.some(([slot, spec]) => !spec.optional && !fed(slot))) return null
  return { ...pipeline, edges }
}

// The node run by another program, keeping its id, label and position (its
// params are the old program's, so dropped). Its inputs are fed as before,
// else from what it read from, and what read from it still gets an output
// it accepts; null if either fails.
export function replaceNode(
  pipeline: Pipeline, id: string, implementation: string, specOf: SpecOf
): Pipeline | null {
  const old = pipeline.nodes.find((n) => n.id === id)
  if (!old || old.kind === "import" || isScript(old)) return null
  const ui = { ...old.ui }
  delete ui.fallback
  const node: PipelineNode = { ...old, implementation, params: {}, ui }
  const spec = specOf(node)
  if (!spec) return null
  const nodes = pipeline.nodes.map((n) => (n.id === id ? node : n))
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const outputType = (e: PipelineEdge) => {
    const source = byId.get(e.source)
    return source && specOf(source)?.outputs[e.source_slot]?.type
  }

  const edges: PipelineEdge[] = []
  for (const e of pipeline.edges) {
    if (!isData(e) || (e.source !== id && e.target !== id)) {
      edges.push(e)
    } else if (e.target === id) {
      const type = outputType(e)
      if (type && spec.inputs[e.target_slot]?.accepts.some((t) => sameType(t, type))) edges.push(e)
    } else {
      const target = byId.get(e.target)
      const accepts = (target && specOf(target)?.inputs[e.target_slot]?.accepts) ?? []
      const output = Object.entries(spec.outputs).find(
        ([slot, out]) => slot === e.source_slot && accepts.some((t) => sameType(t, out.type))
      ) ?? Object.entries(spec.outputs).find(([, out]) => accepts.some((t) => sameType(t, out.type)))
      if (!output) return null
      edges.push({ ...e, source_slot: output[0] })
    }
  }
  let result: Pipeline = { ...pipeline, nodes, edges }
  result = { ...result, edges: [...edges, ...autoConnect(result, id, upstream(pipeline, id), specOf)] }
  const fed = (slot: string) => result.edges.some((e) => e.target === id && e.target_slot === slot)
  if (Object.entries(spec.inputs).some(([slot, input]) => !input.optional && !fed(slot))) return null
  return result
}

// Processing nodes (not import or scripts) in pipeline order
export function steps(pipeline: Pipeline): PipelineNode[] {
  const byId = new Map(pipeline.nodes.map((n) => [n.id, n]))
  return order(pipeline)
    .map((id) => byId.get(id)!)
    .filter((n) => n.kind !== "import" && !isScript(n))
}

// Script nodes in pipeline order
export function scriptNodes(pipeline: Pipeline): PipelineNode[] {
  const byId = new Map(pipeline.nodes.map((n) => [n.id, n]))
  return order(pipeline)
    .map((id) => byId.get(id)!)
    .filter(isScript)
}

export function hasSteps(pipeline: Pipeline | null): boolean {
  return pipeline !== null && pipeline.nodes.some((n) => n.kind !== "import")
}

// Places nodes without a position: steps in a row, scripts below them
export function layout(pipeline: Pipeline): Pipeline {
  if (pipeline.nodes.every((n) => n.ui?.x !== undefined)) return pipeline
  const byId = new Map(pipeline.nodes.map((n) => [n.id, n]))
  const placed = new Map<string, { x: number; y: number }>()
  let column = 0
  for (const id of order(pipeline)) {
    const node = byId.get(id)!
    if (node.ui?.x !== undefined) continue
    placed.set(id, isScript(node) ? { x: column * 240 - 120, y: 180 } : { x: column++ * 240, y: 0 })
  }
  return {
    ...pipeline,
    nodes: pipeline.nodes.map((n) => (placed.has(n.id) ? { ...n, ui: { ...n.ui, ...placed.get(n.id) } } : n)),
  }
}

// Processing nodes not among kinds ("kind:program", what a data type runs)
export function nodesNotIn(pipeline: Pipeline, kinds: string[]): PipelineNode[] {
  return pipeline.nodes.filter(
    (n) => n.kind !== "import" && !isScript(n) && !kinds.includes(`${n.kind}:${n.implementation}`)
  )
}

export function removeNodes(pipeline: Pipeline, ids: string[]): Pipeline {
  return ids.reduce(removeNode, pipeline)
}
