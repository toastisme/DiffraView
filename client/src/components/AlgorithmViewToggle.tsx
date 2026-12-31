import { cn } from "@/lib/utils"
import { AlgorithmView, useRootContext } from "@/contexts/RootContext"

// Colours of the logo's d and V
const VIEWS: { view: AlgorithmView; label: string; color: string }[] = [
  { view: "pipeline", label: "Pipeline View", color: "#96f97b" },
  { view: "details", label: "Details View", color: "#75bafc" },
]

// Pipeline: Pipeline, Pipeline Designer and Pipeline Report; Details: a tab per step
export function AlgorithmViewToggle() {
  const { algorithmView, setAlgorithmView } = useRootContext()
  return (
    <div className="dark flex flex-col gap-1 rounded-md bg-muted p-1 text-sm" role="tablist" aria-label="Algorithm view">
      {VIEWS.map(({ view, label, color }) => (
        <button
          key={view}
          role="tab"
          aria-selected={algorithmView === view}
          data-testid={`algorithm-view-${view}`}
          onClick={() => setAlgorithmView(view)}
          style={{ color }}
          className={cn(
            "rounded px-2 py-1 font-bold transition-opacity",
            algorithmView === view ? "bg-background shadow-sm" : "opacity-60 hover:opacity-100"
          )}
        >
          {label}
        </button>
      ))}
    </div>
  )
}
