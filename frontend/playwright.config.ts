import { defineConfig, devices } from "@playwright/test";

const frontend = "http://127.0.0.1:3100";
const backend = "http://127.0.0.1:8100";
const python = process.env.ODYSSEY_TEST_PYTHON || "python";

export default defineConfig({
  testDir: "./tests",
  timeout: 45_000,
  use: { baseURL: frontend, trace: "retain-on-failure", actionTimeout: 10_000 },
  projects: [{ name: "Chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: `"${python}" -m uvicorn tests.browser_app:app --host 127.0.0.1 --port 8100 --no-access-log`,
      cwd: "../backend",
      url: `${backend}/api/health`,
      timeout: 45_000,
    },
    {
      command: "node .next/standalone/server.js",
      url: frontend,
      env: { API_BASE_URL: backend, HOSTNAME: "127.0.0.1", PORT: "3100" },
      timeout: 45_000,
    },
  ],
});
