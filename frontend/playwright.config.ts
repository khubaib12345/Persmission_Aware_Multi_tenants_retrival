import { defineConfig, devices } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ARTIFACTS = fileURLToPath(
  new URL("../artifacts/playwright/secure-rag-regression", import.meta.url),
);

export default defineConfig({
  testDir: "./e2e/tests",
  outputDir: path.join(ARTIFACTS, "traces"),
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 180_000,
  expect: { timeout: 20_000 },
  reporter: [
    ["list"],
    ["html", { outputFolder: path.join(ARTIFACTS, "reports/playwright-report"), open: "never" }],
    ["json", { outputFile: path.join(ARTIFACTS, "reports/results.json") }],
  ],
  use: {
    baseURL: "http://127.0.0.1:5173",
    viewport: { width: 1440, height: 1000 },
    actionTimeout: 20_000,
    navigationTimeout: 45_000,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
    locale: "en-US",
    timezoneId: "UTC",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 1000 } },
    },
  ],
});
