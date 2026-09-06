import { test, expect } from "@playwright/test";

test("director workspace opens as one dialog and restores focus on close", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  const before = await page.locator("#editor").inputValue();
  const trigger = page.locator("#btn-open-director");

  await trigger.click();
  await expect(page.locator("#director-workspace")).toHaveAttribute("open", "");
  await expect(page.locator("#narrative-stepper")).toHaveCount(1);
  await expect(page.locator("#narrative-content")).toHaveCount(1);
  await expect(page.locator("#editor")).toHaveValue(before);
  await expect(page.locator("#btn-close-director")).toBeFocused();
  await page.screenshot({ path: `${testInfo.outputDir}/director-1440.png`, fullPage: true });

  await page.locator("#btn-close-director").click();
  await expect(page.locator("#director-workspace")).not.toHaveAttribute("open", "");
  await expect(trigger).toBeFocused();
  await expect(page.locator("#editor")).toHaveValue(before);
});

test("closing the director does not cancel a running narrative task", async ({ page }) => {
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await page.locator("#btn-open-director").click();
  await page.locator("#btn-director-draw").click();
  await expect(page.locator("#director-workspace")).toBeVisible();
  await page.locator("#btn-close-director").click();
  await page.locator("#btn-open-director").click();
  await expect(page.locator("#narrative-stepper")).toContainText("抽卡");
});
