import { test, expect } from "@playwright/test";

test("React file workspace owns the project tree and keeps the legacy tree hidden", async ({ page, request }) => {
  const projectId = `react-files-${Date.now()}`;
  const notePath = "chapters/react-opening.md";

  expect((await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "React 文件工作区" },
  })).ok()).toBeTruthy();
  expect((await request.post(`/api/notes/${encodeURIComponent(notePath)}?project_id=${encodeURIComponent(projectId)}`, {
    data: { content: "# React 开篇\n\n文件树正文。" },
  })).ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");

  const filePanel = page.locator("[data-react-file-panel]");
  await expect(filePanel).toBeVisible();
  await expect(page.locator("#app-main[data-react-file-panel-ready='true'] #sidebar-file-panel")).toBeHidden();
  await expect(filePanel.locator("#react-project-switcher")).toHaveValue(projectId);
  await filePanel.getByRole("button", { name: /展开文件夹 chapters/ }).click();
  await expect(filePanel.locator("[role='tree']")).toContainText("react-opening");

  await filePanel.getByRole("button", { name: "react-opening" }).click();
  await expect(page.locator("#note-editor[data-react-document-editor='true']")).toHaveValue("# React 开篇\n\n文件树正文。");
  await expect(page.locator("#legacy-note-editor")).toBeHidden();
});

test("React story chapter section owns the chapter list and preserves document handoff", async ({ page, request }) => {
  const projectId = `react-story-${Date.now()}`;
  const notePath = "chapters/react-story.md";
  expect((await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "React 故事工作区" },
  })).ok()).toBeTruthy();
  expect((await request.post(`/api/notes/${encodeURIComponent(notePath)}?project_id=${encodeURIComponent(projectId)}`, {
    data: { content: "# React 故事\n\n正文交接。" },
  })).ok()).toBeTruthy();
  expect((await request.post(`/api/story/chapters?project_id=${encodeURIComponent(projectId)}`, {
    data: { note_path: notePath, title: "React 故事章节", content: "# React 故事\n\n正文交接。", status: "drafting" },
  })).ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.locator('button[data-nav-icon="story-overview"]').click();
  const chapters = page.locator("#story-chapters[data-react-story-chapters='true']");
  await expect(chapters).toBeVisible();
  await expect(chapters).toContainText("React 故事章节");
  await chapters.getByRole("button", { name: "打开正文" }).click();
  await expect(page.locator("#note-editor[data-react-document-editor='true']")).toHaveValue("# React 故事\n\n正文交接。");
});

test("React story workspace owns overview data panels without a duplicate legacy body", async ({ page, request }) => {
  const projectId = `react-story-overview-${Date.now()}`;
  expect((await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "React 故事概览" },
  })).ok()).toBeTruthy();
  expect((await request.post(`/api/story/entities?project_id=${encodeURIComponent(projectId)}`, {
    data: { kind: "character", name: "新角色", summary: "React 概览实体" },
  })).ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.locator('button[data-nav-icon="story-overview"]').click();

  await expect(page.locator("[data-react-story-content='true']")).toBeVisible();
  await expect(page.locator("#story-settings-section")).toHaveAttribute("data-react-story-section", "true");
  await expect(page.locator("#story-relationships-section")).toHaveAttribute("data-react-story-section", "true");
  await expect(page.locator("#legacy-story-overview-content")).toHaveCount(0);
  await expect(page.locator("#story-settings-list")).toContainText("新角色");
});

test("React settings page owns global configuration forms without a second visible settings body", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "设置" }).first().click();

  await expect(page.locator("[data-react-settings-page='true']")).toBeVisible();
  await expect(page.locator("#settings-ai-api")).toHaveAttribute("data-react-settings-section", "true");
  await expect(page.locator("#legacy-settings-page")).toHaveCount(0);
});

test("React file workspace owns the global new menu without a visible legacy menu", async ({ page }) => {
  await page.goto("/");
  await page.locator("#global-new-button").click();

  const menu = page.locator("[data-react-new-menu='true']");
  await expect(menu).toBeVisible();
  await expect(menu.locator("#story-new-story-actions")).toBeVisible();
  await expect(menu.getByRole("menuitem", { name: "新建章节" })).toBeVisible();
  await expect(page.locator("#legacy-global-new-button")).toBeHidden();
  await expect(page.locator("[data-react-new-menu='true']")).toHaveCount(1);
});

test("React story project setup owns the project creation form", async ({ page }) => {
  await page.goto("/");
  await page.locator("#global-new-button").click();
  await page.getByRole("menuitem", { name: "新建项目" }).click();

  await expect(page.locator("#story-project-setup[data-react-project-setup='true']")).toBeVisible();
  await expect(page.locator("#legacy-story-project-setup")).toHaveCount(0);
  await expect(page.locator("#story-project-setup-id")).toBeVisible();
});

test("React story project setup creates an isolated project through the typed service", async ({ page, request }) => {
  const projectId = `react-setup-${Date.now()}`;
  await page.goto("/");
  await page.locator("#global-new-button").click();
  await page.getByRole("menuitem", { name: "新建项目" }).click();
  await page.locator("#story-project-setup-id").fill(projectId);
  await page.locator("#story-project-setup-name").fill("React 创建项目");
  await page.locator("#story-project-setup-description").fill("项目创建由 React 表单发起。");
  await page.locator("#story-workspace").getByRole("button", { name: "创建并打开项目", exact: true }).click();

  await expect(page.locator("#story-project-setup")).toHaveCount(0);
  await expect(page.locator("[data-react-story-content='true']")).toBeVisible();
  const response = await request.get(`/api/story/project?project_id=${encodeURIComponent(projectId)}`);
  expect(response.ok()).toBeTruthy();
  expect((await response.json()).id).toBe(projectId);
});

test("React file workspace owns the create-name dialog for project documents", async ({ page, request }) => {
  const projectId = `react-dialog-${Date.now()}`;
  expect((await request.post("/api/story/projects", { data: { project_id: projectId, name: "React 创建对话框" } })).ok()).toBeTruthy();
  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.locator("#global-new-button").click();
  await page.getByRole("menuitem", { name: "新建文档" }).click();

  await expect(page.locator("[data-react-name-modal='true']")).toBeVisible();
  await expect(page.locator("#create-name-modal-input")).toBeVisible();
  await expect(page.locator("#legacy-create-name-modal")).toHaveCount(0);
});

test("React owns the confirmation dialog projection while preserving the host action", async ({ page, request }) => {
  const projectId = `react-confirm-${Date.now()}`;
  expect((await request.post("/api/story/projects", { data: { project_id: projectId, name: "React 确认对话框" } })).ok()).toBeTruthy();
  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.locator('button[data-nav-icon="story-overview"]').click();
  await page.locator("#story-workspace").getByRole("button", { name: "返回文档", exact: true }).click();
  await page.locator("#story-context-rail").getByRole("button", { name: "删除项目", exact: true }).click();

  await expect(page.locator("[data-react-dialogs='true']")).toBeVisible();
  await expect(page.getByRole("alertdialog")).toContainText("React 确认对话框");
  await expect(page.locator("#legacy-confirm-modal")).toHaveCount(0);
  await page.getByRole("alertdialog").getByRole("button", { name: "取消", exact: true }).click();
});

test("React global interactions own toast, quick switcher and device preferences", async ({ page }) => {
  await page.goto("/");

  await page.keyboard.press("Control+Alt+P");
  await expect(page.locator("[data-react-quick-switcher='true']")).toBeVisible();
  await expect(page.locator("#legacy-quick-switcher")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(page.locator("[data-react-quick-switcher='true']")).toHaveCount(0);

  await page.evaluate(() => window.dispatchEvent(new CustomEvent("storyide:toast", { detail: { message: "React 通知", type: "success" } })));
  await expect(page.locator("[data-react-toast-region='true']")).toContainText("React 通知");
  await expect(page.locator("#legacy-toast-region")).toHaveCount(0);

  await page.getByRole("button", { name: "设置" }).first().click();
  await expect(page.locator("#settings-theme-select")).toBeVisible();
  await expect(page.locator("#settings-locale-select")).toBeVisible();
});
