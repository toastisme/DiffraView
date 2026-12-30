import type { Pipeline } from "@/lib/diffralib"
import type { PipelineRun, PipelineStepResult } from "@/lib/protocol"
import { order } from "@/lib/pipelineGraph"

const trimDir = (path: string) => path.trim().replace(/[\\/]+$/, "")

function parentDir(path: string): string {
  const trimmed = trimDir(path)
  const cut = Math.max(trimmed.lastIndexOf("/"), trimmed.lastIndexOf("\\"))
  return cut > 0 ? trimmed.slice(0, cut) : trimmed
}

// The first node of a failed or stopped run that did not finish, if the run
// can be resumed with the current images, folder and host
export function resumableNode(
  run: PipelineRun | null,
  stepResults: PipelineStepResult[],
  pipeline: Pipeline | null,
  inputs: { imageDirs: string[]; workDir: string; host: string },
): string | null {
  if (!run || !pipeline || (run.state !== "failed" && run.state !== "stopped")) return null
  if (run.host !== inputs.host || parentDir(run.workDir) !== trimDir(inputs.workDir)) return null
  // The run lists files of the chosen folders, less any correction runs
  const chosen = inputs.imageDirs.map(trimDir)
  const within = (path: string, dir: string) => path === dir || parentDir(path) === dir
  if (!run.imageDirs.every((p) => chosen.some((d) => within(trimDir(p), d)))) return null
  if (!chosen.every((d) => run.imageDirs.some((p) => within(trimDir(p), d)))) return null
  const ok = new Set(stepResults.filter((r) => r.ok).map((r) => r.node))
  if (ok.size === 0) return null
  return order(pipeline).find((id) => !ok.has(id)) ?? null
}
