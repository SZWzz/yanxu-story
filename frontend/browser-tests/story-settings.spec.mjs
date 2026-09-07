import { test, expect } from "@playwright/test";

test("story settings reuses stable entities when creating a relationship", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();

  await page.locator("#workspace-tree-tools [data-workspace-nav='settings']").click();
  await expect(page.locator("#story-settings-view")).toBeVisible();
  await expect(page.locator("#story-settings-entity-count")).toHaveText("5");
  await page.locator('[data-story-tab="relations"]').click();

  await page.locator("#story-settings-from-picker input").fill("沈");
  await expect(page.locator("#story-settings-from-picker .entity-picker-option")).toContainText("沈遥");
  await page.locator("#story-settings-from-picker .entity-picker-option").click();
  await page.locator("#story-settings-to-picker input").fill("顾");
  await expect(page.locator("#story-settings-to-picker .entity-picker-option")).toContainText("顾宁");
  await page.locator("#story-settings-to-picker .entity-picker-option").click();
  await page.locator("#story-settings-relation-type").selectOption("romantic");
  await page.locator("#story-settings-valid-from").fill("2");
  await page.locator("#story-settings-source-ref").fill("ch-002#p3");
  await page.locator("#story-settings-relation-form button[type=submit]").click();
  await expect(page.locator("#story-settings-feedback.success")).toContainText("关系已保存");
  await expect(page.locator("#story-settings-relation-list")).toContainText("恋爱");
  await page.locator('[data-story-tab="overview"]').click();
  await page.locator("#btn-run-story-analysis").click();
  await expect(page.locator("#story-settings-feedback.success")).toContainText("检查完成");
});
