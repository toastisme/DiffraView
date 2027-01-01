import React, { ReactNode, createContext, useState, useContext } from 'react';
import { Status, DefaultAlgorithmContextType, AdvancedOption, ParamDefinition, SymmetryCandidate } from '@/types'

// dials.symmetry basic parameters; an empty string is DIALS' default
export interface RotationSymmetryParams {
  normalisation: string;
  dMin: string;
  minCCHalf: string;
  partialityThreshold: string;
  minIMeanOverSigmaMean: string;
}

export const SYMMETRY_DEFAULTS: RotationSymmetryParams = {
  normalisation: "ml_aniso",
  dMin: "",
  minCCHalf: "",
  partialityThreshold: "",
  minIMeanOverSigmaMean: "",
};

export interface RotationSymmetryContextType extends DefaultAlgorithmContextType {
  params: RotationSymmetryParams;
  setParam: <K extends keyof RotationSymmetryParams>(key: K, value: string) => void;
  advancedOptions: AdvancedOption[];
  setAdvancedOptions: React.Dispatch<React.SetStateAction<AdvancedOption[]>>;
  advancedDefinitions: ParamDefinition[] | null;
  // dials.symmetry's subgroups, one of which apply_symmetry reindexes to
  symmetryCandidates: SymmetryCandidate[];
  symmetryResultsOpen: boolean;
  setSymmetryResultsOpen: React.Dispatch<React.SetStateAction<boolean>>;
}

const RotationSymmetryContext = createContext<RotationSymmetryContextType | undefined>(undefined);

export const RotationSymmetryProvider = ({ children }: { children: ReactNode }) => {

  const [enabled, setEnabled] = useState<boolean>(false);
  const [log, setLog] = useState<string>('');
  const [status, setStatus] = useState<Status>(Status.Default);
  const [progress, setProgress] = useState<number>(0);
  const [params, setParams] = useState<RotationSymmetryParams>(SYMMETRY_DEFAULTS);
  const [advancedOptions, setAdvancedOptions] = useState<AdvancedOption[]>([]);
  const [advancedDefinitions, setAdvancedDefinitions] = useState<ParamDefinition[] | null>(null);
  const [symmetryCandidates, setSymmetryCandidates] = useState<SymmetryCandidate[]>([]);
  const [symmetryResultsOpen, setSymmetryResultsOpen] = useState<boolean>(false);

  const setParam = <K extends keyof RotationSymmetryParams>(key: K, value: string) => {
    setParams((prev) => ({ ...prev, [key]: value }));
  };

  const updateStatus = (status: string) => {
    setStatus(status as Status);
  };

  const actionMap: Record<string, (value: unknown) => void> = {
    enabled: (v) => setEnabled(v as boolean),
    log: (v) => setLog(v as string),
    status: (v) => updateStatus(v as string),
    progress: (v) => setProgress(v as number),
    advancedOptions: (v) => setAdvancedOptions(v as AdvancedOption[]),
    advancedDefinitions: (v) => setAdvancedDefinitions(v as ParamDefinition[] | null),
    symmetryCandidates: (v) => setSymmetryCandidates(v as SymmetryCandidate[]),
    symmetryResultsOpen: (v) => setSymmetryResultsOpen(v as boolean),
  };

  const reset = () => {
    setEnabled(false);
    setLog("");
    setStatus(Status.Default);
    setProgress(0);
    setParams(SYMMETRY_DEFAULTS);
    setAdvancedOptions([]);
    setAdvancedDefinitions(null);
    setSymmetryCandidates([]);
    setSymmetryResultsOpen(false);
  };

  const updateParams = (newParams: Record<string, unknown>) => {
    Object.entries(newParams).forEach(([key, value]) => {
      if (key in actionMap) {
        actionMap[key](value);
      } else if (key in SYMMETRY_DEFAULTS) {
        setParam(key as keyof RotationSymmetryParams, String(value));
      } else {
        console.warn("Tried to update", key, "but not found in RotationSymmetryContext");
      }
    });
  };

  return (
    <RotationSymmetryContext.Provider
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
        params,
        setParam,
        advancedOptions,
        setAdvancedOptions,
        advancedDefinitions,
        symmetryCandidates,
        symmetryResultsOpen,
        setSymmetryResultsOpen,
      }}
    >
      {children}
    </RotationSymmetryContext.Provider>
  );
};

export const useRotationSymmetryContext = () => {
  const context = useContext(RotationSymmetryContext);
  if (!context) {
    throw new Error('useRotationSymmetryContext must be used within a RotationSymmetryProvider');
  }
  return context;
};
