import { importArgs, useImportContext } from "@/contexts/ImportContext"
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"
import { useRootContext } from "@/contexts/RootContext"
import { useExperimentViewerContext } from "@/contexts/ExperimentViewerContext"
import { Status } from "@/types"
import { serverMessage } from "@/lib/protocol"

// The Import tab's Import: the chosen images (either view) into the processing
// folder, so steps can be run here; a pipeline run imports them itself.
// `blocked` says why it can't, if it can't.
export function useImportInputs() {
  const { serverWS } = useRootContext()
  const { imageDirs, workDir, host, running } = usePipelineContext()
  const { softwareBackend, advancedOptions, status, setStatus: setImportStatus } = useImportContext()
  const { setStatus: setViewerStatus } = useExperimentViewerContext()
  const folder = workDir.trim()

  const blocked = imageDirs.length === 0 ? "Choose images to import"
    : !folder ? "Choose a processing folder"
    : host !== "local" ? "Images are imported on this computer: choose it as the Pipeline tab's host"
    : running ? "A pipeline is running"
    : status === Status.Loading ? "Importing"
    : null

  const importInputs = () => {
    if (blocked) return
    // Shown before the server answers
    setImportStatus(Status.Loading)
    setViewerStatus(Status.Loading)
    serverWS.current?.send(serverMessage("file.import_inputs", {
      paths: imageDirs,
      processingDir: folder,
      backend: softwareBackend,
      args: importArgs(advancedOptions),
    }))
  }
  return { importInputs, blocked }
}
