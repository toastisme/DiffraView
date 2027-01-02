import { useState } from "react"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { DIALOG_NO_SLIDE } from "@/components/ui/dialogNoSlide"
import { useRootContext } from "@/contexts/RootContext"
import { usePipelineContext, type DataType } from "@/contexts/pipeline/PipelineContext"
import { DATA_TYPE_LABELS, useDataTypeChange } from "@/hooks/usePipelineDataType"

// Pipeline Graph's data type, which decides the nodes it offers; an open
// dataset's type can't be changed
export function DataTypeSelect() {
  const { capabilities } = useRootContext()
  const { dataType, running } = usePipelineContext()
  const { names, change } = useDataTypeChange()
  const [asking, setAsking] = useState<{ type: DataType; removed: string[] } | null>(null)
  const locked = capabilities.experimentType !== null

  const onChange = (value: string) => {
    const type = value as DataType
    const removed = names(type)
    if (removed.length) setAsking({ type, removed })
    else change(type)
  }

  return (
    <div
      className="absolute top-3 left-3 z-10 flex items-center gap-2 text-xs"
      onMouseDown={(e) => e.stopPropagation()}
      onContextMenu={(e) => e.stopPropagation()}
      title={locked ? "Set by the open dataset" : "The data the pipeline is for: it decides the nodes offered"}
    >
      <span className="text-muted-foreground">Data</span>
      <Select value={dataType} onValueChange={onChange} disabled={locked || running}>
        <SelectTrigger className="h-7 w-40 text-xs" data-testid="pipeline-data-type">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {(Object.keys(DATA_TYPE_LABELS) as DataType[]).map((type) => (
            <SelectItem key={type} value={type} className="text-xs" data-testid={`data-type-${type}`}>
              {DATA_TYPE_LABELS[type]}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <Dialog open={asking !== null} onOpenChange={(open) => { if (!open) setAsking(null) }}>
        <DialogContent style={DIALOG_NO_SLIDE} data-testid="data-type-dialog">
          <DialogHeader>
            <DialogTitle>Change to {asking ? DATA_TYPE_LABELS[asking.type].toLowerCase() : ""} data?</DialogTitle>
            <DialogDescription className="text-base">
              These nodes don't run on it and will be removed: <strong>{asking?.removed.join(", ")}</strong>.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="secondary" onClick={() => setAsking(null)}>Cancel</Button>
            <Button
              onClick={() => {
                if (asking) change(asking.type)
                setAsking(null)
              }}
              data-testid="data-type-confirm"
            >
              Remove and Change
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
