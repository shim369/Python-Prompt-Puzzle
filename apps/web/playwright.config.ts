import { randomBytes } from "node:crypto";
import { existsSync } from "node:fs";

import { defineConfig, devices } from "@playwright/test";

// E2E runs the real stack: a fake LLM, the API on a throwaway database, and the built web
// app. Nothing external is called.
const ROOT = new URL("../..", import.meta.url).pathname;
const ENV_FILE = `${ROOT}.env`;
const PORTS = { web: 13000, api: 18000, llm: 18081 };

if (!process.env.CI && existsSync(ENV_FILE)) process.loadEnvFile(ENV_FILE);

/** The E2E database. Its tables are dropped on every run, so it must be local and "_e2e". */
function e2eDatabaseUrl(): string {
  const explicit = process.env.PP_E2E_DATABASE_URL;
  const url = new URL(explicit ?? process.env.PP_DATABASE_URL ?? "postgresql://localhost/none");
  if (!explicit) url.pathname = `${url.pathname}_e2e`;
  if (!url.pathname.endsWith("_e2e") || !["localhost", "127.0.0.1"].includes(url.hostname)) {
    throw new Error("PP_E2E_DATABASE_URL must point to a local database whose name ends in _e2e");
  }
  return url.toString();
}

// Child processes get no PP_* settings except the ones below: no Gemini key, no dev database.
const baseEnv = Object.fromEntries(
  Object.entries(process.env).filter(
    (entry): entry is [string, string] => !entry[0].startsWith("PP_") && entry[1] !== undefined,
  ),
);
const alembic = "uv run alembic -c apps/api/alembic.ini";

export default defineConfig({
  testDir: "e2e",
  fullyParallel: false,
  workers: 1, // tests share the rankings
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://127.0.0.1:${PORTS.web}`,
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: "node e2e/fake-llm.mjs",
      url: `http://127.0.0.1:${PORTS.llm}/health`,
      env: { ...baseEnv, FAKE_LLM_PORT: String(PORTS.llm) },
      reuseExistingServer: false,
    },
    {
      command: [
        `${alembic} downgrade base`,
        `${alembic} upgrade head`,
        "uv run prompt-puzzle setup-game",
        `exec uv run uvicorn --factory prompt_puzzle.main:create_app --host 127.0.0.1 --port ${PORTS.api} --no-access-log`,
      ].join(" && "),
      cwd: ROOT,
      url: `http://127.0.0.1:${PORTS.api}/readyz`,
      timeout: 120_000,
      env: {
        ...baseEnv,
        PP_LOG_LEVEL: "WARNING",
        PP_DATABASE_URL: e2eDatabaseUrl(),
        PP_SESSION_SECRET: randomBytes(32).toString("hex"),
        PP_SESSION_COOKIE_SECURE: "false",
        PP_OLLAMA_BASE_URL: `http://127.0.0.1:${PORTS.llm}/v1`,
        PP_MODEL_ROUTES: JSON.stringify({ default: "ollama/fake", mock: "mock/mock" }),
        PP_GAME_MODEL: "default",
        PP_JUDGE_MODEL: "default",
      },
      reuseExistingServer: false,
    },
    {
      command: `npx next build && npx next start --hostname 127.0.0.1 --port ${PORTS.web}`,
      url: `http://127.0.0.1:${PORTS.web}/en`,
      timeout: 240_000,
      env: {
        ...baseEnv,
        PP_API_URL: `http://127.0.0.1:${PORTS.api}`,
        PP_SESSION_COOKIE_SECURE: "false",
      },
      reuseExistingServer: false,
    },
  ],
});
