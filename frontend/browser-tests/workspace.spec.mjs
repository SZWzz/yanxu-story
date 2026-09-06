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

test("each desktop rail combination removes only its closed track", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();

  const readLayout = () => page.evaluate(() => {
    const layout = document.querySelector("#layout");
    const center = document.querySelector("#center");
    const left = document.querySelector("#left");
    const right = document.querySelector("#right");
    return {
      classes: layout.className,
      centerLeft: center.getBoundingClientRect().left - layout.getBoundingClientRect().left,
      rightGap: layout.getBoundingClientRect().right - center.getBoundingClientRect().right,
      leftAriaHidden: left.getAttribute("aria-hidden"),
      rightAriaHidden: right.getAttribute("aria-hidden"),
    };
  });

  expect((await readLayout()).centerLeft).toBeGreaterThan(200);
  await page.locator("#btn-toggle-left").click();
  const leftClosed = await readLayout();
  expect(leftClosed.centerLeft).toBeLessThanOrEqual(24);
  expect(leftClosed.rightGap).toBeGreaterThan(250);
  expect(leftClosed.leftAriaHidden).toBe("true");

  await page.locator("#btn-toggle-right").click();
  const bothClosed = await readLayout();
  expect(bothClosed.centerLeft).toBeLessThanOrEqual(24);
  expect(bothClosed.rightGap).toBeLessThanOrEqual(24);
  expect(bothClosed.rightAriaHidden).toBe("true");

  await page.locator("#btn-toggle-left").click();
  const rightClosed = await readLayout();
  expect(rightClosed.centerLeft).toBeGreaterThan(200);
  expect(rightClosed.rightGap).toBeLessThanOrEqual(24);
  expect(rightClosed.leftAriaHidden).toBe("false");
});

test("focus mode restores the previous desktop rail combination", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await page.locator("#btn-toggle-left").click();
  await page.locator("#btn-focus-mode").click();
  await expect(page.locator("#layout")).toHaveClass(/focus-mode/);
  await page.locator("#btn-focus-mode").click();
  await expect(page.locator("#layout")).not.toHaveClass(/focus-mode/);
  await expect(page.locator("#layout")).toHaveClass(/left-rail-closed/);
  await expect(page.locator("#layout")).not.toHaveClass(/right-rail-closed/);
});

test("narrow drawer traps focus and escape returns it to the trigger", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  const leftToggle = page.locator("#btn-toggle-left");
  await leftToggle.focus();
  await leftToggle.click();
  await expect(page.locator("#layout")).toHaveClass(/drawer-open/);
  await expect.poll(() => page.evaluate(() => document.activeElement?.closest("#left")?.id || "")).toBe("left");
  await page.keyboard.press("Escape");
  await expect(page.locator("#layout")).not.toHaveClass(/drawer-open/);
  await expect(page.locator("#btn-toggle-left")).toBeFocused();
});

test("saving a chapter title refreshes its navigation label", async ({ page }) => {
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await page.locator("#f-title").fill("审核：保存后的新标题");
  await page.locator("#btn-save").click();
  await expect(page.locator("#save-state")).toHaveText("已保存");
  await expect(page.locator("#chapter-list li.active")).toContainText("审核：保存后的新标题");
});

test("the web shell uses the application icon for its brand mark and favicon", async ({ page }) => {
  await page.goto("/?demo=1");
  await expect(page.locator("#app-logo")).toHaveAttribute("src", "icon.png");
  await expect(page.locator('link[rel="icon"]')).toHaveAttribute("href", "icon.png");
});

test("saving settings keeps the settings surface exclusive", async ({ page }) => {
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await page.locator("#btn-settings").click();
  await expect(page.locator("#settings-view")).toBeVisible();
  await page.locator("#settings-base-url").fill("http://127.0.0.1:11434/v1");
  await page.locator("#settings-model").fill("local-model");
  await page.locator("#btn-save-settings").click();
  await expect(page.locator("#settings-feedback.success")).toBeVisible();
  await expect(page.locator("#settings-view")).toBeVisible();
  await expect(page.locator("#layout")).toBeHidden();
});

test("settings describe the project and OS-secret storage boundary", async ({ page }) => {
  await page.goto("/?demo=1");
  await page.locator("#btn-settings").click();
  await expect(page.locator("#settings-storage-title").locator(".."))
    .toContainText("分别保存到项目");
  await expect(page.locator("#settings-storage-title").locator(".."))
    .not.toContainText(".storyos/settings.json");
});
