import { test, expect, Page } from "@playwright/test";
import fs from "fs";
import os from "os";
import path from "path";
import { fileURLToPath } from "url";

// Build a pipeline in the graph, check the algorithm tabs follow it, run it
// and open its dataset from Pipeline Report. Needs the centroid_test_data
// images the pytest suite downloads (tests/data/dials_data).
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const CENTROID_DIR = path.join(__dirname, "..", "..", "tests", "data", "dials_data", "centroid_test_data");
const SERVER_PORT = process.env.DIFFRAVIEW_E2E_SERVER_PORT ?? "50010";

let imageDir = "";
let workDir = "";

test.beforeAll(() => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "diffraview-e2e-"));
  imageDir = path.join(root, "images");
  workDir = path.join(root, "work");
  fs.mkdirSync(imageDir);
  for (const name of fs.readdirSync(CENTROID_DIR).filter((n) => /^centroid_\d+\.cbf$/.test(n))) {
    fs.copyFileSync(path.join(CENTROID_DIR, name), path.join(imageDir, name));
  }
});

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

const algorithmTab = (page: Page, name: string) => page.getByRole("tab", { name, exact: true });

const view = (page: Page, name: "pipeline" | "details") => page.getByTestId(`algorithm-view-${name}`).click();

// The Details view's step tabs
async function tabNames(page: Page): Promise<string[]> {
  await view(page, "details");
  const list = page.getByRole("tablist").filter({ has: algorithmTab(page, "Import") });
  const tabs = list.getByRole("tab");
  return (await tabs.allInnerTexts()).map((t) => t.trim());
}

test("a pipeline built in the graph sets the tabs, runs and opens from Pipeline Report", async ({ page }) => {
  test.setTimeout(600_000);
  await page.goto(`/?port=${SERVER_PORT}`);
  // No dataset left open by an earlier test (a reload restores it)
  await sendToServer(page, "file.close_all", {});
  await expect(page.getByTestId("pipeline-setup-tab")).toBeVisible();

  // The Pipeline view first: Pipeline Setup, the graph and the output
  await expect(algorithmTab(page, "Pipeline")).toBeVisible();
  await expect(page.getByTestId("pipeline-graph-tab")).toBeVisible();
  await expect(page.getByTestId("pipeline-output-tab")).toBeVisible();
  await expect(algorithmTab(page, "Import")).toHaveCount(0);
  // Details before import: Import only
  await view(page, "details");
  await expect(algorithmTab(page, "Import")).toBeVisible();
  await expect(algorithmTab(page, "Pipeline")).toHaveCount(0);
  await expect(algorithmTab(page, "Find Spots")).toHaveCount(0);

  await view(page, "pipeline");
  await algorithmTab(page, "Pipeline").click();
  await page.getByTestId("new-pipeline").click();
  await page.getByTestId("pipeline-graph-tab").click();
  await expect(page.getByTestId("graph-node-find_spots")).toBeVisible();

  // Each node has its tab at once, open before data is imported
  expect(await tabNames(page)).toEqual(["Import", "Find Spots"]);
  await expect(algorithmTab(page, "Find Spots")).toBeEnabled();

  await page.waitForTimeout(2000);
  const images = fs.readdirSync(imageDir).sort().map((n) => path.join(imageDir, n));
  await sendToServer(page, "workflow.run", { step: "import", filenames: images, backend: "DIALS" });
  await expect(algorithmTab(page, "Find Spots")).toBeEnabled({ timeout: 120_000 });
  await expect(algorithmTab(page, "Index")).toHaveCount(0);

  // The imported images are what a run processes
  await view(page, "pipeline");
  await algorithmTab(page, "Pipeline").click();
  await expect(page.getByTestId("image-inputs")).toContainText(`${imageDir} (${images.length} images)`);

  // Import shows the images; back to the graph. Drag from Find Spots' output to empty canvas, then pick Index
  await view(page, "pipeline");
  await page.getByTestId("pipeline-graph-tab").click();
  const output = page.getByTestId("graph-node-output-find_spots");
  const box = (await output.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x - 100, box.y + 120, { steps: 5 });
  await page.mouse.up();
  await page.getByTestId("node-picker").getByRole("button", { name: "Index (DIALS)" }).click();
  await expect(page.getByTestId("graph-node-index")).toBeVisible();
  await expect(page.getByTestId("graph-link-find_spots-index")).toHaveCount(1);
  expect(await tabNames(page)).toEqual(["Import", "Find Spots", "Index"]);

  // Clicking a node picks its tab
  await view(page, "pipeline");
  await page.getByTestId("graph-node-index").locator("rect").nth(1).click();
  await view(page, "details");
  await expect(algorithmTab(page, "Index")).toHaveAttribute("data-state", "active", { timeout: 10_000 });

  // Removing a node removes its tab
  await view(page, "pipeline");
  await page.getByTestId("graph-node-delete-index").click({ timeout: 10_000 });
  expect(await tabNames(page)).toEqual(["Import", "Find Spots"]);
  await view(page, "pipeline");
  await output.hover();
  await page.mouse.down();
  await page.mouse.move(box.x - 100, box.y + 120, { steps: 5 });
  await page.mouse.up();
  await page.getByTestId("node-picker").getByRole("button", { name: "Index (DIALS)" }).click();
  await expect(page.getByTestId("graph-node-index")).toBeVisible();

  // Run it
  await algorithmTab(page, "Pipeline").click();
  await sendToServer(page, "pipeline.browse", { field: "imageDirs", paths: [imageDir] });
  await sendToServer(page, "pipeline.browse", { field: "workDir", paths: [workDir] });
  await expect(page.getByText(workDir)).toBeVisible();
  // The images imported above: the tabs know the experiment type
  await view(page, "details");
  await expect(algorithmTab(page, "Find Spots")).toBeEnabled({ timeout: 120_000 });
  await view(page, "pipeline");
  await expect(page.getByTestId("run-pipeline")).toBeEnabled({ timeout: 60_000 });
  // A server that ran pipelines before still follows its last run
  const detach = page.getByRole("button", { name: "Detach" });
  if (await detach.isVisible()) await detach.click();
  await expect(page.getByTestId("run-progress")).toHaveCount(0);
  await page.getByTestId("run-pipeline").click();
  await expect(page.getByTestId("run-progress")).toHaveAttribute("data-state", "finished", { timeout: 300_000 });
  // Its dataset was opened as it ran
  expect(await tabNames(page)).toEqual(["Import", "Find Spots", "Index"]);
  await expect(algorithmTab(page, "Index")).toBeEnabled({ timeout: 60_000 });
  await view(page, "pipeline");

  // Open its dataset from Pipeline Report
  await page.getByTestId("pipeline-output-tab").click();
  const row = page.getByTestId("output-row").first();
  await expect(row).toBeVisible({ timeout: 60_000 });
  await row.click({ button: "right", position: { x: 20, y: 5 } });
  await page.getByTestId("open-dataset").click();
  // Opening switches to the Details view
  await expect(algorithmTab(page, "Index")).toBeEnabled({ timeout: 120_000 });
  expect(await tabNames(page)).toEqual(["Import", "Find Spots", "Index"]);
});

test("Load Pipeline offers xia2 templates, then a file", async ({ page }) => {
  await page.goto(`/?port=${SERVER_PORT}`);
  // No dataset left open by an earlier test (a reload restores it)
  await sendToServer(page, "file.close_all", {});
  await expect(page.getByTestId("pipeline-setup-tab")).toBeVisible();
  await page.getByTestId("load-pipeline").click();
  const items = page.getByTestId("load-pipeline-menu").getByRole("button");
  await expect(items.first()).toContainText("xia2 DIALS");
  await expect(items.last()).toHaveText("From file…");
  await expect(page.getByTestId("template-xia2_xds")).toContainText("xia2 XDS");

  await page.getByTestId("template-xia2_dials").click();
  await expect(page.getByTestId("load-pipeline-menu")).toHaveCount(0);
  await page.getByTestId("pipeline-graph-tab").click();
  for (const node of ["find_spots", "index", "refine", "integrate", "symmetry", "scale", "export_scaled"]) {
    await expect(page.getByTestId(`graph-node-${node}`)).toBeVisible();
  }

  // xia2 3dii: XDS to scaling, no refinement, then CCP4 (or DIALS) export
  await page.getByTestId("pipeline-setup-tab").click();
  await page.getByTestId("load-pipeline").click();
  await page.getByTestId("template-xia2_xds").click();
  await page.getByTestId("pipeline-graph-tab").click();
  await expect(page.getByTestId("graph-node-refine")).toHaveCount(0);
  await expect(page.getByTestId("graph-node-scale")).toContainText("XDS");
  await view(page, "details");
  await view(page, "pipeline");
  await expect(page.getByTestId("graph-node-scale")).toContainText("XDS");
  await expect(page.getByTestId("graph-node-export_scaled")).toContainText(/CCP4|DIALS/);
});

test("Import needs a processing folder, then imports on Import", async ({ page }) => {
  test.setTimeout(300_000);
  await page.goto(`/?port=${SERVER_PORT}`);
  // No dataset left open by an earlier test (a reload restores it)
  await sendToServer(page, "file.close_all", {});
  await expect(page.getByTestId("pipeline-setup-tab")).toBeVisible();
  await page.waitForTimeout(2000); // the viewers connect
  await view(page, "details");
  const image = path.join(imageDir, fs.readdirSync(imageDir).filter((n) => n.endsWith(".cbf")).sort()[0]);
  await sendToServer(page, "file.set_processing_dir", { path: "" });
  await sendToServer(page, "pipeline.browse", { field: "importImages", paths: [image] });
  await expect(page.getByTestId("import-needs-folder")).toBeVisible();
  const folder = path.join(workDir, "import");
  fs.mkdirSync(folder, { recursive: true });
  await expect(page.getByTestId("import-run")).toBeDisabled();
  await sendToServer(page, "file.set_processing_root", { paths: [folder] });
  await expect(page.getByTestId("import-needs-folder")).toHaveCount(0);
  // Not imported until Import
  await page.waitForTimeout(2000);
  expect(fs.readdirSync(folder).filter((n) => n.startsWith("dv_"))).toHaveLength(0);
  await page.getByTestId("import-run").click();
  await expect.poll(() => fs.readdirSync(folder).filter((n) => n.startsWith("dv_")).length, { timeout: 60_000 }).toBe(1);
  await expect(page.getByTestId("import-images")).toContainText(path.basename(image), { timeout: 120_000 });
  // Pipeline Setup shows what was imported
  await view(page, "pipeline");
  await expect(page.getByTestId("image-inputs")).toContainText(path.basename(image));
});

test("A pipeline saved with its inputs asks to use them when loaded", async ({ page }) => {
  test.setTimeout(300_000);
  const root = path.dirname(workDir);
  const folder = path.join(root, "saved_inputs_work");
  const pipelinePath = path.join(root, "saved_inputs.json");
  const node = (id: string) => ({ id, kind: id, implementation: "dials", params: {}, label: "", ui: {} });
  fs.writeFileSync(pipelinePath, JSON.stringify({
    schema_version: 1, name: "", inputs: {},
    ui: { inputs: { images: [imageDir], processingFolder: folder, host: "local" } },
    nodes: [node("import"), node("find_spots")],
    edges: [{ source: "import", source_slot: "experiments", target: "find_spots", target_slot: "experiments" }],
  }));

  await page.goto(`/?port=${SERVER_PORT}`);
  // No dataset left open by an earlier test (a reload restores it)
  await sendToServer(page, "file.close_all", {});
  await expect(page.getByTestId("pipeline-setup-tab")).toBeVisible();
  await page.waitForTimeout(2000);
  await sendToServer(page, "file.set_processing_dir", { path: "" });
  const setup = page.getByTestId("pipeline-setup");

  // Kept: nothing is set or imported
  await sendToServer(page, "pipeline.load_graph", { paths: [pipelinePath] });
  await expect(page.getByTestId("load-inputs-dialog")).toContainText(imageDir);
  await page.getByTestId("load-inputs-skip").click();
  await expect(page.getByTestId("load-inputs-dialog")).toHaveCount(0);
  await expect(setup).not.toContainText(folder);
  expect(fs.existsSync(folder)).toBe(false);

  // Used: Pipeline Setup's images and folder are set (imported by a run or Import)
  await sendToServer(page, "pipeline.load_graph", { paths: [pipelinePath] });
  await page.getByTestId("load-inputs-use").click();
  await expect(page.getByTestId("image-inputs")).toContainText("images");
  await expect(setup).toContainText(folder);

  // Saving offers to include them
  await page.getByTestId("save-pipeline").click();
  await expect(page.getByTestId("save-pipeline-dialog")).toContainText(folder);
  await expect(page.getByTestId("save-pipeline-inputs")).toBeChecked();
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByTestId("save-pipeline-dialog")).toHaveCount(0);
});

test("Run after a failed run offers to resume from the failed step", async ({ page }) => {
  test.setTimeout(600_000);
  const root = path.dirname(workDir);
  const resumeDir = path.join(root, "resume_work");
  const pipelinePath = path.join(root, "find_index.json");
  const node = (id: string) => ({ id, kind: id, implementation: "dials", params: {}, label: "", ui: {} });
  fs.writeFileSync(pipelinePath, JSON.stringify({
    schema_version: 1, name: "", inputs: {}, ui: {},
    nodes: [node("import"), node("find_spots"), node("index")],
    edges: [
      { source: "import", source_slot: "experiments", target: "find_spots", target_slot: "experiments" },
      { source: "find_spots", source_slot: "experiments", target: "index", target_slot: "experiments" },
      { source: "find_spots", source_slot: "reflections", target: "index", target_slot: "reflections" },
    ],
  }));

  await page.goto(`/?port=${SERVER_PORT}`);
  // No dataset left open by an earlier test (a reload restores it)
  await sendToServer(page, "file.close_all", {});
  await expect(page.getByTestId("pipeline-setup-tab")).toBeVisible();
  await page.waitForTimeout(2000);
  await sendToServer(page, "pipeline.load_graph", { paths: [pipelinePath] });
  await expect(page.getByTestId("pipeline-graph-tab")).toBeVisible();
  await algorithmTab(page, "Pipeline").click();
  await sendToServer(page, "pipeline.browse", { field: "imageDirs", paths: [imageDir] });
  await sendToServer(page, "pipeline.browse", { field: "workDir", paths: [resumeDir] });
  await expect(page.getByTestId("run-pipeline")).toBeEnabled({ timeout: 120_000 });
  const detach = page.getByRole("button", { name: "Detach" });
  if (await detach.isVisible()) await detach.click();

  // Made by the first run (imports make their own folders too)
  const runFolders = () =>
    fs.existsSync(resumeDir) ? fs.readdirSync(resumeDir).filter((n) => n.startsWith("dv_")).length : 0;
  const before = runFolders();

  // A cell the data doesn't have: indexing fails
  await page.getByTestId("input-parameters").click();
  const spaceGroup = page.getByPlaceholder("e.g. P 21 21 21");
  const unitCell = page.getByPlaceholder("a b c alpha beta gamma");
  await spaceGroup.fill("P1");
  await unitCell.fill("10 11 12 90 90 90");
  await page.getByTestId("run-pipeline").click();
  await expect(page.getByTestId("run-progress")).toHaveAttribute("data-state", "failed", { timeout: 300_000 });

  // Fixed, then resumed from indexing in the same folder
  await spaceGroup.fill("");
  await unitCell.fill("");
  await page.getByTestId("run-pipeline").click();
  await expect(page.getByTestId("resume-run-dialog")).toBeVisible();
  await expect(page.getByTestId("run-resume")).toHaveText("Resume from Last Step");
  await expect(page.getByTestId("resume-run-dialog")).toContainText("Index (DIALS)");
  await page.getByTestId("run-resume").click();
  await expect(page.getByTestId("resume-run-dialog")).toHaveCount(0);
  await expect(page.getByTestId("run-progress")).toHaveAttribute("data-state", "finished", { timeout: 300_000 });
  expect(runFolders()).toBe(before + 1);

  // A finished run asks nothing
  await page.getByTestId("run-pipeline").click();
  await expect(page.getByTestId("resume-run-dialog")).toHaveCount(0);
  await expect.poll(runFolders, { timeout: 30_000 }).toBe(before + 2);
  await expect(page.getByTestId("run-progress")).toHaveAttribute("data-state", "finished", { timeout: 300_000 });
});
