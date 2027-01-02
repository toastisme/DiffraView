import { ReactNode, createContext, useContext, useState } from 'react';
import { Status, DefaultAlgorithmContextType, AdvancedOption, ParamDefinition } from '@/types'
import { usePipelineContext } from '@/contexts/pipeline/PipelineContext'
import { FieldValue, LATER_STEP_FIELDS, LaterStep, defaultParams } from '@/components/tof_laue/tofLaueLaterSteps'

// A TOF/Laue step after integration (cosym, lambda_norm, scale, export_scaled)
export interface ToFLaueLaterStepContextType extends DefaultAlgorithmContextType {
  step: LaterStep;
  // The tab's own fields (the shared ones are the Pipeline tab's)
  params: Record<string, FieldValue>;
  setParam: (key: string, value: FieldValue) => void;
  advancedOptions: AdvancedOption[];
  setAdvancedOptions: (value: AdvancedOption[]) => void;
  // Parameters the advanced option search offers; null until requested
  advancedDefinitions: ParamDefinition[] | null;
}

const contexts = {
  cosym: createContext<ToFLaueLaterStepContextType | undefined>(undefined),
  lambda_norm: createContext<ToFLaueLaterStepContextType | undefined>(undefined),
  scale: createContext<ToFLaueLaterStepContextType | undefined>(undefined),
  export_scaled: createContext<ToFLaueLaterStepContextType | undefined>(undefined),
} satisfies Record<LaterStep, unknown>;

function ToFLaueLaterStepProvider({ step, children }: { step: LaterStep; children: ReactNode }) {
  const { setProcessingInputs, setTOFExport } = usePipelineContext();
  const [enabled, setEnabled] = useState<boolean>(false);
  const [log, setLog] = useState<string>('');
  const [status, setStatus] = useState<Status>(Status.Default);
  const [progress, setProgress] = useState<number>(0);
  const [params, setParams] = useState<Record<string, FieldValue>>(() => defaultParams(step));
  const [advancedOptions, setAdvancedOptions] = useState<AdvancedOption[]>([]);
  const [advancedDefinitions, setAdvancedDefinitions] = useState<ParamDefinition[] | null>(null);

  const setParam = (key: string, value: FieldValue) => setParams((prev) => ({ ...prev, [key]: value }));
  const updateStatus = (value: string) => setStatus(value as Status);

  const actionMap: Record<string, (value: unknown) => void> = {
    enabled: (value) => setEnabled(Boolean(value)),
    log: (value) => setLog(String(value)),
    status: (value) => updateStatus(String(value)),
    progress: (value) => setProgress(Number(value)),
    advancedOptions: (value) => setAdvancedOptions(value as AdvancedOption[]),
    advancedDefinitions: (value) => setAdvancedDefinitions(value as ParamDefinition[] | null),
  };

  const reset = () => {
    setEnabled(false);
    setLog("");
    setStatus(Status.Default);
    setProgress(0);
    setParams(defaultParams(step));
    setAdvancedOptions([]);
    setAdvancedDefinitions(null);
  };

  const updateParams = (newParams: Record<string, unknown>) => {
    for (const [key, value] of Object.entries(newParams)) {
      const field = LATER_STEP_FIELDS[step].find((f) => f.key === key);
      if (key in actionMap) actionMap[key](value);
      else if (field?.shared === "inputs") setProcessingInputs({ [key]: value });
      else if (field?.shared === "export") setTOFExport({ [key]: value });
      else if (field) setParam(key, value as FieldValue);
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
        params,
        setParam,
        advancedOptions,
        setAdvancedOptions,
        advancedDefinitions,
      }}
    >
      {children}
    </Context.Provider>
  );
}

export const ToFLaueLaterStepProviders = ({ children }: { children: ReactNode }) => (
  <ToFLaueLaterStepProvider step="cosym">
    <ToFLaueLaterStepProvider step="lambda_norm">
      <ToFLaueLaterStepProvider step="scale">
        <ToFLaueLaterStepProvider step="export_scaled">{children}</ToFLaueLaterStepProvider>
      </ToFLaueLaterStepProvider>
    </ToFLaueLaterStepProvider>
  </ToFLaueLaterStepProvider>
);

export const useToFLaueLaterStepContext = (step: LaterStep) => {
  const context = useContext(contexts[step]);
  if (!context) {
    throw new Error(`useToFLaueLaterStepContext(${step}) must be used within ToFLaueLaterStepProviders`);
  }
  return context;
};
