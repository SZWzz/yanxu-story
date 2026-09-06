import { test, expect } from "@playwright/test";

test("closing both rails gives the editor the workspace width", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await page.locator("#btn-toggle-left").click();
  await page.locator("#btn-toggle-right").click();
  const workspace = await page.locator("#layout").boundingBox();
  const editor = await page.locator("#center").boundingBox();
  expect(editor.x - workspace.x).toBeLessThanOrEqual(24);
  expect(workspace.width - editor.width).toBeLessThanOrEqual(48);
});
