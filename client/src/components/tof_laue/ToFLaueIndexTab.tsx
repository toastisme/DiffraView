import { serverMessage } from "@/lib/protocol";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
} from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { Input } from "@/components/ui/input"
import { Button } from "@/components/ui/button"
import { MouseEvent, useRef, useEffect, useState } from "react"
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { ToFLaueDetectSymmetrySheet } from "@/components/tof_laue/ToFLaueDetectSymmetry"
import { ToFLaueIndexAlgorithmSelect } from "@/components/tof_laue/ToFLaueIndexAlgorithmSelect"
import { ToFLaueIndexInputParams } from "@/components/tof_laue/ToFLaueIndexInputParams"
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome"
import { faPlay, faStop, faFileText, faFloppyDisk, faFolderOpen, faShapes } from '@fortawesome/free-solid-svg-icons';
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { useToFLaueIndexContext } from "@/contexts/tof_laue/ToFLaueIndexContext"
import { useToFLaueRefineContext } from "@/contexts/tof_laue/ToFLaueRefineContext"
import { useToFLaueIntegrateContext } from "@/contexts/tof_laue/ToFLaueIntegrateContext"
import { useRootContext } from "@/contexts/RootContext"
import { BackendParams, useStepBackend } from "@/components/BackendParams"
import { Status } from "@/types"
import { advancedOptionsToPhil } from "@/utils"
import { PHIL_FILTERS, withSelectedPaths, withSelectedSavePath } from "@/lib/electron"
import { AlgorithmResetWarning } from "@/components/AlgorithmResetWarning"
import { ALGORITHM_SUCCESSORS } from "@/constants/algorithmSuccessors"

export function ToFLaueIndexTab() {

  const indexState = useToFLaueIndexContext();
  const {
    crystalIDs,
    detectSymmetryEnabled,
    status,
    setStatus,
    log,
    setLog,
    initialUnitCell,
    initialSpacegroup,
    hKLTolerance,
    indexingMethod,
    outlierAlgorithm,
    advancedOptions,
    setAdvancedOptions,
    jointIndexing,
    setIndexingMethod,
    setOutlierAlgorithm,
  } = indexState;

  const { optimizePanelsSeparately, log: refineLog, reset: resetRefine } = useToFLaueRefineContext();
  const { log: integrateLog, reset: resetIntegrate } = useToFLaueIntegrateContext();

  const {
    serverWS,
    stepPayload
  } = useRootContext();
  const { backend, ownForm, args: backendRunArgs } = useStepBackend("index");

  const [selectedCrystalID, setSelectedCrystalID] = useState<string>("0");
  const [pendingRun, setPendingRun] = useState(false);

  const index = (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    const successorLogs = [refineLog, integrateLog];
    const willReset = ALGORITHM_SUCCESSORS.index.filter((_, i) => !!successorLogs[i]);
    if (willReset.length > 0) {
      setPendingRun(true);
      return;
    }
    doIndex();
  };

  const doIndex = () => {
    setStatus(Status.Loading);
    setLog("");
    if (ownForm) {
      serverWS.current?.send(serverMessage("workflow.run", stepPayload("index", { "args": backendRunArgs })));
      return;
    }

    const args: Record<string, string> = {
      "unit_cell": initialUnitCell || "None",
      "space_group": initialSpacegroup || "None",
      "indexing.index_assignment.simple.hkl_tolerance": hKLTolerance,
      "indexing.method": indexingMethod,
      "refinement.reflections.outlier.algorithm": outlierAlgorithm,
      "detector.hierarchy_level": optimizePanelsSeparately ? "1" : "0",
      "joint_indexing": jointIndexing ? "True" : "False",
    };

    // Advanced options override any duplicate keys
    advancedOptions.split(" ").forEach((pair) => {
      const [key, value] = pair.split("=");
      if (key && value !== undefined) {
        args[key] = value;
      }
    });

    serverWS.current?.send(serverMessage("workflow.run", stepPayload("index", {
      "args": args
    })));
  };

  const cancelIndex = (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    serverWS.current?.send(serverMessage("session.cancel"));
  };

  const cardContentRef = useRef<HTMLDivElement | null>(null);

  const buildPhilContent = (): string => {
    return [
      "indexing {",
      `  method = ${indexingMethod}`,
      "  known_symmetry {",
      `    space_group = ${initialSpacegroup || "None"}`,
      `    unit_cell = ${initialUnitCell || "None"}`,
      "  }",
      "  index_assignment {",
      "    simple {",
      `      hkl_tolerance = ${hKLTolerance}`,
      "    }",
      "  }",
      "}",
      "refinement {",
      "  reflections {",
      "    outlier {",
      `      algorithm = ${outlierAlgorithm}`,
      "    }",
      "  }",
      "}",
    ].join("\n") + advancedOptionsToPhil(advancedOptions);
  };

  const savePhil = async (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    serverWS.current?.send(await withSelectedSavePath("workflow.save_params", {
      "step": "index",
      "content": buildPhilContent()
    }, { title: "Save index Phil file", defaultName: "index.phil", filters: PHIL_FILTERS }));
  };

  const loadPhil = async (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    serverWS.current?.send(await withSelectedPaths("workflow.load_params", {
      "step": "index"
    }, { title: "Select Phil file", filters: PHIL_FILTERS }));
  };


  useEffect(() => {
    const cardContentElement = cardContentRef.current;
    if (cardContentElement) {
      cardContentElement.scrollTop = cardContentElement.scrollHeight; }
  }, [log]);

  useEffect(() => {
    if (!(status === Status.Loading) && runningBravaisSettings) {
      setRunningBravaisSettings(false);
    }

  }, [status])

  const refineBravaisSettings = (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    setStatus(Status.Loading);
    setLog("");

    const args={
      "refinement.parameterisation.beam.fix":"all",
      "refinement.parameterisation.detector.fix":"all",
      "refinement.parameterisation.goniometer.fix":"all",
    }

    serverWS.current?.send(serverMessage("workflow.run", stepPayload("refine_bravais_settings", {
      "args": args
    })));
    setRunningBravaisSettings(true);
  }

  const refineBravaisSettingsWithID = (crystalID = "0") => {
    setSelectedCrystalID(crystalID);
    setStatus(Status.Loading);
    setLog("");

    const args = {
      "crystal_id" : crystalID,
      "refinement.parameterisation.beam.fix":"all",
      "refinement.parameterisation.detector.fix":"all",
      "refinement.parameterisation.goniometer.fix":"all",
    };
    serverWS.current?.send(serverMessage("workflow.run", stepPayload("refine_bravais_settings", {
      "args" : args
    })));
    setRunningBravaisSettings(true);
  }

  const [runningBravaisSettings, setRunningBravaisSettings] = useState<boolean>(false);

  return (
    <>
    <AlgorithmResetWarning
      open={pendingRun}
      algorithmsThatWillReset={ALGORITHM_SUCCESSORS.index.filter((_, i) => !![refineLog, integrateLog][i])}
      onConfirm={() => { resetRefine(); resetIntegrate(); setPendingRun(false); doIndex(); }}
      onCancel={() => setPendingRun(false)}
    />
    <Card className="h-full flex flex-col">
      <CardHeader>
        <div className="flex flex-wrap items-center gap-4">
          <div>
            {(status === Status.Loading && !runningBravaisSettings) ? (
              <Button onClick={cancelIndex}><FontAwesomeIcon icon={faStop} style={{ marginRight: '5px', marginTop: "0px" }} />Stop </Button>
            ) : (
              <Button onClick={index}><FontAwesomeIcon icon={faPlay} style={{ marginRight: '5px', marginTop: "0px" }} />Run </Button>
            )
            }
          </div>
          <div>
            <TooltipProvider>
              <Tooltip>
                <TooltipTrigger asChild>
                  {runningBravaisSettings ? (
                    <Button onClick={cancelIndex}><FontAwesomeIcon icon={faStop} style={{ marginRight: '5px', marginTop: "0px" }} />Stop </Button>
                  ) : crystalIDs.length > 1 ?
                   (
                    <Popover>
                      <PopoverTrigger asChild>
                        <Button disabled={!detectSymmetryEnabled}><FontAwesomeIcon icon={faShapes} style={{ marginRight: '5px', marginTop: "0px" }} /> Detect Bravais Lattice </Button>
                      </PopoverTrigger>
                      <PopoverContent className="w-80">
                        <div className="grid gap-4">
                          <div className="space-y-2">
                            <p className="text-sm text-muted-foreground">
                              Select which crystal to apply symmetry to.
                            </p>
                        <div>
                          <Label>Crystal id</Label>
                          <Select onValueChange={(value) => refineBravaisSettingsWithID(value)}>
                            <SelectTrigger >
                            <SelectValue/>
                            </SelectTrigger>
                            <SelectContent>
                            <SelectGroup>
                              {crystalIDs.map((crystalID) => {
                                return(
                                  <SelectItem 
                                    key={crystalID} 
                                    value={crystalID.toString()}>
                                    {crystalID}</SelectItem>
                                )
                              })
                              }
                            </SelectGroup>
                            </SelectContent>
                          </Select>
                        </div>
                          </div>
                        </div>
                      </PopoverContent>
                    </Popover>
                  )
                  :
                   (
                    <Button onClick={refineBravaisSettings} disabled={!detectSymmetryEnabled}><FontAwesomeIcon icon={faShapes} style={{ marginRight: '5px', marginTop: "0px" }} /> Detect Bravais Lattice </Button>
                  )
                  }
                </TooltipTrigger>
                <TooltipContent>
                  <p>Identify possible Bravais lattices</p>
                </TooltipContent>
              </Tooltip>
            </TooltipProvider>
            <ToFLaueDetectSymmetrySheet
              selectedCrystalID={selectedCrystalID}
              index={indexState}
            ></ToFLaueDetectSymmetrySheet>
          </div>
          <div className="ml-auto flex gap-2">
            {!ownForm && (<>
            <Button variant={"secondary"} onClick={savePhil}><FontAwesomeIcon icon={faFloppyDisk} style={{ marginRight: '5px', marginTop: "0px" }} />Save</Button>
            <Button variant={"secondary"} onClick={loadPhil}><FontAwesomeIcon icon={faFolderOpen} style={{ marginRight: '5px', marginTop: "0px" }} />Load</Button>
            </>)}
            <a href="src/assets/documentation/_build/html/docs/indexing.html" target="_blank">
              <Button variant={"secondary"}><FontAwesomeIcon icon={faFileText} style={{ marginRight: '5px', marginTop: "0px" }} />Documentation </Button>
            </a>
          </div>
        </div>
        {ownForm ? <BackendParams step="index" /> : (<>
        <ToFLaueIndexAlgorithmSelect
          indexingMethod={indexingMethod}
          setIndexingMethod={setIndexingMethod}
          outlierAlgorithm={outlierAlgorithm}
          setOutlierAlgorithm={setOutlierAlgorithm}
        ></ToFLaueIndexAlgorithmSelect>
        <ToFLaueIndexInputParams></ToFLaueIndexInputParams>
        <div>
          <Label>Advanced Options</Label>
          <Input value={advancedOptions} onChange={(e) => setAdvancedOptions(e.target.value)} placeholder="See Documentation for full list of options" />
        </div>
        </>)}
      </CardHeader>
      <CardContent className="flex-1 flex flex-col overflow-y-hidden">
        <Card className={status === Status.Loading ? "flex-1 flex flex-col overflow-y-scroll overflow-x-hidden border border-foreground flex-shrink" : status === Status.Default ? "flex-1 flex flex-col overflow-y-scroll" : "flex-1 flex flex-col overflow-y-scroll overflow-x-hidden border border-red-500"} ref={cardContentRef}>
          <CardHeader>
            <CardDescription>
              {backend} Output
            </CardDescription>
          </CardHeader>
          <CardContent >
            {status === Status.Loading ?
              <div style={{ opacity: 0.5, overflowX: "hidden", maxWidth: "100%" }} dangerouslySetInnerHTML={{ __html: log }} />
              :
              <div style={{overflowX:"hidden", maxWidth:"100%"}} dangerouslySetInnerHTML={{ __html: log }} />
            }
          </CardContent>
        </Card>
      </CardContent>
    </Card>
    </>
  )
}
