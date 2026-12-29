import { cn } from "@/lib/utils"
import { AlgorithmView, useRootContext } from "@/contexts/RootContext"

const VIEWS: { view: AlgorithmView; label: string }[] = [
  { view: "pipeline", label: "Pipeline" },
  { view: "details", label: "Details" },
]

// Pipeline: Pipeline Setup, the graph and Pipeline Output; Details: a tab per step
export function AlgorithmViewToggle() {
  const { algorithmView, setAlgorithmView } = useRootContext()
  return (
    <div className="flex flex-col gap-1 rounded-md bg-muted p-1 text-xs" role="tablist" aria-label="Algorithm view">
      {VIEWS.map(({ view, label }) => (
        <button
          key={view}
          role="tab"
          aria-selected={algorithmView === view}
          data-testid={`algorithm-view-${view}`}
          onClick={() => setAlgorithmView(view)}
          className={cn(
            "rounded px-2 py-1 font-medium transition-colors",
            algorithmView === view ? "bg-background text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
          )}
        >
          {label}
        </button>
      ))}
    </div>
  )
}
