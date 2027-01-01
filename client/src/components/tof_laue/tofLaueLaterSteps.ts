// The TOF/Laue steps after integration (README "TOF pipelines"): each tab's
// fields, and the DIALS args they run with. A shared field is the Pipeline
// tab's (processingInputs or tofExport), so pipeline runs use it too.

import type { ProcessingInputs, TOFExport } from "@/contexts/pipeline/PipelineContext"
import type { StepArgs } from "./tofLaueStepArgs"

export type LaterStep = "cosym" | "lambda_norm" | "scale" | "export_scaled"

export type FieldValue = string | boolean

export interface LaterField {
  key: string
  // The DIALS parameter; none for the space group, sent as the run's own
  phil: string | null
  label: string
  title: string
  kind: "number" | "int" | "text" | "select" | "switch"
  options?: [string, string][]
  // Shown when empty: DIALS' default
  placeholder?: string
  // Selects and switches; a value equal to it is left to DIALS
  defaultValue?: FieldValue
  shared?: "inputs" | "export"
  width?: string
}

export const LATER_STEP_FIELDS: Record<LaterStep, LaterField[]> = {
  cosym: [
    {
      key: "spaceGroup", phil: null, label: "Space Group", kind: "text", shared: "inputs", width: "w-32",
      placeholder: "Auto", title: "The Pipeline tab's space group; blank: found from systematic absences",
    },
    {
      key: "normalisation", phil: "normalisation", label: "Normalisation", kind: "select", width: "w-32",
      options: [["ml_iso", "ml_iso"], ["ml_aniso", "ml_aniso"], ["quasi", "quasi"], ["kernel", "kernel"]],
      defaultValue: "ml_iso", title: "dials.cosym normalisation",
    },
    { key: "dMin", phil: "d_min", label: "dmin (Å)", kind: "number", placeholder: "Auto", title: "dials.cosym d_min" },
    { key: "minCCHalf", phil: "min_cc_half", label: "Min CC½", kind: "number", placeholder: "0.6", title: "dials.cosym min_cc_half" },
    {
      key: "minIMeanOverSigmaMean", phil: "min_i_mean_over_sigma_mean", label: "Min <I>/<σ>", kind: "number",
      placeholder: "4", title: "dials.cosym min_i_mean_over_sigma_mean",
    },
    {
      key: "partialityThreshold", phil: "partiality_threshold", label: "Partiality Threshold", kind: "number",
      placeholder: "0.4", title: "dials.cosym partiality_threshold",
    },
    {
      key: "latticeSymmetryMaxDelta", phil: "lattice_symmetry_max_delta", label: "Max Delta (°)", kind: "number",
      placeholder: "0.5", title: "dials.cosym lattice_symmetry_max_delta",
    },
  ],
  lambda_norm: [
    {
      key: "intensityChoice", phil: "intensity_choice", label: "Intensity", kind: "select", width: "w-28",
      options: [["auto", "Auto"], ["profile", "Profile"], ["sum", "Sum"]], defaultValue: "auto",
      title: "dials.lambda_norm intensity_choice",
    },
    { key: "minIsigi", phil: "min_isigi", label: "Min I/σ", kind: "number", placeholder: "-5.0", title: "dials.lambda_norm min_isigi" },
    {
      key: "partialityCutoff", phil: "partiality_cutoff", label: "Min Partiality", kind: "number", placeholder: "0.25",
      title: "dials.lambda_norm partiality_cutoff",
    },
    { key: "nBins", phil: "gpr.nbins", label: "Wavelength Bins", kind: "int", placeholder: "50", title: "dials.lambda_norm gpr.nbins" },
    {
      key: "weighting", phil: "weighting", label: "Weighting", kind: "select", width: "w-32",
      options: [["expected", "Expected"], ["measured", "Measured"]], defaultValue: "expected",
      title: "dials.lambda_norm weighting",
    },
    { key: "anomalous", phil: "anomalous", label: "Anomalous", kind: "switch", defaultValue: false, title: "dials.lambda_norm anomalous" },
    {
      key: "perExperimentFactor", phil: "per_experiment_factor", label: "Per Run Factor", kind: "switch", defaultValue: true,
      title: "dials.lambda_norm per_experiment_factor",
    },
  ],
  scale: [
    {
      key: "model", phil: "model", label: "Model", kind: "select", width: "w-32",
      options: [["Auto", "Auto"], ["tof", "tof"], ["physical", "physical"], ["KB", "KB"], ["array", "array"], ["dose_decay", "dose_decay"]],
      defaultValue: "Auto", title: "dials.scale model",
    },
    { key: "dMin", phil: "cut_data.d_min", label: "dmin (Å)", kind: "number", shared: "inputs", title: "The Pipeline tab's resolution limit (dials.scale cut_data.d_min)" },
    { key: "dMax", phil: "cut_data.d_max", label: "dmax (Å)", kind: "number", shared: "inputs", title: "The Pipeline tab's low resolution limit (dials.scale cut_data.d_max)" },
    {
      key: "partialityCutoff", phil: "cut_data.partiality_cutoff", label: "Min Partiality", kind: "number", placeholder: "0.4",
      title: "dials.scale cut_data.partiality_cutoff",
    },
    { key: "minIsigi", phil: "cut_data.min_isigi", label: "Min I/σ", kind: "number", placeholder: "-5.0", title: "dials.scale cut_data.min_isigi" },
    {
      key: "anomalous", phil: "anomalous", label: "Anomalous", kind: "switch", defaultValue: false, shared: "inputs",
      title: "The Pipeline tab's anomalous switch (dials.scale anomalous)",
    },
  ],
  export_scaled: [
    {
      key: "format", phil: "format", label: "Format", kind: "select", shared: "export", width: "w-40",
      options: [["shelx", "SHELX (.hkl)"], ["mtz", "MTZ"]], title: "dials.export format (the Pipeline tab's)",
    },
    {
      key: "intensity", phil: "intensity", label: "Intensity", kind: "select", shared: "export", width: "w-28",
      options: [["auto", "Auto"], ["profile", "Profile"], ["sum", "Sum"]], title: "dials.export intensity (the Pipeline tab's)",
    },
    {
      key: "minPartiality", phil: "mtz.partiality_threshold", label: "Min Partiality", kind: "number", shared: "export",
      placeholder: "0.4", title: "dials.export mtz.partiality_threshold (the Pipeline tab's)",
    },
    {
      key: "minISigma", phil: "mtz.min_isigi", label: "Min I/σ", kind: "number", shared: "export",
      placeholder: "-5", title: "dials.export mtz.min_isigi (the Pipeline tab's)",
    },
  ],
}

// The Pipeline tab's values of a step's shared fields
export function sharedValues(step: LaterStep, inputs: ProcessingInputs, tofExport: TOFExport): Record<string, FieldValue> {
  const values: Record<string, FieldValue> = {}
  for (const field of LATER_STEP_FIELDS[step]) {
    if (field.shared === "inputs") values[field.key] = inputs[field.key as keyof ProcessingInputs]
    else if (field.shared === "export") values[field.key] = tofExport[field.key as keyof TOFExport]
  }
  return values
}

export function defaultParams(step: LaterStep): Record<string, FieldValue> {
  return Object.fromEntries(
    LATER_STEP_FIELDS[step].filter((f) => !f.shared).map((f) => [f.key, f.defaultValue ?? ""]),
  )
}

export function isValid(field: LaterField, value: FieldValue): boolean {
  if (typeof value !== "string" || value.trim() === "") return true
  if (field.kind === "number") return !isNaN(Number(value))
  if (field.kind === "int") return /^-?\d+$/.test(value.trim())
  return true
}

function fieldArgs(fields: LaterField[], values: Record<string, FieldValue>): StepArgs {
  const args: StepArgs = {}
  for (const field of fields) {
    const value = values[field.key]
    if (field.phil === null || value === undefined) continue
    if (typeof value === "boolean") {
      if (value !== field.defaultValue) args[field.phil] = value ? "True" : "False"
    } else if (value.trim() !== "" && (field.shared === "export" || value !== field.defaultValue)) {
      args[field.phil] = value.trim()
    }
  }
  return args
}

// "key=value key=value", which override the tab's own args
function withAdvanced(args: StepArgs, advancedOptions: string): StepArgs {
  for (const pair of advancedOptions.trim().split(/\s+/)) {
    const eq = pair.indexOf("=")
    if (eq > 0) args[pair.slice(0, eq)] = pair.slice(eq + 1)
  }
  return args
}

// The node's params: the tab's own fields, not the Pipeline tab's
export function laterStepArgs(step: LaterStep, params: Record<string, FieldValue>, advancedOptions: string): StepArgs {
  return withAdvanced(fieldArgs(LATER_STEP_FIELDS[step].filter((f) => !f.shared), params), advancedOptions)
}

// What the tab runs with: the Pipeline tab's fields too, as a pipeline run
export function laterRunArgs(
  step: LaterStep, params: Record<string, FieldValue>, shared: Record<string, FieldValue>, advancedOptions: string,
): StepArgs {
  const sharedFields = LATER_STEP_FIELDS[step].filter((f) => f.shared)
  return { ...fieldArgs(sharedFields, shared), ...laterStepArgs(step, params, advancedOptions) }
}

// Phil file text for args (dotted keys nested)
export function philText(args: StepArgs): string {
  const tree: Record<string, unknown> = {}
  for (const [key, value] of Object.entries(args)) {
    const parts = key.split(".")
    let node = tree
    for (const part of parts.slice(0, -1)) {
      if (typeof node[part] !== "object" || node[part] === null) node[part] = {}
      node = node[part] as Record<string, unknown>
    }
    node[parts[parts.length - 1]] = value
  }
  const lines: string[] = []
  const write = (node: Record<string, unknown>, indent: string) => {
    for (const [key, value] of Object.entries(node)) {
      if (typeof value === "object" && value !== null) {
        lines.push(`${indent}${key} {`)
        write(value as Record<string, unknown>, indent + "  ")
        lines.push(`${indent}}`)
      } else {
        lines.push(`${indent}${key} = ${String(value)}`)
      }
    }
  }
  write(tree, "")
  return lines.join("\n")
}
