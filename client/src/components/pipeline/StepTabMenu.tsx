import type { ReactElement } from "react"
import { ContextMenu, ContextMenuContent, ContextMenuItem, ContextMenuTrigger } from "@/components/ui/context-menu"
import { useShowNode } from "./useShowNode"

// A Details tab's right-click menu: its node in Pipeline Graph
export function StepTabMenu({ nodeId, children }: { nodeId: string | null | undefined; children: ReactElement }) {
  const { showInDesigner } = useShowNode()
  if (!nodeId) return children
  return (
    <ContextMenu>
      {/* On a wrapper: the trigger's data-state would replace the tab's "active" */}
      <ContextMenuTrigger asChild>
        <span className="contents">{children}</span>
      </ContextMenuTrigger>
      <ContextMenuContent>
        <ContextMenuItem onSelect={() => showInDesigner(nodeId)} data-testid="show-step-in-pipeline">
          Show Step in Pipeline
        </ContextMenuItem>
      </ContextMenuContent>
    </ContextMenu>
  )
}
