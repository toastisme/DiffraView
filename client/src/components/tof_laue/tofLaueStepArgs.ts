// The DIALS args each TOF/Laue step tab runs with, built from its context.
// Used to run the step and to set its pipeline node's params.

export type StepArgs = Record<string, string>;

// "key=value key=value", which override the tab's own args
function withAdvanced(args: StepArgs, advancedOptions: string): StepArgs {
  advancedOptions.split(" ").forEach((pair) => {
    const [key, value] = pair.split("=");
    if (key && value !== undefined) {
      args[key] = value;
    }
  });
  return args;
}

export function findSpotsArgs(s: {
  algorithm: string; iQR: string; nBins: string; blur: string; gain: string; sigmaStrong: string;
  sigmaBackground: string; globalThreshold: string; kernelSize: string; minLocal: string;
  advancedOptions: string;
}): StepArgs {
  const args: StepArgs = {};
  if (s.algorithm === "radial_profile") {
    args["threshold.algorithm"] = "radial_profile";
    args["radial_profile.n_iqr"] = s.iQR || "6";
    args["radial_profile.n_bins"] = s.nBins || "100";
    if (s.blur !== "none") {
      args["radial_profile.blur"] = s.blur;
    }
  } else {
    args["threshold.algorithm"] = s.algorithm;
    args["gain"] = s.gain || "1.0";
    args["sigma_strong"] = s.sigmaStrong || "3.0";
    args["sigma_background"] = s.sigmaBackground || "6.0";
    args["global_threshold"] = s.globalThreshold || "0.0";
    args["kernel_size"] = s.kernelSize || "3,3";
    args["min_local"] = s.minLocal || "2";
  }
  return withAdvanced(args, s.advancedOptions);
}

export function indexArgs(s: {
  initialUnitCell: string; initialSpacegroup: string; hKLTolerance: string; indexingMethod: string;
  outlierAlgorithm: string; jointIndexing: boolean; advancedOptions: string;
}, optimizePanelsSeparately: boolean): StepArgs {
  return withAdvanced({
    "unit_cell": s.initialUnitCell || "None",
    "space_group": s.initialSpacegroup || "None",
    "indexing.index_assignment.simple.hkl_tolerance": s.hKLTolerance,
    "indexing.method": s.indexingMethod,
    "refinement.reflections.outlier.algorithm": s.outlierAlgorithm,
    "detector.hierarchy_level": optimizePanelsSeparately ? "1" : "0",
    "joint_indexing": s.jointIndexing ? "True" : "False",
  }, s.advancedOptions);
}

export function refineArgs(s: {
  beamFix: string; crystalFix: string; detectorFix: string; goniometerFix: string;
  outlierAlgorithm: string; optimizePanelsSeparately: boolean; advancedOptions: string;
}): StepArgs {
  return withAdvanced({
    "refinement.parameterisation.beam.fix": s.beamFix,
    "refinement.parameterisation.crystal.fix": s.crystalFix,
    "refinement.parameterisation.detector.fix": s.detectorFix,
    "refinement.parameterisation.goniometer.fix": s.goniometerFix,
    "refinement.reflections.outlier.algorithm": s.outlierAlgorithm,
    "detector.hierarchy_level": s.optimizePanelsSeparately ? "1" : "0",
  }, s.advancedOptions);
}

export interface ToFLaueCorrectionsState {
  applyLorentz: boolean; applyIncidentSpectrum: boolean; applySphericalAbsorption: boolean;
  vanadiumRun: string; emptyRun: string;
  vanadiumRadius: string; vanadiumDensity: string; vanadiumScatteringXSection: string; vanadiumAbsorptionXSection: string;
  sampleRadius: string; sampleDensity: string; sampleScatteringXSection: string; sampleAbsorptionXSection: string;
}

export function integrateArgs(s: ToFLaueCorrectionsState & {
  integrateMethod: string; integrateType: string; maskModel: string; ellipseMaskScale: string;
  backgroundModel: string; dmin: string; currentMinWavelength: number; currentMaxWavelength: number;
  advancedOptions: string;
}): StepArgs {
  const args: StepArgs = {
    "corrections.lorentz": s.applyLorentz ? "True" : "False",
    "method": s.integrateMethod,
    "integration_type": s.integrateType,
    "mask": s.maskModel,
    "wavelength_range": `${s.currentMinWavelength},${s.currentMaxWavelength}`,
  };
  if (s.maskModel === "ellipse") {
    args["ellipse_mask.scale"] = s.ellipseMaskScale;
  }
  args["background_model"] = s.backgroundModel;
  if (s.integrateType === "calculated") {
    args["calculated.dmin"] = s.dmin;
  }
  if (s.applyIncidentSpectrum) {
    args["corrections.incident_run"] = s.vanadiumRun;
    args["corrections.empty_run"] = s.emptyRun;
    if (s.applySphericalAbsorption) {
      args["corrections.absorption.incident_spectrum.sample_radius"] = s.vanadiumRadius;
      args["corrections.absorption.incident_spectrum.sample_number_density"] = s.vanadiumDensity;
      args["corrections.absorption.incident_spectrum.scattering_x_section"] = s.vanadiumScatteringXSection;
      args["corrections.absorption.incident_spectrum.absorption_x_section"] = s.vanadiumAbsorptionXSection;
      args["corrections.absorption.target_spectrum.sample_radius"] = s.sampleRadius;
      args["corrections.absorption.target_spectrum.sample_number_density"] = s.sampleDensity;
      args["corrections.absorption.target_spectrum.scattering_x_section"] = s.sampleScatteringXSection;
      args["corrections.absorption.target_spectrum.absorption_x_section"] = s.sampleAbsorptionXSection;
    }
  }
  return withAdvanced(args, s.advancedOptions);
}
