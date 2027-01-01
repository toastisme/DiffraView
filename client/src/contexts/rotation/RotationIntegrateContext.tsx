import React, { ReactNode, createContext, useState, useContext } from 'react';
import { Status, DefaultAlgorithmContextType, AdvancedOption, ParamDefinition } from '@/types'

export interface RotationIntegrateContextType extends DefaultAlgorithmContextType {
  // {step: space group} of the integrated files (integrate, apply_symmetry)
  exportSpaceGroups: Record<string, string>;
  // integration.profile.fitting; false is summation only
  profileFitting: boolean;
  setProfileFitting: React.Dispatch<React.SetStateAction<boolean>>;
  backgroundAlgorithm: string;
  setBackgroundAlgorithm: React.Dispatch<React.SetStateAction<string>>;
  dmin: string;
  setDmin: React.Dispatch<React.SetStateAction<string>>;
  advancedOptions: AdvancedOption[];
  setAdvancedOptions: React.Dispatch<React.SetStateAction<AdvancedOption[]>>;
  // Parameters the advanced option search offers; null until requested
  advancedDefinitions: ParamDefinition[] | null;
  // Whether a mask stored in the experiment viewer is used
  useMask: boolean;
  setUseMask: React.Dispatch<React.SetStateAction<boolean>>;
}

const RotationIntegrateContext = createContext<RotationIntegrateContextType | undefined>(undefined);

export const RotationIntegrateProvider = ({ children }: { children: ReactNode }) => {

  const [enabled, setEnabled] = useState<boolean>(false);
  const [log, setLog] = useState<string>('');
  const [status, setStatus] = useState<Status>(Status.Default);
  const [progress, setProgress] = useState<number>(0);
  const [exportSpaceGroups, setExportSpaceGroups] = useState<Record<string, string>>({});
  const [profileFitting, setProfileFitting] = useState<boolean>(true);
  const [backgroundAlgorithm, setBackgroundAlgorithm] = useState<string>("Auto");
  const [dmin, setDmin] = useState<string>("");
  const [advancedOptions, setAdvancedOptions] = useState<AdvancedOption[]>([]);
  const [advancedDefinitions, setAdvancedDefinitions] = useState<ParamDefinition[] | null>(null);
  const [useMask, setUseMask] = useState<boolean>(true);

  const updateStatus = (status: string) => {
	setStatus(status as Status);
  };

  const actionMap: Record<string, any> = {
	"enabled": setEnabled,
	"log": setLog,
	"status": updateStatus,
	"progress": setProgress,
	"exportSpaceGroups": setExportSpaceGroups,
	"profileFitting": setProfileFitting,
	"backgroundAlgorithm": setBackgroundAlgorithm,
	"dmin": setDmin,
	"advancedOptions": setAdvancedOptions,
	"advancedDefinitions": setAdvancedDefinitions,
  }

  const reset = () => {
	setEnabled(false);
	setLog("");
	setStatus(Status.Default);
	setProgress(0);
	setExportSpaceGroups({});
	setProfileFitting(true);
	setBackgroundAlgorithm("Auto");
	setDmin("");
	setAdvancedOptions([]);
	setAdvancedDefinitions(null);
	setUseMask(true);
  }

  const updateParams = (params: Record<string, any>) => {
	Object.entries(params).forEach(([key, value]) => {
		if (actionMap.hasOwnProperty(key)){
			actionMap[key](value);
		}
		else{
			console.warn("Tried to update", key, "but not found in RotationIntegrateContext");
		}
	});
  }

  return (
    <RotationIntegrateContext.Provider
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
		exportSpaceGroups,
		profileFitting,
		setProfileFitting,
		backgroundAlgorithm,
		setBackgroundAlgorithm,
		dmin,
		setDmin,
		advancedOptions,
		setAdvancedOptions,
		advancedDefinitions,
		useMask,
		setUseMask,
      }}
    >
      {children}
    </RotationIntegrateContext.Provider>
  );
};

export const useRotationIntegrateContext = () => {
  const context = useContext(RotationIntegrateContext);
  if (!context) {
    throw new Error('useRotationIntegrateContext must be used within a RotationIntegrateProvider');
  }
  return context;
};
