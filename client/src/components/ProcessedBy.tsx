import { FontAwesomeIcon } from "@fortawesome/react-fontawesome"
import { faCheck, faXmark, faChevronRight } from '@fortawesome/free-solid-svg-icons';
import { ProcessedBy } from "@/lib/protocol";

const APP_NAMES: Record<string, string> = { diffraproc: "DiffraProc" };

const STEP_LABELS: Record<string, string> = {
  import: "Import", find_spots: "Find Spots", index: "Index",
  refine_bravais_settings: "Bravais Settings", reindex: "Reindex", refine: "Refine",
  integrate: "Integrate", symmetry: "Symmetry", apply_symmetry: "Apply Symmetry",
  scale: "Scale", export_scaled: "Export", merge: "Merge", export: "Export",
};

// The pipeline another app ran to make the opened folder
export function ProcessedByPanel({ processedBy }: { processedBy: ProcessedBy }) {
  const app = APP_NAMES[processedBy.app] ?? processedBy.app;
  return (
    <div className="space-y-1 text-sm">
      <div className="text-muted-foreground">
        Processed in {app}{processedBy.dataset ? ` (${processedBy.dataset})` : ""}
      </div>
      <div className="flex flex-wrap items-center gap-1">
        {processedBy.steps.map(({ step, implementation, status, cohort }, i) => (
          <span key={step} className="flex items-center gap-1">
            {i > 0 && <FontAwesomeIcon icon={faChevronRight} className="text-muted-foreground h-3" />}
            <span
              className={status === "not_run" ? "text-muted-foreground" : status === "failed" ? "text-red-500" : ""}
              title={[implementation.toUpperCase(), cohort ? `with cohort ${cohort}` : null, status.replace("_", " ")].filter(Boolean).join(", ")}
            >
              {STEP_LABELS[step] ?? step}
              {status === "succeeded" && <FontAwesomeIcon icon={faCheck} className="ml-1 h-3" />}
              {status === "failed" && <FontAwesomeIcon icon={faXmark} className="ml-1 h-3" />}
              {cohort && "*"}
            </span>
          </span>
        ))}
      </div>
      {processedBy.steps.some(({ cohort }) => cohort) && (
        <div className="text-muted-foreground text-xs">* run jointly with the other datasets of its cohort</div>
      )}
    </div>
  );
}
