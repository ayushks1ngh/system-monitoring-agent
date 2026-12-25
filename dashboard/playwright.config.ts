import { defineConfig } from "@playwright/test";

// Started by scripts/e2e.sh, which runs the stack these tests need.
export default defineConfig({
  testDir: "e2e",
  workers: 1, // the tests share one running stack
  timeout: 60_000,
  expect: { timeout: 15_000 }, // pages refresh every 10 seconds
  reporter: "list",
  use: {
    baseURL: process.env.DASHBOARD_URL,
    httpCredentials: { username: "ana", password: process.env.DASHBOARD_PASSWORD ?? "" },
    viewport: { width: 1280, height: 850 },
    screenshot: "only-on-failure",
  },
});
