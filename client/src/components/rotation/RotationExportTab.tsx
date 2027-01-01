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
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { AdvancedOptionsSearch } from "@/components/AdvancedOptionsSearch"
import { MouseEvent, useEffect, useRef } from "react"
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome"
import { faPlay, faStop, faFileText, faFloppyDisk, faFolderOpen } from '@fortawesome/free-solid-svg-icons';
import { useRootContext } from "@/contexts/RootContext"
import {
  MERGE_DEFAULTS,
  RotationMergeParams,
  RotationUnmergedExportParams,
  useRotationExportContext,
} from "@/contexts/rotation/RotationExportContext"
import { Status } from "@/types"
import { PHIL_FILTERS, withSelectedPaths, withSelectedSavePath } from "@/lib/electron"
import { exportStep, mergeSentParams } from "./rotationStepArgs"

type MergeTextParam = { [K in keyof RotationMergeParams]: RotationMergeParams[K] extends string ? K : never }[keyof RotationMergeParams];
type MergeBoolParam = { [K in keyof RotationMergeParams]: RotationMergeParams[K] extends boolean ? K : never }[keyof RotationMergeParams];
type UnmergedTextParam = "minPartiality" | "minISigma";

const NUMBER = /^-?\d*\.?\d+(e-?\d+)?$/i;
const INT = /^\d+$/;
const MERGE_VALIDATORS: Partial<Record<MergeTextParam, (value: string) => boolean>> = {
  frenchWilsonMinReflections: (v) => INT.test(v),
  dMin: (v) => NUMBER.test(v),
  dMax: (v) => NUMBER.test(v),
  wavelengthTolerance: (v) => NUMBER.test(v),
  partialityThreshold: (v) => NUMBER.test(v),
  bestUnitCell: (v) => v.split(/[\s,]+/).filter(Boolean).length === 6
    && v.split(/[\s,]+/).filter(Boolean).every((x) => NUMBER.test(x)),
  nResidues: (v) => INT.test(v),
  nBins: (v) => INT.test(v) && Number(v) >= 1,
  rFreeFraction: (v) => NUMBER.test(v) && Number(v) > 0 && Number(v) < 1,
  rFreeNShells: (v) => INT.test(v) && Number(v) >= 1,
};

const DOCS = "https://dials.github.io/documentation/programs/"

// File extension of each dials.export format
const EXTENSIONS: Record<string, string> = { mtz: "mtz", shelx: "hkl" };

// Phil file text for args (one line per value)
function philText(args: Record<string, string | string[]>): string {
  return Object.entries(args)
    .flatMap(([key, value]) => (Array.isArray(value) ? value : [value]).map((v) => `${key} = ${v}`))
    .join("\n");
}

// Export of the scaled reflections: merged with dials.merge, or unmerged with
// dials.export
export function RotationExportTab() {

  const { serverWS, stepPayload } = useRootContext();
  const state = useRotationExportContext();
  const {
    status, log, enabled, exportType, setExportType, unmergedParams, setUnmergedParam,
    mergeParams, setMergeParam, advancedOptions, setAdvancedOptions, advancedDefinitions,
  } = state;

  const merged = exportType === "merged";
  // dials.merge only writes MTZ
  const format = merged ? "mtz" : unmergedParams.format;
  const { step, args } = exportStep(state);

  const mergeInvalid = (key: MergeTextParam) => {
    const value = mergeParams[key].trim();
    const validator = MERGE_VALIDATORS[key];
    return value !== "" && validator !== undefined && !validator(value);
  };
  const unmergedInvalid = (key: UnmergedTextParam) => {
    const value = unmergedParams[key].trim();
    return value !== "" && !NUMBER.test(value);
  };
  const anyInvalid = merged
    ? mergeSentParams(mergeParams).some((key) => typeof mergeParams[key] === "string" && mergeInvalid(key as MergeTextParam))
    : unmergedInvalid("minPartiality") || unmergedInvalid("minISigma");

  const run = async (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    const extension = EXTENSIONS[format];
    serverWS.current?.send(await withSelectedSavePath("workflow.run", stepPayload(step, { args }), {
      title: "Save file as",
      defaultName: `${merged ? "merged" : "scaled"}.${extension}`,
      filters: [{ name: `${extension.toUpperCase()} files`, extensions: [extension] }, { name: "All files", extensions: ["*"] }],
    }));
  };

  const cancel = (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    serverWS.current?.send(serverMessage("session.cancel"));
  };

  const savePhil = async (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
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

  const select = (id: string, label: string, value: string, onChange: (value: string) => void, options: [string, string][], width = "w-32", disabled: string[] = []) => (
    <div className="flex flex-col text-left">
      <Label htmlFor={id}>{label}</Label>
      <div className={width}>
        <Select value={value} onValueChange={onChange}>
          <SelectTrigger id={id}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              {options.map(([v, text]) => <SelectItem key={v} value={v} disabled={disabled.includes(v)}>{text}</SelectItem>)}
            </SelectGroup>
          </SelectContent>
        </Select>
      </div>
    </div>
  );

  const mergeText = (key: MergeTextParam, label: string, width = "w-24") => (
    <div className="flex flex-col text-left">
      <Label htmlFor={`rotationMerge-${key}`}>{label}</Label>
      <div className={width}>
        <Input
          id={`rotationMerge-${key}`}
          placeholder={MERGE_DEFAULTS[key] || "None"}
          value={mergeParams[key]}
          onChange={(event) => setMergeParam(key, event.target.value)}
          style={{ borderColor: mergeInvalid(key) ? "red" : "" }}
        />
      </div>
    </div>
  );

  const mergeToggle = (key: MergeBoolParam, label: string) => (
    <div className="flex items-center gap-2 h-10 self-end">
      <Switch id={`rotationMerge-${key}`} checked={mergeParams[key]} onCheckedChange={(checked) => setMergeParam(key, checked)} />
      <Label htmlFor={`rotationMerge-${key}`}>{label}</Label>
    </div>
  );

  const unmergedText = (key: UnmergedTextParam, label: string, placeholder: string) => (
    <div className="flex flex-col text-left">
      <Label htmlFor={`rotationExport-${key}`}>{label}</Label>
      <div className="w-24">
        <Input
          id={`rotationExport-${key}`}
          placeholder={placeholder}
          value={unmergedParams[key]}
          onChange={(event) => setUnmergedParam(key as keyof RotationUnmergedExportParams, event.target.value)}
          style={{ borderColor: unmergedInvalid(key) ? "red" : "" }}
        />
      </div>
    </div>
  );

  const row = "flex flex-wrap items-start gap-5 [&_label]:whitespace-nowrap";
  const heading = (text: string) => <p className="text-sm font-medium text-muted-foreground">{text}</p>;

  return (
    <Card className="h-full flex flex-col" data-testid="step-tab-export">
      <CardHeader>
        <div className="flex flex-wrap items-center gap-4">
          <div>
            {status !== Status.Loading ? (
              <Button onClick={(event) => void run(event)} disabled={!enabled || anyInvalid} data-testid="run-export">
                <FontAwesomeIcon icon={faPlay} style={{ marginRight: '5px', marginTop: "0px" }} />Run
              </Button>
            ) : (
              <Button onClick={cancel}><FontAwesomeIcon icon={faStop} style={{ marginRight: '5px', marginTop: "0px" }} />Stop</Button>
            )}
          </div>
          <div className="ml-auto flex gap-2">
            <Button variant={"secondary"} onClick={(event) => void savePhil(event)}><FontAwesomeIcon icon={faFloppyDisk} style={{ marginRight: '5px', marginTop: "0px" }} />Save</Button>
            <Button variant={"secondary"} onClick={(event) => void loadPhil(event)}><FontAwesomeIcon icon={faFolderOpen} style={{ marginRight: '5px', marginTop: "0px" }} />Load</Button>
            <a href={`${DOCS}${merged ? "dials_merge" : "dials_export"}.html`} target="_blank" rel="noreferrer">
              <Button variant={"secondary"}><FontAwesomeIcon icon={faFileText} style={{ marginRight: '5px', marginTop: "0px" }} />Documentation</Button>
            </a>
          </div>
        </div>
        <div className={row}>
          {select("rotationExportType", "Reflections", exportType, setExportType, [
            ["merged", "Merged"], ["unmerged", "Unmerged"],
          ])}
          {select("rotationExportFormat", "Format", format, (value) => setUnmergedParam("format", value), [
            ["mtz", "MTZ (.mtz)"], ["shelx", "SHELX (.hkl)"],
          ], "w-36", merged ? ["shelx"] : [])}
          {!merged && (
            <>
              {select("rotationExportIntensity", "Intensity", unmergedParams.intensity,
                (value) => setUnmergedParam("intensity", value),
                [["scale", "scale"], ["sum", "sum"], ["profile", "profile"]], "w-28")}
              {unmergedText("minPartiality", "Min Partiality", "0.4")}
              {unmergedText("minISigma", "Min I/σ", "-5")}
            </>
          )}
          {merged && (
            <>
              {mergeText("dMin", "d min (Å)")}
              {mergeText("dMax", "d max (Å)")}
              {mergeText("partialityThreshold", "Partiality Threshold")}
              {mergeText("nResidues", "Residues")}
              {mergeToggle("assessSpaceGroup", "Assess Space Group")}
              {mergeToggle("anomalous", "Anomalous")}
              {mergeToggle("combinePartials", "Combine Partials")}
            </>
          )}
        </div>
        {merged && (
          <>
            <div className={row}>
              {mergeText("wavelengthTolerance", "Wavelength Tolerance")}
              {mergeText("bestUnitCell", "Best Unit Cell", "w-64")}
            </div>
            {heading("Merging statistics")}
            <div className={row}>
              {mergeText("nBins", "Bins")}
              {mergeToggle("useInternalVariance", "Internal Variance")}
              {mergeToggle("mergingAnomalous", "Anomalous")}
            </div>
            {heading("Truncation")}
            <div className={row}>
              {mergeToggle("truncate", "French & Wilson")}
              {mergeParams.truncate && (
                <>
                  {select("rotationMerge-frenchWilsonImplementation", "Implementation",
                    mergeParams.frenchWilsonImplementation,
                    (value) => setMergeParam("frenchWilsonImplementation", value),
                    [["dials", "dials"], ["cctbx", "cctbx"]], "w-28")}
                  {mergeText("frenchWilsonMinReflections", "Min Reflections")}
                  {mergeToggle("fallbackToFlatPrior", "Fallback to Flat Prior")}
                </>
              )}
            </div>
            {heading("R-free flags")}
            <div className={row}>
              {mergeToggle("generateRFree", "Generate")}
              {mergeParams.generateRFree && (
                <>
                  {mergeText("rFreeFraction", "Fraction")}
                  {mergeText("rFreeNShells", "Shells")}
                  {select("rotationMerge-rFreeExtend", "Extend", mergeParams.rFreeExtend,
                    (value) => setMergeParam("rFreeExtend", value),
                    [["None", "auto"], ["True", "True"], ["False", "False"]], "w-24")}
                  {mergeText("rFreeReference", "Reference", "w-64")}
                  {mergeToggle("rFreeUseLatticeSymmetry", "Lattice Symmetry")}
                  {mergeToggle("rFreeUseDatamanShells", "Dataman Shells")}
                  {mergeToggle("rFreeRelativeToCompleteSet", "Relative to Complete")}
                </>
              )}
            </div>
          </>
        )}
        <div className="space-y-1">
          {/* One search per program, as their parameters differ */}
          <AdvancedOptionsSearch
            key={step}
            step={step}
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
  )
}
