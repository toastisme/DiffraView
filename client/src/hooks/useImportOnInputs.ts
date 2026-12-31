import { useEffect, useRef } from "react"
import { importArgs, useImportContext } from "@/contexts/ImportContext"
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"
import { useRootContext } from "@/contexts/RootContext"
import { useExperimentViewerContext } from "@/contexts/ExperimentViewerContext"
import { Status } from "@/types"
import { serverMessage } from "@/lib/protocol"

const key = (paths: string[]) => JSON.stringify([...paths].sort())

// Imports the chosen images (either view) once a processing folder is set, so
// the experiment type, and so the Details view's tabs, follow them
export function useImportOnInputs() {
  const { serverWS } = useRootContext()
  const { imageDirs, importedInputs, workDir, host, running } = usePipelineContext()
  const { softwareBackend, advancedOptions, setStatus: setImportStatus } = useImportContext()
  const { setStatus: setViewerStatus } = useExperimentViewerContext()
  const requested = useRef<string | null>(null)

  useEffect(() => {
    const folder = workDir.trim()
    if (host !== "local" || running || !folder || imageDirs.length === 0) return
    if (key(imageDirs) === key(importedInputs)) return
    // Once per images and folder, so a failed import isn't retried until one changes
    const wanted = key(imageDirs) + folder
    if (wanted === requested.current) return
    requested.current = wanted
    // Shown before the server answers
    setImportStatus(Status.Loading)
    setViewerStatus(Status.Loading)
    serverWS.current?.send(serverMessage("file.import_inputs", {
      paths: imageDirs,
      processingDir: folder,
      backend: softwareBackend,
      args: importArgs(advancedOptions),
    }))
  }, [imageDirs, importedInputs, workDir, host, running])
}
