import React, { useRef, useState, createContext, useEffect, useContext } from 'react';
import { useImportContext } from './ImportContext';
import { useExperimentViewerContext } from './ExperimentViewerContext';
import { useRLVContext } from './RLVContext';
import { useExperimentPlannerContext } from './ExperimentPlannerContext';
import { useIntegrationProfilerContext } from './IntegrationProfilerContext';
import { usePluginContext } from './PluginContext';
import { usePipelineContext } from './pipeline/PipelineContext';
import { useUtilsContext } from './UtilsContext';
import { ModeName, modeName } from '@/lib/modes';
import { useToFLaueModeState } from './tof_laue/ToFLaueMode';
import { useRotationModeState } from './rotation/RotationMode';
import { Reflection } from '@/types';
import { serverWSAddr } from '@/lib/server';
import {
  Capabilities,
  DEFAULT_CAPABILITIES,
  REPLACED_CLOSE_CODE,
  ServerEvent,
  StateTarget,
  StepName,
  ViewerName,
  serverMessage,
} from '@/lib/protocol';

export type AlgorithmView = "pipeline" | "details";

interface RootContextType {
	serverWS: React.MutableRefObject<WebSocket | null>;
	currentFileKey: string;
	setCurrentFileKey : React.Dispatch<React.SetStateAction<string>>;
	openFileKeys: string[];
	// The open dataset's steps with results (shown green in the tabs and graph)
	completedSteps: string[];
	numExperiments: number;
	experimentNames: Record<string, string>;
	selectedReflectionID : string;
	setSelectedReflectionID : React.Dispatch<React.SetStateAction<string>>;
	reflectionTableEnabled : boolean;
	reflections : Reflection[];
	setReflections : React.Dispatch<React.SetStateAction<Reflection[]>>;
	calculatedIntegratedReflections : Reflection[];
	setCalculatedIntegratedReflections : React.Dispatch<React.SetStateAction<Reflection[]>>;
	selectedExptID : string,
	setSelectedExptID : React.Dispatch<React.SetStateAction<string>>;
    showCalculatedIntegratedReflections: boolean;
    setShowCalculatedIntegratedReflections: React.Dispatch<React.SetStateAction<boolean>>,
	setActiveStateTab: React.Dispatch<React.SetStateAction<ViewerName>>;
  activeStateTab: ViewerName
  // Viewers opened from the Utils menu (OPTIONAL_VIEWERS), shown as closable tabs
  openViewers: ViewerName[]
  openViewer: (id: ViewerName) => void
  closeViewer: (id: ViewerName) => void
  // What the loaded dataset supports (backends, steps, viewers, features)
  capabilities: Capabilities
  // Payload of a workflow.run message, run by the step's backend
  stepPayload: (step: StepName, payload?: Record<string, unknown>) => Record<string, unknown>
  // Backend of each step: its pipeline node's, or what a reopened folder recorded (the import's by default)
  backendFor: (step: StepName) => string
  stepBackends: Partial<Record<StepName, string>>
  setStepBackend: (step: StepName, backend: string) => void
  // Args of steps run by a backend with its own form (e.g. XDS), by step
  backendArgs: Partial<Record<StepName, Record<string, string>>>
  setBackendArg: (step: StepName, key: string, value: string) => void
	setActiveAlgorithmTab: React.Dispatch<React.SetStateAction<string>>;
  activeAlgorithmTab: string
  // The algorithm panel shows the pipeline's tabs or each step's (AlgorithmViewToggle)
  algorithmView: AlgorithmView
  setAlgorithmView: (view: AlgorithmView) => void
  // Pipeline Setup's processing folder (one for imports and runs)
  processingDir: string,
	setProcessingDir: (dir: string) => void;
  setUserMessage: (msg: string) => void;
}

// Viewer whose sidebar the S key toggles for each state tab
const SIDEBAR_VIEWERS: Partial<Record<ViewerName, string>> = {
  experiment_viewer: "experiment_viewer",
  rlv: "rlv",
  experiment_planner: "experiment_planner",
  integration_profiler: "shoebox_viewer",
};

// What Pipeline Setup and the graph list, asked for on connecting
const PIPELINE_LISTS = [
  "pipeline.node_types", "pipeline.list_scripts", "pipeline.list_hosts", "pipeline.list_runs",
] as const;

const RootContext = createContext<RootContextType | undefined>(undefined);

interface RootProviderProps{
	children: React.ReactNode;
	setAppLoading : React.Dispatch<React.SetStateAction<boolean>>;
	setUserMessage : (msg: string) => void;
}

export const RootProvider: React.FC<RootProviderProps> = ({ children, setAppLoading, setUserMessage }) => {

  const emptyReflectionTable: Reflection[] = [
    {
      id: "0",
      panel: "-",
      panelName: "-",
      millerIdx: "-",
      XYZObs: "-",
      XYZCal: "-",
      wavelength: "-",
      wavelengthCal:  "-",
      tof: "-",
      tofCal: "-",
      peakIntensity: "-",
      summedIntensity: "-",
      profileIntensity: "-",
      partiality: "-",
      exported: "-",
      exptID: "0"
    }
  ]

  const serverWS = useRef<WebSocket | null>(null);
  const [currentFileKey, setCurrentFileKey] = useState<string>("");
  const [openFileKeys, setOpenFileKeys] = useState<string[]>([]);
  const [completedSteps, setCompletedSteps] = useState<string[]>([]);
  const [numExperiments, setNumExperiments] = useState<number>(0);
  const [experimentNames, setExperimentNames] = useState<Record<string, string>>({});
  const [reflections, setReflections] = useState<Reflection[]>(emptyReflectionTable)
  const [calculatedIntegratedReflections, setCalculatedIntegratedReflections] = useState<Reflection[]>(emptyReflectionTable)
  const [selectedReflectionID, setSelectedReflectionID] = useState<string>("");
  const [selectedExptID, setSelectedExptID] = useState<string>("0");
  // Sent by the server but not used here
  const [, setSelectedReflectionTableExptID] = useState<string>("0");
  const [reflectionTableEnabled, setReflectionTableEnabled] = useState<boolean>(false);
  const [showCalculatedIntegratedReflections, setShowCalculatedIntegratedReflections] = useState<boolean>(false);
  const [activeStateTab, setActiveStateTab] = useState<ViewerName>("experiment_viewer");
  const [openViewers, setOpenViewers] = useState<ViewerName[]>([]);
  const openViewer = (id: ViewerName) => {
    setOpenViewers((open) => (open.includes(id) ? open : [...open, id]));
    setActiveStateTab(id);
  };
  const closeViewer = (id: ViewerName) => setOpenViewers((open) => open.filter((v) => v !== id));
  const [capabilities, setCapabilities] = useState<Capabilities>(DEFAULT_CAPABILITIES);
  const [activeAlgorithmTab, setActiveAlgorithmTab] = useState<string>("import");
  const [algorithmView, setAlgorithmView] = useState<AlgorithmView>("pipeline");
  const { workDir: processingDir, setWorkDir: setProcessingDir, processingInputsPayload } = usePipelineContext();
  const [stepBackends, setStepBackends] = useState<Partial<Record<StepName, string>>>({});
  const [backendArgs, setBackendArgs] = useState<Partial<Record<StepName, Record<string, string>>>>({});

  const activeStateTabRef = useRef<ViewerName | null>(null);

  useEffect(() => {
    activeStateTabRef.current = activeStateTab;
  }, [activeStateTab]);

  const {
	reset: importReset, 
	softwareBackend,
	updateParams: updateImportParams} = useImportContext();

  function backendFor(step: StepName) {
    return stepBackends[step] ?? softwareBackend;
  }

  function setStepBackend(step: StepName, backend: string) {
    setStepBackends((prev) => ({ ...prev, [step]: backend }));
  }

  function setBackendArg(step: StepName, key: string, value: string) {
    setBackendArgs((prev) => ({ ...prev, [step]: { ...(prev[step] ?? {}), [key]: value } }));
  }

  // Mantid steps, scale and symmetry read Pipeline Setup's inputs, as their pipeline nodes do
  function stepPayload(step: StepName, payload: Record<string, unknown> = {}) {
    const backend = backendFor(step);
    const shared = backend === "MANTID" || step === "scale" || step === "symmetry";
    const inputs = shared ? { processingInputs: processingInputsPayload() } : {};
    return { "step": step, "backend": backend, ...inputs, ...payload };
  }
	
  const {
	reset: experimentViewerReset, 
	updateParams: updateExperimentViewerParams,
	setHidden: setExperimentViewerHidden
	} = useExperimentViewerContext();

  const {
	reset: rLVReset, 
	setHidden: setRLVHidden,
	updateParams: updateRLVParams} = useRLVContext();

  const {
	reset: experimentPlannerReset, 
	setHidden: setExperimentPlannerHidden,
	orientations: experimentPlannerOrientations,
	predReflections: experimentPlannerPredReflections,
	updateParams: updateExperimentPlannerParams} = useExperimentPlannerContext();

  const {
	reset: integrationProfilerReset,
	setHidden: setIntegrationProfilerHidden,
	updateParams: updateIntegrationProfilerParams} = useIntegrationProfilerContext();

  const { updateParams: updatePluginParams } = usePluginContext();
  const { updateParams: updatePipelineParams, dataType } = usePipelineContext();
  const dataTypeRef = useRef(dataType);
  dataTypeRef.current = dataType;

  const { updateParams: updateUtilsParams, reset: utilsReset } = useUtilsContext();

  // Each mode's algorithm tab contexts
  const modeStates: Record<ModeName, ReturnType<typeof useToFLaueModeState>> = {
    tof_laue: useToFLaueModeState(),
    rotation: useRotationModeState(),
  };

  // Read by the server message handler, which is set up once on connecting
  const experimentTypeRef = useRef<string | null>(null);

  useEffect(() => {
    setAppLoading(true)
    connectToServer();
	reset();
	setDefaultStateTabsVisibility();
  setDefaultAlgorithmTabsVisibility();
  }, [])

  function reset(){

	setNumExperiments(0);
	setCurrentFileKey("");
	setCompletedSteps([]);
	setExperimentNames({});
	setReflectionTableEnabled(false);
  setReflections([]);
  setCalculatedIntegratedReflections([]);
  setShowCalculatedIntegratedReflections(false);

	importReset();
	experimentViewerReset();
	rLVReset();
	experimentPlannerReset();
	integrationProfilerReset();
	utilsReset();
	Object.values(modeStates).forEach(({ reset }) => reset());

	experimentTypeRef.current = null;
	setCapabilities(DEFAULT_CAPABILITIES);
	setStepBackends({});
	setBackendArgs({});
	setDefaultStateTabsVisibility();
  setDefaultAlgorithmTabsVisibility();
  }

  function resetCalculatedReflections(){
    setCalculatedIntegratedReflections([]);
    setShowCalculatedIntegratedReflections(false);
  }

  function updateCalculatedReflectionTable(msg: any): void {
    msg = msg ?? {};
    const panelKeys = Object.keys(msg);
    const reflections: Reflection[] = [];

    for (var i = 0; i < panelKeys.length; i++) {
      const panelReflections = msg[panelKeys[i]];
      for (var j = 0; j < panelReflections.length; j++) {
        const refl = panelReflections[j];
        console.log("refl", refl);
        reflections.push({
          id: refl["id"],
          peakIntensity: "peakIntensity" in refl ? refl["peakIntensity"].toFixed(0) : "-",
          panel: panelKeys[i],
          panelName: refl["panelName"],
          millerIdx: "millerIdx" in refl && refl["indexed"] ? "(" + refl["millerIdx"][0] + ", " + refl["millerIdx"][1] + ", " + refl["millerIdx"][2] + ")" : "-",
          XYZObs: "-",
          XYZCal: "xyzCal" in refl && refl["indexed"] ? "(" + refl["xyzCal"][1].toFixed(0) + ", " + refl["xyzCal"][0].toFixed(0) + ")" : "-",
          wavelength: "-", 
          wavelengthCal: "wavelengthCal" in refl ? refl["wavelengthCal"].toFixed(3) : "-",
          tof: "-",
          tofCal: "tofCal" in refl ? (refl["tofCal"]).toFixed(0) : "-",
          summedIntensity: "summedIntensity" in refl ? (refl["summedIntensity"]).toFixed(3) : "-",
          profileIntensity: "profileIntensity" in refl ? (refl["profileIntensity"]).toFixed(3) : "-",
          partiality: "partiality" in refl ? (refl["partiality"]).toFixed(3) : "-",
          exported: "exported" in refl ? refl["exported"] : "-",
          exptID: "exptID" in refl ? refl["exptID"] : "0",
        });
      }
    }

    setCalculatedIntegratedReflections(reflections);
  }

  const handleKeyDown = (event: any) => {

    const isInput = event.target.tagName === 'INPUT' || event.target.tagName === 'TEXTAREA' || event.target.isContentEditable;

    if (isInput) {
      return; 
    }

    const sidebarViewer = activeStateTabRef.current && SIDEBAR_VIEWERS[activeStateTabRef.current];
    if ((event.key === 's' || event.key === 'S') && sidebarViewer) {
      serverWS.current?.send(serverMessage("viewer.toggle_sidebar", {
        "viewer": sidebarViewer,
      }));
    }
  };

  useEffect(() => {
    window.addEventListener('keydown', handleKeyDown);

    return () => {
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, []);

  useEffect(() => {
    if (experimentPlannerOrientations.length !== 0) {
      serverWS.current?.send(serverMessage("planner.set_params", {
        "orientations": experimentPlannerOrientations,
        "num_reflections": experimentPlannerPredReflections,
      }));
    }
  }, [experimentPlannerOrientations])

  function updateReflectionTable(msg: any): void {
    msg = msg ?? {};
	setReflectionTableEnabled(Object.keys(msg).length > 0);
    const panelKeys = Object.keys(msg);
    const reflections: Reflection[] = [];

    for (var i = 0; i < panelKeys.length; i++) {
      const panelReflections = msg[panelKeys[i]];
      for (var j = 0; j < panelReflections.length; j++) {
        const refl = panelReflections[j];
        reflections.push({
          id: refl["id"],
          peakIntensity: "peakIntensity" in refl ? refl["peakIntensity"].toFixed(0) : "-",
          panel: panelKeys[i],
          panelName: refl["panelName"],
          millerIdx: "millerIdx" in refl && refl["indexed"] ? "(" + refl["millerIdx"][0] + ", " + refl["millerIdx"][1] + ", " + refl["millerIdx"][2] + ")" : "-",
          XYZObs: "xyzObs" in refl ? "(" + refl["xyzObs"][1].toFixed(0) + ", " + refl["xyzObs"][0].toFixed(0) + ")" : "-",
          XYZCal: "xyzCal" in refl && refl["indexed"] ? "(" + refl["xyzCal"][1].toFixed(0) + ", " + refl["xyzCal"][0].toFixed(0) + ")" : "-",
          wavelength: "wavelength" in refl ? refl["wavelength"].toFixed(3) : "-",
          wavelengthCal: "wavelengthCal" in refl ? refl["wavelengthCal"].toFixed(3) : "-",
          tof: "tof" in refl ? (refl["tof"]).toFixed(0) : "-",
          tofCal: "tofCal" in refl ? (refl["tofCal"]).toFixed(0) : "-",
          summedIntensity: "summedIntensity" in refl ? (refl["summedIntensity"]).toFixed(3) : "-",
          profileIntensity: "profileIntensity" in refl ? (refl["profileIntensity"]).toFixed(3) : "-",
          partiality: "partiality" in refl ? (refl["partiality"]).toFixed(3) : "-",
          exported: "exported" in refl ? refl["exported"] : "-",
          exptID: "exptID" in refl ? refl["exptID"] : "0",
        });
      }
    }

    setReflections(reflections);
  }

  function updateNumExperiments(val : number){
	setNumExperiments(val);
	updateExperimentPlannerParams({"numExperiments" : val});
  }


  const actionMap: Record<string, any> = {
	"openFileKeys" : setOpenFileKeys,
	"currentFileKey" : setCurrentFileKey,
	"completedSteps" : setCompletedSteps,
	"numExperiments" : updateNumExperiments,
	"experimentNames" : setExperimentNames,
	"reflectionTable" : updateReflectionTable,
	"calculatedReflectionTable": updateCalculatedReflectionTable,
	"resetCalculatedReflectionTable": resetCalculatedReflections,
	"selectedReflectionTableExptID" : setSelectedReflectionTableExptID,
	"selectedReflectionID" : setSelectedReflectionID,
  "processingDir" : setProcessingDir,
  "userMessage" : setUserMessage,
  "backendArgs" : setBackendArgs
  }

  const updateParams = (params: Record<string, any>) => {

	Object.entries(params).forEach(([key, value]) => {
		if (actionMap.hasOwnProperty(key)){
			actionMap[key](value);
		}
		else{
			console.warn("Tried to update", key, "but not found in RootContext");
		}
	});
  }

  function setDefaultStateTabsVisibility(){

    setRLVHidden(true);
    setExperimentPlannerHidden(true);
    setIntegrationProfilerHidden(true);
    setExperimentViewerHidden(false);
    setActiveStateTab("experiment_viewer");
  }

  function setDefaultAlgorithmTabsVisibility(){
    setActiveAlgorithmTab("import");

  }

  const serverConnected = useRef(false);

  function connectToServer(): void {

    console.log("connect to server called");

    if (serverWS.current) {
      serverWS.current.onopen = null;
      serverWS.current.onclose = null;
      serverWS.current.onerror = null;
      serverWS.current.onmessage = null;
      if (serverWS.current.readyState === WebSocket.OPEN ||
          serverWS.current.readyState === WebSocket.CONNECTING) {
        serverWS.current.close();
      }
    }

    serverConnected.current = false;
    serverWS.current = new WebSocket(serverWSAddr);

    serverWS.current.onopen = () => {
      console.log('Frontend opened connection to server');
      serverConnected.current = true;
      if (serverWS.current?.readyState === WebSocket.OPEN) {
        // restore: the server's open dataset, after a reload
        serverWS.current?.send(serverMessage("session.connect", {
          "id": "gui",
          "restore": true,
        }));
        for (const request of PIPELINE_LISTS) {
          const payload = request === "pipeline.node_types" ? { experimentType: dataTypeRef.current } : {};
          serverWS.current?.send(serverMessage(request, payload));
        }
      }
      setAppLoading(false);
    };

    serverWS.current.onerror = (event: any) => {
      console.log("Frontend connection error:", event);
    }

    serverWS.current.onclose = (event: CloseEvent) => {
      if (event.code === REPLACED_CLOSE_CODE) {
        throw new Error("DiffraView was opened in another window. Reload this page to use it here instead.")
      }
      if (serverConnected.current) {
        throw new Error("Server has crashed. Please restart the app.")
      }
    };

    serverWS.current.onmessage = (event: any) => {
      const msg: ServerEvent = JSON.parse(event.data);
      handleServerMessage(msg);
    };
  }

  const displayError = (msg: string) => {
      throw new Error(msg);
  }

  // Updaters for the "state.update" targets every mode has
  const stateUpdaters: Partial<Record<StateTarget, (params: Record<string, any>) => void>> = {
    root: updateParams,
    import: updateImportParams,
    experiment_viewer: updateExperimentViewerParams,
    rlv: updateRLVParams,
    experiment_planner: updateExperimentPlannerParams,
    integration_profiler: updateIntegrationProfilerParams,
    plugin: updatePluginParams,
    utils: updateUtilsParams,
    pipeline: updatePipelineParams,
  };

  // Algorithm tab targets (find_spots, ...) go to the loaded mode's contexts
  // (before import, those of the pipeline's data type)
  const stateUpdater = (target: StateTarget) => {
    if (target in stateUpdaters) {
      return stateUpdaters[target];
    }
    const mode = modeName(experimentTypeRef.current ?? dataTypeRef.current);
    return mode === null ? undefined : modeStates[mode].updaters[target];
  };

  const handleServerMessage = (msg: ServerEvent) => {

    switch (msg.type) {

      case "state.update":
        {
          const update = stateUpdater(msg.target);
          if (update !== undefined) {
            update(msg.params);
          } else {
            console.warn("No state for update target:", msg.target);
          }
        }
        break;

      case "session.capabilities": {
        const { type: _type, ...capabilities } = msg;
        experimentTypeRef.current = capabilities.experimentType;
        setCapabilities(capabilities);
        setStepBackends((prev) => ({ ...prev, ...capabilities.stepBackends }));
        break;
      }

      case "session.lost_connection":
        throw new Error("Server has crashed. Please restart the app.");

      case "session.error":
        displayError(msg.error);
        break;

      case "session.clear_experiment":
        reset();
        break;

      default:
        console.warn("Unhandled server message:", msg);
    }

  };

  return <RootContext.Provider value={{
	serverWS,
	currentFileKey,
	setCurrentFileKey,
	openFileKeys,
	completedSteps,
	numExperiments,
	experimentNames,
	selectedReflectionID,
	setSelectedReflectionID,
	reflectionTableEnabled,
	reflections,
	setReflections,
	calculatedIntegratedReflections,
	setCalculatedIntegratedReflections,
	selectedExptID,
	setSelectedExptID,
	showCalculatedIntegratedReflections,
	setShowCalculatedIntegratedReflections,
	setActiveStateTab,
  activeStateTab,
  openViewers,
  openViewer,
  closeViewer,
  capabilities,
  stepPayload,
  backendFor,
  stepBackends,
  setStepBackend,
  backendArgs,
  setBackendArg,
	setActiveAlgorithmTab,
  activeAlgorithmTab,
  algorithmView,
  setAlgorithmView,
  processingDir,
  setProcessingDir,
  setUserMessage
  }}>{children}</RootContext.Provider>;
};

export const useRootContext = () => {
  const context = useContext(RootContext);
  if (!context) {
    throw new Error('useRootContext must be used within a RootProvider');
  }
  return context;
};
