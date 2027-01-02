
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
} from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { Input } from "@/components/ui/input"
import { Button } from "@/components/ui/button"

import { FontAwesomeIcon } from "@fortawesome/react-fontawesome"
import { faDownload, faFileText, faFolder, faFolderOpen } from '@fortawesome/free-solid-svg-icons';
import { faFileImage } from '@fortawesome/free-solid-svg-icons';
import { importArgs, useImportContext } from "@/contexts/ImportContext";
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext";
import { useRootContext } from "@/contexts/RootContext"
import { Status } from "../types"
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { withSelectedPaths } from "@/lib/electron"
import { ProcessedByPanel } from "@/components/ProcessedBy"
import { useImportInputs } from "@/hooks/useImportInputs"

export function ImportTab() {

  const {
    serverWS,
    currentFileKey,
    processingDir,
    } = useRootContext();

  const {
    browseImagesEnabled,
    setBrowseImagesEnabled,
    status,
    log,
    softwareBackend,
    advancedOptions,
    setAdvancedOptions,
    processedBy,
   } = useImportContext();

  const { imageDirs } = usePipelineContext();
  const { importInputs, blocked } = useImportInputs();
  const getAlgorithmOptions = () => importArgs(advancedOptions);
  const waitingForFolder = processingDir === "" && imageDirs.length > 0;

  function getReducedProcessingDir(dirPath: string){
    const parts = dirPath.split(/[\\/]/);
    return parts.pop();
  }

  // Picks the images (Pipeline Setup's too), imported by Import (each folder as
  // its own file) or by a pipeline run
  async function browseForImport(directory: boolean) {
      const title = directory ? "Select image folders" : "Select files";
      serverWS.current?.send(await withSelectedPaths("pipeline.browse", {
        field: "importImages", title, directory, multiple: true,
      }, { title, directory, multiple: true }));
  }

  async function browseToSetProcessingFolder() {
      const algorithmOptions = getAlgorithmOptions();
        setBrowseImagesEnabled(false);
        serverWS.current?.send(await withSelectedPaths("file.set_processing_root", {
          "backend" : softwareBackend,
          "args": algorithmOptions
        }, { title: "Select a folder for processing", directory: true }));

  }


  return (
<Card className="w-full md:w-full h-full flex flex-col">
  <CardHeader>
    <div className="flex items-center w-full gap-4">
        <Button
          disabled={!browseImagesEnabled}
          onClick={() => browseForImport(false)}
          data-testid="import-images"
        >
          <FontAwesomeIcon
            icon={faFileImage}
            style={{ marginRight: "5px", marginTop: "0px" }}
          />
          {currentFileKey !== "" ? currentFileKey : "Browse"}
        </Button>
        <Button
          variant={"secondary"}
          disabled={!browseImagesEnabled}
          onClick={() => browseForImport(true)}
          data-testid="import-folders"
          title="Import every image in one or more folders; each folder is one dataset"
        >
          <FontAwesomeIcon
            icon={faFolderOpen}
            style={{ marginRight: "5px", marginTop: "0px" }}
          />
          Folders
        </Button>
        <TooltipProvider>
          <Tooltip>
            <TooltipTrigger>
              <Button variant={"secondary"}
                disabled={!browseImagesEnabled}
                onClick={browseToSetProcessingFolder}
              >
                <FontAwesomeIcon
                  icon={faFolder}
                  style={{ marginRight: "5px", marginTop: "0px" }}
                />
                {processingDir !== "" ? getReducedProcessingDir(processingDir) : "Processing Folder"}
              </Button>
            </TooltipTrigger>
            <TooltipContent>
              <p>
                Set the folder where processing files are stored (also the Pipeline tab's Output). <br/>
                Each import and pipeline run makes its own dv_&lt;time&gt; folder in it.<br/>
                Current directory: {processingDir === "" ? "None"  : processingDir}
              </p>
            </TooltipContent>
          </Tooltip>
        </TooltipProvider>
        <Button
          disabled={!browseImagesEnabled || blocked !== null}
          onClick={importInputs}
          title={blocked ?? "Import the images here, to run steps in this view (a pipeline run imports them itself)"}
          data-testid="import-run"
        >
          <FontAwesomeIcon icon={faDownload} style={{ marginRight: "5px", marginTop: "0px" }} />
          Import
        </Button>
      <div className="ml-auto">
        <a
          href="src/assets/documentation/_build/html/docs/importing_data.html"
          target="_blank"
        >
          <Button variant={"secondary"}>
            <FontAwesomeIcon
              icon={faFileText}
              style={{ marginRight: "5px", marginTop: "0px" }}
            />
            Documentation
          </Button>
        </a>
      </div>
    </div>
    <div className="space-y-1">
      <Label>Advanced Options</Label>
      <Input
        value={advancedOptions}
        onChange={(e) => setAdvancedOptions(e.target.value)}
        placeholder="See Documentation for full list of options"
      />
    </div>
    {waitingForFolder && (
      <p className="text-xs text-amber-500" data-testid="import-needs-folder">
        Choose a processing folder to import {imageDirs.length === 1 ? "the image" : "the images"}, or run the pipeline.
      </p>
    )}
    {processedBy && <ProcessedByPanel processedBy={processedBy} />}
  </CardHeader>

  <CardContent className="flex-1 flex flex-col overflow-y-hidden">
    <Card
      className={
        status === Status.Loading ? "flex-1 flex flex-col overflow-y-hidden custom-scrollbar border border-foreground" :
        status === Status.Default ? "flex-1 flex flex-col overflow-y-hidden custom-scrollbar border" : "flex-1 flex flex-col overflow-y-scroll custom-scrollbar border border-red-500"
      }
    >
      <CardHeader>
        <CardDescription>DIALS Output</CardDescription>
      </CardHeader>
      <CardContent className="flex-1 overflow-y-scroll">
        {status === Status.Loading ? (
          <div
            style={{ opacity: 0.5 }}
            dangerouslySetInnerHTML={{ __html: log }}
          />
        ) : (
          <div dangerouslySetInnerHTML={{ __html: log }} />
        )}
      </CardContent>
    </Card>
  </CardContent>

  <CardFooter />
</Card>


  )
}
