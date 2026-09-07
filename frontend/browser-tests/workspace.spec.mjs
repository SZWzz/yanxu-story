import { test, expect } from "@playwright/test";

test("closing both rails gives the editor the workspace width", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await page.locator("#btn-toggle-right").click();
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
  await page.locator("#btn-toggle-right").click();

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
  await page.locator("#btn-toggle-right").click();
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

test("chapter context stays collapsed until the author asks for it", async ({ page }) => {
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await expect(page.locator("#contract-bar")).toBeHidden();
  await expect(page.locator("#summary-area")).toBeHidden();
  await expect(page.locator("#btn-toggle-chapter-context")).toHaveAttribute("aria-expanded", "false");

  await page.locator("#btn-toggle-chapter-context").click();
  await expect(page.locator("#contract-bar")).toBeVisible();
  await expect(page.locator("#summary-area")).toBeVisible();
  await expect(page.locator("#btn-toggle-chapter-context")).toHaveAttribute("aria-expanded", "true");

  await page.locator("#btn-toggle-chapter-context").click();
  await expect(page.locator("#contract-bar")).toBeHidden();
  await expect(page.locator("#summary-area")).toBeHidden();
});

test("Homepage starts as a compact MOC with only the active writing documents", async ({ page }) => {
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await expect(page.locator(".document-tab:not(.document-tab--new)")).toHaveCount(2);
  await expect(page.locator("#layout")).toHaveClass(/right-rail-closed/);
  await expect(page.locator("#workspace-dock")).toHaveClass(/collapsed/);

  await page.locator("#workspace-nav-home").click();
  await expect(page.locator("#workspace-home-stats")).toBeHidden();
  await expect(page.locator(".workspace-home-entry")).toHaveCount(3);
  await expect(page.locator("#workspace-tree-tools")).toBeHidden();
});

test("the left icon rail switches one contextual pane without leaving the workbench", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();

  await expect(page.locator("#workspace-tree-structure")).toBeVisible();
  await expect(page.locator("#workspace-tree-tools")).toBeHidden();
  await expect(page.locator("#workspace-rail")).toBeVisible();

  await page.locator("#workspace-nav-settings").click();
  await expect(page.locator("#workspace-tree-tools")).toBeVisible();
  await expect(page.locator("#workspace-tree-structure")).toBeHidden();
  await expect(page.locator("#workspace-rail")).toBeVisible();
  await expect(page.locator("#workspace-nav-settings")).toHaveClass(/active/);

  await page.locator("#workspace-nav-chapters").click();
  await expect(page.locator("#workspace-tree-structure")).toBeVisible();
  await expect(page.locator("#workspace-tree-tools")).toBeHidden();
  await expect(page.locator("#editor")).toBeVisible();

  await page.locator("#workspace-pane-close").click();
  await expect(page.locator(".workspace-sidebar")).toBeHidden();
  await expect(page.locator("#workspace-rail")).toBeVisible();
  await page.locator("#workspace-nav-graph").click();
  await expect(page.locator(".workspace-sidebar")).toBeVisible();
  await expect(page.locator("#workspace-tree-graph")).toBeVisible();
});

test("story space navigation opens the overview and document surfaces", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await page.locator("#workspace-nav-home").click();
  await expect(page.locator("#workspace-home")).toBeVisible();
  await expect(page.locator("#workspace-home-chapter-count")).not.toHaveText("0");
  await expect(page.locator("#document-tabs [aria-selected='true']")).toContainText("故事空间");
  await page.locator("#tab-current-chapter").click();
  await expect(page.locator("#workspace-home")).toBeHidden();
  await expect(page.locator("#editor")).toBeVisible();
  await page.locator("#workspace-nav-graph").click();
  await expect(page.locator("#tab-graph")).toBeVisible();
  await expect(page.locator("#inspector-graph")).toHaveAttribute("open", "");
  await page.locator("#workspace-nav-settings").click();
  await expect(page.locator("#tab-story-settings")).toBeVisible();
  await page.locator("#tab-story-settings").click();
  await expect(page.locator("#story-settings-view")).toBeVisible();
  await expect(page.locator("#layout")).toBeVisible();
  await page.locator("#btn-close-story-settings").click();
  await expect(page.locator("#layout")).toBeVisible();
  await expect(page.locator("#workspace-home")).toBeHidden();
});

test("chapter and canon resources keep independent document refs in one workspace", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();

  await page.locator("#chapter-list li").nth(1).click();
  await expect(page.locator(".document-tab[data-document-id='chapter:ch-002']")).toContainText("第二章 回声");
  await expect(page.locator("#document-tabs [aria-selected='true']")).toContainText("第二章 回声");
  await expect(page.locator("#editor")).toHaveValue("她把那句话写在手心，直到潮气把墨水化开。");

  await page.locator(".document-tab[data-document-id='chapter:ch-001']").click();
  await expect(page.locator("#document-tabs [aria-selected='true']")).toContainText("第一章 雨停之前");
  await expect(page.locator("#editor")).toHaveValue(/雨在凌晨四点停下/);

  await page.locator("#workspace-nav-entities").click();
  await page.locator("#entity-list li").first().click();
  await expect(page.locator("#layout")).toBeVisible();
  await expect(page.locator("#story-settings-view")).toBeVisible();
  await expect(page.locator("#document-tabs [aria-selected='true']")).toContainText("沈遥");
  await expect(page.locator(".story-settings-focused")).toHaveCount(1);

  await page.locator("#workspace-nav-settings").click();
  await page.locator("#btn-open-director").click();
  await expect(page.locator("#document-tabs [aria-selected='true']")).toContainText("叙事导演");
  await page.locator("#tab-current-chapter").click();
  await expect(page.locator("#editor")).toBeVisible();
  await expect(page.locator("#workspace-tree-tools")).toBeVisible();
});

test("resource tree opens timeline and research as their own document refs", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();

  await page.locator("#workspace-nav-graph").click();
  await page.locator("[data-workspace-nav='timeline']").click();
  await expect(page.locator("#workspace-timeline-view")).toBeVisible();
  await expect(page.locator("#document-tabs [aria-selected='true']")).toContainText("时间线");

  await page.locator("#workspace-nav-research").click();
  await expect(page.locator("#workspace-research-view")).toBeVisible();
  await expect(page.locator("#document-tabs [aria-selected='true']")).toContainText("研究资料");
  await page.locator("#workspace-research-add").click();
  await expect(page.locator("#status")).toContainText("研究资料导入暂未配置");
});

test("chapter document refs restore saved editor position and clean state", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  const editor = page.locator("#editor");
  const longText = Array.from({ length: 90 }, (_, index) => `第${index + 1}行：雨后的街道仍然保留着这段叙事。`).join("\n");
  await editor.fill(longText);
  await page.locator("#btn-save").click();
  await expect(page.locator("#save-state")).toHaveText("已保存");
  const savedScrollTop = await editor.evaluate((element) => {
    element.scrollTop = element.scrollHeight;
    return element.scrollTop;
  });
  expect(savedScrollTop).toBeGreaterThan(0);

  await page.locator("#chapter-list li").nth(1).click();
  await page.locator(".document-tab[data-document-id='chapter:ch-001']").click();
  await expect(editor).toHaveValue(longText);
  await expect(page.locator(".document-tab[data-document-id='chapter:ch-001'] .document-tab-dirty")).toHaveCount(0);
  await expect.poll(() => editor.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
});

test("the editor document restores its selection and exposes a writing-first toolbar", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?demo=1");
  const editor = page.locator("#editor");
  await expect(editor).toBeEnabled();
  await expect(page.locator("#editor-toolbar")).toBeVisible();
  await expect(page.locator("#editor-toolbar-mode")).toHaveText("Markdown");

  await editor.fill("第一章的本地草稿，返回时仍应保持当前编辑位置。" );
  const selection = await editor.evaluate((element) => {
    element.setSelectionRange(5, 10);
    return { start: element.selectionStart, end: element.selectionEnd };
  });
  page.once("dialog", (dialog) => dialog.accept());
  await page.locator("#chapter-list li").nth(1).click();
  await expect(editor).toHaveValue("她把那句话写在手心，直到潮气把墨水化开。");

  await page.locator(".document-tab[data-document-id='chapter:ch-001']").click();
  await expect(editor).toHaveValue("第一章的本地草稿，返回时仍应保持当前编辑位置。" );
  await expect.poll(() => editor.evaluate((element) => ({ start: element.selectionStart, end: element.selectionEnd }))).toEqual(selection);
});

test("the writing surface reports explicit StoryLinks without binding plain text", async ({ page }) => {
  await page.goto("/?demo=1");
  const editor = page.locator("#editor");
  await expect(editor).toBeEnabled();

  await editor.fill("[[人物/e-shen|沈遥]] 站在旧码头边。\n普通文本中的顾宁不会被自动绑定。");
  await expect.poll(() => page.locator("#editor-semantic-status").textContent()).toContain("1 个已确认链接");
  await page.locator("#editor-semantic-status").click();
  await expect(page.locator("#editor-semantic-details")).toContainText("1 个显式 StoryLink");

  await editor.fill("[[人物/不存在]]");
  await expect.poll(() => page.locator("#editor-semantic-status").textContent()).toContain("1 个链接问题");
  await expect(page.locator("#editor-semantic-details")).toContainText("找不到");
});

test("core document tabs stay open and the plus action creates a chapter", async ({ page }) => {
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await expect(page.locator("#tab-workspace-home")).not.toHaveAttribute("data-document-fixed", "true");
  await expect(page.locator("#tab-current-chapter")).not.toHaveAttribute("data-document-fixed", "true");
  await expect(page.locator("#tab-workspace-home").locator("..").locator(".document-tab-close")).toHaveCount(1);
  await expect(page.locator("#tab-current-chapter").locator("..").locator(".document-tab-close")).toHaveCount(1);
  await expect(page.locator(".document-tab-close")).toHaveCount(2);
  let promptIndex = 0;
  page.on("dialog", async (dialog) => {
    if (dialog.type() === "prompt") {
      await dialog.accept(promptIndex++ === 0 ? "第三章 新的开始" : "");
    } else {
      await dialog.dismiss();
    }
  });
  await page.locator("#tab-new-document").click();
  await expect(page.locator("#chapter-list li")).toHaveCount(3);
  await expect(page.locator("#document-tabs [aria-selected='true']")).toContainText("第三章 新的开始");
});

test("closable workspace tabs behave like editor tabs and keyboard shortcuts cycle them", async ({ page }) => {
  await page.goto("/?demo=1");
  await page.locator("#workspace-nav-graph").click();
  await expect(page.locator("#tab-graph")).toBeVisible();
  await page.locator("[data-close-document='graph']").click();
  await expect(page.locator("#tab-graph")).toHaveCount(0);
  await expect(page.locator("#editor")).toBeVisible();

  await page.locator("#workspace-nav-graph").click();
  await expect(page.locator("#tab-graph")).toBeVisible();
  await page.locator("#workspace-nav-diagnostics").click();
  await expect(page.locator("#tab-diagnostics")).toBeVisible();
  await page.locator("#tab-graph").click();
  await page.keyboard.press("Control+Tab");
  await expect(page.locator("#document-tabs [aria-selected='true']")).toHaveId("tab-diagnostics");
  await page.keyboard.press("Control+W");
  await expect(page.locator("#tab-diagnostics")).toHaveCount(0);
  await expect(page.locator("#document-tabs [aria-selected='true']")).toHaveId("tab-current-chapter");
});

test("resource groups collapse and quick open focuses the search field", async ({ page }) => {
  await page.goto("/?demo=1");
  const structure = page.locator("#workspace-tree-structure");
  await structure.locator(".workspace-tree-heading-button").click();
  await expect(structure).toHaveClass(/is-collapsed/);
  await expect(structure.locator("#chapter-list")).toBeHidden();
  await page.keyboard.press("Control+K");
  await expect(page.locator("#workspace-quick-switcher")).toBeVisible();
  await expect(page.locator("#workspace-quick-switcher-input")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.locator("#workspace-quick-switcher")).toBeHidden();
});

test("the story space exposes the 0.2 workspace tree and dock panels", async ({ page }) => {
  await page.goto("/?demo=1");
  await expect(page.locator("#workspace-dock")).toBeVisible();
  await expect(page.locator("#workspace-dock-tabs")).toContainText("问题");
  await expect(page.locator("#workspace-dock-tabs")).toContainText("任务");
  await expect(page.locator("#workspace-dock-tabs")).toContainText("输出");
  await expect(page.locator("#workspace-dock-tabs")).toContainText("Story Control");
  await expect(page.locator("#workspace-tree-entry")).toBeHidden();
  await expect(page.locator("#workspace-tree-structure")).toBeVisible();
  await expect(page.locator("#workspace-tree-review")).toBeHidden();
  await page.locator("#workspace-nav-control-rail").click();
  await expect(page.locator("#workspace-tree-review")).toBeVisible();
  await page.locator("[data-workspace-panel='tasks']").click();
  await expect(page.locator("[data-workspace-panel-view='tasks']")).toBeVisible();
});

test("graph, diagnostics, and Story Control open as workspace documents", async ({ page }) => {
  await page.goto("/?demo=1");
  await page.locator("#workspace-nav-graph").click();
  await expect(page.locator("#workspace-graph-view")).toBeVisible();
  await expect(page.locator("#workspace-graph")).toBeVisible();
  await page.locator("#workspace-nav-diagnostics").click();
  await expect(page.locator("#workspace-diagnostics-view")).toBeVisible();
  await page.locator("#workspace-nav-control-rail").click();
  await expect(page.locator("#workspace-control-view")).toBeVisible();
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
