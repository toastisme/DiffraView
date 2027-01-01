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
import { Switch } from "@/components/ui/switch"
import { MouseEvent, useState, useRef, useEffect } from "react"
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome"
import { faPlay, faStop, faFileText, faFloppyDisk, faFolderOpen } from '@fortawesome/free-solid-svg-icons';
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { useRootContext } from "@/contexts/RootContext"
import { useExperimentViewerContext } from "@/contexts/ExperimentViewerContext"
import { useRotationIntegrateContext } from "@/contexts/rotation/RotationIntegrateContext"
import { useRotationScaleContext } from "@/contexts/rotation/RotationScaleContext"
import { useRotationSymmetryContext } from "@/contexts/rotation/RotationSymmetryContext"
import { AdvancedOptionsSearch } from "@/components/AdvancedOptionsSearch"
import { BackendParams, useStepBackend } from "@/components/BackendParams"
import { AlgorithmResetWarning } from "@/components/AlgorithmResetWarning"
import { Status } from "@/types"
import { isNumber, advancedOptionsPhil } from "@/utils"
import { integrateArgs } from "./rotationStepArgs"
import { PHIL_FILTERS, withSelectedPaths, withSelectedSavePath } from "@/lib/electron"

// Integrate for rotation data (dials.integrate), which always integrates the
// reflections predicted from the refined model
export function RotationIntegrateTab() {

  const { serverWS, stepPayload } = useRootContext();
  const { backend, ownForm, args: backendRunArgs } = useStepBackend("integrate");
  const { maskStored } = useExperimentViewerContext();

  const {
    status,
    setStatus,
    log,
    setLog,
    profileFitting,
    setProfileFitting,
    backgroundAlgorithm,
    setBackgroundAlgorithm,
    dmin,
    setDmin,
    advancedOptions,
    setAdvancedOptions,
    advancedDefinitions,
    enabled,
    useMask,
    setUseMask,
  } = useRotationIntegrateContext();
  const { log: scaleLog, reset: resetScale } = useRotationScaleContext();
  const { log: symmetryLog, reset: resetSymmetry } = useRotationSymmetryContext();
  const resetTabs = [...(symmetryLog ? ["Symmetry"] : []), ...(scaleLog ? ["Scale"] : [])];

  const [dminValid, setDminValid] = useState<boolean>(true);
  const [pendingRun, setPendingRun] = useState<boolean>(false);
  const cardContentRef = useRef<HTMLDivElement | null>(null);

  function getAlgorithmOptions(): Record<string, string | string[]> {
    return integrateArgs({ profileFitting, backgroundAlgorithm, dmin, advancedOptions });
  }

  const buildPhilContent = (): string => {
    const background = backgroundAlgorithm === "Auto" ? [] : [
      "  background {",
      `    algorithm = ${backgroundAlgorithm}`,
      "  }",
    ];
    return [
      "integration {",
      "  profile {",
      `    fitting = ${profileFitting ? "True" : "False"}`,
      "  }",
      ...background,
      "}",
      "prediction {",
      `  d_min = ${dmin || "None"}`,
      "}",
    ].join("\n") + advancedOptionsPhil(advancedOptions);
  };

  const integrate = (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    if (resetTabs.length > 0) {
      setPendingRun(true);
      return;
    }
    doIntegrate();
  };

  const doIntegrate = () => {
    setStatus(Status.Loading);
    setLog("");
    if (ownForm) {
      serverWS.current?.send(serverMessage("workflow.run", stepPayload("integrate", { "args": backendRunArgs })));
      return;
    }
    serverWS.current?.send(serverMessage("workflow.run", stepPayload("integrate", {
      "args": getAlgorithmOptions(),
      "use_mask": maskStored && useMask,
    })));
  };

  const cancelIntegrate = (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    serverWS.current?.send(serverMessage("session.cancel"));
  };

  const savePhil = async (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    serverWS.current?.send(await withSelectedSavePath("workflow.save_params", {
      "step": "integrate",
      "content": buildPhilContent()
    }, { title: "Save integrate Phil file", defaultName: "integrate.phil", filters: PHIL_FILTERS }));
  };

  const loadPhil = async (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    serverWS.current?.send(await withSelectedPaths("workflow.load_params", {
      "step": "integrate"
    }, { title: "Select Phil file", filters: PHIL_FILTERS }));
  };

  function updateNumber(
    event: React.ChangeEvent<HTMLInputElement>,
    setValue: (value: string) => void,
    setValid: (valid: boolean) => void,
  ) {
    const cleanedInput = event.target.value.replace(" ", "");
    setValid(isNumber(cleanedInput) || cleanedInput === "");
    setValue(cleanedInput);
  }

  useEffect(() => {
    const cardContentElement = cardContentRef.current;
    if (cardContentElement) {
      cardContentElement.scrollTop = cardContentElement.scrollHeight;
    }
  }, [log]);

  return (
    <>
    <AlgorithmResetWarning
      open={pendingRun}
      algorithmsThatWillReset={resetTabs}
      onConfirm={() => { resetScale(); resetSymmetry(); setPendingRun(false); doIntegrate(); }}
      onCancel={() => setPendingRun(false)}
    />
    <Card className="h-full flex flex-col">
      <CardHeader>
        <div className="flex flex-wrap items-center gap-4">
          <div>
            {status !== Status.Loading ? (
              <Button onClick={integrate} disabled={!enabled}><FontAwesomeIcon icon={faPlay} style={{ marginRight: '5px', marginTop: "0px" }} />Run </Button>
            ) : (
              <Button onClick={cancelIntegrate}><FontAwesomeIcon icon={faStop} style={{ marginRight: '5px', marginTop: "0px" }} />Stop </Button>
            )}
          </div>
          <div className="ml-auto flex gap-2">
            {!ownForm && (<>
            <Button variant={"secondary"} onClick={savePhil}><FontAwesomeIcon icon={faFloppyDisk} style={{ marginRight: '5px', marginTop: "0px" }} />Save</Button>
            <Button variant={"secondary"} onClick={loadPhil}><FontAwesomeIcon icon={faFolderOpen} style={{ marginRight: '5px', marginTop: "0px" }} />Load</Button>
            </>)}
            <a href="src/assets/documentation/_build/html/docs/integration.html" target="_blank">
              <Button variant={"secondary"}><FontAwesomeIcon icon={faFileText} style={{ marginRight: '5px', marginTop: "0px" }} />Documentation </Button>
            </a>
          </div>
        </div>
        {ownForm ? <BackendParams step="integrate" /> : (<>
        <div className="flex flex-wrap items-start gap-5 [&_label]:whitespace-nowrap">
          <div className="flex flex-col">
            <Label>Algorithm</Label>
            <div className="w-48">
              <Select
                value={profileFitting ? "profile" : "summation"}
                onValueChange={(value) => setProfileFitting(value === "profile")}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectItem value="summation">Summation</SelectItem>
                    <SelectItem value="profile">Profile fitting</SelectItem>
                  </SelectGroup>
                </SelectContent>
              </Select>
            </div>
          </div>
          <div className="flex flex-col">
            <Label>Background Algorithm</Label>
            <div className="w-40">
              <Select value={backgroundAlgorithm} onValueChange={setBackgroundAlgorithm}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectItem value="Auto">auto</SelectItem>
                    <SelectItem value="simple">simple</SelectItem>
                    <SelectItem value="glm">glm</SelectItem>
                    <SelectItem value="gmodel">gmodel</SelectItem>
                    <SelectItem value="null">null</SelectItem>
                  </SelectGroup>
                </SelectContent>
              </Select>
            </div>
          </div>
          <div className="flex flex-col">
            <Label>dmin (Å)</Label>
            <div className="w-20">
              <Input
                style={{ borderColor: dminValid ? "" : "red" }}
                placeholder="None"
                value={dmin}
                onChange={(event) => updateNumber(event, setDmin, setDminValid)} />
            </div>
          </div>
        </div>
        {maskStored && (
          <div className="flex items-center gap-2">
            <Switch id="rotation_integrate_use_mask" checked={useMask} onCheckedChange={setUseMask} />
            <Label htmlFor="rotation_integrate_use_mask">Use Mask</Label>
          </div>
        )}
        <div className="space-y-1">
          <AdvancedOptionsSearch
            step="integrate"
            enabled={enabled}
            definitions={advancedDefinitions}
            options={advancedOptions}
            onChange={setAdvancedOptions}
          />
        </div>
        </>)}
      </CardHeader>
      <CardContent className="flex-1 flex flex-col overflow-hidden">
        <Card className={status === Status.Loading ? "flex-1 flex flex-col overflow-y-scroll border border-foreground" : status === Status.Default ? "flex-1 flex flex-col overflow-y-scroll" : "flex-1 flex flex-col overflow-y-scroll border border-red-500"} ref={cardContentRef}>
          <CardHeader>
            <CardDescription>
              {backend} Output
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div style={{ opacity: status === Status.Loading ? 0.5 : 1 }} dangerouslySetInnerHTML={{ __html: log }} />
          </CardContent>
        </Card>
      </CardContent>
    </Card>
    </>
  )
}
