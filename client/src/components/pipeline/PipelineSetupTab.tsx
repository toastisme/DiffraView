import { useEffect, useRef, useState } from "react"
import { ClipLoader } from "react-spinners"
import { ChevronDown, Download, Folder, FolderOpen, Images, Play, Plug, Plus, Save, Server, Square, Unplug, Workflow, X } from "lucide-react"
import { ProgressTabTrigger } from "@/components/ui/ProgressTabTrigger"
import { TabLoadingIndicator } from "@/components/ui/TabLoadingIndicator"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { usePipelineContext, type BrowseField, type SweepPrep } from "@/contexts/pipeline/PipelineContext"
import { useRootContext } from "@/contexts/RootContext"
import { useImportContext } from "@/contexts/ImportContext"
import { Status } from "@/types"
import type { Pipeline } from "@/lib/diffralib"
import { serverMessage, type PipelineRun, type PipelineRunState, type PipelineStepResult, type PipelineTemplate } from "@/lib/protocol"
import { addNode, connect, newPipeline, specLookup } from "@/lib/pipelineGraph"
import { ProcessingInputsPanel } from "./ProcessingInputsPanel"
import { TOFCorrectionsPanel } from "./TOFCorrectionsPanel"
import { TOFExportPanel } from "./TOFExportPanel"
import { TOFMantidPanel } from "./TOFMantidPanel"
import { TOFRangePanel } from "./TOFRangePanel"
import { useImportInputs } from "@/hooks/useImportInputs"
import { resumableNode } from "@/lib/resumeRun"
import { ResumeRunDialog } from "./ResumeRunDialog"
import { nodeLabel } from "./nodeStyle"
import { LoadInputsDialog, SavePipelineDialog } from "./SavePipelineDialog"

const RUN_STATE_LABEL: Record<PipelineRunState, string> = {
  running: "Running",
  finished: "Finished",
  failed: "Failed",
  stopped: "Stopped",
}

const RUN_STATE_COLOR: Record<PipelineRunState, string> = {
  running: "#f59e0b",
  finished: "#10b981",
  failed: "#ef4444",
  stopped: "hsl(215, 16%, 65%)",
}

// In light mode the primary button's colour, so the logo colours read; secondary in dark
const NODE_STATUS_BG =
  "self-start bg-primary hover:bg-primary/60 dark:bg-secondary dark:hover:bg-secondary/80"

// The logo's d and V
const PROGRESS_FROM = [0x96, 0xf9, 0x7b]
const PROGRESS_TO = [0x75, 0xba, 0xfc]
const rgb = (c: number[]) => `rgb(${c.map(Math.round).join(", ")})`

// The logo's green to blue across the whole bar; a failed or stopped run its state's colour
function progressBackground(state: PipelineRunState, pct: number): string {
  if (state === "failed" || state === "stopped") return RUN_STATE_COLOR[state]
  return `linear-gradient(90deg, ${rgb(PROGRESS_FROM)}, ${rgb(PROGRESS_TO)}) 0 0 / ${pct > 0 ? 10000 / pct : 100}% 100%`
}

// The bar's colour where it ends
function progressColor(pct: number): string {
  const t = Math.min(1, Math.max(0, pct / 100))
  return rgb(PROGRESS_FROM.map((c, i) => c + (PROGRESS_TO[i] - c) * t))
}

function LoadPipelineMenu({ templates, disabled, onTemplate, onFile }: {
  templates: PipelineTemplate[]
  disabled: boolean
  onTemplate: (id: string) => void
  onFile: () => void
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    if (!open) return
    const onClickOutside = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    window.addEventListener("mousedown", onClickOutside)
    return () => window.removeEventListener("mousedown", onClickOutside)
  }, [open])

  const choose = (action: () => void) => {
    setOpen(false)
    action()
  }
  const item = "flex w-full flex-col items-start gap-0.5 px-3 py-1.5 text-left text-xs hover:bg-muted transition-colors disabled:opacity-50 disabled:hover:bg-transparent"
  return (
    <div ref={ref} className="relative">
      <Button variant="secondary" size="sm" onClick={() => setOpen((o) => !o)} disabled={disabled} data-testid="load-pipeline">
        <FolderOpen className="mr-1.5" size={16} />
        Load Pipeline
        <ChevronDown className="ml-1.5" size={14} />
      </Button>
      {open && (
        <div className="absolute z-50 mt-1 left-0 w-72 rounded-md border border-border bg-card shadow-xl py-1" data-testid="load-pipeline-menu">
          {templates.map((t) => (
            <button
              key={t.id}
              type="button"
              className={item}
              disabled={!t.available}
              title={t.reason ?? undefined}
              onClick={() => choose(() => onTemplate(t.id))}
              data-testid={`template-${t.id}`}
            >
              <span className="font-medium">{t.name}</span>
              <span className="text-muted-foreground">{t.reason ?? t.description}</span>
            </button>
          ))}
          {templates.length > 0 && <div className="my-1 border-t border-border" />}
          <button type="button" className={item} onClick={() => choose(onFile)} data-testid="load-pipeline-file">
            <span className="font-medium">From file…</span>
          </button>
        </div>
      )}
    </div>
  )
}

function AttachRunMenu({ runs, onAttach, onForget }: {
  runs: PipelineRun[]
  onAttach: (runId: string) => void
  onForget: (runId: string) => void
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    if (!open) return
    const onClickOutside = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    window.addEventListener("mousedown", onClickOutside)
    return () => window.removeEventListener("mousedown", onClickOutside)
  }, [open])

  if (runs.length === 0) return null
  return (
    <div ref={ref} className="relative">
      <Button variant="secondary" size="sm" onClick={() => setOpen((o) => !o)}>
        <Plug className="mr-1.5" size={16} />
        Attach
        <ChevronDown className="ml-1.5" size={14} />
      </Button>
      {open && (
        <div className="absolute z-50 mt-1 left-0 w-72 max-h-64 overflow-y-auto rounded-md border border-border bg-card shadow-xl py-1">
          {runs.map((run) => (
            <div key={run.runId} className="flex items-center hover:bg-muted transition-colors">
              <button
                type="button"
                onClick={() => {
                  onAttach(run.runId)
                  setOpen(false)
                }}
                className="flex flex-1 min-w-0 flex-col items-start gap-0.5 px-3 py-1.5 text-left text-xs"
              >
                <span className="font-medium">Run on {run.host}</span>
                <span className="text-muted-foreground truncate w-full" title={run.workDir}>{run.workDir}</span>
                {run.startedAt && (
                  <span className="text-muted-foreground">Started {new Date(run.startedAt * 1000).toLocaleString()}</span>
                )}
                <span style={{ color: RUN_STATE_COLOR[run.state] }}>
                  {RUN_STATE_LABEL[run.state]}
                  {run.state !== "running" && run.finishedAt ? ` ${new Date(run.finishedAt * 1000).toLocaleString()}` : ""}
                </span>
              </button>
              <button
                type="button"
                onClick={() => onForget(run.runId)}
                className="mr-2 flex-shrink-0 rounded p-1 text-muted-foreground hover:text-destructive"
                title={run.state === "running"
                  ? "Remove from this list; the run keeps going"
                  : "Remove from this list; its output files are kept"}
              >
                <X size={14} />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// A path that names a file (an image) rather than a folder
const isFilePath = (path: string) => /\.[^\\/.]+$/.test(path)
const parentDir = (path: string) => path.replace(/[\\/][^\\/]*$/, "")

// Image files and folders; a folder's files are listed as one row
function ImageList({ label, paths, onChange, remote, onBrowseFiles, onBrowseFolders, disabled, hint, trailing, after }: {
  label: string
  trailing?: React.ReactNode
  after?: React.ReactNode
  paths: string[]
  onChange: (paths: string[]) => void
  remote: boolean
  onBrowseFiles: () => void
  onBrowseFolders: () => void
  disabled: boolean
  hint: string
}) {
  const [typed, setTyped] = useState("")
  const addTyped = () => {
    const path = typed.trim().replace(/\/+$/, "")
    if (path && !paths.includes(path)) onChange([...paths, path])
    setTyped("")
  }
  const rows: { key: string; label: string; file: boolean; members: string[] }[] = []
  for (const path of paths) {
    if (!isFilePath(path)) {
      rows.push({ key: path, label: path, file: false, members: [path] })
      continue
    }
    const dir = parentDir(path)
    const row = rows.find((r) => r.file && r.key === dir)
    if (row) row.members.push(path)
    else rows.push({ key: dir, label: dir, file: true, members: [path] })
  }
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-center gap-2 flex-wrap">
        <span className="text-sm font-medium w-14 shrink-0" title={hint}>{label}</span>
        {remote ? (
          <>
            <Input
              className="h-8 w-64 text-sm"
              placeholder="Image or folder path on the host"
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && addTyped()}
              disabled={disabled}
            />
            <Button variant="secondary" size="sm" onClick={addTyped} disabled={disabled || !typed.trim()}>
              <Plus className="mr-1.5" size={16} />
              Add
            </Button>
          </>
        ) : (
          <>
            <Button variant="secondary" size="sm" onClick={onBrowseFiles} disabled={disabled} data-testid="add-image-files">
              <Plus className="mr-1.5" size={16} />
              Add Images
            </Button>
            <Button variant="secondary" size="sm" onClick={onBrowseFolders} disabled={disabled} data-testid="add-image-folder">
              <Plus className="mr-1.5" size={16} />
              Add Folder
            </Button>
          </>
        )}
        {trailing}
        {after}
      </div>
      {rows.length > 0 && (
        <ul className="flex flex-col gap-0.5" data-testid="image-inputs">
          {rows.map((row) => (
            <li key={`${row.file}:${row.key}`} className="flex items-center gap-1 text-sm">
              {row.file
                ? <Images size={12} className="shrink-0 text-muted-foreground" />
                : <Folder size={12} className="shrink-0 text-muted-foreground" />}
              <span className="truncate" title={row.members.join("\n")}>
                {row.label}
                {row.file && (
                  <span className="text-muted-foreground">
                    {row.members.length === 1
                      ? ` (${row.members[0].slice(row.key.length + 1)})`
                      : ` (${row.members.length} images)`}
                  </span>
                )}
              </span>
              <button
                type="button"
                onClick={() => onChange(paths.filter((p) => !row.members.includes(p)))}
                disabled={disabled}
                className="shrink-0 rounded p-0.5 text-muted-foreground hover:text-destructive disabled:opacity-50"
                title="Remove from the list (nothing on disk is touched)"
              >
                <X size={12} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

// Where a run goes, folded away
function ProcessingSettings({ children }: { children: React.ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="border border-border rounded-sm">
      <button
        type="button"
        className="w-full flex items-center gap-2 px-2 py-1.5 text-sm font-medium hover:bg-muted/50"
        onClick={() => setOpen((o) => !o)}
        data-testid="processing-settings"
      >
        <ChevronDown className={`w-3.5 h-3.5 transition-transform ${open ? "" : "-rotate-90"}`} />
        Processing Settings
      </button>
      {open && <div className="px-2 pb-2 pt-1 flex flex-col gap-2">{children}</div>}
    </div>
  )
}

function DirField({ label, value, onChange, remote, onBrowse, disabled, title }: {
  label: string
  value: string
  onChange: (path: string) => void
  remote: boolean
  onBrowse: () => void
  disabled: boolean
  title: string
}) {
  return (
    <div className="flex items-center gap-2 flex-1 basis-56 min-w-0 ml-4">
      <span className="text-sm font-medium shrink-0" title={title}>{label}</span>
      {remote ? (
        <Input
          className="h-8 w-64 text-sm"
          placeholder="Folder path on the host"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          disabled={disabled}
          title={title}
        />
      ) : (
        <>
          <Button variant="secondary" size="sm" onClick={onBrowse} disabled={disabled} title={title} data-testid="choose-work-dir">
            <Folder className="mr-1.5" size={16} />
            Choose…
          </Button>
          <span className="text-sm text-muted-foreground truncate" title={value}>{value}</span>
          {value && (
            <button
              type="button"
              onClick={() => onChange("")}
              disabled={disabled}
              className="shrink-0 rounded p-0.5 text-muted-foreground hover:text-destructive disabled:opacity-50"
              title="Clear"
              data-testid="clear-work-dir"
            >
              <X size={12} />
            </button>
          )}
        </>
      )}
    </div>
  )
}

interface NewHost {
  name: string
  hostname: string
  user: string
  port: string
  sshKeyPath: string
  remotePython: string
  remoteSetup: string
}

const EMPTY_HOST: NewHost = {
  name: "", hostname: "", user: "", port: "", sshKeyPath: "", remotePython: "", remoteSetup: "",
}

// pipeline.add_host checks the SSH connection and the host's DIALS before saving it
function AddHostForm({ onClose }: { onClose: () => void }) {
  const { serverWS } = useRootContext()
  const { hostAdded, error } = usePipelineContext()
  const [host, setHost] = useState<NewHost>(EMPTY_HOST)
  const [pending, setPending] = useState(false)

  useEffect(() => {
    if (pending && hostAdded === host.name.trim()) onClose()
  }, [hostAdded])

  useEffect(() => {
    if (error) setPending(false)
  }, [error])

  const field = (key: keyof NewHost, label: string, placeholder: string, title?: string) => (
    <label className="flex flex-col gap-0.5 text-sm" title={title}>
      <span className="font-medium">{label}</span>
      <Input
        className="h-8 text-sm"
        placeholder={placeholder}
        value={host[key]}
        onChange={(e) => setHost((prev) => ({ ...prev, [key]: e.target.value }))}
        disabled={pending}
      />
    </label>
  )

  return (
    <div className="flex flex-col gap-2 rounded-md border border-border p-3">
      <p className="text-sm text-muted-foreground">
        Passwordless SSH must already work for this host. The connection is tested before it is saved.
      </p>
      <div className="grid grid-cols-2 gap-2">
        {field("name", "Name *", "e.g. cluster", "How the host is listed")}
        {field("hostname", "Hostname *", "cluster.example.org")}
        {field("user", "User", "optional")}
        {field("port", "Port", "22")}
        {field("sshKeyPath", "SSH key", "optional")}
        {field("remotePython", "Python", "python3", "A Python with DIALS and DiffraView on that host")}
        {field("remoteSetup", "Setup command", "e.g. conda activate dials", "Run before every launch")}
      </div>
      <div className="flex items-center gap-2">
        <Button
          size="sm"
          disabled={pending || !host.name.trim() || !host.hostname.trim()}
          onClick={() => {
            setPending(true)
            serverWS.current?.send(serverMessage("pipeline.add_host", { ...host }))
          }}
        >
          <Server className="mr-1.5" size={16} />
          {pending ? "Testing connection…" : "Test and Add"}
        </Button>
        <Button variant="secondary" size="sm" onClick={onClose} disabled={pending}>Cancel</Button>
      </div>
    </div>
  )
}

function Toggle({ id, label, title, checked, onChange, disabled }: {
  id: string
  label: string
  title: string
  checked: boolean
  onChange: (value: boolean) => void
  disabled: boolean
}) {
  return (
    <div className="flex items-center gap-2">
      <Switch id={id} checked={checked} onCheckedChange={onChange} disabled={disabled} />
      <label htmlFor={id} className="text-sm cursor-pointer" title={title}>{label}</label>
    </div>
  )
}

export function PipelineSetupTrigger() {
  const { run, running, stepResults, datasets, pipeline, summaryLoading, tabFlash } = usePipelineContext()
  const total = (pipeline?.nodes.length ?? 1) * Math.max(1, datasets.count)
  const progress = running ? Math.min(100, (stepResults.length / total) * 100) : 0
  const failed = run?.state === "failed"
  const { serverWS } = useRootContext()
  return (
    <ProgressTabTrigger
      value="pipeline-setup"
      progress={progress}
      flash={tabFlash}
      loading={running || summaryLoading}
      className={running || summaryLoading ? "border border-foreground flex-1" : failed ? "border border-red-500 flex-1" : "flex-1"}
      data-testid="pipeline-setup-tab"
    >
      <TabLoadingIndicator
        loading={running || summaryLoading}
        onCancel={running ? () => serverWS.current?.send(serverMessage("pipeline.cancel", {})) : undefined}
      />
      <Workflow className="size-4 mr-1.5" />
      Pipeline
    </ProgressTabTrigger>
  )
}

// Pipeline Setup: the pipeline file, where and on what it runs, and the run
export function PipelineSetupTab() {
  const { serverWS, setAlgorithmView } = useRootContext()
  const {
    pipeline, setPipeline, setSelectedNodeId, setPipelineTab, graphPath, savedInputs, applySavedInputs, nodeTypes, templates, scripts, run, runs, datasets, stepResults, activeStep, log, error,
    setError, hosts, running, summaryLoading,
    imageDirs, setImageDirs, workDir, setWorkDir, host, setHost,
    resolutionCutoff, setResolutionCutoff,
    smallMolecule, setSmallMolecule, sweepPrep, setSweepPrep, runPayload, dataType,
  } = usePipelineContext()
  const { status: importStatus } = useImportContext()
  const { importInputs, blocked: importBlocked } = useImportInputs()
  const [addingHost, setAddingHost] = useState(false)
  const [resumeNode, setResumeNode] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const logRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight
  }, [log])

  const send = (type: Parameters<typeof serverMessage>[0], payload: Record<string, unknown> = {}) => {
    setError(null)
    serverWS.current?.send(serverMessage(type, payload))
  }
  const browse = (field: BrowseField, title: string, directory: boolean, multiple = false) =>
    send("pipeline.browse", { field, title, directory, multiple })

  // Import then DIALS spot finding
  const startPipeline = () => {
    let started: Pipeline = newPipeline()
    const findSpots = nodeTypes.find((t) => t.kind === "find_spots" && t.implementation === "dials")
    if (findSpots) {
      const node = {
        id: findSpots.nodeId, kind: findSpots.kind, implementation: findSpots.implementation,
        params: {}, label: "", ui: { x: 240, y: 0 },
      }
      started = connect(addNode(started, node), "import", node.id, specLookup(scripts)) ?? started
    }
    setPipeline(started)
  }

  const kinds = new Set(pipeline?.nodes.map((n) => n.kind) ?? [])
  const hasSpotFinding = kinds.has("find_spots")
  const hasIndexing = kinds.has("index")
  const hasScaling = kinds.has("scale")
  const hasSymmetry = kinds.has("symmetry")
  const tof = dataType === "TOF"
  const mantidKinds = new Set(pipeline?.nodes.filter((n) => n.implementation === "mantid").map((n) => n.kind) ?? [])
  const remote = host !== "local"
  const importing = importStatus === Status.Loading
  const otherRuns = runs.filter((r) => !r.followed)
  // As picking the node in the graph does
  const openNodeTab = (id: string) => {
    setSelectedNodeId(id)
    setAlgorithmView("details")
  }
  const stepLabel = (id: string) => {
    const node = pipeline?.nodes.find((n) => n.id === id)
    return node ? nodeLabel(node, scripts) : id
  }
  const hasInputs = imageDirs.length > 0 || !!workDir.trim()
  const savePipeline = (includeInputs: boolean) => {
    setSaving(false)
    const inputs = includeInputs ? { images: imageDirs, processingFolder: workDir.trim(), host } : undefined
    const saved = pipeline && { ...pipeline, ui: { ...pipeline.ui, experimentType: dataType } }
    send("pipeline.save_graph", { pipeline: saved, inputs })
  }

  const canRun = !!pipeline && !running && kinds.size > 1 && imageDirs.length > 0 && !!workDir.trim() && !importing

  const runPipeline = () => {
    if (!canRun) return
    const node = resumableNode(run, stepResults, pipeline, { imageDirs, workDir, host })
    if (node) setResumeNode(node)
    else send("pipeline.run", runPayload())
  }
  const runAgain = (resume: boolean) => {
    setResumeNode(null)
    send("pipeline.run", resume && run ? { ...runPayload(), resumeRun: run.runId } : runPayload())
  }

  const totalSteps = pipeline?.nodes.length ?? 1
  const progressPct = !run ? 0 : run.state === "finished" ? 100
    : Math.min(100, (stepResults.length / (totalSteps * Math.max(1, datasets.count))) * 100)
  // The progress while a step ran, before its result counted
  const pctBefore = (r: PipelineStepResult) =>
    Math.min(100, (stepResults.indexOf(r) / (totalSteps * Math.max(1, datasets.count))) * 100)
  const sweep = (patch: Partial<SweepPrep>) => setSweepPrep(patch)

  return (
    <Card className="h-full flex flex-col" data-testid="pipeline-setup">
      <CardContent className="pt-4 flex-1 min-h-0 flex flex-col gap-3 text-sm overflow-y-auto">
        <div className="flex items-center gap-2 flex-wrap">
          {running ? (
            <Button className="w-36 shrink-0" variant="secondary" onClick={() => send("pipeline.cancel")}>
              <Square className="mr-1.5" size={16} />
              Stop
            </Button>
          ) : (
            <Button className="w-36 shrink-0" onClick={runPipeline} disabled={!canRun} data-testid="run-pipeline">
              <Play className="mr-1.5" size={16} />
              Run Pipeline
            </Button>
          )}
          {run && (
            <div
              className="flex-1 min-w-16 h-2 rounded-full bg-muted overflow-hidden"
              data-testid="run-progress"
              data-state={run.state}
              title={datasets.count > 1 ? `Dataset ${datasets.index + 1} of ${datasets.count}` : RUN_STATE_LABEL[run.state]}
            >
              <div
                className="h-full rounded-full transition-all duration-300"
                style={{ width: `${progressPct}%`, background: progressBackground(run.state, progressPct) }}
              />
            </div>
          )}
          {run && (
            <Button
              variant="secondary"
              size="sm"
              onClick={() => send("pipeline.detach")}
              title={running ? "Stop following this run; it keeps going" : "Clear this run from the panel"}
            >
              <Unplug className="mr-1.5" size={16} />
              Detach
            </Button>
          )}
          <div className="flex items-center gap-2 ml-auto">
            <Button variant="secondary" size="sm" onClick={startPipeline} disabled={running} data-testid="new-pipeline">
              <Plus className="mr-1.5" size={16} />
              New Pipeline
            </Button>
            <LoadPipelineMenu
              templates={templates}
              disabled={running}
              onTemplate={(id) => send("pipeline.load_template", { id })}
              onFile={() => send("pipeline.load_graph")}
            />
            <Button
              variant="secondary"
              size="sm"
              onClick={() => (hasInputs ? setSaving(true) : savePipeline(false))}
              disabled={!pipeline}
              data-testid="save-pipeline"
            >
              <Save className="mr-1.5" size={16} />
              Save Pipeline
            </Button>
          </div>
        </div>
        {pipeline && (
          <div className="flex items-center gap-2 min-w-0 text-sm text-muted-foreground">
            <Button
              variant="secondary"
              size="sm"
              className={`${NODE_STATUS_BG} shrink-0`}
              style={{ color: `rgb(${PROGRESS_FROM.join(",")})` }}
              onClick={() => {
                setPipelineTab("pipeline_graph")
                setAlgorithmView("pipeline")
              }}
              data-testid="pipeline-loaded"
            >
              Pipeline loaded
            </Button>
            {graphPath && <span className="truncate" title={graphPath}>{graphPath}</span>}
          </div>
        )}

        <div className="border-t border-border pt-3">
          <ImageList
            label="Input"
            paths={imageDirs}
            onChange={setImageDirs}
            remote={remote}
            onBrowseFiles={() => browse("imageDirs", "Select images", false, true)}
            onBrowseFolders={() => browse("imageDirs", "Select image folders", true, true)}
            disabled={running}
            hint="Images or folders of them, as imported. Each folder (or the images picked from it) is one dataset, scaled on its own."
            trailing={
              <DirField
                label="Output"
                value={workDir}
                onChange={(path) => {
                  setWorkDir(path)
                  if (!remote) send("file.set_processing_dir", { path })
                }}
                remote={remote}
                onBrowse={() => browse("workDir", "Select the processing folder", true)}
                disabled={running}
                title="The processing folder, shared with Import. Each import and run makes its own dv_<time> folder here; several image folders each get a subfolder of that"
              />
            }
            after={
              <Button
                variant="secondary" size="sm"
                disabled={importBlocked !== null}
                onClick={importInputs}
                title={importBlocked ?? "Import the images now, to see them and set what needs the data; a run then starts from this import"}
                data-testid="pipeline-import"
              >
                <Download className="mr-1.5" size={16} />
                Import Data
              </Button>
            }
          />
        </div>
        <ProcessingSettings>
          <div className="flex items-center gap-2 flex-wrap">
            <label className="flex items-center gap-2 text-sm">
              <span className="font-medium">Run on</span>
              <select
                className="h-8 rounded-sm border border-input bg-background px-2 text-sm"
                value={host}
                onChange={(e) => {
                  setHost(e.target.value)
                  setImageDirs([])
                  setWorkDir("")
                }}
                disabled={running}
              >
                {hosts.map((h) => (
                  <option key={h.name} value={h.name}>
                    {h.name === "local" ? "This computer" : h.name}{h.slurm ? " (Slurm)" : ""}
                  </option>
                ))}
              </select>
            </label>
            <Button variant="secondary" size="sm" onClick={() => setAddingHost((a) => !a)} disabled={running}>
              <Server className="mr-1.5" size={16} />
              Add Host
            </Button>
            {!running && (
              <AttachRunMenu
                runs={otherRuns}
                onAttach={(runId) => send("pipeline.attach", { runId })}
                onForget={(runId) => send("pipeline.forget", { runId })}
              />
            )}
          </div>
          {addingHost && <AddHostForm onClose={() => setAddingHost(false)} />}
        </ProcessingSettings>

        <ProcessingInputsPanel
          hasIndexing={hasIndexing}
          hasScaling={hasScaling}
          resolutionCutoff={resolutionCutoff}
          hasSymmetry={hasSymmetry}
          remote={remote}
          tof={tof}
        >
          {!tof && <div className="flex items-center gap-4 flex-wrap">
            {hasScaling && (
              <Toggle
                id="small-molecule" label="Small Molecule" checked={smallMolecule} disabled={running}
                onChange={(v) => {
                  setSmallMolecule(v)
                  setResolutionCutoff(!v)
                }}
                title="xia2's small-molecule mode: no resolution cutoff, glide planes tested for the space group, SHELX output from export"
              />
            )}
            {hasScaling && (
              <Toggle
                id="resolution-cutoff" label="Apply Resolution Cutoff" checked={resolutionCutoff} disabled={running}
                onChange={setResolutionCutoff}
                title="After scaling, estimate the resolution limit (dials.estimate_resolution) and scale again to it, as xia2 does"
              />
            )}
            {hasSpotFinding && (
              <Toggle
                id="estimate-gain" label="Estimate Gain" checked={sweepPrep.estimateGain} disabled={running}
                onChange={(v) => sweep({ estimateGain: v })}
                title="Estimate the detector gain (dials.estimate_gain) for spot finding"
              />
            )}
            {hasSpotFinding && (
              <Toggle
                id="detect-blanks" label="Detect Blank Images" checked={sweepPrep.detectBlanks} disabled={running}
                onChange={(v) => sweep(v ? { detectBlanks: true } : { detectBlanks: false, removeBlanks: false })}
                title="After spot finding, flag images with few or no spots, as xia2 does"
              />
            )}
            {hasIndexing && (
              <Toggle
                id="search-beam-centre" label="Search Beam Centre" checked={sweepPrep.searchBeamCentre} disabled={running}
                onChange={(v) => sweep({ searchBeamCentre: v })}
                title="Refine the beam centre from the strong spots (dials.search_beam_position) before indexing"
              />
            )}
            {hasIndexing && (
              <Toggle
                id="check-indexing-symmetry" label="Check Indexing Offset" checked={sweepPrep.checkIndexingSymmetry}
                disabled={running} onChange={(v) => sweep({ checkIndexingSymmetry: v })}
                title="After indexing, test Miller index offsets (dials.check_indexing_symmetry) and reindex if one fits better"
              />
            )}
            {hasSpotFinding && hasIndexing && sweepPrep.detectBlanks && (
              <Toggle
                id="remove-blanks" label="Remove Blank Images" checked={sweepPrep.removeBlanks} disabled={running}
                onChange={(v) => sweep({ removeBlanks: v })}
                title="Process only the longest stretch of each sweep without blank images (dials.slice_sequence)"
              />
            )}
          </div>}
          {tof && (kinds.has("find_spots") || mantidKinds.size > 0) && (
            <TOFRangePanel mantid={mantidKinds.size > 0} />
          )}
          {tof && kinds.has("integrate") && <TOFCorrectionsPanel remote={remote} mantid={mantidKinds.has("integrate")} />}
          {tof && mantidKinds.size > 0 && (
            <TOFMantidPanel remote={remote} index={mantidKinds.has("index")} integrate={mantidKinds.has("integrate")} />
          )}
          {tof && kinds.has("export") && <TOFExportPanel mantid={mantidKinds.has("export")} />}
        </ProcessingInputsPanel>

        {stepResults.filter((r) => !r.ok).map((r) => (
          <Button
            key={`${r.dataset}/${r.node}`}
            variant="secondary"
            size="sm"
            className={NODE_STATUS_BG}
            style={{ color: progressColor(pctBefore(r)) }}
            onClick={() => openNodeTab(r.node)}
            title="Open its tab in the Details view"
          >
            {datasets.count > 1 ? `${r.dataset}: ${stepLabel(r.node)} failed` : `${stepLabel(r.node)} failed`}
          </Button>
        ))}
        {running && activeStep && (
          <Button
            variant="secondary"
            size="sm"
            className={`${NODE_STATUS_BG} gap-2`}
            style={{ color: progressColor(progressPct) }}
            onClick={() => openNodeTab(activeStep.node)}
            title="Open its tab in the Details view"
            data-testid="running-node"
          >
            <ClipLoader color={progressColor(progressPct)} size={14} aria-label="Running" />
            Running {datasets.count > 1 && activeStep.dataset ? `${activeStep.dataset}: ` : ""}{stepLabel(activeStep.node)}
          </Button>
        )}
        {error && <p className="text-sm text-red-500 whitespace-pre-wrap break-words" data-testid="pipeline-error">{error}</p>}
        <Card
          className={
            "flex-1 min-h-64 flex flex-col overflow-y-hidden custom-scrollbar border" +
            (running || summaryLoading ? " border-foreground" : run?.state === "failed" ? " border-red-500" : "")
          }
        >
          <CardHeader>
            <CardDescription>Pipeline Log</CardDescription>
          </CardHeader>
          {summaryLoading && !running && !log ? (
            <CardContent className="flex-1 flex items-center justify-center gap-2 text-muted-foreground" data-testid="pipeline-log-loading">
              <ClipLoader color="currentColor" size={16} aria-label="Loading Spinner" />
              Loading pipeline log…
            </CardContent>
          ) : (
            <CardContent
              ref={logRef}
              className="flex-1 min-h-0 overflow-y-scroll text-base"
              data-testid="pipeline-log"
              dangerouslySetInnerHTML={{ __html: log }}
            />
          )}
        </Card>
      </CardContent>
      <SavePipelineDialog
        open={saving}
        images={imageDirs}
        processingFolder={workDir.trim()}
        onSave={savePipeline}
        onCancel={() => setSaving(false)}
      />
      <LoadInputsDialog
        inputs={savedInputs}
        onAnswer={(accept) => {
          const folder = savedInputs?.processingFolder
          if (accept && folder && (savedInputs?.host ?? "local") === "local") {
            send("file.set_processing_dir", { path: folder })
          }
          applySavedInputs(accept)
        }}
      />
      <ResumeRunDialog
        open={resumeNode !== null}
        node={resumeNode}
        pipeline={pipeline}
        scripts={scripts}
        onRestart={() => runAgain(false)}
        onResume={() => runAgain(true)}
        onCancel={() => setResumeNode(null)}
      />
    </Card>
  )
}
