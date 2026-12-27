import type { PlaywrightTestConfig } from "@playwright/test";

import base from "./playwright.config";

const size = { width: 960, height: 720 };

const config: PlaywrightTestConfig = {
  ...base,
  testDir: "demo",
  timeout: 90_000,
  use: { ...base.use, locale: "ja-JP", video: { mode: "on", size } },
  projects: [{ name: "demo", use: { browserName: "chromium", viewport: size } }],
};

export default config;
