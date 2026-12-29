import { useEffect, useRef } from "react"
import { useRootContext } from "@/contexts/RootContext"
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"
import { useRotationFindSpotsContext } from "@/contexts/rotation/RotationFindSpotsContext"
import { useRotationIndexContext } from "@/contexts/rotation/RotationIndexContext"
import { useRotationRefineContext } from "@/contexts/rotation/RotationRefineContext"
import { useRotationIntegrateContext } from "@/contexts/rotation/RotationIntegrateContext"
import { useRotationScaleContext } from "@/contexts/rotation/RotationScaleContext"
import { serverMessage, StepName } from "@/lib/protocol"
import { steps, updateNode } from "@/lib/pipelineGraph"
import { findSpotsArgs, indexArgs, integrateArgs, refineArgs, scaleArgs, StepArgs } from "./rotationStepArgs"

type TabStep = "find_spots" | "index" | "refine" | "integrate" | "scale"

// Pipeline Setup's processing inputs, not the index node's
const SHARED_INDEX_ARGS = ["unit_cell", "space_group"]

const text = (value: string | string[] | undefined) => (Array.isArray(value) ? value.join("\n") : value ?? "")

function sameParams(a: Record<string, string>, b: Record<string, string>) {
  const keys = Object.keys(a)
  return keys.length === Object.keys(b).length && keys.every((k) => a[k] === b[k])
}

// Keeps the pipeline's step nodes and the rotation step tabs as one: node
// params fill the tabs (pipeline.apply_params), then tab edits go to the
// nodes; the Software menu and node implementations follow each other.
export function RotationPipelineSync() {
  const { serverWS, currentFileKey, backendFor, stepBackends, setStepBackend, backendArgs, capabilities } = useRootContext()
  const { pipeline, editPipeline, nodeTypes, applyRequest, applySent, paramsApplied, requestApply } = usePipelineContext()
  const findSpots = useRotationFindSpotsContext()
  const index = useRotationIndexContext()
  const refine = useRotationRefineContext()
  const integrate = useRotationIntegrateContext()
  const scale = useRotationScaleContext()

  const indexed = indexArgs(index)
  SHARED_INDEX_ARGS.forEach((key) => delete indexed[key])
  const args: Record<TabStep, StepArgs> = {
    find_spots: findSpotsArgs(findSpots),
    index: indexed,
    refine: refineArgs(refine),
    integrate: integrateArgs(integrate),
    scale: scaleArgs(scale.params, scale.advancedOptions),
  }
  const argsKey = JSON.stringify(args)

  useEffect(() => {
    requestApply()
  }, [currentFileKey])

  useEffect(() => {
    if (!pipeline || applyRequest <= applySent.current) return
    applySent.current = applyRequest
    serverWS.current?.send(serverMessage("pipeline.apply_params", { pipeline, seq: applyRequest }))
  }, [applyRequest, pipeline])

  // Tab args and node params once filled; a node gets the args that differ
  // from them
  const baseline = useRef<{ args: Record<TabStep, StepArgs>; params: Record<string, Record<string, string>> } | null>(null)

  useEffect(() => {
    if (!paramsApplied || !pipeline) {
      baseline.current = null
      return
    }
    if (baseline.current === null) {
      baseline.current = { args, params: Object.fromEntries(pipeline.nodes.map((n) => [n.id, n.params])) }
      return
    }
    const base = baseline.current
    editPipeline((p) => {
      let changed = false
      const nodes = p.nodes.map((node) => {
        if (!(node.id in args)) return node
        const step = node.id as TabStep
        let params: Record<string, string>
        if (node.implementation !== "dials") {
          params = { ...(backendArgs[step] ?? {}) }
        } else {
          params = { ...(base.params[node.id] ?? {}) }
          for (const [key, value] of Object.entries(args[step])) {
            if (text(value) !== text(base.args[step][key])) params[key] = text(value)
          }
        }
        if (sameParams(params, node.params)) return node
        changed = true
        return { ...node, params }
      })
      return changed ? { ...p, nodes } : null
    })
  }, [paramsApplied, argsKey, backendArgs])

  // Backend each step node was last matched with, by node id
  const synced = useRef<Record<string, string>>({})
  const supports = (backend: string, step: string) => (capabilities.backends[backend] ?? []).includes(step as StepName)

  useEffect(() => {
    for (const node of pipeline ? steps(pipeline) : []) {
      const backend = node.implementation.toUpperCase()
      if (synced.current[node.id] === backend) continue
      synced.current[node.id] = backend
      if (backendFor(node.id as StepName) !== backend && supports(backend, node.id)) {
        setStepBackend(node.id as StepName, backend)
      }
    }
  }, [pipeline, capabilities])

  useEffect(() => {
    for (const node of pipeline ? steps(pipeline) : []) {
      const backend = backendFor(node.id as StepName)
      if (synced.current[node.id] === backend) continue
      synced.current[node.id] = backend
      const implementation = backend.toLowerCase()
      if (nodeTypes.some((t) => t.kind === node.kind && t.implementation === implementation)) {
        editPipeline((p) => updateNode(p, node.id, { implementation, params: {} }))
      }
    }
  }, [stepBackends])

  return null
}
