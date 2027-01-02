import { useEffect, useRef } from "react"
import { useRootContext } from "@/contexts/RootContext"
import { useBackendParams } from "@/components/BackendParams"
import { DEFAULT_TOF_CORRECTIONS, TOFCorrections, usePipelineContext } from "@/contexts/pipeline/PipelineContext"
import { useToFLaueFindSpotsContext } from "@/contexts/tof_laue/ToFLaueFindSpotsContext"
import { useToFLaueIndexContext } from "@/contexts/tof_laue/ToFLaueIndexContext"
import { useToFLaueRefineContext } from "@/contexts/tof_laue/ToFLaueRefineContext"
import { useToFLaueIntegrateContext } from "@/contexts/tof_laue/ToFLaueIntegrateContext"
import { serverMessage, StepName } from "@/lib/protocol"
import { steps } from "@/lib/pipelineGraph"
import { useToFLaueLaterStepContext } from "@/contexts/tof_laue/ToFLaueLaterStepContexts"
import { findSpotsArgs, indexArgs, integrateArgs, refineArgs, StepArgs, ToFLaueCorrectionsState } from "./tofLaueStepArgs"
import { LaterStep, laterStepArgs } from "./tofLaueLaterSteps"

type TabStep = "find_spots" | "index" | "refine" | "integrate" | LaterStep

// Pipeline Setup's (processing inputs, TOF corrections), not the nodes'
const SHARED_ARGS: Partial<Record<TabStep, (key: string) => boolean>> = {
  index: (key) => key === "unit_cell" || key === "space_group",
  integrate: (key) => key.startsWith("corrections."),
}

// A repeated parameter is one value per line
const text = (value: string | string[] | undefined) => (Array.isArray(value) ? value.join("\n") : value ?? "")

function sameParams(a: Record<string, string>, b: Record<string, string>) {
  const keys = Object.keys(a)
  return keys.length === Object.keys(b).length && keys.every((k) => a[k] === b[k])
}

function tabCorrections(s: ToFLaueCorrectionsState): TOFCorrections {
  const run = (path: string) => (path === "None" ? "" : path)
  return {
    lorentz: s.applyLorentz,
    incidentSpectrum: s.applyIncidentSpectrum,
    incidentRun: run(s.vanadiumRun),
    emptyRun: run(s.emptyRun),
    sphericalAbsorption: s.applySphericalAbsorption,
    vanadium: {
      radius: s.vanadiumRadius, numberDensity: s.vanadiumDensity,
      scatteringXSection: s.vanadiumScatteringXSection, absorptionXSection: s.vanadiumAbsorptionXSection,
    },
    sample: {
      radius: s.sampleRadius, numberDensity: s.sampleDensity,
      scatteringXSection: s.sampleScatteringXSection, absorptionXSection: s.sampleAbsorptionXSection,
    },
  }
}

function tabParams(c: TOFCorrections): ToFLaueCorrectionsState {
  return {
    applyLorentz: c.lorentz,
    applyIncidentSpectrum: c.incidentSpectrum,
    vanadiumRun: c.incidentRun || "None",
    emptyRun: c.emptyRun || "None",
    applySphericalAbsorption: c.sphericalAbsorption,
    vanadiumRadius: c.vanadium.radius,
    vanadiumDensity: c.vanadium.numberDensity,
    vanadiumScatteringXSection: c.vanadium.scatteringXSection,
    vanadiumAbsorptionXSection: c.vanadium.absorptionXSection,
    sampleRadius: c.sample.radius,
    sampleDensity: c.sample.numberDensity,
    sampleScatteringXSection: c.sample.scatteringXSection,
    sampleAbsorptionXSection: c.sample.absorptionXSection,
  }
}

// Keeps the pipeline's step nodes and the TOF/Laue step tabs as one, as
// RotationPipelineSync does: node params fill the tabs, tab edits go to the
// nodes, and the Integrate tab's corrections are Pipeline Setup's.
export function ToFLauePipelineSync() {
  const { serverWS, currentFileKey, backendFor, stepBackends, setStepBackend, backendArgs, capabilities } = useRootContext()
  const {
    pipeline, editPipeline, applyRequest, applySent, paramsApplied, requestApply, dataType, tofCorrections, setTOFCorrections, run,
    tofRange, setTOFRange,
  } = usePipelineContext()
  const findSpots = useToFLaueFindSpotsContext()
  const index = useToFLaueIndexContext()
  const refine = useToFLaueRefineContext()
  const integrate = useToFLaueIntegrateContext()
  const later = [
    useToFLaueLaterStepContext("cosym"),
    useToFLaueLaterStepContext("lambda_norm"),
    useToFLaueLaterStepContext("scale"),
    useToFLaueLaterStepContext("export_scaled"),
  ]
  const enabled = capabilities.experimentType === null || capabilities.features.includes("pipeline")

  const args: Record<TabStep, StepArgs> = {
    find_spots: findSpotsArgs(findSpots),
    index: indexArgs(index, refine.optimizePanelsSeparately),
    refine: refineArgs(refine),
    integrate: integrateArgs(integrate),
    ...Object.fromEntries(later.map((c) => [c.step, laterStepArgs(c.step, c.params, c.advancedOptions)])) as Record<LaterStep, StepArgs>,
  }
  for (const [step, shared] of Object.entries(SHARED_ARGS)) {
    const stepArgs = args[step as TabStep]
    Object.keys(stepArgs).filter(shared).forEach((key) => delete stepArgs[key])
  }
  // The whole range is dials.tof_integrate's default
  if (integrate.currentMinWavelength <= integrate.minWavelength && integrate.currentMaxWavelength >= integrate.maxWavelength) {
    delete args.integrate["wavelength_range"]
  }
  const argsKey = JSON.stringify(args)

  useEffect(() => {
    if (enabled) requestApply()
  }, [currentFileKey, enabled])

  useEffect(() => {
    if (!enabled || !pipeline || applyRequest <= applySent.current) return
    applySent.current = applyRequest
    serverWS.current?.send(serverMessage("pipeline.apply_params", { pipeline, seq: applyRequest, experimentType: dataType }))
  }, [applyRequest, pipeline, enabled])

  // A node given another program gets its tab's params for it
  const programs = pipeline ? steps(pipeline).map((n) => `${n.id}:${n.implementation}`).join() : ""

  const baseline = useRef<{ args: Record<TabStep, StepArgs>; params: Record<string, Record<string, string>> } | null>(null)

  useEffect(() => {
    if (!enabled || !paramsApplied || !pipeline) {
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
          for (const key of new Set([...Object.keys(args[step]), ...Object.keys(base.args[step])])) {
            if (text(args[step][key]) === text(base.args[step][key])) continue
            if (key in args[step]) params[key] = text(args[step][key])
            else delete params[key]
          }
        }
        if (sameParams(params, node.params)) return node
        changed = true
        return { ...node, params }
      })
      return changed ? { ...p, nodes } : null
    })
  }, [paramsApplied, argsKey, backendArgs, enabled, programs])

  // The Integrate tab's corrections are Pipeline Setup's: the tab follows
  // them, except once they are edited in it (from opening its corrections
  // until Pipeline Setup's change, another dataset opens or a run starts),
  // or, once, when only the tab has any (a reopened folder)
  const tabKey = JSON.stringify(tabCorrections(integrate))
  const setupKey = JSON.stringify(tabCorrections(tabParams(tofCorrections)))
  const editing = useRef(false)
  const seen = useRef<{ tab: string; setup: string } | null>(null)

  useEffect(() => {
    if (integrate.correctionsOpened > 0) editing.current = true
  }, [integrate.correctionsOpened])

  useEffect(() => {
    editing.current = false
  }, [currentFileKey, run?.runId])

  useEffect(() => {
    if (!enabled || !pipeline) {
      seen.current = null
      return
    }
    const last = seen.current
    seen.current = { tab: tabKey, setup: setupKey }
    if (last !== null && setupKey !== last.setup && tabKey === last.tab) editing.current = false
    if (tabKey === setupKey) return
    const fromTab = tabCorrections(integrate)
    const onlyTab = last === null && setupKey === JSON.stringify(tabCorrections(tabParams(DEFAULT_TOF_CORRECTIONS)))
      && (fromTab.lorentz || fromTab.incidentSpectrum)
    if (editing.current || onlyTab) setTOFCorrections(fromTab)
    else integrate.updateParams(tabParams(tofCorrections))
  }, [tabKey, setupKey, enabled, pipeline === null])

  const backendParams = useBackendParams()
  // Before import, a backend runs a step if it has a form for it
  const supports = (backend: string, step: string) =>
    capabilities.experimentType === null
      ? backend === "DIALS" || backendParams[backend]?.[step as StepName] !== undefined
      : (capabilities.backends[backend] ?? []).includes(step as StepName)

  useEffect(() => {
    if (!enabled) return
    for (const node of pipeline ? steps(pipeline) : []) {
      const backend = node.implementation.toUpperCase()
      if (backendFor(node.id as StepName) !== backend && supports(backend, node.id)) {
        setStepBackend(node.id as StepName, backend)
      }
    }
  }, [pipeline, capabilities, stepBackends, backendParams, enabled])

  // The Find Spots tab's TOF range is Pipeline Setup's (null: every time of
  // flight); lastRange is the value both had, to tell which one moved
  const lastRange = useRef("")
  useEffect(() => {
    const { minTOF, maxTOF, stepTOF, currentMinTOF, currentMaxTOF } = findSpots
    if (!(maxTOF > minTOF && stepTOF > 0)) return
    const half = stepTOF / 2
    const whole = currentMinTOF <= minTOF + half && currentMaxTOF >= maxTOF - half
    const tab: [number, number] | null = whole ? null : [currentMinTOF, currentMaxTOF]
    const tabKey = JSON.stringify(tab)
    const setupKey = JSON.stringify(tofRange)
    if (tabKey === setupKey) {
      lastRange.current = tabKey
    } else if (setupKey !== lastRange.current) {
      lastRange.current = setupKey
      const [low, high] = tofRange ?? [minTOF, maxTOF]
      serverWS.current?.send(serverMessage("tof.set_range", { current_tof_min: low, current_tof_max: high }))
    } else {
      setTOFRange(tab)
    }
  }, [findSpots.minTOF, findSpots.maxTOF, findSpots.stepTOF, findSpots.currentMinTOF, findSpots.currentMaxTOF, tofRange])

  return null
}
