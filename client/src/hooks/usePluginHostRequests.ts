import { useEffect } from "react";
import { usePluginContext } from "@/contexts/PluginContext";
import { useRootContext } from "@/contexts/RootContext";
import { useImportContext } from "@/contexts/ImportContext";
import { serverMessage } from "@/lib/protocol";

// The reverse of usePluginIframeTheme: requests a loaded plugin's iframes may
// make of DiffraView via postMessage (they are served from PluginManager's
// own origin and can't reach this server's WebSocket). Only messages from
// that origin are accepted, and only the commands handled below.
//
//   open_processing_folder {folder}: switch the plugin dropdown to None and
//   open the folder as File > Open Processing Folder would, without its
//   dialog. The folder needs DIALS outputs or a diffraview_state.json.
export function usePluginHostRequests() {
  const { pluginViewerUrl, pluginActionsUrl, selectPlugin } = usePluginContext();
  const { serverWS } = useRootContext();
  const { setBrowseImagesEnabled, softwareBackend } = useImportContext();

  useEffect(() => {
    const pluginUrl = pluginViewerUrl ?? pluginActionsUrl;
    if (!pluginUrl) return;
    const pluginOrigin = new URL(pluginUrl).origin;

    const onMessage = (event: MessageEvent) => {
      if (event.origin !== pluginOrigin) return;
      const data = event.data;
      if (data?.channel !== "diffraview_plugin") return;
      if (data.command === "open_processing_folder" && typeof data.folder === "string" && data.folder) {
        selectPlugin(null);
        setBrowseImagesEnabled(false);
        serverWS.current?.send(
          serverMessage("file.open_processing_folder", {
            paths: [data.folder],
            backend: softwareBackend,
            args: {},
          })
        );
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [pluginViewerUrl, pluginActionsUrl, selectPlugin, serverWS, setBrowseImagesEnabled, softwareBackend]);
}
