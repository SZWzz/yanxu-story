import { test, expect } from "@playwright/test";

async function openDirectorFromTools(page) {
  await page.locator("#workspace-nav-settings").click();
  await page.locator("#btn-open-director").click();
}

test("director workspace opens as one dialog and restores focus on close", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  const before = await page.locator("#editor").inputValue();
  const trigger = page.locator("#btn-open-director");

  await openDirectorFromTools(page);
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
  await openDirectorFromTools(page);
  await page.locator("#btn-director-draw").click();
  await expect(page.locator("#director-workspace")).toBeVisible();
  await page.locator("#btn-close-director").click();
  await openDirectorFromTools(page);
  await expect(page.locator("#narrative-stepper")).toContainText("抽卡");
});

test("the director document stays switchable from the narrow story drawer", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await page.locator("#btn-toggle-left").click();
  await openDirectorFromTools(page);
  await expect(page.locator("#director-workspace")).toHaveAttribute("open", "");
  await expect(page.locator("#document-tabs [aria-selected='true']")).toContainText("叙事导演");
  await page.locator("#tab-current-chapter").click();
  await expect(page.locator("#editor")).toBeVisible();
  await expect(page.locator("#director-workspace")).toBeHidden();
});

test("closing the director from a narrow drawer restores the rail trigger", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await page.locator("#btn-toggle-left").click();
  await openDirectorFromTools(page);
  await page.keyboard.press("Escape");

  await expect(page.locator("#director-workspace")).not.toHaveAttribute("open", "");
  await expect(page.locator("#layout")).not.toHaveClass(/drawer-open/);
  await expect(page.locator("#btn-toggle-left")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.locator("#layout")).not.toHaveClass(/drawer-open/);
  await expect(page.locator("#btn-toggle-left")).toBeFocused();
});

test("director cards stay inside the narrow viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await page.locator("#btn-toggle-left").click();
  await openDirectorFromTools(page);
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
