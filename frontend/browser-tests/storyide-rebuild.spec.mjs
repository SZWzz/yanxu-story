import { test, expect } from "@playwright/test";

test("StoryIDE brand assets and PWA metadata are served from the current workspace", async ({ page }) => {
  await page.goto("/");

  await expect(page).toHaveTitle("StoryIDE");
  await expect(page.locator('.icon-rail-logo')).toHaveAttribute("alt", "StoryIDE");
  await expect(page.locator('link[rel="icon"][type="image/svg+xml"]')).toHaveAttribute(
    "href",
    "/static/favicon.svg",
  );
  await expect(page.locator('link[rel="icon"][type="image/png"][sizes="32x32"]')).toHaveAttribute(
    "href",
    "/static/favicon-32.png",
  );
  await expect(page.locator('link[rel="apple-touch-icon"]')).toHaveAttribute(
    "href",
    "/static/apple-touch-icon.png",
  );
  await expect(page.locator('script[src*="/app.js"]')).toHaveAttribute("src", /v=0\.3\.2&ui=6/);

  const manifestResponse = await page.request.get("/manifest.json");
  expect(manifestResponse.ok()).toBeTruthy();
  const manifest = await manifestResponse.json();
  expect(manifest.name).toBe("StoryIDE");
  expect(manifest.short_name).toBe("StoryIDE");
  expect(manifest.id).toBe("/?source=pwa");
  expect(manifest.theme_color).toBe("#2563EB");
  expect(manifest.icons).toEqual(expect.arrayContaining([
    expect.objectContaining({ src: "/static/icon-192.png", type: "image/png", sizes: "192x192" }),
    expect.objectContaining({ src: "/static/icon-512.png", type: "image/png", sizes: "512x512" }),
  ]));
});

test("全局新建菜单统一故事入口并复用项目创建工作区", async ({ page }) => {
  await page.goto("/");
  const newButton = page.locator("#global-new-button");
  await expect(newButton).toBeVisible();
  await newButton.click();

  await expect(page.locator("#story-new-story-actions")).toBeVisible();
  await expect(page.getByRole("menuitem", { name: "新建章节" })).toBeVisible();
  await expect(page.getByRole("menuitem", { name: "新建项目" })).toBeVisible();
  await expect(page.getByRole("menuitem", { name: "新建绘图" })).toBeVisible();

  await page.getByRole("menuitem", { name: "新建项目" }).click();
  await expect(page.locator("#story-project-setup")).toBeVisible();
  await expect(page.locator("#story-project-setup-id")).toBeVisible();
  await expect(page.locator("#story-workspace-tools")).toBeHidden();
});

test("设置页按工作区、设备偏好和后端状态分组呈现", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "设置" }).first().click();

  await expect(page.locator("#settings-workspace-card")).toBeVisible();
  await expect(page.locator("#settings-ai-api")).toBeVisible();
  await expect(page.locator("#settings-rag")).toBeVisible();
  await expect(page.locator("#settings-device-preferences")).toBeVisible();
  await expect(page.locator("#settings-creation-preferences")).toBeVisible();
  await expect(page.locator("#settings-backend-status")).toBeVisible();
  await expect(page.locator("#settings-backend-status")).toContainText("后端与功能状态");
  await expect(page.locator("#settings-backend-status")).toContainText(/已连接|连接异常|读取中/);
  await expect(page.locator("#settings-workspace-card")).toContainText(/当前工作区|尚未选择故事项目/);
  await expect(page.locator("#settings-ai-api")).toContainText("AI API");
  await expect(page.locator("#settings-ai-api")).toContainText("全局生效");
  await expect(page.locator("#settings-rag")).toContainText("RAG");
  await expect(page.locator("#settings-rag")).toContainText("全局配置");
  await expect(page.locator("#settings-ai-provider")).toBeVisible();
  await expect(page.locator("#settings-rag-max-results")).toBeVisible();
});

test("中文章节在当前原生编辑器内完成语义识别与安全重构", async ({ page, request }) => {
  const suffix = `${Date.now()}`;
  const projectId = `story${suffix}`;
  const entityName = `顾宁${suffix}`;
  const notePath = `章节-${suffix}.md`;
  const content = `# 第一章\n[[${entityName}|${entityName}]] 站在潮湿的码头边。\n普通文本中的${entityName}不会自动变成链接。`;

  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `浏览器故事 ${suffix}` },
  });
  expect(projectResponse.ok()).toBeTruthy();

  const entityResponse = await request.post(`/api/story/entities?project_id=${projectId}`, {
    data: { kind: "character", name: entityName },
  });
  expect(entityResponse.ok()).toBeTruthy();
  const entity = await entityResponse.json();

  const noteResponse = await request.post(
    `/api/notes/${encodeURIComponent(notePath)}?project_id=${projectId}`,
    { data: { content } },
  );
  expect(noteResponse.ok()).toBeTruthy();

  const chapterResponse = await request.post(`/api/story/chapters?project_id=${projectId}`, {
    data: { note_path: notePath, title: `第一章 ${suffix}`, content },
  });
  expect(chapterResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  const noteUrl = `/${notePath.slice(0, -3).split("/").map(encodeURIComponent).join("/")}`;
  await page.goto(noteUrl);
  await expect(page).toHaveTitle(new RegExp("StoryIDE"));
  await expect(page.locator("#note-editor")).toHaveValue(content);

  await page.locator('button[aria-label="故事设定"]').click();
  await expect(page.locator("#story-workspace")).toBeVisible();
  await expect(page.locator("#story-chapters")).toContainText(`第一章 ${suffix}`);
  const chapterRow = page
    .locator("#story-chapters div.flex.items-center.justify-between")
    .filter({ hasText: `第一章 ${suffix}` });
  await expect(chapterRow).toHaveCount(1);
  await chapterRow.getByRole("button", { name: "打开正文" }).click();

  await expect(page.locator(".editor-semantic-gutter")).toBeVisible();
  await expect.poll(() => page.evaluate(() => window.$root.storySemanticAnalysis?.references?.length)).toBe(1);
  await expect.poll(() => page.evaluate(() => window.$root.storySemanticAnalysis?.diagnostics?.length)).toBe(0);

  await page.locator('button[aria-label="故事设定"]').click();
  await expect(page.locator("#story-workspace")).toBeVisible();
  const refactor = page.locator('#story-workspace select[aria-label="选择设定"]');
  await refactor.selectOption(entity.id);
  await page.locator('#story-workspace input[aria-label="新显示名"]').fill("宁宁");
  await page.getByRole("button", { name: "生成预览" }).click();
  await expect(page.locator("#story-workspace")).toContainText("1 项变更");
  await page.getByRole("button", { name: /确认并生成/ }).click();

  await expect(page.locator("#note-editor")).toHaveValue(
    content.replace(`|${entityName}]]`, "|宁宁]]"),
  );
  await expect.poll(() => page.evaluate(() => window.$root.storyCurrentChapter()?.current_revision_id)).not.toBe(
    "",
  );
});
