import { defineConfig, devices } from "@playwright/test";

// DIFFRAVIEW_E2E_CLIENT_PORT / DIFFRAVIEW_E2E_SERVER_PORT: run beside an open app
const clientPort = process.env.DIFFRAVIEW_E2E_CLIENT_PORT ?? "50011";

export default defineConfig({
  testDir: "./e2e",
  // Every test is the one GUI client of the same server
  workers: 1,
  timeout: 180_000,
  use: {
    baseURL: `http://localhost:${clientPort}`,
  },
  webServer: {
    command: `npx vite --host localhost --port ${clientPort}`,
    url: `http://localhost:${clientPort}`,
    reuseExistingServer: true,
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
});
