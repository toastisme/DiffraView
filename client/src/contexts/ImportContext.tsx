import React, { ReactNode, createContext, useState, useContext } from 'react';
import { SoftwareBackend, Status, DefaultAlgorithmContextType } from '../types'
import { ProcessedBy } from '@/lib/protocol'

export interface ImportContextType extends DefaultAlgorithmContextType {
	browseImagesEnabled : boolean;
	setBrowseImagesEnabled: React.Dispatch<React.SetStateAction<boolean>>;
	instrumentName: string;
	experimentDescription: string;
	reflectionsSummary: string;
	crystalSummary: string[];
	softwareBackend: SoftwareBackend;
	setSoftwareBackend: React.Dispatch<React.SetStateAction<SoftwareBackend>>;
	advancedOptions: string;
	setAdvancedOptions: React.Dispatch<React.SetStateAction<string>>;
	processedBy: ProcessedBy | null;
}

// The Advanced Options text ("key=value ...") as import args
export function importArgs(advancedOptions: string): Record<string, string> {
  const args: Record<string, string> = {}
  for (const pair of advancedOptions.split(" ")) {
    const [key, value] = pair.split("=")
    if (key !== "" && value !== undefined) args[key] = value
  }
  return args
}

const ImportContext = createContext<ImportContextType | undefined>(undefined);

export const ImportProvider = ({ children }: { children: ReactNode }) => {

  const [enabled, setEnabled] = useState<boolean>(true);
  const [log, setLog] = useState<string>('');
  const [status, setStatus] = useState<Status>(Status.Default);
  const [progress, setProgress] = useState<number>(0);
  const [softwareBackend, setSoftwareBackend] = useState<SoftwareBackend>(SoftwareBackend.DIALS);
  const [browseImagesEnabled, setBrowseImagesEnabled] = useState<boolean>(true);
  const [advancedOptions, setAdvancedOptions] = useState<string>("");
  const [instrumentName, setInstrumentName] = useState<string>("");
  const [experimentDescription, setExperimentDescription] = useState<string>("");
  const [reflectionsSummary, setReflectionsSummary] = useState<string>("");
  const [crystalSummary, setCrystalSummary] = useState<string[]>([]);
  const [processedBy, setProcessedBy] = useState<ProcessedBy | null>(null);

  const updateStatus = (status: string) => {
	const s = status as Status;
	setStatus(s);
	if (s === Status.Default){
		setBrowseImagesEnabled(true);
	}
  };

  const updateSoftwareBackend = (softwareBackend: string) => {
	const s = softwareBackend as SoftwareBackend
	setSoftwareBackend(s);
  }
  

  const actionMap: Record<string, any> = {
	"log" : setLog,
	"status" : updateStatus,
	"softwareBackend" : updateSoftwareBackend,
	"browseImagesEnabled": setBrowseImagesEnabled,
	"instrumentName" : setInstrumentName,
	"experimentDescription" : setExperimentDescription,
	"reflectionsSummary" : setReflectionsSummary,
	"crystalSummary" : setCrystalSummary,
	"progress" : setProgress,
	"advancedOptions" : setAdvancedOptions,
	"processedBy" : setProcessedBy,
  }

  const reset = () => {
	setLog("");
	setStatus(Status.Default);
	setBrowseImagesEnabled(true);
	setInstrumentName("");
	setExperimentDescription("");
	setReflectionsSummary("");
	setCrystalSummary([]);
	setProgress(0);
	setAdvancedOptions("");
	setProcessedBy(null);
  }

  const updateEnabled = (enabled: boolean) => {
	setEnabled(enabled);
  };

  const updateParams = (params: Record<string, any>) => {

	Object.entries(params).forEach(([key, value]) => {
		if (actionMap.hasOwnProperty(key)){
			actionMap[key](value);
		}
		else{
			console.warn("Tried to update", key, "but not found in ImportContext");
		}
	});
  }

  return (
    <ImportContext.Provider
      value={{
		status,
		enabled,
		progress,
		setStatus,
		setProgress,
        updateStatus,
		updateParams,
		updateEnabled,
		reset,
		log,
		setLog,
		browseImagesEnabled,
		setBrowseImagesEnabled,
		instrumentName,
		experimentDescription,
		reflectionsSummary,
		crystalSummary,
		softwareBackend,
		setSoftwareBackend,
		advancedOptions,
		setAdvancedOptions,
		processedBy,
      }}
    >
      {children}
    </ImportContext.Provider>
  );
};

export const useImportContext = () => {
  const context = useContext(ImportContext);
  if (!context) {
    throw new Error('useImportContext must be used within an ImportProvider');
  }
  return context;
};
