// The pipeline being edited (graph viewer, Pipeline Setup and the step tabs)
// and the followed run (state target `pipeline`; README "Pipelines").
import React, { createContext, useContext, useRef, useState } from "react"
import type { Pipeline } from "@/lib/diffralib"
import type { Capabilities, PipelineNodeType, PipelineRun, PipelineStepResult, PipelineTemplate } from "@/lib/protocol"
import { layout, ScriptDeclaration } from "@/lib/pipelineGraph"

export interface SweepPrep {
  detectBlanks: boolean
  removeBlanks: boolean
  estimateGain: boolean
  searchBeamCentre: boolean
  checkIndexingSymmetry: boolean
}

// xia2's defaults, except the beam centre search (pipeline/beam_centre.py)
export const DEFAULT_SWEEP_PREP: SweepPrep = {
  detectBlanks: true,
  removeBlanks: false,
  estimateGain: false,
  searchBeamCentre: false,
  checkIndexingSymmetry: false,
}

// xia2's user inputs (pipeline/processing_inputs.py); text as typed, checked
// by the server. Blank: xia2's default.
export interface ProcessingInputs {
  spaceGroup: string
  unitCell: string
  anomalous: boolean
  dMin: string
  dMax: string
  ccHalf: string
  misigma: string
  absorptionLevel: string
  reference: string
  twoThetaRefine: boolean
  clusterSweeps: boolean
}

export const DEFAULT_PROCESSING_INPUTS: ProcessingInputs = {
  spaceGroup: "",
  unitCell: "",
  anomalous: false,
  dMin: "",
  dMax: "",
  ccHalf: "0.3",
  misigma: "",
  absorptionLevel: "",
  reference: "",
  twoThetaRefine: true,
  clusterSweeps: false,
}

export type PipelineSummaryRow = Record<string, string | number | boolean | null>

export interface PipelineSummary {
  rows: PipelineSummaryRow[]
  combined?: PipelineSummaryRow | null
  combinedGroups?: PipelineSummaryRow[]
  csvPath: string | null
  unitCellGiven?: boolean
  host?: string | null
  reports?: unknown[]
  reportPath?: string | null
}

// importImages: the Import tab's pick, which replaces the images
// Pipeline Setup's inputs saved in a pipeline file
export interface SavedInputs {
  images?: string[]
  processingFolder?: string
  host?: string
}

export type BrowseField = "imageDirs" | "importImages" | "workDir" | "reference" | "incidentRun" | "emptyRun"
  | "detectorCalibration"

// dials.tof_integrate's absorption parameters of one cylinder (sample or vanadium)
export interface TOFAbsorption {
  radius: string
  numberDensity: string
  scatteringXSection: string
  absorptionXSection: string
}

// Pipeline Setup's TOF corrections, as the Integrate tab's
export interface TOFCorrections {
  lorentz: boolean
  incidentSpectrum: boolean
  incidentRun: string
  emptyRun: string
  sphericalAbsorption: boolean
  vanadium: TOFAbsorption
  sample: TOFAbsorption
}

export const DEFAULT_TOF_CORRECTIONS: TOFCorrections = {
  lorentz: false,
  incidentSpectrum: false,
  incidentRun: "",
  emptyRun: "",
  sphericalAbsorption: false,
  vanadium: { radius: "3.0", numberDensity: "0.0722", scatteringXSection: "5.158", absorptionXSection: "4.4883" },
  sample: { radius: "", numberDensity: "", scatteringXSection: "", absorptionXSection: "" },
}

const ABSORPTION_PARAMS: Record<keyof TOFAbsorption, string> = {
  radius: "sample_radius",
  numberDensity: "sample_number_density",
  scatteringXSection: "scattering_x_section",
  absorptionXSection: "absorption_x_section",
}

// The corrections as dials.tof_integrate parameters (processingInputs.tofCorrections)
export function tofCorrectionParams(c: TOFCorrections): Record<string, string> {
  const params: Record<string, string> = { "corrections.lorentz": c.lorentz ? "True" : "False" }
  if (!c.incidentSpectrum || !c.incidentRun) return params
  params["corrections.incident_run"] = c.incidentRun
  if (c.emptyRun) params["corrections.empty_run"] = c.emptyRun
  if (c.sphericalAbsorption) {
    for (const [spectrum, values] of [["incident_spectrum", c.vanadium], ["target_spectrum", c.sample]] as const) {
      for (const [key, name] of Object.entries(ABSORPTION_PARAMS)) {
        const value = values[key as keyof TOFAbsorption].trim()
        if (value) params[`corrections.absorption.${spectrum}.${name}`] = value
      }
    }
  }
  return params
}

// Pipeline Setup's TOF export options (dials.export, or Mantid's SaveReflections)
export interface TOFExport {
  format: "shelx" | "mtz" | "jana" | "gsas" | "fullprof"
  intensity: "auto" | "profile" | "sum"
  minPartiality: string
  minISigma: string
}

export const DEFAULT_TOF_EXPORT: TOFExport = { format: "shelx", intensity: "auto", minPartiality: "", minISigma: "" }

// Mantid steps' own options
export interface TOFMantid {
  detectorCalibration: string
  calibratePanels: boolean
  indexRuns: "each" | "global"
  vanadiumRebunch: string
  vanadiumSmoothPoints: string
}

export const DEFAULT_TOF_MANTID: TOFMantid = {
  detectorCalibration: "", calibratePanels: false, indexRuns: "each", vanadiumRebunch: "", vanadiumSmoothPoints: "",
}

// processingInputs.tofMantid
export function tofMantidParams(m: TOFMantid): Record<string, string> {
  return {
    detector_calibration: m.detectorCalibration.trim(),
    calibrate_panels: m.calibratePanels ? "true" : "false",
    index_runs: m.indexRuns,
    vanadium_rebunch: m.vanadiumRebunch.trim(),
    vanadium_smooth_points: m.vanadiumSmoothPoints.trim(),
  }
}

// The export options as dials.export parameters (processingInputs.tofExport)
export function tofExportParams(e: TOFExport): Record<string, string> {
  return {
    format: e.format,
    intensity: e.intensity,
    "mtz.partiality_threshold": e.minPartiality.trim(),
    "mtz.min_isigi": e.minISigma.trim(),
  }
}

// A plugin's note on a node (pipeline.annotate), drawn on the graph
export interface NodeAnnotation {
  optimised?: boolean
  model?: string
  // node id -> metrics of that node the model is scored on
  metricLinks?: Record<string, string[]>
}

interface PipelineContextType {
  // null until one is loaded or made
  pipeline: Pipeline | null
  setPipeline: (pipeline: Pipeline | null) => void
  editPipeline: (edit: (pipeline: Pipeline) => Pipeline | null) => void
  graphPath: string | null
  savedInputs: SavedInputs | null
  applySavedInputs: (accept: boolean) => void
  selectedNodeId: string | null
  setSelectedNodeId: (id: string | null) => void
  nodeTypes: PipelineNodeType[]
  // Backends' parameter forms for the pipeline's data (the step tabs' before import)
  backendParams: Capabilities["backendParams"]
  // "kind:program" of the nodes each data type runs
  nodeKinds: Partial<Record<DataType, string[]>>
  templates: PipelineTemplate[]
  scripts: ScriptDeclaration[]

  // The followed run
  run: PipelineRun | null
  datasets: { index: number; count: number; name: string | null }
  activeStep: { node: string; dataset: string | null } | null
  stepResults: PipelineStepResult[]
  log: string
  // The active dataset's log of each node (node id -> text)
  nodeLogs: Record<string, string>
  // The followed run's node being run, if it is running
  runningNode: string | null
  // The Pipeline view's tab (pipeline-setup, pipeline_graph, pipeline_output)
  pipelineTab: string
  setPipelineTab: (tab: string) => void
  // A node Pipeline Graph centres on (seq: each request, so the same node again)
  focusNode: { id: string; seq: number } | null
  requestFocus: (id: string) => void
  // Nodes the followed run failed, until run again from their tab
  failedNodes: Set<string>
  clearFailedNode: (id: string) => void
  summary: PipelineSummary | null
  // An opened folder's report, still being read
  summaryLoading: boolean
  error: string | null
  setError: (error: string | null) => void
  runs: PipelineRun[]
  hosts: { name: string; slurm: boolean }[]
  hostAdded: string | null
  running: boolean

  // Pipeline Setup
  // Image files and/or folders (each folder, or its files, one dataset)
  imageDirs: string[]
  setImageDirs: (dirs: string[]) => void
  // The processing folder, shared with Import; blank: beside the images
  workDir: string
  setWorkDir: (dir: string) => void
  host: string
  setHost: (host: string) => void
  resolutionCutoff: boolean
  setResolutionCutoff: (value: boolean) => void
  smallMolecule: boolean
  setSmallMolecule: (value: boolean) => void
  sweepPrep: SweepPrep
  setSweepPrep: (patch: Partial<SweepPrep>) => void
  // Also the Index tab's unit cell and space group
  processingInputs: ProcessingInputs
  // The imported data's type, which decides the steps and Pipeline Setup's options
  // The data the pipeline is for (Pipeline Graph's dropdown; an open dataset's)
  dataType: DataType
  setDataType: (value: DataType) => void
  tofCorrections: TOFCorrections
  setTOFCorrections: (patch: Partial<TOFCorrections>) => void
  tofExport: TOFExport
  setTOFExport: (patch: Partial<TOFExport>) => void
  tofMantid: TOFMantid
  setTOFMantid: (patch: Partial<TOFMantid>) => void
  // TOF data: the times of flight used (µs), null for all
  tofRange: [number, number] | null
  setTOFRange: (value: [number, number] | null) => void
  setProcessingInputs: (patch: Partial<ProcessingInputs>) => void

  // Node params -> step tabs: pipeline.apply_params is sent once per
  // applyRequest; the tabs edit the nodes once paramsApplied
  applyRequest: number
  applySent: React.MutableRefObject<number>
  paramsApplied: boolean
  // Fill the step tabs from the pipeline again (a new dataset's tabs)
  requestApply: () => void

  // Counts pipelines set (loaded, made, recorded), not edits
  pipelineLoads: number
  // The Pipeline tabs' flash: held back while the saved inputs are asked about
  tabFlash: number
  annotations: Record<string, NodeAnnotation>
  setAnnotations: (annotations: Record<string, NodeAnnotation>) => void
  // pipeline.run's payload for the current setup
  runPayload: () => Record<string, unknown>

  updateParams: (params: Record<string, any>) => void
}

export type DataType = "ROTATION" | "TOF"

// A graph's data type, as templates and saved files record it
export function graphDataType(pipeline: Pipeline | null): DataType | null {
  const value = pipeline?.ui?.experimentType
  return value === "TOF" || value === "ROTATION" ? value : null
}

const PipelineContext = createContext<PipelineContextType | undefined>(undefined)

export const PipelineProvider = ({ children }: { children: React.ReactNode }) => {
  const [pipeline, setPipelineState] = useState<Pipeline | null>(null)
  const [graphPath, setGraphPath] = useState<string | null>(null)
  const [savedInputs, setSavedInputs] = useState<SavedInputs | null>(null)
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [pipelineTab, setPipelineTab] = useState("pipeline-setup")
  const [focusNode, setFocusNode] = useState<{ id: string; seq: number } | null>(null)
  const requestFocus = (id: string) => setFocusNode((prev) => ({ id, seq: (prev?.seq ?? 0) + 1 }))
  const [nodeTypes, setNodeTypes] = useState<PipelineNodeType[]>([])
  const [backendParams, setBackendParams] = useState<Capabilities["backendParams"]>({})
  const [nodeKinds, setNodeKinds] = useState<Partial<Record<DataType, string[]>>>({})
  const [templates, setTemplates] = useState<PipelineTemplate[]>([])
  const [scripts, setScripts] = useState<ScriptDeclaration[]>([])
  const [run, setRun] = useState<PipelineRun | null>(null)
  const [datasets, setDatasets] = useState<{ index: number; count: number; name: string | null }>(
    { index: 0, count: 1, name: null }
  )
  const [activeStep, setActiveStep] = useState<{ node: string; dataset: string | null } | null>(null)
  const [stepResults, setStepResults] = useState<PipelineStepResult[]>([])
  const [clearedFailures, setClearedFailures] = useState<{ runId: string | null; nodes: string[] }>(
    { runId: null, nodes: [] }
  )
  const [log, setLog] = useState("")
  const [nodeLogs, setNodeLogs] = useState<Record<string, string>>({})
  const [summary, setSummary] = useState<PipelineSummary | null>(null)
  const [summaryLoading, setSummaryLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [runs, setRuns] = useState<PipelineRun[]>([])
  const [hosts, setHosts] = useState<{ name: string; slurm: boolean }[]>([{ name: "local", slurm: false }])
  const [hostAdded, setHostAdded] = useState<string | null>(null)
  const [imageDirs, setImageDirs] = useState<string[]>([])
  const [workDir, setWorkDir] = useState("")
  const [host, setHost] = useState("local")
  const [resolutionCutoff, setResolutionCutoff] = useState(true)
  const [smallMolecule, setSmallMolecule] = useState(false)
  const [sweepPrep, setSweepPrepState] = useState<SweepPrep>(DEFAULT_SWEEP_PREP)
  const [processingInputs, setProcessingInputsState] = useState<ProcessingInputs>(DEFAULT_PROCESSING_INPUTS)
  const [dataType, setDataType] = useState<DataType>("ROTATION")
  const [tofCorrections, setTOFCorrectionsState] = useState<TOFCorrections>(DEFAULT_TOF_CORRECTIONS)
  const setTOFCorrections = (patch: Partial<TOFCorrections>) =>
    setTOFCorrectionsState((prev) => ({ ...prev, ...patch }))
  const [tofExport, setTOFExportState] = useState<TOFExport>(DEFAULT_TOF_EXPORT)
  const setTOFExport = (patch: Partial<TOFExport>) => setTOFExportState((prev) => ({ ...prev, ...patch }))
  const [tofMantid, setTOFMantidState] = useState<TOFMantid>(DEFAULT_TOF_MANTID)
  const [tofRange, setTOFRange] = useState<[number, number] | null>(null)
  const setTOFMantid = (patch: Partial<TOFMantid>) => setTOFMantidState((prev) => ({ ...prev, ...patch }))
  const [applyRequest, setApplyRequest] = useState(0)
  const applySent = useRef(0)
  const [paramsApplied, setParamsApplied] = useState(false)
  const [annotations, setAnnotations] = useState<Record<string, NodeAnnotation>>({})
  const [pipelineLoads, setPipelineLoads] = useState(0)

  const setSweepPrep = (patch: Partial<SweepPrep>) => setSweepPrepState((prev) => ({ ...prev, ...patch }))
  const setProcessingInputs = (patch: Partial<ProcessingInputs>) =>
    setProcessingInputsState((prev) => ({ ...prev, ...patch }))

  // A new pipeline: its params go to the step tabs before the tabs edit it
  const requestApply = () => {
    setParamsApplied(false)
    setApplyRequest((n) => n + 1)
  }

  const setPipeline = (value: Pipeline | null) => {
    setPipelineState(value && layout(value))
    setSelectedNodeId(null)
    setAnnotations({})
    setPipelineLoads((n) => n + 1)
    requestApply()
  }

  const editPipeline = (edit: (pipeline: Pipeline) => Pipeline | null) => {
    setPipelineState((prev) => (prev === null ? prev : edit(prev) ?? prev))
  }

  // Accepted: the saved inputs replace Pipeline Setup's
  const applySavedInputs = (accept: boolean) => {
    const inputs = savedInputs
    setSavedInputs(null)
    if (!accept || !inputs) return
    if (inputs.host && hosts.some((h) => h.name === inputs.host)) setHost(inputs.host)
    if (inputs.images) setImageDirs(inputs.images)
    if (inputs.processingFolder) setWorkDir(inputs.processingFolder)
  }

  const runId = run?.runId ?? null
  const cleared = clearedFailures.runId === runId ? clearedFailures.nodes : []
  const failedNodes = new Set(stepResults.filter((r) => !r.ok && !cleared.includes(r.node)).map((r) => r.node))
  const clearFailedNode = (id: string) => {
    if (!failedNodes.has(id)) return
    setClearedFailures((prev) => ({ runId, nodes: [...(prev.runId === runId ? prev.nodes : []), id] }))
  }

  const runPayload = () => ({
    pipeline,
    host,
    imageDirs,
    workDir: workDir.trim(),
    resolutionCutoff,
    smallMolecule,
    experimentType: dataType,
    processingInputs: dataType === "TOF"
      ? {
        ...processingInputs,
        tofCorrections: tofCorrectionParams(tofCorrections),
        tofExport: tofExportParams(tofExport),
        tofMantid: tofMantidParams(tofMantid),
        tofRange,
      }
      : processingInputs,
    ...sweepPrep,
  })

  const onBrowsed = ({ field, paths }: { field: BrowseField; paths: string[] }) => {
    if (!paths.length) return
    if (field === "imageDirs") {
      setImageDirs((prev) => [...prev, ...paths.filter((p) => !prev.includes(p))])
    } else if (field === "importImages") {
      setImageDirs(paths)
    } else if (field === "workDir") {
      setWorkDir(paths[0])
    } else if (field === "reference") {
      setProcessingInputs({ reference: paths[0] })
    } else if (field === "incidentRun" || field === "emptyRun") {
      setTOFCorrections({ [field]: paths[0] })
    } else if (field === "detectorCalibration") {
      setTOFMantid({ detectorCalibration: paths[0] })
    }
  }

  const actionMap: Record<string, (value: any) => void> = {
    run: setRun,
    datasets: setDatasets,
    activeStep: setActiveStep,
    stepResults: setStepResults,
    log: setLog,
    nodeLogs: setNodeLogs,
    summary: setSummary,
    summaryLoading: setSummaryLoading,
    error: setError,
    runs: setRuns,
    hosts: setHosts,
    hostAdded: setHostAdded,
    scripts: setScripts,
    nodeTypes: setNodeTypes,
    backendParams: setBackendParams,
    nodeKinds: setNodeKinds,
    templates: setTemplates,
    nodeTypesFor: () => {},
    graph: (value: Pipeline) => {
      setPipeline(value)
      const type = graphDataType(value)
      if (type) setDataType(type)
    },
    recordPipeline: setPipeline,
    graphPath: setGraphPath,
    // Saved with the pipeline loaded; used once the user accepts (applySavedInputs)
    graphInputs: setSavedInputs,
    browsed: onBrowsed,
    // What Import last imported: the images a run processes
    imageInputs: (paths: string[]) => {
      setImageDirs(paths)
    },
    paramsApplied: (seq: number) => {
      if (seq === applySent.current) setParamsApplied(true)
    },
  }

  const updateParams = (params: Record<string, any>) => {
    Object.entries(params).forEach(([key, value]) => {
      if (key in actionMap) {
        actionMap[key](value)
      } else {
        console.warn("Tried to update", key, "but not found in PipelineContext")
      }
    })
  }

  return (
    <PipelineContext.Provider
      value={{
        pipeline, setPipeline, editPipeline, graphPath, savedInputs, applySavedInputs, selectedNodeId, setSelectedNodeId,
        nodeTypes, backendParams, nodeKinds, templates, scripts,
        run, datasets, activeStep, stepResults, log, nodeLogs,
        runningNode: run?.state === "running" ? activeStep?.node ?? null : null,
        failedNodes, clearFailedNode, pipelineTab, setPipelineTab, focusNode, requestFocus,
        summary, summaryLoading, error, setError, runs, hosts, hostAdded,
        running: run?.state === "running",
        imageDirs, setImageDirs, workDir, setWorkDir, host, setHost,
        resolutionCutoff, setResolutionCutoff,
        smallMolecule, setSmallMolecule, sweepPrep, setSweepPrep, processingInputs, setProcessingInputs,
        dataType, setDataType, tofCorrections, setTOFCorrections, tofExport, setTOFExport,
        tofMantid, setTOFMantid, tofRange, setTOFRange, applyRequest, applySent, paramsApplied, requestApply,
        pipelineLoads, tabFlash: pipeline && !savedInputs ? pipelineLoads : 0,
        annotations, setAnnotations, runPayload,
        updateParams,
      }}
    >
      {children}
    </PipelineContext.Provider>
  )
}

export const usePipelineContext = () => {
  const context = useContext(PipelineContext)
  if (!context) {
    throw new Error("usePipelineContext must be used within a PipelineProvider")
  }
  return context
}
