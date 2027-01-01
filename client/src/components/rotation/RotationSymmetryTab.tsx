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
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { AdvancedOptionsSearch } from "@/components/AdvancedOptionsSearch"
import { RotationSymmetryResultsSheet } from "@/components/rotation/RotationSymmetryResults"
import { MouseEvent, useEffect, useRef } from "react"
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome"
import { faPlay, faStop, faFileText, faFloppyDisk, faFolderOpen, faTable } from '@fortawesome/free-solid-svg-icons';
import { useRootContext } from "@/contexts/RootContext"
import { RotationSymmetryParams, useRotationSymmetryContext } from "@/contexts/rotation/RotationSymmetryContext"
import { Status } from "@/types"
import { isNumber } from "@/utils"
import { PHIL_FILTERS, withSelectedPaths, withSelectedSavePath } from "@/lib/electron"
import { symmetryArgs } from "./rotationStepArgs"

type NumberParam = Exclude<keyof RotationSymmetryParams, "normalisation">;

// [param, label, DIALS' default]
const NUMBER_FIELDS: [NumberParam, string, string][] = [
  ["dMin", "dmin (Å)", "Auto"],
  ["minCCHalf", "Min CC½", "0.6"],
  ["partialityThreshold", "Partiality Threshold", "0.4"],
  ["minIMeanOverSigmaMean", "Min <I>/<σ>", "4"],
];

// Phil file text for args (one line per value)
function philText(args: Record<string, string | string[]>): string {
  return Object.entries(args)
    .flatMap(([key, value]) => (Array.isArray(value) ? value : [value]).map((v) => `${key} = ${v}`))
    .join("\n");
}

// The Laue group of the integrated reflections (dials.symmetry); a chosen
// candidate is applied by reindexing them (apply_symmetry)
export function RotationSymmetryTab() {

  const { serverWS, stepPayload } = useRootContext();
  const {
    status, setStatus, log, setLog, enabled, params, setParam, advancedOptions, setAdvancedOptions,
    advancedDefinitions, symmetryCandidates, symmetryResultsOpen, setSymmetryResultsOpen,
  } = useRotationSymmetryContext();

  const invalid = (key: NumberParam) => params[key].trim() !== "" && !isNumber(params[key].trim());
  const anyInvalid = NUMBER_FIELDS.some(([key]) => invalid(key));
  const args = symmetryArgs(params, advancedOptions);

  const run = (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    setStatus(Status.Loading);
    setLog("");
    serverWS.current?.send(serverMessage("workflow.run", stepPayload("symmetry", { args })));
  };

  const applySymmetry = (id: string) => {
    setStatus(Status.Loading);
    setLog("");
    serverWS.current?.send(serverMessage("workflow.run", stepPayload("apply_symmetry", { id })));
  };

  const cancel = (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    serverWS.current?.send(serverMessage("session.cancel"));
  };

  const savePhil = async (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    serverWS.current?.send(await withSelectedSavePath("workflow.save_params", {
      step: "symmetry", content: philText(args),
    }, { title: "Save symmetry Phil file", defaultName: "symmetry.phil", filters: PHIL_FILTERS }));
  };

  const loadPhil = async (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    serverWS.current?.send(await withSelectedPaths("workflow.load_params", { step: "symmetry" },
      { title: "Select Phil file", filters: PHIL_FILTERS }));
  };

  const logRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [log]);

  return (
    <>
    <RotationSymmetryResultsSheet
      candidates={symmetryCandidates}
      open={symmetryResultsOpen}
      setOpen={setSymmetryResultsOpen}
      status={status}
      applySymmetry={applySymmetry}
    />
    <Card className="h-full flex flex-col" data-testid="step-tab-symmetry">
      <CardHeader>
        <div className="flex flex-wrap items-center gap-4">
          <div>
            {status !== Status.Loading ? (
              <Button onClick={run} disabled={!enabled || anyInvalid} data-testid="run-symmetry">
                <FontAwesomeIcon icon={faPlay} style={{ marginRight: '5px', marginTop: "0px" }} />Run
              </Button>
            ) : (
              <Button onClick={cancel}><FontAwesomeIcon icon={faStop} style={{ marginRight: '5px', marginTop: "0px" }} />Stop</Button>
            )}
          </div>
          {symmetryCandidates.length > 0 && (
            <Button variant={"secondary"} onClick={() => setSymmetryResultsOpen(true)}>
              <FontAwesomeIcon icon={faTable} style={{ marginRight: '5px', marginTop: "0px" }} />Candidates
            </Button>
          )}
          <div className="ml-auto flex gap-2">
            <Button variant={"secondary"} onClick={(event) => void savePhil(event)}><FontAwesomeIcon icon={faFloppyDisk} style={{ marginRight: '5px', marginTop: "0px" }} />Save</Button>
            <Button variant={"secondary"} onClick={(event) => void loadPhil(event)}><FontAwesomeIcon icon={faFolderOpen} style={{ marginRight: '5px', marginTop: "0px" }} />Load</Button>
            <a href="https://dials.github.io/documentation/programs/dials_symmetry.html" target="_blank" rel="noreferrer">
              <Button variant={"secondary"}><FontAwesomeIcon icon={faFileText} style={{ marginRight: '5px', marginTop: "0px" }} />Documentation</Button>
            </a>
          </div>
        </div>
        <div className="flex flex-wrap items-start gap-5 [&_label]:whitespace-nowrap">
          <div className="flex flex-col text-left">
            <Label htmlFor="rotationSymmetry-normalisation">Normalisation</Label>
            <div className="w-32">
              <Select value={params.normalisation} onValueChange={(value) => setParam("normalisation", value)}>
                <SelectTrigger id="rotationSymmetry-normalisation">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    {["ml_aniso", "ml_iso", "quasi", "kernel"].map((value) => (
                      <SelectItem key={value} value={value}>{value}</SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </div>
          </div>
          {NUMBER_FIELDS.map(([key, label, placeholder]) => (
            <div key={key} className="flex flex-col text-left">
              <Label htmlFor={`rotationSymmetry-${key}`}>{label}</Label>
              <div className="w-24">
                <Input
                  id={`rotationSymmetry-${key}`}
                  placeholder={placeholder}
                  value={params[key]}
                  onChange={(event) => setParam(key, event.target.value.replace(" ", ""))}
                  style={{ borderColor: invalid(key) ? "red" : "" }}
                />
              </div>
            </div>
          ))}
        </div>
        <div className="space-y-1">
          <AdvancedOptionsSearch
            step="symmetry"
            enabled={enabled}
            definitions={advancedDefinitions}
            options={advancedOptions}
            onChange={setAdvancedOptions}
          />
        </div>
      </CardHeader>
      <CardContent className="flex-1 flex flex-col overflow-hidden">
        <Card className={status === Status.Loading ? "flex-1 flex flex-col overflow-y-scroll border border-foreground" : status === Status.Default ? "flex-1 flex flex-col overflow-y-scroll" : "flex-1 flex flex-col overflow-y-scroll border border-red-500"} ref={logRef}>
          <CardHeader>
            <CardDescription>
              DIALS Output
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div style={status === Status.Loading ? { opacity: 0.5 } : undefined} dangerouslySetInnerHTML={{ __html: log }} />
          </CardContent>
        </Card>
      </CardContent>
    </Card>
    </>
  )
}
