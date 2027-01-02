import { test, expect } from "@playwright/test";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const DATA_DIR = path.join(__dirname, "data");
const NXS_PATH = path.join(DATA_DIR, "sxd_nacl_run.nxs");
const NXS_URL = "https://zenodo.org/records/4415768/files/sxd_nacl_run.nxs";
const SERVER_PORT = process.env.DIFFRAVIEW_E2E_SERVER_PORT ?? "50010";

test.beforeAll(async () => {
  fs.mkdirSync(DATA_DIR, { recursive: true });
  if (!fs.existsSync(NXS_PATH)) {
    const response = await fetch(NXS_URL);
    fs.writeFileSync(NXS_PATH, Buffer.from(await response.arrayBuffer()));
  }
});

test("import SXD NaCl: Browse button shows filename and log is populated", async ({
  page,
}) => {
  await page.goto(`/?port=${SERVER_PORT}`);
  // No dataset left open by an earlier test (a reload restores it)
  await page.evaluate((port) => new Promise<void>((resolve) => {
    const ws = new WebSocket(`ws://127.0.0.1:${port}/`);
    ws.onopen = () => {
      ws.send(JSON.stringify({ channel: "server", type: "file.close_all", payload: {} }));
      resolve();
    };
  }), SERVER_PORT);

  // Import is in the Details view (Browse button starts enabled)
  await page.getByTestId("algorithm-view-details").click();
  await expect(page.getByRole("button", { name: "Browse" })).toBeVisible();

  // Before anything is loaded only the viewers every mode has are offered
  await expect(page.getByRole("tab", { name: "Detector Space", exact: true })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Reciprocal Space" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Experiment Planner" })).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "Integration Profiler" })).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "Import", exact: true })).toBeVisible();
  for (const step of ["Find Spots", "Index", "Refine", "Integrate"]) {
    await expect(page.getByRole("tab", { name: step, exact: true })).toHaveCount(0);
  }
  // (viewer panels stay mounted, hidden, so count visible labels only)
  const linePlotAxis = page.locator("svg").getByText("ToF (usec)").filter({ visible: true });
  await expect(linePlotAxis).toHaveCount(0);

  // Allow time for all four viewer iframes to load and register their
  // WebSocket connections with the server. clear_experiment() requires all
  // five connections (gui + 4 viewers) to be present before import can run.
  await page.waitForTimeout(2000);

  // Inject the import message from within the browser using its native
  // WebSocket. Returning a Promise ensures page.evaluate only resolves once
  // the connection is open and the message has been sent. The server responds
  // to the registered gui connection, so React state updates and the UI
  // re-renders normally.
  await page.evaluate(({ nxsPath, port }) => {
    return new Promise<void>((resolve, reject) => {
      const ws = new WebSocket(`ws://127.0.0.1:${port}/`);
      ws.onopen = () => {
        ws.send(
          JSON.stringify({
            channel: "server",
            type: "workflow.run",
            payload: { step: "import", filenames: [nxsPath], backend: "DIALS" },
          })
        );
        resolve();
      };
      ws.onerror = (e) => reject(new Error(`WebSocket error: ${e}`));
    });
  }, { nxsPath: NXS_PATH, port: SERVER_PORT });

  // After a successful import, currentFileKey is set to the filename and
  // replaces the "Browse" label on the button.
  await expect(
    page.getByRole("button", { name: "sxd_nacl_run.nxs" })
  ).toBeVisible({ timeout: 120_000 });

  // A TOF dataset offers the planner and profiler in the Utils menu, as tabs
  // only once opened there
  await expect(page.getByRole("tab", { name: "Experiment Planner" })).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "Integration Profiler" })).toHaveCount(0);
  await page.getByRole("menuitem", { name: "Utils" }).click();
  await expect(page.getByTestId("open-experiment_planner")).toBeVisible();
  await expect(page.getByTestId("open-integration_profiler")).toBeVisible();
  await page.keyboard.press("Escape");
  for (const step of ["Find Spots", "Index", "Refine", "Integrate"]) {
    await expect(page.getByRole("tab", { name: step, exact: true })).toBeVisible();
  }
  await expect(linePlotAxis.first()).toBeVisible();

  // TOF pipelines: the TOF template only, its corrections and no xia2 options
  await page.getByTestId("algorithm-view-pipeline").click();
  await page.getByTestId("load-pipeline").click();
  await expect(page.getByTestId("template-xia2_dials")).toBeDisabled();
  await page.getByTestId("template-tof_dials").click();
  await page.getByTestId("input-parameters").click();
  await expect(page.getByTestId("tof-corrections")).toBeVisible();
  await expect(page.getByTestId("tof-export")).toBeVisible();
  await page.getByTestId("tof-export-format").selectOption("mtz");
  await expect(page.locator("#determine-symmetry")).toHaveCount(0);
  await page.getByTestId("tof-incident-spectrum").click();
  await expect(page.getByTestId("tof-incidentRun")).toBeVisible();
  await page.getByTestId("pipeline-graph-tab").click();
  for (const node of ["integrate", "cosym", "lambda_norm", "scale", "export_scaled"]) {
    await expect(page.getByTestId(`graph-node-${node}`)).toBeVisible();
  }

  // The all-Mantid template (if Mantid is here): its own options and export formats
  await page.getByTestId("pipeline-setup-tab").click();
  await page.getByTestId("load-pipeline").click();
  const mantidOnly = page.getByTestId("template-tof_mantid_only");
  if (await mantidOnly.isEnabled()) {
    await mantidOnly.click();
    await expect(page.getByTestId("tof-mantid")).toBeVisible();
    await expect(page.getByTestId("tof-corrections-mantid")).toBeVisible();
    await expect(page.getByTestId("tof-export-format")).toHaveValue("shelx");
    await page.getByTestId("tof-export-format").selectOption("jana");
    await page.getByTestId("tof-mantid-index-runs").selectOption("global");
    await page.getByTestId("tof-mantid-calibrate").click();
  } else {
    await page.keyboard.press("Escape");
  }
  await page.getByTestId("algorithm-view-details").click();

  // The log card should not have a red border (import did not fail)
  await expect(
    page.locator(".custom-scrollbar").filter({ hasText: "DIALS Output" })
  ).not.toHaveClass(/border-red-500/);
});
