import { test, expect, Page } from "@playwright/test";
import fs from "fs";
import os from "os";
import path from "path";
import { fileURLToPath } from "url";

// A TOF pipeline's nodes each have a Details tab, and the running node's tab
// shows as loading. Uses the SXD NaCl run import.spec.ts downloads, and the
// tof_dials template less lambda_norm and scale (one run can't be scaled).
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const NXS_PATH = path.join(__dirname, "data", "sxd_nacl_run.nxs");
const NXS_URL = "https://zenodo.org/records/4415768/files/sxd_nacl_run.nxs";
const TEMPLATE = path.join(__dirname, "..", "..", "src", "diffraview", "pipeline", "templates", "tof_dials.json");
const SERVER_PORT = process.env.DIFFRAVIEW_E2E_SERVER_PORT ?? "50010";

let workDir = "";
let graphPath = "";

test.beforeAll(async () => {
  fs.mkdirSync(path.dirname(NXS_PATH), { recursive: true });
  if (!fs.existsSync(NXS_PATH)) {
    const response = await fetch(NXS_URL);
    fs.writeFileSync(NXS_PATH, Buffer.from(await response.arrayBuffer()));
  }
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "diffraview-e2e-tof-"));
  workDir = path.join(root, "work");
  graphPath = path.join(root, "tof.json");
  const graph = JSON.parse(fs.readFileSync(TEMPLATE, "utf8"));
  const dropped = new Set(["lambda_norm", "scale"]);
  graph.nodes = graph.nodes.filter((n: { id: string }) => !dropped.has(n.id));
  graph.edges = graph.edges.filter(
    (e: { source: string; target: string }) => !dropped.has(e.source) && !dropped.has(e.target)
  );
  for (const slot of ["experiments", "reflections"]) {
    graph.edges.push({ source: "cosym", source_slot: slot, target: "export_scaled", target_slot: slot });
  }
  fs.writeFileSync(graphPath, JSON.stringify(graph));
});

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

const view = (page: Page, name: "pipeline" | "details") => page.getByTestId(`algorithm-view-${name}`).click();

test("a TOF pipeline's nodes have Details tabs, loading while they run", async ({ page }) => {
  test.setTimeout(600_000);
  await page.goto(`/?port=${SERVER_PORT}`);
  // No dataset left open by an earlier test (a reload restores it)
  await sendToServer(page, "file.close_all", {});
  await expect(page.getByTestId("pipeline-setup-tab")).toBeVisible();
  await page.waitForTimeout(2000);

  // Images and processing folder (imported by the run); the graph is for TOF
  // data, so the graph's data type and the Details tabs are TOF's before import
  await sendToServer(page, "pipeline.browse", { field: "imageDirs", paths: [NXS_PATH] });
  await sendToServer(page, "pipeline.browse", { field: "workDir", paths: [workDir] });
  await sendToServer(page, "pipeline.load_graph", { paths: [graphPath] });
  await page.getByTestId("pipeline-graph-tab").click();
  await expect(page.getByTestId("pipeline-data-type")).toHaveText("Time of flight");
  await view(page, "details");

  // A tab per node, in the pipeline's order
  const tabs = ["tab-find-spots", "tab-index", "tab-refine", "tab-integrate", "tab-cosym", "tab-export"];
  for (const id of tabs) await expect(page.getByTestId(id)).toBeVisible({ timeout: 30_000 });
  const order = await page.locator('[data-testid^="tab-"]').evaluateAll(
    (els) => els.map((e) => e.getAttribute("data-testid"))
  );
  expect(order.filter((id) => tabs.includes(id!))).toEqual(tabs);

  // A Details tab edit goes to its node; the corrections are Pipeline Setup's
  await page.getByTestId("tab-find-spots").click();
  await page.getByPlaceholder("3.0", { exact: true }).fill("4.0");
  await view(page, "pipeline");
  await page.getByRole("tab", { name: "Pipeline", exact: true }).click();
  await page.getByTestId("input-parameters").click();
  await page.getByTestId("tof-lorentz").click();

  // Run it: the running node's tab shows its spinner
  await view(page, "pipeline");
  await expect(page.getByTestId("run-pipeline")).toBeEnabled({ timeout: 60_000 });
  const detach = page.getByRole("button", { name: "Detach" });
  if (await detach.isVisible()) await detach.click();
  await page.getByTestId("run-pipeline").click();
  await view(page, "details");
  await expect(
    page.getByTestId("tab-integrate").getByLabel("Loading Spinner")
  ).toBeVisible({ timeout: 180_000 });

  await view(page, "pipeline");
  await expect(page.getByTestId("run-progress")).toHaveAttribute("data-state", "finished", { timeout: 300_000 });
  const runs = fs.readdirSync(workDir).filter((n) => fs.existsSync(path.join(workDir, n, ".diffraview")));
  const runDir = path.join(workDir, runs[runs.length - 1], ".diffraview");
  const spec = JSON.parse(fs.readFileSync(path.join(runDir, fs.readdirSync(runDir)[0], "spec.json"), "utf8"));
  const findSpots = spec.pipeline.nodes.find((n: { id: string }) => n.id === "find_spots");
  expect(findSpots.params).toEqual({ sigma_strong: "4.0" });
  expect(spec.inputs.tofCorrections["corrections.lorentz"]).toBe("True");
  await view(page, "details");
  await page.getByTestId("tab-integrate").click();
  await page.getByRole("button", { name: "Apply Corrections" }).click();
  await expect(page.locator("#lorentz")).toHaveAttribute("data-state", "checked");
  // Edited in the tab, they change in Pipeline Setup
  await page.locator("#lorentz").click();
  await page.keyboard.press("Escape");
  await view(page, "pipeline");
  await page.getByRole("tab", { name: "Pipeline", exact: true }).click();
  await expect(page.getByTestId("tof-lorentz")).toHaveAttribute("data-state", "unchecked");

  // The step tabs show each node's log, and no spinner once done
  await view(page, "details");
  await expect(page.getByTestId("tab-cosym").getByLabel("Loading Spinner")).toHaveCount(0);
  await page.getByTestId("tab-cosym").click();
  await expect(page.getByTestId("step-tab-cosym")).toContainText("dials.symmetry");
  await page.getByTestId("tab-export").click();
  await expect(page.getByTestId("step-tab-export_scaled")).toContainText("exported.hkl");
});
