import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"
import { useRootContext } from "@/contexts/RootContext"

// The logo's green (AlgorithmViewToggle's Pipeline View)
export const DONE_GREEN = "#96f97b"

// The Details tabs up to the last done one are filled with this (ScrollableTabsList's fillCount)
export const DONE_FILL = "rgba(150, 249, 123, 0.1)"

// A tab heading in the fill: the selected one a little greener
export const DONE_TAB_CLASS = "data-[state=active]:bg-[#96f97b]/10"

// The pipeline nodes shown as done: the open dataset's steps with results,
// or with no dataset open, those the followed run finished for every dataset so far
export function useCompletedNodes(): Set<string> {
  const { pipeline, stepResults } = usePipelineContext()
  const { completedSteps, currentFileKey } = useRootContext()
  const ids = (pipeline?.nodes ?? []).map((n) => n.id)
  if (currentFileKey) {
    const done = new Set(completedSteps)
    return new Set(ids.filter((id) => done.has(id)))
  }
  return new Set(ids.filter((id) => {
    const results = stepResults.filter((r) => r.node === id)
    return results.length > 0 && results.every((r) => r.ok)
  }))
}
