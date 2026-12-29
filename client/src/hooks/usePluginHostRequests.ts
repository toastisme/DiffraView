import { useEffect, useRef } from "react";
import { usePluginContext } from "@/contexts/PluginContext";
import { useRootContext } from "@/contexts/RootContext";
import { useImportContext } from "@/contexts/ImportContext";
import { NodeAnnotation, usePipelineContext } from "@/contexts/pipeline/PipelineContext";
import { serverMessage, ServerRequestType } from "@/lib/protocol";

// The messages a loaded plugin's pages and DiffraView exchange by
// postMessage (README "Plugins"). Plugin pages are served from
// PluginManager's own origin and can't reach this server's WebSocket; only
// messages from that origin are accepted, and DiffraView posts only to
// iframes from it.
//
// From the plugin, {channel: "diffraview_plugin", command, ...}:
//   open_processing_folder {folder}
//   pipeline.hello: send the pipeline messages below now
//   pipeline.annotate {nodes: {id: NodeAnnotation}}
//   pipeline.set_plugin_data {data}: kept in pipeline.ui.plugins[<plugin name>]
//   pipeline.select_node {node}
//   pipeline.run {models, predictSamples}: run with Pipeline Setup's inputs
//   pipeline.cancel
// To the plugin: pipeline.graph, pipeline.status, pipeline.results.
export function usePluginHostRequests() {
  const { pluginOrigin, pluginName, selectPlugin } = usePluginContext();
  const { serverWS } = useRootContext();
  const { setBrowseImagesEnabled, softwareBackend } = useImportContext();
  const {
    pipeline, selectedNodeId, setSelectedNodeId, nodeTypes, running, imageDirs, workDir, host,
    processingInputs, run, activeStep, datasets, error, stepResults, summary, setAnnotations,
    runPayload, pipelineLoads, editPipeline,
  } = usePipelineContext();

  const messages = {
    graph: {
      command: "pipeline.graph",
      pipeline,
      pipelineLoads,
      selectedNode: selectedNodeId,
      nodeTypes,
      running,
      setup: { imageDirs, workDir, host, processingInputs },
    },
    status: { command: "pipeline.status", run, activeStep, datasets, error },
    results: { command: "pipeline.results", stepResults, summary },
  };
  const latest = useRef(messages);
  latest.current = messages;
  const payload = useRef(runPayload);
  payload.current = runPayload;

  const post = (message: object, target?: MessageEventSource | null) => {
    if (!pluginOrigin) return;
    const data = { channel: "diffraview_plugin", ...message };
    if (target) {
      (target as Window).postMessage(data, pluginOrigin);
      return;
    }
    document.querySelectorAll("iframe").forEach((frame) => {
      try {
        if (new URL(frame.src).origin === pluginOrigin) {
          frame.contentWindow?.postMessage(data, pluginOrigin);
        }
      } catch {
        // iframe without a URL
      }
    });
  };

  useEffect(() => post(messages.graph), [
    pluginOrigin, pipeline, pipelineLoads, selectedNodeId, nodeTypes, running, imageDirs, workDir, host, processingInputs,
  ]);
  useEffect(() => post(messages.status), [pluginOrigin, run, activeStep, datasets, error]);
  useEffect(() => post(messages.results), [pluginOrigin, stepResults, summary]);
  useEffect(() => {
    if (!pluginOrigin) setAnnotations({});
  }, [pluginOrigin]);

  useEffect(() => {
    if (!pluginOrigin) return;
    const send = (type: ServerRequestType, body?: Record<string, unknown>) => serverWS.current?.send(serverMessage(type, body));

    const onMessage = (event: MessageEvent) => {
      if (event.origin !== pluginOrigin) return;
      const data = event.data;
      if (data?.channel !== "diffraview_plugin") return;
      switch (data.command) {
        case "open_processing_folder":
          if (typeof data.folder !== "string" || !data.folder) return;
          selectPlugin(null);
          setBrowseImagesEnabled(false);
          send("file.open_processing_folder", { paths: [data.folder], backend: softwareBackend, args: {} });
          return;
        case "pipeline.hello":
          Object.values(latest.current).forEach((message) => post(message, event.source));
          return;
        case "pipeline.annotate":
          setAnnotations(annotationsFrom(data.nodes));
          return;
        case "pipeline.set_plugin_data":
          if (!pluginName) return;
          editPipeline((p) => {
            const plugins = { ...((p.ui?.plugins as Record<string, unknown>) ?? {}) };
            if (data.data == null) delete plugins[pluginName];
            else plugins[pluginName] = data.data;
            return { ...p, ui: { ...p.ui, plugins } };
          });
          return;
        case "pipeline.select_node":
          setSelectedNodeId(typeof data.node === "string" ? data.node : null);
          return;
        case "pipeline.run":
          send("pipeline.run", {
            ...payload.current(),
            models: stringMap(data.models),
            predictSamples: Number(data.predictSamples) || 1,
          });
          return;
        case "pipeline.cancel":
          send("pipeline.cancel");
          return;
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [pluginOrigin, pluginName, selectPlugin, serverWS, setBrowseImagesEnabled, softwareBackend]);
}

function stringMap(value: unknown): Record<string, string> {
  if (!value || typeof value !== "object") return {};
  return Object.fromEntries(
    Object.entries(value).filter(([, v]) => typeof v === "string" && v)
  ) as Record<string, string>;
}

function annotationsFrom(value: unknown): Record<string, NodeAnnotation> {
  if (!value || typeof value !== "object") return {};
  const result: Record<string, NodeAnnotation> = {};
  for (const [id, note] of Object.entries(value as Record<string, any>)) {
    if (!note || typeof note !== "object") continue;
    const links: Record<string, string[]> = {};
    for (const [target, metrics] of Object.entries(note.metricLinks ?? {})) {
      if (Array.isArray(metrics)) links[target] = metrics.filter((m) => typeof m === "string");
    }
    result[id] = {
      optimised: note.optimised === true,
      model: typeof note.model === "string" ? note.model : undefined,
      metricLinks: links,
    };
  }
  return result;
}
