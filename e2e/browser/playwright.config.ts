// The sending dashboard in a real browser, against the running harness (specs/001-sending-e2e-harness, US5).
// Run with e2e\harness.cmd test browser (or `npm test` here once the harness is up).
import { defineConfig, devices } from "@playwright/test"

const runDir = process.env.E2E_RUN_DIR ?? "../.state/runs/manual"

export default defineConfig({
  testDir: "./tests",
  outputDir: `${runDir}/browser/test-results`,
  reporter: [["list"], ["html", { outputFolder: `${runDir}/browser/report`, open: "never" }], ["json", { outputFile: `${runDir}/browser/results.json` }]],
  globalSetup: "./tests/global-setup.ts",
  // One browser, one test at a time: the tests share the harness's single database and mail server.
  workers: 1,
  fullyParallel: false,
  retries: 0,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  use: {
    baseURL: "http://localhost:3100",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
})
