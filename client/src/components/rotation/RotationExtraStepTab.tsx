import { serverMessage, ExtraStepName } from "@/lib/protocol";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
} from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import { MouseEvent, useEffect, useRef } from "react"
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome"
import { faPlay, faStop, faFileText } from '@fortawesome/free-solid-svg-icons';
import { useRootContext } from "@/contexts/RootContext"
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"
import { BeamCentre, ExtraStepResult, useRotationExtraStepContext } from "@/contexts/rotation/RotationExtraStepContexts"
import { AdvancedOptionsSearch } from "@/components/AdvancedOptionsSearch"
import { Status } from "@/types"
import { extraArgs } from "./rotationStepArgs"

const DOCS = "https://dials.github.io/documentation/programs/"

// What each tab runs and says about it (README "xia2 steps")
const STEPS: Record<ExtraStepName, { program: string; docs: string; about: string }> = {
  estimate_gain: {
    program: "dials.estimate_gain",
    docs: `${DOCS}dials_estimate_gain.html`,
    about: "Estimates the detector gain from the imported images; Find Spots then uses it.",
  },
  detect_blanks: {
    program: "dials.detect_blanks",
    docs: `${DOCS}index.html`,
    about: "Finds images with too few strong spots (xia2's settings) and can cut them off before indexing (dials.slice_sequence).",
  },
  search_beam_position: {
    program: "dials.search_beam_position",
    docs: `${DOCS}dials_search_beam_position.html`,
    about: "Refines the beam centre from the strong spots; Index reads the optimised geometry.",
  },
  check_indexing_symmetry: {
    program: "dials.check_indexing_symmetry",
    docs: `${DOCS}dials_check_indexing_symmetry.html`,
    about: "Checks the indexing for an hkl offset and reindexes the reflections if one fits better (one sweep only, as xia2).",
  },
  cluster: {
    program: "dials.correlation_matrix",
    docs: `${DOCS}dials_correlation_matrix.html`,
    about: "Clusters the sweeps by the correlation of their intensities, after the symmetry is applied.",
  },
  estimate_resolution: {
    program: "dials.estimate_resolution",
    docs: `${DOCS}dials_estimate_resolution.html`,
    about: "Estimates the resolution limit (Pipeline Setup's criteria; CC1/2 = 0.3 by default) and, if it lies inside the data, scales again with it. A d_min given in Pipeline Setup skips it.",
  },
  space_group: {
    program: "dials.symmetry",
    docs: `${DOCS}dials_symmetry.html`,
    about: "Picks the space group from systematic absences in the scaled data (dials.symmetry laue_group=None), or applies Pipeline Setup's space group (dials.reindex).",
  },
  two_theta_refine: {
    program: "dials.two_theta_refine",
    docs: `${DOCS}dials_two_theta_refine.html`,
    about: "Refines one unit cell, with its standard deviations, from the scaled reflections' positions.",
  },
};

const fmt = (value: number | undefined, digits = 1) => (value === undefined ? "" : value.toFixed(digits));

function BeamCentres({ before, after }: { before: BeamCentre[]; after: BeamCentre[] }) {
  return (
    <table className="text-sm [&_td]:pr-4 [&_th]:pr-4 [&_th]:text-left">
      <thead>
        <tr><th>Experiment</th><th>Panel</th><th>Before (px)</th><th>After (px)</th><th>After (mm)</th></tr>
      </thead>
      <tbody>
        {after.map((centre, i) => {
          const old = before[i];
          return (
            <tr key={i}>
              <td>{centre.experiment}</td>
              <td>{centre.panel ?? ""}</td>
              <td>{old?.x === undefined ? "" : `${fmt(old.x)}, ${fmt(old.y)}`}</td>
              <td>{centre.x === undefined ? "misses the detector" : `${fmt(centre.x)}, ${fmt(centre.y)}`}</td>
              <td>{centre.xMm === undefined ? "" : `${fmt(centre.xMm, 2)}, ${fmt(centre.yMm, 2)}`}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function Found({ step, result }: { step: ExtraStepName; result: ExtraStepResult }) {
  return (
    <div className="flex flex-col gap-2 text-sm" data-testid={`result-${step}`}>
      <div>{result.summary}</div>
      {step === "search_beam_position" && result.after && result.after.length > 0 && (
        <BeamCentres before={result.before ?? []} after={result.after} />
      )}
    </div>
  );
}

// One of the xia2 steps around the main ones (pipeline/extra_steps.py)
export function RotationExtraStepTab({ step }: { step: ExtraStepName }) {
  const { serverWS, stepPayload } = useRootContext();
  const { processingInputsPayload, smallMolecule } = usePipelineContext();
  const state = useRotationExtraStepContext(step);
  const { status, setStatus, log, setLog, result, removeBlanks, setRemoveBlanks, advancedOptions, setAdvancedOptions } = state;
  const info = STEPS[step];

  const run = (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    setStatus(Status.Loading);
    setLog("");
    serverWS.current?.send(serverMessage("workflow.run", stepPayload(step, {
      args: extraArgs(state),
      processingInputs: processingInputsPayload(),
      smallMolecule,
    })));
  };

  const cancel = (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    serverWS.current?.send(serverMessage("session.cancel"));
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
              <Button onClick={run} disabled={!state.enabled} data-testid={`run-${step}`}>
                <FontAwesomeIcon icon={faPlay} style={{ marginRight: '5px', marginTop: "0px" }} />Run
              </Button>
            ) : (
              <Button onClick={cancel}><FontAwesomeIcon icon={faStop} style={{ marginRight: '5px', marginTop: "0px" }} />Stop</Button>
            )}
          </div>
          {step === "detect_blanks" && (
            <div className="flex items-center gap-2" title="Cut blank images off the ends of each sweep (dials.slice_sequence) before indexing">
              <Switch id="detect_blanks_remove" checked={removeBlanks} onCheckedChange={setRemoveBlanks} />
              <Label htmlFor="detect_blanks_remove">Remove blank images</Label>
            </div>
          )}
          <div className="ml-auto flex gap-2">
            <a href={info.docs} target="_blank" rel="noreferrer">
              <Button variant={"secondary"}><FontAwesomeIcon icon={faFileText} style={{ marginRight: '5px', marginTop: "0px" }} />Documentation</Button>
            </a>
          </div>
        </div>
        <CardDescription>{info.about}</CardDescription>
        {step !== "detect_blanks" && (
          <AdvancedOptionsSearch
            step={step}
            enabled={state.enabled}
            definitions={state.advancedDefinitions}
            options={advancedOptions}
            onChange={setAdvancedOptions}
          />
        )}
        {result && status !== Status.Loading && <Found step={step} result={result} />}
      </CardHeader>
      <CardContent className="flex-1 flex flex-col overflow-hidden">
        <Card className={status === Status.Loading ? "flex-1 flex flex-col overflow-y-scroll border border-foreground" : status === Status.Default ? "flex-1 flex flex-col overflow-y-scroll" : "flex-1 flex flex-col overflow-y-scroll border border-red-500"} ref={logRef}>
          <CardHeader>
            <CardDescription>
              {info.program} Output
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
