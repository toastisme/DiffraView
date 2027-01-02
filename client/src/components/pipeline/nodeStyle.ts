// How pipeline nodes are drawn and which algorithm tab shows each
import type { PipelineNode } from "@/lib/diffralib"
import { implementationLabels } from "@/lib/diffralib"
import { isScript, processingSpec, ScriptDeclaration, scriptName } from "@/lib/pipelineGraph"

export const NODE_WIDTH = 192
export const NODE_HEADER_HEIGHT = 36
export const NODE_PORT_ROW_HEIGHT = 28
export const NODE_HEIGHT = NODE_HEADER_HEIGHT + NODE_PORT_ROW_HEIGHT * 2 + 8
export const PORT_RADIUS = 7
export const PORT_OFFSET_X = 10

const KIND_COLORS: Record<string, string> = {
  import: "#64748b",
  find_spots: "#10b981",
  index: "#3b82f6",
  refine: "#f59e0b",
  integrate: "#8b5cf6",
  symmetry: "#14b8a6",
  cosym: "#14b8a6",
  lambda_norm: "#06b6d4",
  scale: "#ec4899",
  export: "#ef4444",
  analysis: "#94a3b8",
  estimate_gain: "#84cc16",
  detect_blanks: "#84cc16",
  search_beam_position: "#84cc16",
  check_indexing_symmetry: "#60a5fa",
  cluster: "#2dd4bf",
  estimate_resolution: "#f472b6",
  space_group: "#f472b6",
  two_theta_refine: "#f472b6",
}

export const KIND_LABELS: Record<string, string> = {
  import: "Import",
  find_spots: "Spot Finding",
  index: "Indexing",
  refine: "Refinement",
  integrate: "Integration",
  symmetry: "Symmetry",
  cosym: "Symmetry",
  lambda_norm: "Wavelength Normalisation",
  scale: "Scaling",
  export: "Export",
  analysis: "Scripts",
  estimate_gain: "Estimate Gain",
  detect_blanks: "Blank Images",
  search_beam_position: "Search Beam Position",
  check_indexing_symmetry: "Check Indexing Symmetry",
  cluster: "Cluster Sweeps",
  estimate_resolution: "Resolution Cutoff",
  space_group: "Space Group",
  two_theta_refine: "Refine Cell (2θ)",
}

export function kindColor(kind: string): string {
  return KIND_COLORS[kind] ?? "#94a3b8"
}

export function nodeLabel(node: PipelineNode, scripts: ScriptDeclaration[] = []): string {
  if (node.label) return node.label
  if (node.kind === "import") return "Import"
  if (isScript(node)) {
    return scripts.find((s) => s.name === scriptName(node))?.label ?? "Script"
  }
  return programLabel(processingSpec(node.kind, node.implementation)?.label ?? node.kind, node.implementation)
}

// A step and the program running it, e.g. "Index (XDS)"; spec labels of
// programs other than DIALS already name them
export function programLabel(label: string, implementation: string): string {
  const program = ` (${implementationLabel(implementation)})`
  return label.endsWith(program) ? label : `${label}${program}`
}

export function implementationLabel(implementation: string): string {
  return implementationLabels[implementation] ?? implementation
}

// The algorithm tab of a node (RotationAlgorithmTabs' tab values)
const STEP_TAB_VALUES: Record<string, string> = {
  find_spots: "find-spots",
  index: "index",
  refine: "refine",
  integrate: "integrate",
  symmetry: "symmetry",
  apply_symmetry: "symmetry",
  scale: "scale",
  export_scaled: "export",
  merge: "export",
  estimate_gain: "estimate-gain",
  detect_blanks: "detect-blanks",
  search_beam_position: "search-beam-position",
  check_indexing_symmetry: "check-indexing-symmetry",
  cluster: "cluster",
  estimate_resolution: "estimate-resolution",
  space_group: "space-group",
  two_theta_refine: "two-theta-refine",
}

export function nodeTabValue(node: PipelineNode): string | null {
  if (node.kind === "import") return "import"
  if (isScript(node)) return `script-${node.id}`
  return STEP_TAB_VALUES[node.id] ?? null
}
