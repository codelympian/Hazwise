import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests against a running stack (ADR-061): API, worker and frontend are
 * started first (`make e2e` locally, the e2e job in CI), with LLM_PROVIDER=mock.
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 180_000, // the run is a worker job; CI runners are slow
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0, // a retry would hide a flaky test; a failure should be looked at
  forbidOnly: Boolean(process.env.CI),
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "chromium",
      // Locally, E2E_CHANNEL=msedge uses the installed Edge instead of a downloaded browser.
      use: { ...devices["Desktop Chrome"], channel: process.env.E2E_CHANNEL || undefined },
    },
  ],
});
