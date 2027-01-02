import React, { ReactNode, createContext, useState, useContext } from 'react';
import { BravaisLattice, Status, DefaultAlgorithmContextType, AdvancedOption, ParamDefinition } from '@/types'
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome"
import { faCheck, faTimes} from '@fortawesome/free-solid-svg-icons';
import { usePipelineContext } from '@/contexts/pipeline/PipelineContext';

export interface ToFLaueIndexContextType extends DefaultAlgorithmContextType {
  detectSymmetryEnabled: boolean;
  crystalIDs: number[];
  bravaisLattices: BravaisLattice[];
  detectSymmetryOpen: boolean;
  setDetectSymmetryOpen: React.Dispatch<React.SetStateAction<boolean>>
  selectedBravaisLatticeID: string;
  setSelectedBravaisLatticeID: React.Dispatch<React.SetStateAction<string>>;
  initialUnitCell: string,
  setInitialUnitCell: React.Dispatch<React.SetStateAction<string>>;
  hKLTolerance: string,
  setHKLTolerance:React.Dispatch<React.SetStateAction<string>>;
  initialSpacegroup: string,
  setInitialSpacegroup: React.Dispatch<React.SetStateAction<string>>;
  indexingMethod: string;
  setIndexingMethod: React.Dispatch<React.SetStateAction<string>>;
  outlierAlgorithm: string;
  setOutlierAlgorithm: React.Dispatch<React.SetStateAction<string>>;
  advancedOptions: AdvancedOption[];
  setAdvancedOptions: React.Dispatch<React.SetStateAction<AdvancedOption[]>>;
  // Parameters the advanced option search offers; null until requested
  advancedDefinitions: ParamDefinition[] | null;
  jointIndexing: boolean;
  setJointIndexing: React.Dispatch<React.SetStateAction<boolean>>;
}

const ToFLaueIndexContext = createContext<ToFLaueIndexContextType | undefined>(undefined);

export const ToFLaueIndexProvider = ({ children }: { children: ReactNode }) => {

  const initialBravaisLattices: BravaisLattice[] = [];
  const [bravaisLattices, setBravaisLattices] = useState<BravaisLattice[]>(initialBravaisLattices);
  const [enabled, setEnabled] = useState<boolean>(true);
  const [log, setLog] = useState<string>('');
  const [status, setStatus] = useState<Status>(Status.Default);
  const [progress, setProgress] = useState<number>(0);
  const [selectedBravaisLatticeID, setSelectedBravaisLatticeID] = useState<string>("");
  const [detectSymmetryOpen, setDetectSymmetryOpen] = useState<boolean>(false);
  const [detectSymmetryEnabled, setDetectSymmetryEnabled] = useState<boolean>(false);
  const [crystalIDs, setCrystalIDs] = useState<number[]>([]);
  // Pipeline Setup's (processingInputs, "" there for "None"); kept on reset
  const { processingInputs, setProcessingInputs } = usePipelineContext();
  const initialUnitCell = processingInputs.unitCell || "None";
  const initialSpacegroup = processingInputs.spaceGroup || "None";
  const sharedSetter = (key: "unitCell" | "spaceGroup", current: string) =>
	(value: React.SetStateAction<string>) => {
	  const next = typeof value === "function" ? value(current) : value;
	  setProcessingInputs({ [key]: next === "None" ? "" : next });
	};
  const setInitialUnitCell = sharedSetter("unitCell", initialUnitCell);
  const setInitialSpacegroup = sharedSetter("spaceGroup", initialSpacegroup);
  const [hKLTolerance, setHKLTolerance] = useState<string>("0.3");
  const [indexingMethod, setIndexingMethod] = useState<string>("fft3d");
  const [outlierAlgorithm, setOutlierAlgorithm] = useState<string>("auto");
  const [advancedOptions, setAdvancedOptions] = useState<AdvancedOption[]>([]);
  const [advancedDefinitions, setAdvancedDefinitions] = useState<ParamDefinition[] | null>(null);
  // Off, as TOF pipelines index each run on its own (pipeline/tof_steps.py)
  const [jointIndexing, setJointIndexing] = useState<boolean>(false);

  const updateStatus = (status: string) => {
	const s = status as Status;
	setStatus(s);
  };

  const updateBravaisLattices = (bravaisLattices: any) => {

	const lattices: BravaisLattice[] = [];
	for (var i = 0; i < bravaisLattices.length; i++) {
		const bl: any = bravaisLattices[i];

		const unitCell: string[] = bl["Unit Cell"].replace(/\(|\)/g, '').split(', ') as unknown as string[]

		lattices.push(
		{
			id: bl["Candidate"],
			metricFit: bl["Metric Fit"],
			RMSD: bl["RMSD"],
			cc: bl["Min/Max CC"],
			lattice: bl["Lattice"],
			a: unitCell[0],
			b: unitCell[1],
			c: unitCell[2],
			alpha: unitCell[3],
			beta: unitCell[4],
			gamma: unitCell[5],
			volume: bl["Volume"],
			recommended: bl["Recommended"] == "True" ? <FontAwesomeIcon icon={faCheck} /> : <FontAwesomeIcon icon={faTimes} />
		}
		)
	}
	setBravaisLattices(lattices)
  }

  type ActionFunc = (...args: any[]) => void;

  const actionMap: Record<string, ActionFunc> = {
	"enabled" : setEnabled,
	"log" : setLog,
	"status" : updateStatus,
	"crystalIDs" : setCrystalIDs,
	"bravaisLattices" : updateBravaisLattices,
	"detectSymmetryEnabled": setDetectSymmetryEnabled,
	"detectSymmetryOpen": setDetectSymmetryOpen,
	"initialUnitCell": setInitialUnitCell,
	"initialSpacegroup": setInitialSpacegroup,
	"hKLTolerance": setHKLTolerance,
	"indexingMethod": setIndexingMethod,
	"outlierAlgorithm": setOutlierAlgorithm,
	"advancedOptions": setAdvancedOptions,
	"advancedDefinitions": setAdvancedDefinitions,
	"progress": setProgress,
	"jointIndexing": setJointIndexing,
  }

  const reset = () => {
	setLog("");
	setStatus(Status.Default);
	setEnabled(false);
	setBravaisLattices(initialBravaisLattices);
	setSelectedBravaisLatticeID("");
	setDetectSymmetryOpen(false);
	setDetectSymmetryEnabled(false);
	setCrystalIDs([]);
	setHKLTolerance("0.3");
	setIndexingMethod("fft3d");
	setOutlierAlgorithm("auto");
	setAdvancedOptions([]);
	setAdvancedDefinitions(null);
	setProgress(0);
	setJointIndexing(false);
  }

  const updateParams = (params: Record<string, any>) => {

	Object.entries(params).forEach(([key, value]) => {
		if (actionMap.hasOwnProperty(key)){
			actionMap[key](value);
		}
		else{
			console.warn("Tried to update", key, "but not found in ToFLaueIndexContext");
		}
	});
  }

  const updateEnabled = (enabled: boolean) => {
	setEnabled(enabled);
  };

  return (
    <ToFLaueIndexContext.Provider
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
		detectSymmetryEnabled,
		crystalIDs,
		bravaisLattices,
		detectSymmetryOpen,
		setDetectSymmetryOpen,
		selectedBravaisLatticeID,
		setSelectedBravaisLatticeID,
		initialUnitCell,
		setInitialUnitCell,
		initialSpacegroup,
		setInitialSpacegroup,
		hKLTolerance,
		setHKLTolerance,
		indexingMethod,
		setIndexingMethod,
		outlierAlgorithm,
		setOutlierAlgorithm,
		advancedOptions,
		setAdvancedOptions,
		advancedDefinitions,
		jointIndexing,
		setJointIndexing,
      }}
    >
      {children}
    </ToFLaueIndexContext.Provider>
  );

};

export const useToFLaueIndexContext = () => {
  const context = useContext(ToFLaueIndexContext);
  if (!context) {
    throw new Error('useToFLaueIndexContext must be used within an ToFLaueIndexProvider');
  }
  return context;
};