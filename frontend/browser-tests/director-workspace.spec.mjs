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

test("the director modal owns Tab when opened from a narrow drawer", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await page.locator("#btn-toggle-right").click();
  await page.locator("#btn-open-director").click();
  await expect(page.locator("#director-workspace")).toHaveAttribute("open", "");

  const focusedIds = [];
  for (let index = 0; index < 6; index += 1) {
    await page.keyboard.press("Tab");
    focusedIds.push(await page.evaluate(() => document.activeElement?.id || ""));
  }
  expect(focusedIds).toContain("btn-director-draw");
  expect(await page.evaluate(() => {
    const dialog = document.querySelector("#director-workspace");
    return dialog?.contains(document.activeElement) || false;
  })).toBe(true);
  await page.keyboard.press("Shift+Tab");
  expect(await page.evaluate(() => {
    const dialog = document.querySelector("#director-workspace");
    return dialog?.contains(document.activeElement) || false;
  })).toBe(true);
});

test("closing the director from a narrow drawer restores drawer context before Escape closes it", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await page.locator("#btn-toggle-right").click();
  await page.locator("#btn-open-director").click();
  await page.keyboard.press("Escape");

  await expect(page.locator("#director-workspace")).not.toHaveAttribute("open", "");
  await expect(page.locator("#layout")).toHaveClass(/drawer-open/);
  await expect(page.locator("#btn-open-director")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.locator("#layout")).not.toHaveClass(/drawer-open/);
  await expect(page.locator("#btn-toggle-right")).toBeFocused();
});

test("director cards stay inside the narrow viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await page.locator("#btn-toggle-right").click();
  await page.locator("#btn-open-director").click();
  await page.locator("#btn-director-draw").click();
  await expect(page.locator(".director-card")).toHaveCount(5);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);

  const boxes = await page.locator(".director-card").evaluateAll((cards) => cards.map((card) => {
    const box = card.getBoundingClientRect();
    return { left: box.left, right: box.right };
  }));
  for (const box of boxes) {
    expect(box.left).toBeGreaterThanOrEqual(0);
    expect(box.right).toBeLessThanOrEqual(390);
  }
});
