// The pipeline being edited (graph viewer, Pipeline Setup and the step tabs)
// and the followed run (state target `pipeline`; README "Pipelines").
import React, { createContext, useContext, useRef, useState } from "react"
import type { Pipeline } from "@/lib/diffralib"
import type { PipelineNodeType, PipelineRun, PipelineStepResult, PipelineTemplate } from "@/lib/protocol"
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
  host?: string | null
  reports?: unknown[]
  reportPath?: string | null
}

// importImages: the Import tab's pick, which replaces the images
export type BrowseField = "imageDirs" | "importImages" | "workDir" | "reference"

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
  selectedNodeId: string | null
  setSelectedNodeId: (id: string | null) => void
  nodeTypes: PipelineNodeType[]
  templates: PipelineTemplate[]
  scripts: ScriptDeclaration[]

  // The followed run
  run: PipelineRun | null
  datasets: { index: number; count: number; name: string | null }
  activeStep: { node: string; dataset: string | null } | null
  stepResults: PipelineStepResult[]
  log: string
  summary: PipelineSummary | null
  error: string | null
  setError: (error: string | null) => void
  runs: PipelineRun[]
  hosts: { name: string; slurm: boolean }[]
  hostAdded: string | null
  exported: string | null
  running: boolean

  // Pipeline Setup
  // Image files and/or folders (each folder, or its files, one dataset)
  imageDirs: string[]
  setImageDirs: (dirs: string[]) => void
  // The processing folder, shared with Import; blank: beside the images
  workDir: string
  setWorkDir: (dir: string) => void
  // The images last imported (imageInputs); others are imported once workDir is set
  importedInputs: string[]
  host: string
  setHost: (host: string) => void
  determineSymmetry: boolean
  setDetermineSymmetry: (value: boolean) => void
  resolutionCutoff: boolean
  setResolutionCutoff: (value: boolean) => void
  smallMolecule: boolean
  setSmallMolecule: (value: boolean) => void
  sweepPrep: SweepPrep
  setSweepPrep: (patch: Partial<SweepPrep>) => void
  // Also the Index tab's unit cell and space group
  processingInputs: ProcessingInputs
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
  annotations: Record<string, NodeAnnotation>
  setAnnotations: (annotations: Record<string, NodeAnnotation>) => void
  // pipeline.run's payload for the current setup
  runPayload: () => Record<string, unknown>

  updateParams: (params: Record<string, any>) => void
}

const PipelineContext = createContext<PipelineContextType | undefined>(undefined)

export const PipelineProvider = ({ children }: { children: React.ReactNode }) => {
  const [pipeline, setPipelineState] = useState<Pipeline | null>(null)
  const [graphPath, setGraphPath] = useState<string | null>(null)
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [nodeTypes, setNodeTypes] = useState<PipelineNodeType[]>([])
  const [templates, setTemplates] = useState<PipelineTemplate[]>([])
  const [scripts, setScripts] = useState<ScriptDeclaration[]>([])
  const [run, setRun] = useState<PipelineRun | null>(null)
  const [datasets, setDatasets] = useState<{ index: number; count: number; name: string | null }>(
    { index: 0, count: 1, name: null }
  )
  const [activeStep, setActiveStep] = useState<{ node: string; dataset: string | null } | null>(null)
  const [stepResults, setStepResults] = useState<PipelineStepResult[]>([])
  const [log, setLog] = useState("")
  const [summary, setSummary] = useState<PipelineSummary | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [runs, setRuns] = useState<PipelineRun[]>([])
  const [hosts, setHosts] = useState<{ name: string; slurm: boolean }[]>([{ name: "local", slurm: false }])
  const [hostAdded, setHostAdded] = useState<string | null>(null)
  const [exported, setExported] = useState<string | null>(null)
  const [imageDirs, setImageDirs] = useState<string[]>([])
  const [workDir, setWorkDir] = useState("")
  const [importedInputs, setImportedInputs] = useState<string[]>([])
  const [host, setHost] = useState("local")
  const [determineSymmetry, setDetermineSymmetry] = useState(true)
  const [resolutionCutoff, setResolutionCutoff] = useState(true)
  const [smallMolecule, setSmallMolecule] = useState(false)
  const [sweepPrep, setSweepPrepState] = useState<SweepPrep>(DEFAULT_SWEEP_PREP)
  const [processingInputs, setProcessingInputsState] = useState<ProcessingInputs>(DEFAULT_PROCESSING_INPUTS)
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

  const runPayload = () => ({
    pipeline,
    host,
    imageDirs,
    workDir: workDir.trim(),
    determineSymmetry,
    resolutionCutoff,
    smallMolecule,
    processingInputs,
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
    }
  }

  const actionMap: Record<string, (value: any) => void> = {
    run: setRun,
    datasets: setDatasets,
    activeStep: setActiveStep,
    stepResults: setStepResults,
    log: setLog,
    summary: setSummary,
    error: setError,
    runs: setRuns,
    hosts: setHosts,
    hostAdded: setHostAdded,
    scripts: setScripts,
    nodeTypes: setNodeTypes,
    templates: setTemplates,
    graph: setPipeline,
    recordPipeline: setPipeline,
    graphPath: setGraphPath,
    browsed: onBrowsed,
    // What Import last imported: the images a run processes
    imageInputs: (paths: string[]) => {
      setImageDirs(paths)
      setImportedInputs(paths)
    },
    exported: setExported,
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
        pipeline, setPipeline, editPipeline, graphPath, selectedNodeId, setSelectedNodeId,
        nodeTypes, templates, scripts,
        run, datasets, activeStep, stepResults, log, summary, error, setError, runs, hosts, hostAdded,
        exported, running: run?.state === "running",
        imageDirs, setImageDirs, workDir, setWorkDir, importedInputs, host, setHost,
        determineSymmetry, setDetermineSymmetry, resolutionCutoff, setResolutionCutoff,
        smallMolecule, setSmallMolecule, sweepPrep, setSweepPrep, processingInputs, setProcessingInputs,
        applyRequest, applySent, paramsApplied, requestApply,
        pipelineLoads, annotations, setAnnotations, runPayload,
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
