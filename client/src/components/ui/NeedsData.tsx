import { ReactNode } from "react"
import { useRootContext } from "@/contexts/RootContext"
import { cn } from "@/lib/utils"

export const NEEDS_DATA_TITLE = "Import data to enable"

// Controls that need the imported data (e.g. its time of flight range):
// greyed out, with a hint, until a dataset is open
export function NeedsData({ children, className }: { children: ReactNode; className?: string }) {
  const { capabilities } = useRootContext()
  if (capabilities.experimentType !== null) return <div className={className}>{children}</div>
  return (
    <div className={cn("cursor-not-allowed", className)} title={NEEDS_DATA_TITLE} data-testid="needs-data">
      <div className="pointer-events-none opacity-50" aria-disabled>{children}</div>
    </div>
  )
}
