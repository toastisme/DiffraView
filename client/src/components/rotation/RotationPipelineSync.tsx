import { useEffect, useRef } from "react"
import { useRootContext } from "@/contexts/RootContext"
import { useBackendParams } from "@/components/BackendParams"
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"
import { useRotationFindSpotsContext } from "@/contexts/rotation/RotationFindSpotsContext"
import { useRotationIndexContext } from "@/contexts/rotation/RotationIndexContext"
import { useRotationRefineContext } from "@/contexts/rotation/RotationRefineContext"
import { useRotationIntegrateContext } from "@/contexts/rotation/RotationIntegrateContext"
import { useRotationScaleContext } from "@/contexts/rotation/RotationScaleContext"
import { useRotationExportContext } from "@/contexts/rotation/RotationExportContext"
import { useRotationSymmetryContext } from "@/contexts/rotation/RotationSymmetryContext"
import { serverMessage, StepName } from "@/lib/protocol"
import { steps } from "@/lib/pipelineGraph"
import { useRotationExtraStepContext } from "@/contexts/rotation/RotationExtraStepContexts"
import { ExtraStepName } from "@/lib/protocol"
import { extraArgs, findSpotsArgs, indexArgs, integrateArgs, mergeArgs, refineArgs, scaleArgs, StepArgs, symmetryArgs, unmergedExportArgs } from "./rotationStepArgs"

type TabStep = "find_spots" | "index" | "refine" | "integrate" | "symmetry" | "scale" | "export_scaled" | "merge" | ExtraStepName

// Pipeline Setup's processing inputs, not the index node's
const SHARED_INDEX_ARGS = ["unit_cell", "space_group"]

const text = (value: string | string[] | undefined) => (Array.isArray(value) ? value.join("\n") : value ?? "")

function sameParams(a: Record<string, string>, b: Record<string, string>) {
  const keys = Object.keys(a)
  return keys.length === Object.keys(b).length && keys.every((k) => a[k] === b[k])
}

// Keeps the pipeline's step nodes and the rotation step tabs as one: node
// params fill the tabs (pipeline.apply_params), then tab edits go to the
// nodes; each step runs with its node's program.
export function RotationPipelineSync() {
  const { serverWS, currentFileKey, backendFor, stepBackends, setStepBackend, backendArgs, capabilities } = useRootContext()
  const { pipeline, editPipeline, applyRequest, applySent, paramsApplied, requestApply, dataType } = usePipelineContext()
  const findSpots = useRotationFindSpotsContext()
  const index = useRotationIndexContext()
  const refine = useRotationRefineContext()
  const integrate = useRotationIntegrateContext()
  const scale = useRotationScaleContext()
  const exportState = useRotationExportContext()
  const symmetry = useRotationSymmetryContext()
  const extras: Record<ExtraStepName, StepArgs> = {
    estimate_gain: extraArgs(useRotationExtraStepContext("estimate_gain")),
    detect_blanks: extraArgs(useRotationExtraStepContext("detect_blanks")),
    search_beam_position: extraArgs(useRotationExtraStepContext("search_beam_position")),
    check_indexing_symmetry: extraArgs(useRotationExtraStepContext("check_indexing_symmetry")),
    cluster: extraArgs(useRotationExtraStepContext("cluster")),
    estimate_resolution: extraArgs(useRotationExtraStepContext("estimate_resolution")),
    space_group: extraArgs(useRotationExtraStepContext("space_group")),
    two_theta_refine: extraArgs(useRotationExtraStepContext("two_theta_refine")),
  }

  const indexed = indexArgs(index)
  SHARED_INDEX_ARGS.forEach((key) => delete indexed[key])
  const args: Record<TabStep, StepArgs> = {
    find_spots: findSpotsArgs(findSpots),
    index: indexed,
    refine: refineArgs(refine),
    integrate: integrateArgs(integrate),
    symmetry: symmetryArgs(symmetry.params, symmetry.advancedOptions),
    scale: scaleArgs(scale.params, scale.advancedOptions),
    // The Export tab's options are one program's at a time
    export_scaled: unmergedExportArgs(exportState.unmergedParams, exportState.exportType === "unmerged" ? exportState.advancedOptions : []),
    merge: mergeArgs(exportState.mergeParams, exportState.exportType === "merged" ? exportState.advancedOptions : []),
    ...extras,
  }
  const argsKey = JSON.stringify(args)

  useEffect(() => {
    requestApply()
  }, [currentFileKey])

  useEffect(() => {
    if (!pipeline || applyRequest <= applySent.current) return
    applySent.current = applyRequest
    serverWS.current?.send(serverMessage("pipeline.apply_params", { pipeline, seq: applyRequest, experimentType: dataType }))
  }, [applyRequest, pipeline])

  // A node given another program gets its tab's params for it
  const programs = pipeline ? steps(pipeline).map((n) => `${n.id}:${n.implementation}`).join() : ""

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
        } else if (step in extras) {
          // The tab shows all of its node's params
          params = Object.fromEntries(Object.entries(args[step]).map(([k, v]) => [k, text(v)]))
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
  }, [paramsApplied, argsKey, backendArgs, programs])

  const backendParams = useBackendParams()
  // Before import, a backend runs a step if it has a form for it
  const supports = (backend: string, step: string) =>
    capabilities.experimentType === null
      ? backend === "DIALS" || backendParams[backend]?.[step as StepName] !== undefined
      : (capabilities.backends[backend] ?? []).includes(step as StepName)

  useEffect(() => {
    for (const node of pipeline ? steps(pipeline) : []) {
      const backend = node.implementation.toUpperCase()
      if (backendFor(node.id as StepName) !== backend && supports(backend, node.id)) {
        setStepBackend(node.id as StepName, backend)
      }
    }
  }, [pipeline, capabilities, stepBackends, backendParams])

  return null
}
