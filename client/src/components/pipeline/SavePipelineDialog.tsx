import { useEffect, useState } from "react"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import type { SavedInputs } from "@/contexts/pipeline/PipelineContext"

interface SavePipelineDialogProps {
  open: boolean
  images: string[]
  processingFolder: string
  onSave: (includeInputs: boolean) => void
  onCancel: () => void
}

export function SavePipelineDialog({ open, images, processingFolder, onSave, onCancel }: SavePipelineDialogProps) {
  const [include, setInclude] = useState(true)
  useEffect(() => {
    if (open) setInclude(true)
  }, [open])
  return (
    <Dialog open={open} onOpenChange={(isOpen) => { if (!isOpen) onCancel() }}>
      <DialogContent data-testid="save-pipeline-dialog">
        <DialogHeader>
          <DialogTitle>Save Pipeline</DialogTitle>
          <DialogDescription>
            The images and processing folder can be saved with the pipeline, and are then set again when
            it is loaded.
          </DialogDescription>
        </DialogHeader>
        <label className="flex items-start gap-2 text-sm">
          <Checkbox
            className="mt-0.5"
            checked={include}
            onCheckedChange={(checked) => setInclude(checked === true)}
            data-testid="save-pipeline-inputs"
          />
          <span className="flex flex-col gap-1 min-w-0">
            <span>Include the images and processing folder</span>
            {images.length > 0 && (
              <span className="text-xs text-muted-foreground truncate" title={images.join("\n")}>
                Images: {images.length === 1 ? images[0] : `${images[0]} and ${images.length - 1} more`}
              </span>
            )}
            {processingFolder && (
              <span className="text-xs text-muted-foreground truncate" title={processingFolder}>
                Processing folder: {processingFolder}
              </span>
            )}
          </span>
        </label>
        <DialogFooter>
          <Button variant="secondary" onClick={onCancel}>Cancel</Button>
          <Button onClick={() => onSave(include)} data-testid="save-pipeline-confirm">Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

// Fades and zooms in, without the dialog's slide from the corner (inline, so
// it beats the dialog's slide classes)
const NO_SLIDE = {
  "--tw-enter-translate-x": "0",
  "--tw-enter-translate-y": "0",
  "--tw-exit-translate-x": "0",
  "--tw-exit-translate-y": "0",
} as React.CSSProperties

interface LoadInputsDialogProps {
  inputs: SavedInputs | null
  onAnswer: (accept: boolean) => void
}

// A loaded pipeline's saved inputs: used only if accepted, as they are then imported
export function LoadInputsDialog({ inputs, onAnswer }: LoadInputsDialogProps) {
  const images = inputs?.images ?? []
  return (
    <Dialog open={inputs !== null} onOpenChange={(isOpen) => { if (!isOpen) onAnswer(false) }}>
      <DialogContent data-testid="load-inputs-dialog" style={NO_SLIDE}>
        <DialogHeader>
          <DialogTitle>Use the pipeline's saved inputs?</DialogTitle>
          <DialogDescription>
            This pipeline was saved with its images and processing folder. Using them replaces Pipeline
            Setup's and imports the images.
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-1 text-sm text-muted-foreground min-w-0">
          {images.length > 0 && (
            <span className="truncate" title={images.join("\n")}>
              Images: {images.length === 1 ? images[0] : `${images[0]} and ${images.length - 1} more`}
            </span>
          )}
          {inputs?.processingFolder && (
            <span className="truncate" title={inputs.processingFolder}>
              Processing folder: {inputs.processingFolder}
            </span>
          )}
          {inputs?.host && inputs.host !== "local" && <span>Run on: {inputs.host}</span>}
        </div>
        <DialogFooter>
          <Button variant="secondary" onClick={() => onAnswer(false)} data-testid="load-inputs-skip">
            Keep Current
          </Button>
          <Button onClick={() => onAnswer(true)} data-testid="load-inputs-use">Use Saved Inputs</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
