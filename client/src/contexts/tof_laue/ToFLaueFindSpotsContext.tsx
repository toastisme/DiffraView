import React, { createContext, useContext, useEffect, useState, ReactNode } from 'react';
import { Status, DefaultAlgorithmContextType, AdvancedOption, ParamDefinition } from '@/types';

export interface ToFLaueFindSpotsContextType extends DefaultAlgorithmContextType {
  minTOF: number;
  setMinTOF: React.Dispatch<React.SetStateAction<number>>;
  maxTOF: number;
  setMaxTOF: React.Dispatch<React.SetStateAction<number>>;
  currentMinTOF: number;
  setCurrentMinTOF: React.Dispatch<React.SetStateAction<number>>;
  currentMaxTOF: number;
  setCurrentMaxTOF: React.Dispatch<React.SetStateAction<number>>;
  stepTOF: number;
  setStepTOF: React.Dispatch<React.SetStateAction<number>>;
  minWavelength: number;
  setMinWavelength: React.Dispatch<React.SetStateAction<number>>;
  maxWavelength: number;
  setMaxWavelength: React.Dispatch<React.SetStateAction<number>>;
  currentMinWavelength: number;
  setCurrentMinWavelength: React.Dispatch<React.SetStateAction<number>>;
  currentMaxWavelength: number;
  setCurrentMaxWavelength: React.Dispatch<React.SetStateAction<number>>;
  displayUnit: "tof" | "wavelength";
  setDisplayUnit: React.Dispatch<React.SetStateAction<"tof" | "wavelength">>;
  gain: string;
  setGain: React.Dispatch<React.SetStateAction<string>>;
  sigmaStrong: string;
  setSigmaStrong: React.Dispatch<React.SetStateAction<string>>;
  sigmaBackground: string;
  setSigmaBackground: React.Dispatch<React.SetStateAction<string>>;
  globalThreshold: string;
  setGlobalThreshold: React.Dispatch<React.SetStateAction<string>>;
  kernelSize: string;
  setKernelSize: React.Dispatch<React.SetStateAction<string>>;
  minLocal: string;
  setMinLocal: React.Dispatch<React.SetStateAction<string>>;
  iQR: string;
  setIQR: React.Dispatch<React.SetStateAction<string>>;
  blur: string;
  setBlur: React.Dispatch<React.SetStateAction<string>>;
  nBins: string;
  setNBins: React.Dispatch<React.SetStateAction<string>>;
  debug: boolean;
  setDebug: React.Dispatch<React.SetStateAction<boolean>>;
  debugImageIdx: number;
  setDebugImageIdx: React.Dispatch<React.SetStateAction<number>>;
  debugView: string;
  setDebugView: React.Dispatch<React.SetStateAction<string>>;
  numTOFBins: number;
  setNumTOFBins: React.Dispatch<React.SetStateAction<number>>;
  algorithm: string;
  setAlgorithm: React.Dispatch<React.SetStateAction<string>>;
  updateTOFRangeEnabled: boolean;
  setUpdateTOFRangeEnabled: React.Dispatch<React.SetStateAction<boolean>>;
  advancedOptions: AdvancedOption[];
  setAdvancedOptions: React.Dispatch<React.SetStateAction<AdvancedOption[]>>;
  // Parameters the advanced option search offers; null until requested
  advancedDefinitions: ParamDefinition[] | null;
  // Whether a mask stored in the experiment viewer is used
  useMask: boolean;
  setUseMask: React.Dispatch<React.SetStateAction<boolean>>;
}

const ToFLaueFindSpotsContext = createContext<ToFLaueFindSpotsContextType | undefined>(undefined);

export const ToFLaueFindSpotsProvider = ({ children }: { children: ReactNode }) => {

  const [log, setLog] = useState<string>("");
  const [status, setStatus] = useState<Status>(Status.Default);
  const [progress, setProgress] = useState<number>(0);
  const [enabled, setEnabled] = useState<boolean>(false);
  const [minTOF, setMinTOF] = useState<number>(0);
  const [maxTOF, setMaxTOF] = useState<number>(0);
  const [currentMinTOF, setCurrentMinTOF] = useState<number>(0);
  const [currentMaxTOF, setCurrentMaxTOF] = useState<number>(0);
  const [stepTOF, setStepTOF] = useState<number>(0);
  const [minWavelength, setMinWavelength] = useState<number>(0);
  const [maxWavelength, setMaxWavelength] = useState<number>(0);
  const [currentMinWavelength, setCurrentMinWavelength] = useState<number>(0);
  const [currentMaxWavelength, setCurrentMaxWavelength] = useState<number>(0);
  const [displayUnit, setDisplayUnit] = useState<"tof" | "wavelength">("tof");
  const [updateTOFRangeEnabled, setUpdateTOFRangeEnabled] = useState<boolean>(true);
  const [gain, setGain] = useState<string>("1.0");
  const [sigmaStrong, setSigmaStrong] = useState<string>("3.0");
  const [sigmaBackground, setSigmaBackground] = useState<string>("6.0");
  const [globalThreshold, setGlobalThreshold] = useState<string>("0.0");
  const [kernelSize, setKernelSize] = useState<string>("3,3");
  const [minLocal, setMinLocal] = useState<string>("2");
  const [iQR, setIQR] = useState<string>("6");
  const [blur, setBlur] = useState<string>("none");
  const [nBins, setNBins] = useState<string>("100");
  const [debug, setDebug] = useState<boolean>(false);
  const [debugImageIdx, setDebugImageIdx] = useState<number>(0);
  const [debugView, setDebugView] = useState<string>("image");
  const [numTOFBins, setNumTOFBins] = useState<number>(0);
  const [algorithm, setAlgorithm] = useState<string>("dispersion_extended");
  const [advancedOptions, setAdvancedOptions] = useState<AdvancedOption[]>([]);
  const [advancedDefinitions, setAdvancedDefinitions] = useState<ParamDefinition[] | null>(null);
  const [useMask, setUseMask] = useState<boolean>(true);

  const updateStatus = (status: string) => {
	const s = status as Status;
	setStatus(s);
  };

  const actionMap: Record<string, any> = {
	"enabled": setEnabled,
	"log" : setLog,
	"status" : updateStatus,
	"minTOF" : setMinTOF,
	"maxTOF" : setMaxTOF,
	"currentMinTOF" : setCurrentMinTOF,
	"currentMaxTOF" : setCurrentMaxTOF,
	"stepTOF" : setStepTOF,
	"minWavelength" : setMinWavelength,
	"maxWavelength" : setMaxWavelength,
	"currentMinWavelength" : setCurrentMinWavelength,
	"currentMaxWavelength" : setCurrentMaxWavelength,
	"gain" : setGain,
	"sigmaStrong": setSigmaStrong,
	"sigmaBackground" : setSigmaBackground,
	"globalThreshold" : setGlobalThreshold,
	"kernelSize": setKernelSize,
	"minLocal" : setMinLocal,
	"iQR" : setIQR,
	"blur" : setBlur,
	"nBins" : setNBins,
	"debug" : setDebug,
	"debugImageIdx": setDebugImageIdx,
	"debugView" : setDebugView,
	"numTOFBins" : setNumTOFBins,
	"algorithm" : setAlgorithm,
  "updateTOFRangeEnabled" : setUpdateTOFRangeEnabled,
  "progress" : setProgress,
  "advancedOptions" : setAdvancedOptions,
  "advancedDefinitions" : setAdvancedDefinitions,
  }

  useEffect(() => {
    setNumTOFBins(Math.floor((maxTOF - minTOF)/stepTOF));
	setCurrentMinTOF(minTOF);
	setCurrentMaxTOF(maxTOF);
  }, [minTOF, maxTOF, stepTOF]);

  useEffect(() => {
	setCurrentMinWavelength(minWavelength);
	setCurrentMaxWavelength(maxWavelength);
  }, [minWavelength, maxWavelength]);

  const reset = () => {
	setLog("");
	setStatus(Status.Default);
	setMinTOF(0);
	setMaxTOF(0);
	setCurrentMinTOF(0);
	setCurrentMaxTOF(0);
	setStepTOF(0);
	setMinWavelength(0);
	setMaxWavelength(0);
	setCurrentMinWavelength(0);
	setCurrentMaxWavelength(0);
	setDisplayUnit("tof");
	setGain("1.0");
	setSigmaStrong("3.0");
	setSigmaBackground("6.0");
	setGlobalThreshold("0.0");
	setKernelSize("3,3");
	setMinLocal("2");
	setIQR("6");
	setBlur("none");
	setNBins("100");
	setDebug(false);
	setDebugImageIdx(0);
	setDebugView("image");
	setNumTOFBins(0);
	setAlgorithm("dispersion_extended");
  setUpdateTOFRangeEnabled(true);
  setProgress(0);
  setAdvancedOptions([]);
  setAdvancedDefinitions(null);
  setUseMask(true);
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
			console.warn("Tried to update", key, "but not found in ToFLaueFindSpotsContext");
		}
	});
  }

  return (
    <ToFLaueFindSpotsContext.Provider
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
    minTOF,
    setMinTOF,
    maxTOF,
    setMaxTOF,
    currentMinTOF,
    setCurrentMinTOF,
    currentMaxTOF,
    setCurrentMaxTOF,
    stepTOF,
    setStepTOF,
    minWavelength,
    setMinWavelength,
    maxWavelength,
    setMaxWavelength,
    currentMinWavelength,
    setCurrentMinWavelength,
    currentMaxWavelength,
    setCurrentMaxWavelength,
    displayUnit,
    setDisplayUnit,
    gain,
    setGain,
    sigmaStrong,
    setSigmaStrong,
    sigmaBackground,
    setSigmaBackground,
    globalThreshold,
    setGlobalThreshold,
    kernelSize,
    setKernelSize,
    minLocal,
    setMinLocal,
    iQR,
    setIQR,
    blur,
    setBlur,
    nBins,
    setNBins,
    debug,
    setDebug,
    debugImageIdx,
    setDebugImageIdx,
    debugView,
    setDebugView,
    numTOFBins,
    setNumTOFBins,
    algorithm,
    setAlgorithm,
    updateTOFRangeEnabled,
    setUpdateTOFRangeEnabled,
    advancedOptions,
    setAdvancedOptions,
    advancedDefinitions,
    useMask,
    setUseMask,
      }}
    >
      {children}
    </ToFLaueFindSpotsContext.Provider>
  );
};

export const useToFLaueFindSpotsContext = () => {
  const context = useContext(ToFLaueFindSpotsContext);
  if (!context) {
    throw new Error("useToFLaueFindSpotsContext must be used within a ToFLaueFindSpotsProvider");
  }
  return context;
};
