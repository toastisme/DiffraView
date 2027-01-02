import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { DIALOG_NO_SLIDE } from "@/components/ui/dialogNoSlide"
import type { Pipeline } from "@/lib/diffralib"
import type { ScriptDeclaration } from "@/lib/pipelineGraph"
import { nodeLabel } from "./nodeStyle"

interface ResumeRunDialogProps {
  open: boolean
  node: string | null
  pipeline: Pipeline | null
  scripts: ScriptDeclaration[]
  // Offered after steps run in the Details view, not a failed run
  fromDetails?: boolean
  onRestart: () => void
  onResume: () => void
  onCancel: () => void
}

export function ResumeRunDialog({ open, node, pipeline, scripts, fromDetails = false, onRestart, onResume, onCancel }: ResumeRunDialogProps) {
  const found = node ? pipeline?.nodes.find((n) => n.id === node) : undefined
  const label = found ? nodeLabel(found, scripts) : fromDetails ? "the next step" : "the failed step"
  return (
    <Dialog open={open} onOpenChange={(isOpen) => { if (!isOpen) onCancel() }}>
      <DialogContent data-testid="resume-run-dialog" style={DIALOG_NO_SLIDE}>
        <DialogHeader>
          <DialogTitle>{fromDetails ? "Steps were run in the Details view" : "The last run did not finish"}</DialogTitle>
          <DialogDescription className="text-base">
            {fromDetails ? (
              <>
                Run every step from the beginning, or resume from <strong>{label}</strong>, starting from
                the results of the steps before it in the Details view.
              </>
            ) : (
              <>
                Restart from the beginning in a new folder, or resume from the last step, <strong>{label}</strong>, in
                the last run's folder, keeping the results of the steps before it. Steps whose settings
                have changed since are run again.
              </>
            )}
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="secondary" onClick={onCancel}>Cancel</Button>
          <Button variant="secondary" onClick={onRestart} data-testid="run-from-start">Restart</Button>
          <Button onClick={onResume} data-testid="run-resume">Resume from Last Step</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
