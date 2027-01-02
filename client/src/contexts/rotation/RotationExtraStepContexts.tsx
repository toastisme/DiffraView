import { ReactNode, createContext, useContext, useState } from 'react';
import { Status, DefaultAlgorithmContextType, AdvancedOption, ParamDefinition } from '@/types'
import { ExtraStepName } from '@/lib/protocol'

// Blank Images' own switch (not a dials.detect_blanks parameter)
export const REMOVE_BLANKS = "remove_blanks";

// What a xia2 step found (RotationMode._extra_found)
export interface BeamCentre {
  experiment: number;
  panel?: number;
  x?: number;
  y?: number;
  xMm?: number;
  yMm?: number;
}

export interface ExtraStepResult {
  summary: string;
  gain?: number | null;
  blankImages?: number;
  removed?: number;
  before?: BeamCentre[];
  after?: BeamCentre[];
  hklOffset?: number[] | null;
  clusters?: { labels: string[]; clusters: { positions: number[] }[]; outliers: number[] } | null;
  dMin?: number | null;
  dMinEstimate?: number | null;
  spaceGroup?: string | null;
  cell?: number[] | null;
  cellSd?: number[] | null;
}

export interface RotationExtraStepContextType extends DefaultAlgorithmContextType {
  step: ExtraStepName;
  result: ExtraStepResult | null;
  removeBlanks: boolean;
  setRemoveBlanks: (value: boolean) => void;
  advancedOptions: AdvancedOption[];
  setAdvancedOptions: (value: AdvancedOption[]) => void;
  // Parameters the advanced option search offers; null until requested
  advancedDefinitions: ParamDefinition[] | null;
}

const contexts = {
  estimate_gain: createContext<RotationExtraStepContextType | undefined>(undefined),
  detect_blanks: createContext<RotationExtraStepContextType | undefined>(undefined),
  search_beam_position: createContext<RotationExtraStepContextType | undefined>(undefined),
  check_indexing_symmetry: createContext<RotationExtraStepContextType | undefined>(undefined),
  cluster: createContext<RotationExtraStepContextType | undefined>(undefined),
  estimate_resolution: createContext<RotationExtraStepContextType | undefined>(undefined),
  space_group: createContext<RotationExtraStepContextType | undefined>(undefined),
  two_theta_refine: createContext<RotationExtraStepContextType | undefined>(undefined),
} satisfies Record<ExtraStepName, unknown>;

const isTrue = (value: unknown) => ["true", "yes", "1", "on"].includes(String(value).trim().toLowerCase());

function RotationExtraStepProvider({ step, children }: { step: ExtraStepName; children: ReactNode }) {
  const [enabled, setEnabled] = useState<boolean>(false);
  const [log, setLog] = useState<string>('');
  const [status, setStatus] = useState<Status>(Status.Default);
  const [progress, setProgress] = useState<number>(0);
  const [result, setResult] = useState<ExtraStepResult | null>(null);
  const [removeBlanks, setRemoveBlanks] = useState<boolean>(false);
  const [advancedOptions, setAdvancedOptions] = useState<AdvancedOption[]>([]);
  const [advancedDefinitions, setAdvancedDefinitions] = useState<ParamDefinition[] | null>(null);

  const updateStatus = (value: string) => setStatus(value as Status);

  // A node's or a run's args: the tab's own switch, the rest as advanced options
  const setArgs = (args: Record<string, string | string[]>) => {
    setRemoveBlanks(isTrue(args[REMOVE_BLANKS]));
    setAdvancedOptions(Object.entries(args)
      .filter(([path]) => path !== REMOVE_BLANKS)
      .flatMap(([path, value]) => String(value).split("\n").map((v) => ({ path, value: v }))));
  };

  const actionMap: Record<string, (value: unknown) => void> = {
    enabled: (value) => setEnabled(Boolean(value)),
    log: (value) => setLog(String(value)),
    status: (value) => updateStatus(String(value)),
    progress: (value) => setProgress(Number(value)),
    result: (value) => setResult((value as ExtraStepResult | null) ?? null),
    args: (value) => setArgs((value ?? {}) as Record<string, string>),
    advancedOptions: (value) => setAdvancedOptions(value as AdvancedOption[]),
    advancedDefinitions: (value) => setAdvancedDefinitions(value as ParamDefinition[] | null),
  };

  const reset = () => {
    setEnabled(false);
    setLog("");
    setStatus(Status.Default);
    setProgress(0);
    setResult(null);
    setRemoveBlanks(false);
    setAdvancedOptions([]);
    setAdvancedDefinitions(null);
  };

  const updateParams = (newParams: Record<string, unknown>) => {
    for (const [key, value] of Object.entries(newParams)) {
      if (key in actionMap) actionMap[key](value);
      else console.warn("Tried to update", key, "but not found in the", step, "context");
    }
  };

  const Context = contexts[step];
  return (
    <Context.Provider
      value={{
        step,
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
        result,
        removeBlanks,
        setRemoveBlanks,
        advancedOptions,
        setAdvancedOptions,
        advancedDefinitions,
      }}
    >
      {children}
    </Context.Provider>
  );
}

export const RotationExtraStepProviders = ({ children }: { children: ReactNode }) => (
  <RotationExtraStepProvider step="estimate_gain">
    <RotationExtraStepProvider step="detect_blanks">
      <RotationExtraStepProvider step="search_beam_position">
        <RotationExtraStepProvider step="check_indexing_symmetry">
          <RotationExtraStepProvider step="cluster">
            <RotationExtraStepProvider step="estimate_resolution">
              <RotationExtraStepProvider step="space_group">
                <RotationExtraStepProvider step="two_theta_refine">{children}</RotationExtraStepProvider>
              </RotationExtraStepProvider>
            </RotationExtraStepProvider>
          </RotationExtraStepProvider>
        </RotationExtraStepProvider>
      </RotationExtraStepProvider>
    </RotationExtraStepProvider>
  </RotationExtraStepProvider>
);

export const useRotationExtraStepContext = (step: ExtraStepName) => {
  const context = useContext(contexts[step]);
  if (!context) {
    throw new Error(`useRotationExtraStepContext(${step}) must be used within RotationExtraStepProviders`);
  }
  return context;
};
