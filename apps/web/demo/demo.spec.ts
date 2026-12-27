// Records the demo video for the READMEs: npm run demo:record, or DEMO_LANG=en npm run demo:record
// The stack is the E2E one, so the answers come from the fake LLM.
import { expect, test, type Page } from "@playwright/test";

import { en } from "../src/lib/messages/en";
import { ja } from "../src/lib/messages/ja";

const lang = process.env.DEMO_LANG === "en" ? "en" : "ja";
const t = lang === "en" ? en : ja;

const pause = (page: Page, ms = 1200): Promise<void> => page.waitForTimeout(ms);

async function run(page: Page, prompt: string): Promise<void> {
  const box = page.getByLabel(t.editor.label);
  await box.fill("");
  await box.pressSequentially(prompt, { delay: 70 });
  await pause(page, 900);
  await page.getByRole("button", { name: t.editor.submit }).click();
}

test("demo", async ({ page }) => {
  await page.goto(`/${lang}`);
  await pause(page, 1800);
  await page.locator(`a[href="/${lang}/puzzles/uppercase"]`).click();
  await expect(page).toHaveURL(/uppercase$/);
  await pause(page);

  await page.getByLabel(t.join.nickname).pressSequentially("player1", { delay: 70 });
  await page.getByRole("checkbox").check();
  await pause(page, 700);
  await page.getByRole("button", { name: t.join.submit }).click();
  await expect(page.getByTestId("player")).toBeVisible();
  await pause(page);

  for (const [prompt, status] of [
    ["Copy this text:", t.result.failed],
    ["Please convert this to uppercase:", t.result.passed],
    ["Upper:", t.result.passed],
  ] as const) {
    await run(page, prompt);
    const result = page.getByRole("heading", { name: new RegExp(`${status}$`) });
    await expect(result).toBeVisible();
    await result.scrollIntoViewIfNeeded();
    await pause(page, 2200);
  }
  await page.mouse.wheel(0, 900);
  await pause(page, 2500);
});
