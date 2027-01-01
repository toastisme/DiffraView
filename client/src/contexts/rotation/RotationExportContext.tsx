import React, { ReactNode, createContext, useState, useContext } from 'react';
import { Status, DefaultAlgorithmContextType, AdvancedOption, ParamDefinition } from '@/types'

// Scaled reflections without merging (dials.export)
export interface RotationUnmergedExportParams {
  format: string;
  intensity: string;
  minPartiality: string;
  minISigma: string;
}

export const UNMERGED_EXPORT_DEFAULTS: RotationUnmergedExportParams = {
  format: "mtz",
  intensity: "scale",
  minPartiality: "",
  minISigma: "",
};

// dials.merge basic parameters; an empty string is DIALS' default (None)
export interface RotationMergeParams {
  assessSpaceGroup: boolean;
  anomalous: boolean;
  truncate: boolean;
  frenchWilsonImplementation: string;
  frenchWilsonMinReflections: string;
  fallbackToFlatPrior: boolean;
  dMin: string;
  dMax: string;
  wavelengthTolerance: string;
  combinePartials: boolean;
  partialityThreshold: string;
  bestUnitCell: string;
  nResidues: string;
  useInternalVariance: boolean;
  nBins: string;
  mergingAnomalous: boolean;
  generateRFree: boolean;
  rFreeFraction: string;
  rFreeUseLatticeSymmetry: boolean;
  rFreeUseDatamanShells: boolean;
  rFreeNShells: string;
  rFreeExtend: string;
  rFreeRelativeToCompleteSet: boolean;
  rFreeReference: string;
}

export const MERGE_DEFAULTS: RotationMergeParams = {
  assessSpaceGroup: true,
  anomalous: true,
  truncate: true,
  frenchWilsonImplementation: "dials",
  frenchWilsonMinReflections: "200",
  fallbackToFlatPrior: true,
  dMin: "",
  dMax: "",
  wavelengthTolerance: "1e-4",
  combinePartials: true,
  partialityThreshold: "0.4",
  bestUnitCell: "",
  nResidues: "200",
  useInternalVariance: false,
  nBins: "20",
  mergingAnomalous: false,
  generateRFree: true,
  rFreeFraction: "0.05",
  rFreeUseLatticeSymmetry: true,
  rFreeUseDatamanShells: false,
  rFreeNShells: "20",
  rFreeExtend: "None",
  rFreeRelativeToCompleteSet: false,
  rFreeReference: "",
};

export interface RotationExportContextType extends DefaultAlgorithmContextType {
  // merged (dials.merge) or unmerged (dials.export)
  exportType: string;
  setExportType: (exportType: string) => void;
  unmergedParams: RotationUnmergedExportParams;
  setUnmergedParam: <K extends keyof RotationUnmergedExportParams>(key: K, value: string) => void;
  mergeParams: RotationMergeParams;
  setMergeParam: <K extends keyof RotationMergeParams>(key: K, value: RotationMergeParams[K]) => void;
  advancedOptions: AdvancedOption[];
  setAdvancedOptions: React.Dispatch<React.SetStateAction<AdvancedOption[]>>;
  // The program's parameters for the option search; null until requested
  advancedDefinitions: ParamDefinition[] | null;
}

const RotationExportContext = createContext<RotationExportContextType | undefined>(undefined);

export const RotationExportProvider = ({ children }: { children: ReactNode }) => {

  const [enabled, setEnabled] = useState<boolean>(false);
  const [log, setLog] = useState<string>('');
  const [status, setStatus] = useState<Status>(Status.Default);
  const [progress, setProgress] = useState<number>(0);
  const [exportType, setExportTypeState] = useState<string>("merged");
  const [unmergedParams, setUnmergedParams] = useState<RotationUnmergedExportParams>(UNMERGED_EXPORT_DEFAULTS);
  const [mergeParams, setMergeParams] = useState<RotationMergeParams>(MERGE_DEFAULTS);
  const [advancedOptions, setAdvancedOptions] = useState<AdvancedOption[]>([]);
  const [advancedDefinitions, setAdvancedDefinitions] = useState<ParamDefinition[] | null>(null);

  // Each program has its own options
  const setExportType = (value: string) => {
    setExportTypeState((previous) => {
      if (previous !== value) {
        setAdvancedOptions([]);
        setAdvancedDefinitions(null);
      }
      return value;
    });
  };

  const setUnmergedParam = <K extends keyof RotationUnmergedExportParams>(key: K, value: string) => {
    setUnmergedParams((prev) => ({ ...prev, [key]: value }));
  };

  const setMergeParam = <K extends keyof RotationMergeParams>(key: K, value: RotationMergeParams[K]) => {
    setMergeParams((prev) => ({ ...prev, [key]: value }));
  };

  const updateStatus = (status: string) => {
    setStatus(status as Status);
  };

  const actionMap: Record<string, (value: unknown) => void> = {
    enabled: (v) => setEnabled(v as boolean),
    log: (v) => setLog(v as string),
    status: (v) => updateStatus(v as string),
    progress: (v) => setProgress(v as number),
    advancedDefinitions: (v) => setAdvancedDefinitions(v as ParamDefinition[] | null),
    exportType: (v) => setExportTypeState(v as string),
    advancedOptions: (v) => setAdvancedOptions(v as AdvancedOption[]),
  };

  const reset = () => {
    setEnabled(false);
    setLog("");
    setStatus(Status.Default);
    setProgress(0);
    setExportTypeState("merged");
    setUnmergedParams(UNMERGED_EXPORT_DEFAULTS);
    setMergeParams(MERGE_DEFAULTS);
    setAdvancedOptions([]);
    setAdvancedDefinitions(null);
  };

  const updateParams = (newParams: Record<string, unknown>) => {
    Object.entries(newParams).forEach(([key, value]) => {
      if (key in actionMap) {
        actionMap[key](value);
      } else if (key in UNMERGED_EXPORT_DEFAULTS) {
        setUnmergedParam(key as keyof RotationUnmergedExportParams, String(value));
      } else if (key in MERGE_DEFAULTS) {
        setMergeParam(key as keyof RotationMergeParams, value as RotationMergeParams[keyof RotationMergeParams]);
      } else {
        console.warn("Tried to update", key, "but not found in RotationExportContext");
      }
    });
  };

  return (
    <RotationExportContext.Provider
      value={{
        status,
        enabled,
        progress,
        setStatus,
        setProgress,
        updateStatus,
        updateParams,
        updateEnabled: setEnabled,
        reset,
        log,
        setLog,
        exportType,
        setExportType,
        unmergedParams,
        setUnmergedParam,
        mergeParams,
        setMergeParam,
        advancedOptions,
        setAdvancedOptions,
        advancedDefinitions,
      }}
    >
      {children}
    </RotationExportContext.Provider>
  );
};

export const useRotationExportContext = () => {
  const context = useContext(RotationExportContext);
  if (!context) {
    throw new Error('useRotationExportContext must be used within a RotationExportProvider');
  }
  return context;
};
