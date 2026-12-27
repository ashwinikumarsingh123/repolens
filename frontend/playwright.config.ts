import { defineConfig } from "@playwright/test";

const baseURL = process.env.REPOLENS_BASE_URL || "http://127.0.0.1:3000";

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./.next/playwright-results",
  timeout: 240_000,
  expect: { timeout: 15_000 },
  workers: 1,
  use: { baseURL, channel: "chrome" },
  webServer: process.env.REPOLENS_BASE_URL ? undefined : {
    command: "npm run dev -- --port 3000",
    url: baseURL,
    reuseExistingServer: true,
  },
});
