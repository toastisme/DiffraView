import { test, expect, Page } from "@playwright/test";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";

// A plugin with an actions page and a viewer tab (fixtures/plugin) and the
// messages it and DiffraView exchange (README "Plugins").
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PLUGIN_DIR = path.join(__dirname, "fixtures", "plugin");
const SERVER_PORT = process.env.DIFFRAVIEW_E2E_SERVER_PORT ?? "50010";

// Sends a message as the GUI would (the server answers the page's connection)
async function sendToServer(page: Page, type: string, payload: Record<string, unknown>) {
  await page.evaluate(
    ({ port, type, payload }) =>
      new Promise<void>((resolve, reject) => {
        const ws = new WebSocket(`ws://127.0.0.1:${port}/`);
        ws.onopen = () => {
          ws.send(JSON.stringify({ channel: "server", type, payload }));
          resolve();
        };
        ws.onerror = (e) => reject(new Error(`WebSocket error: ${e}`));
      }),
    { port: SERVER_PORT, type, payload }
  );
}

test("a plugin's pages get the pipeline, annotate it and run it", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto(`/?port=${SERVER_PORT}`);
  // No dataset left open by an earlier test (a reload restores it)
  await sendToServer(page, "file.close_all", {});
  await expect(page.getByTestId("pipeline-setup-tab")).toBeVisible();

  await page.getByRole("tab", { name: "Pipeline", exact: true }).click();
  await page.getByTestId("new-pipeline").click();
  await page.getByTestId("pipeline-graph-tab").click();
  await expect(page.getByTestId("graph-node-find_spots")).toBeVisible();

  try {
    await page.waitForTimeout(1000);
    await sendToServer(page, "plugin.load", { paths: [PLUGIN_DIR] });

    // The actions page replaces the algorithm panel; the viewers stay, with the plugin's tab
    const actions = page.frameLocator('iframe[src$="/actions.html"]');
    await expect(actions.locator("#nodes")).toHaveText("nodes: import,find_spots", { timeout: 30_000 });

    // The graph moves to the viewers; its annotation is drawn on it
    await page.getByTestId("pipeline-graph-viewer-tab").click();
    const overlay = page.getByTestId("annotation-overlay").filter({ visible: true });
    await expect(overlay).toContainText("FakeModel");
    await expect(overlay).toContainText("f1");

    // Its viewer tab
    await page.getByTestId("plugin-tab-fake").click();
    await expect(page.frameLocator('iframe[src$="/tab.html"]').locator("#selected")).toHaveText("pipeline: yes");

    // A run it asks for reaches the server, and its status comes back
    await actions.locator("#run").click();
    await expect(actions.locator("#error")).toContainText("No images to process.", { timeout: 30_000 });

    // Its own data is kept in the pipeline and comes back with a loaded one
    await actions.locator("#save").click();
    await expect(actions.locator("#data")).toHaveText("data: set loads: 1");
    const file = test.info().outputPath("pipeline.json");
    fs.writeFileSync(file, JSON.stringify({
      nodes: [{ id: "import", kind: "import", implementation: "dials", params: {} }],
      edges: [],
      ui: { plugins: { "Fake Plugin": { note: "from file" } } },
    }));
    await sendToServer(page, "pipeline.load_graph", { paths: [file] });
    await expect(actions.locator("#data")).toHaveText("data: from file loads: 2");
  } finally {
    await sendToServer(page, "plugin.unload", {});
  }

  // Unloaded: the algorithm tabs, no plugin tab, no annotations
  await expect(page.getByTestId("plugin-tab-fake")).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "Pipeline", exact: true })).toBeVisible();
  await expect(page.getByTestId("pipeline-graph-viewer-tab")).toHaveCount(0);
  await page.getByTestId("pipeline-graph-tab").click();
  await expect(page.getByTestId("annotation-overlay")).not.toContainText("FakeModel");
});
