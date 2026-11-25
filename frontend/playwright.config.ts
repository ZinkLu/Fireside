import { defineConfig, devices } from "@playwright/test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const root = process.env.FIRESIDE_TEST_ROOT ?? mkdtempSync(join(tmpdir(), "fireside-e2e-"));

process.env.FIRESIDE_TEST_ROOT = root;

const port = Number(process.env.FIRESIDE_TEST_PORT ?? 18765);

export default defineConfig({
  testDir: "./e2e",
  outputDir: join(root, "results"),
  fullyParallel: false,
  workers: 1,
  timeout: 45_000,
  expect: { timeout: 10_000 },
  reporter: "list",
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    launchOptions: process.env.CHROMIUM_EXECUTABLE ? { executablePath: process.env.CHROMIUM_EXECUTABLE } : {},
  },
  projects: [
    { name: "desktop", testIgnore: "desktop-boundary.spec.ts", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } } },
    { name: "mobile", testMatch: ["desktop-boundary.spec.ts", "play.spec.ts"], grep: /@consumer/, use: { ...devices["iPhone 13"], defaultBrowserType: "chromium" } },
  ],
  webServer: {
    command: "node e2e/server.mjs",
    url: `http://127.0.0.1:${port}/api/v1/health`,
    reuseExistingServer: false,
    timeout: 90_000,
    env: { FIRESIDE_TEST_ROOT: root, FIRESIDE_TEST_PORT: String(port), PYTHONDONTWRITEBYTECODE: "1" },
  },
});
