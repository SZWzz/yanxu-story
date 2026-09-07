import { test, expect } from "@playwright/test";

async function reachAudit(page) {
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await page.locator("#workspace-nav-settings").click();
  await page.locator("#btn-open-director").click();

  await page.locator("#btn-director-draw").click();
  await expect(page.locator("#btn-director-generate-directions")).toBeVisible();
  await page.locator("#btn-director-generate-directions").click();
  await expect(page.locator("[data-director-select]").first()).toBeVisible();
  await page.locator("[data-director-select]").first().click();
  await expect(page.locator("#btn-director-generate-outline")).toBeVisible();
  await page.locator("#btn-director-generate-outline").click();
  await expect(page.locator("#btn-director-generate-draft")).toBeVisible();
  await page.locator("#btn-director-generate-draft").click();
  await expect(page.locator("#btn-director-generate-audit")).toBeVisible();
  await page.locator("#btn-director-generate-audit").click();
  await expect(page.locator("#btn-director-apply-draft")).toBeVisible();
}

test("accepting a draft while the editor is dirty preserves the manuscript", async ({ page }) => {
  await reachAudit(page);
  const editor = page.locator("#editor");
  await page.locator("#btn-close-director").click();
  await editor.fill("作者刚刚写下、不能被草稿覆盖的正文。");
  await expect(page.locator("#save-state")).toHaveText("未保存");
  await page.locator("#workspace-nav-settings").click();
  await page.locator("#btn-open-director").click();
  await page.locator("#btn-director-apply-draft").click();

  await expect(editor).toHaveValue("作者刚刚写下、不能被草稿覆盖的正文。");
  await expect(page.locator("#narrative-apply-message")).toContainText("未保存");
});

test("a clean draft can be accepted once", async ({ page }) => {
  await reachAudit(page);
  await page.locator("#btn-director-apply-draft").click();
  await expect(page.locator("#btn-director-apply-draft")).toBeDisabled();
  await expect(page.locator("#narrative-apply-message")).toContainText("已接受到章节");
});

test("a saved manuscript keeps an older draft readable but blocks acceptance", async ({ page }) => {
  await reachAudit(page);
  await page.locator("#btn-close-director").click();
  await page.locator("#editor").fill("保存后正文已经改变。");
  await page.locator("#btn-save").click();
  await expect(page.locator("#save-state")).toHaveText("已保存");
  await page.locator("#workspace-nav-settings").click();
  await page.locator("#btn-open-director").click();
  await page.locator("#btn-director-apply-draft").click();
  await expect(page.locator("#narrative-apply-message")).toContainText("正文已改变");
});
