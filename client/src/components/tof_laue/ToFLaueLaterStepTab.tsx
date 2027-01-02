import { serverMessage } from "@/lib/protocol";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
} from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { Input } from "@/components/ui/input"
import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { MouseEvent, useEffect, useRef } from "react"
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome"
import { faPlay, faStop, faFileText, faFloppyDisk, faFolderOpen } from '@fortawesome/free-solid-svg-icons';
import { useRootContext } from "@/contexts/RootContext"
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"
import { useToFLaueLaterStepContext } from "@/contexts/tof_laue/ToFLaueLaterStepContexts"
import { AdvancedOptionsSearch } from "@/components/AdvancedOptionsSearch"
import { Status } from "@/types"
import { PHIL_FILTERS, withSelectedPaths, withSelectedSavePath } from "@/lib/electron"
import {
  FieldValue, LATER_STEP_FIELDS, LaterField, LaterStep, isValid, laterRunArgs, philText, sharedValues,
} from "./tofLaueLaterSteps"

const DOCS = "https://dials.github.io/documentation/programs/"
const DOCUMENTATION: Record<LaterStep, string> = {
  cosym: `${DOCS}dials_cosym.html`,
  // dials.lambda_norm has no page yet
  lambda_norm: `${DOCS}index.html`,
  scale: `${DOCS}dials_scale.html`,
  export_scaled: `${DOCS}dials_export.html`,
}

const EXPORT_FILES: Record<string, { name: string; filters: { name: string; extensions: string[] }[] }> = {
  shelx: { name: "exported.hkl", filters: [{ name: "HKL files", extensions: ["hkl"] }, { name: "All files", extensions: ["*"] }] },
  mtz: { name: "exported.mtz", filters: [{ name: "MTZ files", extensions: ["mtz"] }, { name: "All files", extensions: ["*"] }] },
}

function Field({ field, value, setValue }: { field: LaterField; value: FieldValue; setValue: (value: FieldValue) => void }) {
  const id = `tof_laue_${field.key}_${field.phil ?? "run"}`
  if (field.kind === "switch") {
    return (
      <div className="flex items-center gap-2 self-end pb-2" title={field.title}>
        <Switch id={id} checked={value === true} onCheckedChange={setValue} />
        <Label htmlFor={id}>{field.label}</Label>
      </div>
    )
  }
  return (
    <div className="flex flex-col text-left" title={field.title}>
      <Label htmlFor={id}>{field.label}</Label>
      {field.kind === "select" ? (
        <div className={field.width ?? "w-32"}>
          <Select value={String(value)} onValueChange={setValue}>
            <SelectTrigger id={id}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                {field.options!.map(([option, label]) => (
                  <SelectItem key={option} value={option}>{label}</SelectItem>
                ))}
              </SelectGroup>
            </SelectContent>
          </Select>
        </div>
      ) : (
        <div className={field.width ?? "w-24"}>
          <Input
            id={id}
            value={String(value)}
            placeholder={field.placeholder}
            onChange={(event) => setValue(field.kind === "text" ? event.target.value : event.target.value.replace(" ", ""))}
            style={{ borderColor: isValid(field, value) ? "" : "red" }}
          />
        </div>
      )}
    </div>
  )
}

// A TOF/Laue step after integration, laid out as the Integrate tab
export function ToFLaueLaterStepTab({ step }: { step: LaterStep }) {
  const { serverWS, stepPayload } = useRootContext();
  const { processingInputs, setProcessingInputs, tofExport, setTOFExport } = usePipelineContext();
  const state = useToFLaueLaterStepContext(step);
  const { status, setStatus, log, setLog, params, setParam, advancedOptions, setAdvancedOptions } = state;
  const fields = LATER_STEP_FIELDS[step];
  const shared = sharedValues(step, processingInputs, tofExport);
  const valueOf = (field: LaterField) => (field.shared ? shared[field.key] : params[field.key]) ?? "";
  const setValue = (field: LaterField) => (value: FieldValue) => {
    if (field.shared === "inputs") setProcessingInputs({ [field.key]: value });
    else if (field.shared === "export") setTOFExport({ [field.key]: value });
    else setParam(field.key, value);
  };
  const valid = fields.every((field) => isValid(field, valueOf(field)));
  const spaceGroup = step === "cosym" ? processingInputs.spaceGroup.trim() : "";

  const run = async (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    const payload = stepPayload(step, {
      args: laterRunArgs(step, params, shared, advancedOptions),
      ...(step === "cosym" ? { space_group: spaceGroup } : {}),
    });
    setStatus(Status.Loading);
    setLog("");
    if (step === "export_scaled") {
      const file = EXPORT_FILES[String(shared.format)] ?? EXPORT_FILES.shelx;
      serverWS.current?.send(await withSelectedSavePath("workflow.run", payload, {
        title: "Save file as", defaultName: file.name, filters: file.filters,
      }));
      return;
    }
    serverWS.current?.send(serverMessage("workflow.run", payload));
  };

  const cancel = (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    serverWS.current?.send(serverMessage("session.cancel"));
  };

  const savePhil = async (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    const args = laterRunArgs(step, params, shared, advancedOptions);
    if (spaceGroup) args["space_group"] = spaceGroup;
    serverWS.current?.send(await withSelectedSavePath("workflow.save_params", {
      step, content: philText(args),
    }, { title: `Save ${step} Phil file`, defaultName: `${step}.phil`, filters: PHIL_FILTERS }));
  };

  const loadPhil = async (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    serverWS.current?.send(await withSelectedPaths("workflow.load_params", { step },
      { title: "Select Phil file", filters: PHIL_FILTERS }));
  };

  const logRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [log]);

  return (
    <Card className="h-full flex flex-col" data-testid={`step-tab-${step}`}>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-4">
          <div>
            {status !== Status.Loading ? (
              <Button onClick={(event) => void run(event)} disabled={!state.enabled || !valid} data-testid={`run-${step}`}>
                <FontAwesomeIcon icon={faPlay} style={{ marginRight: '5px', marginTop: "0px" }} />Run
              </Button>
            ) : (
              <Button onClick={cancel}><FontAwesomeIcon icon={faStop} style={{ marginRight: '5px', marginTop: "0px" }} />Stop</Button>
            )}
          </div>
          <div className="ml-auto flex gap-2">
            <Button variant={"secondary"} onClick={(event) => void savePhil(event)}><FontAwesomeIcon icon={faFloppyDisk} style={{ marginRight: '5px', marginTop: "0px" }} />Save</Button>
            <Button variant={"secondary"} onClick={(event) => void loadPhil(event)}><FontAwesomeIcon icon={faFolderOpen} style={{ marginRight: '5px', marginTop: "0px" }} />Load</Button>
            <a href={DOCUMENTATION[step]} target="_blank" rel="noreferrer">
              <Button variant={"secondary"}><FontAwesomeIcon icon={faFileText} style={{ marginRight: '5px', marginTop: "0px" }} />Documentation</Button>
            </a>
          </div>
        </div>
        <div className="flex flex-wrap items-start gap-5 [&_label]:whitespace-nowrap">
          {fields.map((field) => (
            <Field key={field.key} field={field} value={valueOf(field)} setValue={setValue(field)} />
          ))}
        </div>
        <AdvancedOptionsSearch
          step={step}
          enabled={state.enabled}
          definitions={state.advancedDefinitions}
          options={advancedOptions}
          onChange={setAdvancedOptions}
        />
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
      <CardFooter>
      </CardFooter>
    </Card>
  )
}
