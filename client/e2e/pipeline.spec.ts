import { test, expect, Page } from "@playwright/test";
import fs from "fs";
import os from "os";
import path from "path";
import { fileURLToPath } from "url";

// Build a pipeline in the graph, check the algorithm tabs follow it, run it
// and open its dataset from Pipeline Output. Needs the centroid_test_data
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

async function tabNames(page: Page): Promise<string[]> {
  const list = page.getByRole("tablist").filter({ has: algorithmTab(page, "Pipeline Setup") });
  const tabs = list.getByRole("tab");
  return (await tabs.allInnerTexts()).map((t) => t.trim());
}

test("a pipeline built in the graph sets the tabs, runs and opens from Pipeline Output", async ({ page }) => {
  test.setTimeout(600_000);
  await page.goto(`/?port=${SERVER_PORT}`);
  await expect(page.getByRole("button", { name: "Browse" })).toBeVisible();

  // Before import: Import and Pipeline Setup; the graph and output viewers
  await expect(algorithmTab(page, "Import")).toBeVisible();
  await expect(algorithmTab(page, "Pipeline Setup")).toBeVisible();
  await expect(page.getByTestId("pipeline-graph-tab")).toBeVisible();
  await expect(page.getByTestId("pipeline-output-tab")).toBeVisible();
  await expect(algorithmTab(page, "Find Spots")).toHaveCount(0);

  await algorithmTab(page, "Pipeline Setup").click();
  await page.getByTestId("new-pipeline").click();
  await page.getByTestId("pipeline-graph-tab").click();
  await expect(page.getByTestId("graph-node-find_spots")).toBeVisible();

  // Still no step tabs until data is imported
  await expect(algorithmTab(page, "Find Spots")).toHaveCount(0);

  await page.waitForTimeout(2000);
  const images = fs.readdirSync(imageDir).sort().map((n) => path.join(imageDir, n));
  await sendToServer(page, "workflow.run", { step: "import", filenames: images, backend: "DIALS" });
  await expect(algorithmTab(page, "Find Spots")).toBeVisible({ timeout: 120_000 });
  await expect(algorithmTab(page, "Index")).toHaveCount(0);

  // Import shows the images; back to the graph. Drag from Find Spots' output to empty canvas, then pick Index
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
  await expect(algorithmTab(page, "Index")).toBeVisible();
  expect(await tabNames(page)).toEqual(["Import", "Pipeline Setup", "Find Spots", "Index"]);

  // Clicking a node opens its tab
  await page.getByTestId("graph-node-index").locator("rect").nth(1).click();
  await expect(algorithmTab(page, "Index")).toHaveAttribute("data-state", "active", { timeout: 10_000 });

  // Removing a node removes its tab
  await page.getByTestId("graph-node-delete-index").click({ timeout: 10_000 });
  await expect(algorithmTab(page, "Index")).toHaveCount(0);
  await output.hover();
  await page.mouse.down();
  await page.mouse.move(box.x - 100, box.y + 120, { steps: 5 });
  await page.mouse.up();
  await page.getByTestId("node-picker").getByRole("button", { name: "Index (DIALS)" }).click();
  await expect(algorithmTab(page, "Index")).toBeVisible();

  // Run it
  await algorithmTab(page, "Pipeline Setup").click();
  await sendToServer(page, "pipeline.browse", { field: "imageDirs", paths: [imageDir] });
  await sendToServer(page, "pipeline.browse", { field: "workDir", paths: [workDir] });
  await expect(page.getByText(workDir)).toBeVisible();
  // A server that ran pipelines before still follows its last run
  const detach = page.getByRole("button", { name: "Detach" });
  if (await detach.isVisible()) await detach.click();
  await expect(page.getByTestId("run-state")).toHaveCount(0);
  await page.getByTestId("run-pipeline").click();
  await expect(page.getByTestId("run-state")).toHaveText("Finished", { timeout: 300_000 });

  // Open its dataset from Pipeline Output
  await page.getByTestId("pipeline-output-tab").click();
  const row = page.getByTestId("output-row").first();
  await expect(row).toBeVisible({ timeout: 60_000 });
  await row.click({ button: "right", position: { x: 20, y: 5 } });
  await page.getByTestId("open-dataset").click();
  await expect(algorithmTab(page, "Index")).toBeEnabled({ timeout: 120_000 });
  expect(await tabNames(page)).toEqual(["Import", "Pipeline Setup", "Find Spots", "Index"]);
});
