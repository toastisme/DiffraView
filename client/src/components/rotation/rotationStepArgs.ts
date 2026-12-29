// The DIALS args each rotation step tab runs with, built from its context.
// Used to run the step and to set its pipeline node's params.
import { AdvancedOption } from "@/types"
import { withAdvancedOptions } from "@/utils"
import { RotationScaleParams, SCALE_DEFAULTS } from "@/contexts/rotation/RotationScaleContext"

export type StepArgs = Record<string, string | string[]>;

export function findSpotsArgs(s: {
  algorithm: string; iQR: string; nBins: string; blur: string; gain: string; sigmaStrong: string;
  sigmaBackground: string; globalThreshold: string; kernelSize: string; minLocal: string;
  advancedOptions: AdvancedOption[];
}): StepArgs {
  const args: Record<string, string> = { "threshold.algorithm": s.algorithm };
  if (s.algorithm === "radial_profile") {
    args["radial_profile.n_iqr"] = s.iQR || "6";
    args["radial_profile.n_bins"] = s.nBins || "100";
    if (s.blur !== "none") {
      args["radial_profile.blur"] = s.blur;
    }
  } else {
    args["gain"] = s.gain || "1.0";
    args["sigma_strong"] = s.sigmaStrong || "3.0";
    args["sigma_background"] = s.sigmaBackground || "6.0";
    args["global_threshold"] = s.globalThreshold || "0.0";
    args["kernel_size"] = s.kernelSize || "3,3";
    args["min_local"] = s.minLocal || "2";
  }
  return withAdvancedOptions(args, s.advancedOptions);
}

export const DEFAULT_UNIT_CELL = "None";

export function indexArgs(s: {
  initialUnitCell: string; initialSpacegroup: string; hKLTolerance: string; indexingMethod: string;
  outlierAlgorithm: string; jointIndexing: boolean; advancedOptions: AdvancedOption[];
}): StepArgs {
  const args: Record<string, string> = {
    "unit_cell": s.initialUnitCell || DEFAULT_UNIT_CELL,
    "space_group": s.initialSpacegroup || "None",
    "indexing.index_assignment.simple.hkl_tolerance": s.hKLTolerance,
    "indexing.method": s.indexingMethod,
    "refinement.reflections.outlier.algorithm": s.outlierAlgorithm,
    "joint_indexing": s.jointIndexing ? "True" : "False",
  };
  return withAdvancedOptions(args, s.advancedOptions);
}

export function refineArgs(s: {
  beamFix: string; crystalFix: string; detectorFix: string; goniometerFix: string;
  outlierAlgorithm: string; advancedOptions: AdvancedOption[];
}): StepArgs {
  const args: Record<string, string> = {
    "refinement.parameterisation.beam.fix": s.beamFix,
    "refinement.parameterisation.crystal.fix": s.crystalFix,
    "refinement.parameterisation.detector.fix": s.detectorFix,
    "refinement.parameterisation.goniometer.fix": s.goniometerFix,
    "refinement.reflections.outlier.algorithm": s.outlierAlgorithm,
  };
  return withAdvancedOptions(args, s.advancedOptions);
}

export function integrateArgs(s: {
  profileFitting: boolean; backgroundAlgorithm: string; dmin: string; advancedOptions: AdvancedOption[];
}): StepArgs {
  const args: Record<string, string> = {
    "integration.profile.fitting": s.profileFitting ? "True" : "False",
  };
  // dials.integrate fails if Auto (its default) is given explicitly
  if (s.backgroundAlgorithm !== "Auto") {
    args["integration.background.algorithm"] = s.backgroundAlgorithm;
  }
  if (s.dmin !== "") {
    args["prediction.d_min"] = s.dmin;
  }
  return withAdvancedOptions(args, s.advancedOptions);
}

// dials.scale Phil name of each param
export const SCALE_PHIL_NAMES: Record<keyof RotationScaleParams, string> = {
  model: "model",
  anomalous: "anomalous",
  overwriteExistingModels: "overwrite_existing_models",
  reflectionSelectionMethod: "reflection_selection.method",
  isigmaCutoff: "reflection_selection.random.multi_dataset.Isigma_cutoff",
  bestUnitCell: "reflection_selection.best_unit_cell",
  stillsMinIsigma: "weighting.error_model.basic.stills.min_Isigma",
  stillsMinMultiplicity: "weighting.error_model.basic.stills.min_multiplicity",
  resetErrorModel: "weighting.error_model.reset_error_model",
  errorModelGroup: "weighting.error_model.error_model_group",
  checkConsistentIndexing: "scaling_options.check_consistent_indexing",
  filteringMethod: "filtering.method",
  maxCycles: "filtering.deltacchalf.max_cycles",
  maxPercentRemoved: "filtering.deltacchalf.max_percent_removed",
  minCompleteness: "filtering.deltacchalf.min_completeness",
  deltaCCHalfMode: "filtering.deltacchalf.mode",
  groupSize: "filtering.deltacchalf.group_size",
  stdCutoff: "filtering.deltacchalf.stdcutoff",
};

const SCALE_FILTERING_PARAMS: (keyof RotationScaleParams)[] = [
  "maxCycles", "maxPercentRemoved", "minCompleteness", "deltaCCHalfMode", "groupSize", "stdCutoff",
];

// Params sent: those changed from DIALS' defaults, filtering only if used
export function scaleSentParams(params: RotationScaleParams): (keyof RotationScaleParams)[] {
  const deltaCCHalf = params.filteringMethod === "deltacchalf";
  return (Object.keys(SCALE_PHIL_NAMES) as (keyof RotationScaleParams)[]).filter((key) =>
    params[key] !== SCALE_DEFAULTS[key]
    && params[key] !== ""
    && (deltaCCHalf || !SCALE_FILTERING_PARAMS.includes(key))
    && (key !== "groupSize" || params.deltaCCHalfMode === "image_group"));
}

export function scalePhilValue(params: RotationScaleParams, key: keyof RotationScaleParams): string {
  const value = params[key];
  if (typeof value === "boolean") {
    return value ? "True" : "False";
  }
  // Lists (unit cell, error model group) as DIALS writes them
  return value.trim().split(/[\s,]+/).join(",");
}

export function scaleArgs(params: RotationScaleParams, advancedOptions: AdvancedOption[]): StepArgs {
  const args: Record<string, string> = {};
  scaleSentParams(params).forEach((key) => {
    args[SCALE_PHIL_NAMES[key]] = scalePhilValue(params, key);
  });
  return withAdvancedOptions(args, advancedOptions);
}
