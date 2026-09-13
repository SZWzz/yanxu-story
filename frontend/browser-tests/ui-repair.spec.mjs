import { test, expect } from "@playwright/test";

function parseRgb(value) {
  const channels = value.match(/[\d.]+/g)?.slice(0, 3).map(Number) ?? [];
  return channels.map((channel) => channel / 255);
}

function luminance(rgb) {
  const linear = rgb.map((channel) => (
    channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4
  ));
  return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
}

function contrastRatio(foreground, background) {
  const foregroundLuminance = luminance(parseRgb(foreground));
  const backgroundLuminance = luminance(parseRgb(background));
  return (
    (Math.max(foregroundLuminance, backgroundLuminance) + 0.05)
    / (Math.min(foregroundLuminance, backgroundLuminance) + 0.05)
  );
}

test("主要与描边按钮使用明确语义并保持文字可读", async ({ page, request }) => {
  const projectId = `ui-buttons-${Date.now()}`;
  const response = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "按钮语义回归" },
  });
  expect(response.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.locator('button[data-nav-icon="story-overview"]').click();

  const outlineButton = page.locator("#story-workspace-tools");
  await expect(outlineButton).toBeVisible();
  await expect(outlineButton).toHaveClass(/btn-outline/);
  await expect(outlineButton).toHaveText("打开工具");
  // Theme variables are loaded asynchronously after the shell mounts. Wait
  // for the semantic outline color before inspecting the complete style set,
  // otherwise this assertion can race the first paint of the story workspace.
  await expect.poll(
    () => outlineButton.evaluate((element) => getComputedStyle(element).color),
  ).toBe("rgb(29, 78, 216)");

  const colors = await outlineButton.evaluate((element) => {
    const root = document.createElement("span");
    root.style.position = "fixed";
    root.style.visibility = "hidden";
    document.body.append(root);
    const resolve = (value) => {
      root.style.color = value;
      return getComputedStyle(root).color;
    };
    const buttonStyle = getComputedStyle(element);
    const headerBackground = getComputedStyle(element.closest("header")).backgroundColor;
    const result = {
      actual: buttonStyle.color,
      accent: resolve("var(--accent-primary)"),
      onAccent: resolve("var(--on-accent)"),
      background: headerBackground,
    };
    root.remove();
    return result;
  });

  expect(colors.actual).toBe(colors.accent);
  expect(colors.actual).not.toBe(colors.onAccent);
  expect(contrastRatio(colors.actual, colors.background)).toBeGreaterThanOrEqual(4.5);
});

test("全局新建按钮不重复显示加号", async ({ page }) => {
  await page.goto("/");

  const newButton = page.locator("#global-new-button");
  await expect(newButton).toContainText("+ 新建");
  await expect(newButton.locator("svg")).toHaveCount(0);
  await expect(newButton).toHaveClass(/btn-primary/);
  await expect(newButton).toHaveCSS("border-radius", "8px");
  await expect(newButton).toHaveCSS("font-weight", "600");
  await expect(page.getByRole("button", { name: "+ 新建", exact: true }).nth(1)).toHaveClass(/btn-primary/);
});

test("章节核心操作按钮使用成组的主次层级", async ({ page, request }) => {
  const projectId = `ui-editor-actions-${Date.now()}`;
  const notePath = `第一章-${Date.now()}.md`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "章节操作按钮回归" },
  });
  expect(projectResponse.ok()).toBeTruthy();

  const noteResponse = await request.post(`/api/notes/${encodeURIComponent(notePath)}?project_id=${encodeURIComponent(projectId)}`, {
    data: { content: "# 第一章\n\n正文内容。" },
  });
  expect(noteResponse.ok()).toBeTruthy();
  const chapterResponse = await request.post(`/api/story/chapters?project_id=${encodeURIComponent(projectId)}`, {
    data: { note_path: notePath, title: "第一章", content: "# 第一章\n\n正文内容。", status: "drafting" },
  });
  expect(chapterResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto(`/${notePath.slice(0, -3).split("/").map(encodeURIComponent).join("/")}`);

  const actionGroup = page.locator("#editor-story-action-group");
  await expect(actionGroup).toBeVisible();
  await expect(actionGroup).toHaveClass(/editor-story-action-group/);
  await expect(actionGroup.locator("#editor-story-context")).toHaveClass(/btn-secondary/);
  await expect(actionGroup.locator("#editor-story-draw-cards")).toHaveClass(/btn-primary/);
  await expect(actionGroup.locator("svg[aria-hidden='true']")).toHaveCount(2);
});

test("编辑器与任务坞使用清晰的工作区层级", async ({ page, request }) => {
  const projectId = `ui-editor-shell-${Date.now()}`;
  const notePath = `第一章-${Date.now()}.md`;
  expect((await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "编辑器层级回归" },
  })).ok()).toBeTruthy();
  expect((await request.post(`/api/notes/${encodeURIComponent(notePath)}?project_id=${encodeURIComponent(projectId)}`, {
    data: { content: "# 第一章\n\n正文内容。" },
  })).ok()).toBeTruthy();
  expect((await request.post(`/api/story/chapters?project_id=${encodeURIComponent(projectId)}`, {
    data: { note_path: notePath, title: "第一章", content: "# 第一章\n\n正文内容。", status: "drafting" },
  })).ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto(`/${notePath.slice(0, -3).split("/").map(encodeURIComponent).join("/")}`);

  await expect(page.locator("#editor-toolbar")).toHaveClass(/editor-toolbar-surface/);
  await expect(page.locator("#editor-document-title")).toHaveClass(/editor-document-title/);
  await expect(page.locator("#editor-view-switcher")).toHaveClass(/editor-view-switcher/);
  await expect(page.locator("#editor-format-toolbar")).toHaveClass(/editor-format-toolbar/);
  await expect(page.locator("#story-task-dock")).toHaveClass(/story-task-dock/);
  await expect(page.locator("#story-task-dock-header")).toHaveClass(/story-task-dock-header/);
  const taskCards = page.locator("#story-task-dock-content .story-task-dock-toggle");
  await expect(taskCards).toHaveCount(4);
  await expect(taskCards.first()).toHaveClass(/btn-secondary/);
});

test("全局 Agent 入口和任务坞控制使用清晰的状态样式", async ({ page }) => {
  await page.goto("/");

  const agentToggle = page.locator("#agent-toggle");
  await expect(agentToggle).toBeVisible();
  await expect(agentToggle).toHaveClass(/agent-toggle/);
  await expect(agentToggle.locator(".agent-toggle-icon")).toHaveCount(1);
  await expect(agentToggle.locator(".agent-toggle-label")).toHaveCount(0);
  await expect(agentToggle).toHaveCSS("min-height", "56px");

  const taskControls = page.locator("#story-task-dock-controls");
  await expect(taskControls).toBeVisible();
  await expect(taskControls).toHaveClass(/story-task-dock-controls/);
  await expect(taskControls.locator("[aria-pressed='true']")).toHaveCount(1);
  await expect(taskControls.locator(".task-dock-chevron")).toHaveCount(1);
});

test("左侧图标导航保持干净并用视觉分隔标记故事工具组", async ({ page }) => {
  await page.goto("/");

  const rail = page.locator(".icon-rail");
  await expect(rail).toHaveAttribute("role", "navigation");
  await expect(rail).toHaveAttribute("aria-label", "工作区导航");
  await expect(rail).toHaveAttribute("data-surface", "workspace-navigation");
  await expect(rail.locator(".icon-rail-group-label")).toHaveCount(0);

  const storyTools = rail.locator('[data-nav-group="story-tools"]');
  await expect(storyTools).toHaveAttribute("role", "group");
  await expect(storyTools).toHaveAttribute("aria-label", "故事工具");
  await expect(storyTools).toHaveCSS("border-top-width", "1px");
  await expect(storyTools.locator('button[data-nav-icon="story-rag"]')).toBeVisible();
  await expect(storyTools.locator('button[data-nav-icon="story-graph"]')).toBeVisible();
  await expect(rail.locator('[data-nav-group="story"] button[data-nav-icon="story-overview"]')).toBeVisible();
});

test("左侧栏面板标题使用稳定的工作区层级，而不是全大写装饰", async ({ page }) => {
  await page.goto("/");
  await page.locator('button[data-nav-icon="files"]').click();

  const filesGroup = page.locator('.icon-rail-group[data-nav-group="files"]');
  const storyGroup = page.locator('.icon-rail-group[data-nav-group="story"]');
  const toolsGroup = page.locator('.icon-rail-group[data-nav-group="story-tools"]');
  await expect(filesGroup).toHaveAttribute("data-surface", "resource-navigation");
  await expect(storyGroup).toHaveAttribute("data-surface", "story-navigation");
  await expect(toolsGroup).toHaveAttribute("data-surface", "story-tools");

  const header = page.locator(".sidebar-panel-header").first();
  await expect(header).toBeVisible();
  await expect(header).not.toHaveCSS("text-transform", "uppercase");
});

test("故事设置空状态说明下一步动作", async ({ page, request }) => {
  const projectId = `ui-empty-settings-${Date.now()}`;
  const response = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "空状态回归" },
  });
  expect(response.ok()).toBeTruthy();

  await page.addInitScript((id) => {
    localStorage.setItem("storyProjectId", id);
    localStorage.setItem("sidebarPanelCollapsed", "false");
  }, projectId);
  await page.goto("/");
  await page.locator('button[data-nav-icon="story-overview"]').click();

  const emptyState = page.locator('[data-empty-state="story-settings"]');
  await expect(emptyState).toHaveAttribute("role", "status");
  await expect(emptyState).toContainText("添加设定");
});

test("故事概览隐藏明显导入噪声并提示原始记录仍然保留", async ({ page, request }) => {
  const projectId = `ui-entity-cleanup-${Date.now()}`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "设定清理回归" },
  });
  expect(projectResponse.ok()).toBeTruthy();

  for (const entity of [
    { kind: "character", name: "gu", summary: "" },
    { kind: "character", name: "顾yuan", summary: "" },
    { kind: "character", name: "顾宁", summary: "灯塔守望者", aliases: ["阿宁"] },
    { kind: "world", name: "玄黄界", summary: "" },
    { kind: "world_rule", name: "玄黄界", summary: "玄黄界的基础规则" },
  ]) {
    const entityResponse = await request.post(`/api/story/entities?project_id=${encodeURIComponent(projectId)}`, {
      data: entity,
    });
    expect(entityResponse.ok()).toBeTruthy();
  }

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.locator('button[data-nav-icon="story-overview"]').click();

  const list = page.locator("#story-settings-list");
  await expect(list).toContainText("顾宁");
  await expect(list).not.toContainText("gu");
  await expect(list).not.toContainText("顾yuan");
  await expect(list.locator('[data-entity-name="玄黄界"]')).toHaveCount(1);
  await expect(page.locator(".story-data-notice").first()).toContainText("原始数据未删除");
});

test("Agent 使用覆盖式桌面抽屉，不挤压编辑器", async ({ page }) => {
  await page.goto("/");

  await page.locator("#agent-toggle").click();
  await expect(page.locator("#agent-panel")).toBeVisible();

  const panelLayout = await page.locator("#agent-panel").evaluate((element) => {
    const rect = element.getBoundingClientRect();
    const style = getComputedStyle(element);
    return { position: style.position, width: rect.width, right: rect.right };
  });

  expect(panelLayout.position).toBe("fixed");
  expect(panelLayout.width).toBeGreaterThanOrEqual(320);
  expect(panelLayout.right).toBeLessThanOrEqual(1280);
});

test("Agent 抽屉的按钮和输入区使用统一的工作面板层级", async ({ page }) => {
  await page.goto("/");
  await page.locator("#agent-toggle").click();

  const panel = page.locator("#agent-panel");
  await expect(panel).toHaveClass(/agent-panel/);
  await expect(panel.locator(".agent-panel-header")).toBeVisible();
  await expect(panel.locator(".agent-panel-brand-icon")).toHaveCount(1);
  await expect(panel.locator(".agent-session-controls")).toBeVisible();
  await expect(panel.locator(".agent-session-controls .btn")).toHaveCount(2);
  await expect(panel.locator(".agent-context-bar")).toBeVisible();
  await expect(panel.locator("#agent-context")).toBeVisible();
  await expect(panel.locator("#agent-context")).toHaveClass(/agent-composer-icon-button/);
  await expect(panel.locator("#agent-input")).toHaveClass(/agent-composer-input/);
  await expect(panel.locator("button[type='submit']")).toHaveClass(/btn-primary/);
});

test("移动端 Agent 打开时隐藏底部导航，避免层级重叠", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");

  await page.locator("#agent-toggle").click();
  await expect(page.locator("#agent-panel")).toBeVisible();
  await expect(page.locator(".mobile-bottom-tabs")).toBeHidden();
});

test("任务坞只保留状态摘要，不复制卡片决策操作", async ({ page }) => {
  await page.goto("/");

  await expect(page.locator("#story-task-dock")).toBeVisible();
  await expect(page.locator("#story-task-dock .agent-card-action")).toHaveCount(0);
  await expect(page.locator("#story-task-dock").getByRole("button", { name: "显示详情", exact: true })).toBeVisible();
});

test("Agent 模型不可用时显示本地化状态和设置入口", async ({ page }) => {
  await page.goto("/");
  await page.locator("#agent-toggle").click();
  await page.locator("#agent-input").fill("你好");

  const messageResponse = page.waitForResponse((response) =>
    response.request().method() === "POST"
      && response.url().includes("/api/agent/sessions/")
      && response.url().includes("/messages"),
  );
  await page.locator("#agent-panel").getByRole("button", { name: "发送", exact: true }).click();
  expect((await messageResponse).ok()).toBeTruthy();

  await expect(page.locator("#agent-panel")).toContainText("尚未配置模型");
  await expect(page.locator("#agent-panel")).not.toContainText("no model provider is configured");
  await expect(page.locator("#agent-panel").getByRole("button", { name: "前往模型设置", exact: true }).first()).toBeVisible();
});

test("Agent 只保留全局入口，欢迎态不重复快捷动作", async ({ page, request }) => {
  const projectId = `ui-agent-actions-${Date.now()}`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "Agent 入口收口回归" },
  });
  expect(projectResponse.ok()).toBeTruthy();
  const chapterResponse = await request.post(`/api/story/chapters?project_id=${encodeURIComponent(projectId)}`, {
    data: { note_path: "第一章.md", title: "第一章", content: "收口正文。", status: "drafting" },
  });
  expect(chapterResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.locator('button[data-nav-icon="story-overview"]').click();
  await page.locator("#story-chapters").getByRole("button", { name: "打开正文" }).click();

  await expect(page.locator("#editor-agent")).toHaveCount(0);
  await page.locator("#agent-toggle").click();
  const welcomeActions = page.locator(".agent-welcome-actions");
  await expect(welcomeActions).toBeVisible();
  await expect(welcomeActions.getByRole("button", { name: "查看当前上下文", exact: true })).toHaveCount(1);
  await expect(welcomeActions.getByRole("button", { name: "开始本章创作", exact: true })).toHaveCount(0);
  await expect(welcomeActions.getByRole("button", { name: "检查交付", exact: true })).toHaveCount(0);
  await expect(page.locator("#agent-panel .agent-composer").getByRole("button", { name: "开始本章创作", exact: true })).toHaveCount(1);
  await expect(page.locator("#agent-panel .agent-composer").getByRole("button", { name: "检查交付", exact: true })).toHaveCount(1);
});

test("左侧文件树区分故事资料与用户文件并显示项目名称", async ({ page, request }) => {
  const projectId = `ui-file-groups-${Date.now()}`;
  const projectName = "左侧资料分组回归";
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: projectName },
  });
  expect(projectResponse.ok()).toBeTruthy();

  for (const notePath of ["人物.md", "世界.md", "关系.md", "故事线.md", "草稿.md"]) {
    const noteResponse = await request.post(`/api/notes/${encodeURIComponent(notePath)}?project_id=${encodeURIComponent(projectId)}`, {
      data: { content: `# ${notePath}` },
    });
    expect(noteResponse.ok()).toBeTruthy();
  }

  await page.addInitScript((id) => {
    localStorage.setItem("storyProjectId", id);
    localStorage.setItem("sidebarPanelCollapsed", "false");
  }, projectId);
  await page.goto("/");

  await expect(page.locator("#project-root-label")).toHaveText(projectName);
  const storyFiles = page.locator('[data-story-files-group="system"]');
  await expect(storyFiles).toBeVisible();
  await expect(storyFiles).toContainText("人物");
  await expect(storyFiles).toContainText("世界");
  await expect(storyFiles.locator('.note-item[data-path="草稿.md"]')).toHaveCount(0);
  await expect(page.locator('[data-story-files-group="user"] .note-item[data-path="草稿.md"]')).toBeVisible();
});

test("左侧文件面板使用稳定的导航控件层级", async ({ page, request }) => {
  const projectId = `ui-sidebar-shell-${Date.now()}`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "文件面板层级回归" },
  });
  expect(projectResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => {
    localStorage.setItem("storyProjectId", id);
    localStorage.setItem("sidebarPanelCollapsed", "false");
  }, projectId);
  await page.goto("/");

  await expect(page.locator("#sidebar-file-panel")).toHaveClass(/sidebar-file-panel/);
  await expect(page.locator("#sidebar-files-header")).toHaveClass(/sidebar-files-header/);
  await expect(page.locator("#global-new-button")).toHaveClass(/sidebar-new-button/);
  await expect(page.locator("#sidebar-project-tree")).toHaveClass(/sidebar-project-tree/);
  await expect(page.locator("#sidebar-project-root")).toHaveClass(/sidebar-project-root/);
  await expect(page.locator("#sidebar-tree-toolbar")).toHaveClass(/sidebar-tree-toolbar/);
  await expect(page.locator("#sidebar-tree-toolbar .sidebar-tree-toolbar-actions")).toHaveCount(1);
  await expect(page.locator("#sidebar-tree-toolbar .sidebar-tree-toolbar-action")).toHaveCount(3);
  await expect(page.locator("#sidebar-drag-zone")).toHaveClass(/sidebar-drag-zone/);
});

test("故事总览的次级区块使用分组层级而不是重复卡片边框", async ({ page, request }) => {
  const projectId = `ui-overview-sections-${Date.now()}`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "总览分组层级回归" },
  });
  expect(projectResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.locator('button[data-nav-icon="story-overview"]').click();

  await expect(page.locator("#sidebar-file-panel")).toBeHidden();
  await expect(page.locator(".sidebar-panel")).toHaveCSS("width", "0px");
  await expect(page.locator("#story-context-rail")).toBeHidden();
  await expect(page.locator("#story-workspace")).toHaveCSS("position", "relative");
  await expect(page.locator("#story-workspace-header")).toHaveClass(/story-workspace-header/);
  await expect(page.locator("#story-overview-nav")).toBeVisible();
  await expect(page.locator("#story-overview-nav button")).toHaveCount(6);
  await expect(page.locator("#story-overview-summary")).toHaveClass(/story-overview-summary/);
  await expect(page.locator("#story-overview-content")).toHaveClass(/story-workspace-content/);

  // The Settings-style shell is shared by both views, but the two workspaces
  // must remain mutually exclusive instead of rendering as a split screen.
  await page.locator('button[data-nav-icon="settings"]').click();
  await expect(page.locator("#settings-page-header")).toBeVisible();
  await page.locator('button[data-nav-icon="story-overview"]').click();
  await expect(page.locator("#story-workspace-header")).toBeVisible();
  await expect(page.locator("#settings-page-header")).toBeHidden();
  await expect(page.locator("#sidebar-file-panel")).toBeHidden();
  await expect(page.locator(".sidebar-panel")).toHaveCSS("width", "0px");
  await expect(page.locator("#story-context-rail")).toBeHidden();

  await page.getByRole("button", { name: "确定性检查", exact: true }).click();
  await expect(page.locator("#story-deterministic-checks")).toBeInViewport();
  await expect(page.locator("#story-setting-generation")).toHaveClass(/story-overview-secondary/);
  await expect(page.locator("#story-workspace .story-overview-secondary")).toHaveCount(6);
});

test("统一图谱入口包含关系网络与反向链接视图", async ({ page, request }) => {
  const projectId = `ui-backlink-graph-${Date.now()}`;
  const sourcePath = "章节/第一章.md";
  const targetPath = "设定/灯塔.md";
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "反向链接图谱回归" },
  });
  expect(projectResponse.ok()).toBeTruthy();
  for (const [path, content] of [
    [sourcePath, `# 第一章\n\n[[${targetPath.slice(0, -3)}]]`],
    [targetPath, "# 灯塔\n\n守望者记录。"],
  ]) {
    const response = await request.post(`/api/notes/${encodeURIComponent(path)}?project_id=${encodeURIComponent(projectId)}`, {
      data: { content },
    });
    expect(response.ok()).toBeTruthy();
  }

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto(`/${targetPath.slice(0, -3).split("/").map(encodeURIComponent).join("/")}`);
  await expect(page.locator("#note-editor")).toBeVisible();
  await expect(page.locator('button[data-nav-icon="backlinks"]')).toHaveCount(0);

  await expect(page.locator('button[data-nav-icon="story-graph"]')).toHaveCount(1);
  await page.locator('button[data-nav-icon="story-graph"]').click();
  await expect(page.locator("#graph-overlay")).toBeVisible();
  await expect(page.locator("#backlinks-panel")).toBeHidden();
  await expect(page.locator("#graph-toolbar")).toBeVisible();
  await expect(page.locator("#graph-toolbar")).toContainText("图谱");
  await expect(page.locator("#graph-legend")).toBeVisible();
  await expect(page.locator("#graph-source-list")).toBeVisible();
  await page.locator('[data-graph-mode="references"]').click();
  await expect(page.locator("#graph-overlay")).toHaveClass(/graph-reference-mode/);
  await expect(page.locator("#graph-reference-inspector")).toBeVisible();
  await expect(page.locator("#graph-reference-inspector")).toContainText("第一章");
  await expect(page.locator('[data-graph-mode="references"]')).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("#graph-reference-inspector")).toContainText("入链");

  const toolbarBounds = await page.locator("#graph-toolbar").boundingBox();
  const inspectorBounds = await page.locator("#graph-reference-inspector").boundingBox();
  expect(toolbarBounds).not.toBeNull();
  expect(inspectorBounds).not.toBeNull();
  expect(toolbarBounds.x + toolbarBounds.width).toBeLessThanOrEqual(inspectorBounds.x + 1);
  expect(inspectorBounds.height).toBeLessThanOrEqual(480);
  expect(Math.abs(toolbarBounds.y - inspectorBounds.y)).toBeLessThanOrEqual(1);
  expect(Math.abs(toolbarBounds.width - inspectorBounds.width)).toBeLessThanOrEqual(1);
  expect(Math.abs(toolbarBounds.height - inspectorBounds.height)).toBeLessThanOrEqual(1);
});
