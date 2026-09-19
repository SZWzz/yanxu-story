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

test("编辑器和故事设定动作暴露上下文语义", async ({ page, request }) => {
  const projectId = `ui-a11y-${Date.now()}`;
  const notePath = `第一章-${Date.now()}.md`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "无障碍语义回归" },
  });
  expect(projectResponse.ok()).toBeTruthy();
  const entityResponse = await request.post(`/api/story/entities?project_id=${encodeURIComponent(projectId)}`, {
    data: { kind: "character", name: "顾宁", summary: "灯塔守望者" },
  });
  expect(entityResponse.ok()).toBeTruthy();
  const noteResponse = await request.post(`/api/notes/${encodeURIComponent(notePath)}?project_id=${encodeURIComponent(projectId)}`, {
    data: { content: "# 第一章\n\n正文内容。" },
  });
  expect(noteResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto(`/${encodeURIComponent(notePath)}`);
  await expect(page.locator("#syntax-overlay")).toHaveAttribute("aria-hidden", "true");
  await expect(page.locator("#editor-view-switcher")).toHaveAttribute("role", "group");
  await expect(page.locator("#editor-view-switcher")).toHaveAttribute("aria-label", "编辑视图模式");

  await page.locator('button[data-nav-icon="story-overview"]').click();
  await expect(page.locator('#story-settings-section [data-entity-name="顾宁"]')).toBeVisible();
  await expect(page.locator('#story-settings-section button[aria-label="打开设定：顾宁"]')).toBeVisible();
  await expect(page.locator('#story-settings-section button[aria-label="删除设定：顾宁"]')).toBeVisible();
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

test("章节上下文入口使用成组的工作区层级", async ({ page, request }) => {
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
  await expect(actionGroup.locator("#editor-story-draw-cards")).toHaveCount(0);
  await expect(actionGroup.locator("svg[aria-hidden='true']")).toHaveCount(1);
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

test("Agent 入口进入真实会话表面且任务坞控制使用清晰的状态样式", async ({ page }) => {
  await page.goto("/");

  const agentToggle = page.locator("#agent-toggle");
  await expect(agentToggle).toBeVisible();
  await expect(agentToggle).toHaveClass(/agent-toggle/);
  await expect(agentToggle.locator(".agent-toggle-icon")).toHaveCount(1);
  await expect(agentToggle.locator(".agent-toggle-label")).toHaveCount(0);
  await expect(agentToggle).toHaveAttribute("title", "打开 Agent");
  await expect(agentToggle).toHaveAttribute("data-agent-entry", "conversation");
  await expect(page.locator("#agent-panel")).toBeHidden();

  const taskControls = page.locator("#story-task-dock-controls");
  await expect(taskControls).toBeVisible();
  await expect(taskControls).toHaveClass(/story-task-dock-controls/);
  await expect(taskControls.locator("button:visible")).toHaveCount(1);
  await expect(taskControls.getByRole("button", { name: "显示详情", exact: true }))
    .toHaveClass(/story-task-dock-control-merged/);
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

test("关系空状态可直接进入故事控制中的创建表单", async ({ page, request }) => {
  const projectId = `ui-empty-relationships-${Date.now()}`;
  const response = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "关系空状态回归" },
  });
  expect(response.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.locator('button[data-nav-icon="story-overview"]').click();

  const section = page.locator("#story-relationships-section");
  await expect(section).toBeVisible();
  await expect(page.locator("#story-continue-writing .btn-primary")).toHaveText("新建章节");
  const emptyState = section.locator('[data-empty-state="story-relationships"]');
  await expect(emptyState).toContainText("创建关系");
  await emptyState.getByRole("button", { name: "创建关系", exact: true }).click();

  const contextRelationships = page.locator("#story-context-relationships");
  await expect(page.locator("#story-context-rail")).toBeVisible();
  await expect(contextRelationships).toBeVisible();
  await expect(contextRelationships).toHaveAttribute("open", "");
  await expect(contextRelationships.locator("form")).toBeVisible();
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

test("任务坞只保留状态摘要，不复制卡片决策操作", async ({ page }) => {
  await page.goto("/");

  await expect(page.locator("#story-task-dock")).toBeVisible();
  await expect(page.locator("#story-task-dock .agent-card-action")).toHaveCount(0);
  await expect(page.locator("#story-task-dock").getByRole("button", { name: "显示详情", exact: true })).toBeVisible();
});

test("编辑器底部状态栏合并为单行并保留按需详情", async ({ page, request }) => {
  const projectId = `ui-bottom-status-${Date.now()}`;
  const notePath = `底部状态-${Date.now()}.md`;
  expect((await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "底部状态栏回归" },
  })).ok()).toBeTruthy();
  expect((await request.post(`/api/notes/${encodeURIComponent(notePath)}?project_id=${encodeURIComponent(projectId)}`, {
    data: { content: "# 第一章\n\n正文内容。" },
  })).ok()).toBeTruthy();
  expect((await request.post(`/api/story/chapters?project_id=${encodeURIComponent(projectId)}`, {
    data: { note_path: notePath, title: "第一章", content: "# 第一章\n\n正文内容。", status: "drafting" },
  })).ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto(`/${notePath.slice(0, -3).split("/").map(encodeURIComponent).join("/")}`);

  const taskHeader = page.locator("#story-task-dock-header");
  await expect(taskHeader).toHaveClass(/story-task-dock-header-compact/);
  await expect(page.locator("#story-task-dock-summary")).toHaveClass(/story-task-dock-summary-compact/);
  await expect(page.locator("#story-task-dock-controls")).toHaveClass(/story-task-dock-controls-compact/);
  await expect(page.locator("#story-task-dock").getByRole("button", { name: "显示详情", exact: true }))
    .toHaveClass(/story-task-dock-control-compact/);
  await expect.poll(() => taskHeader.evaluate((element) => element.getBoundingClientRect().height)).toBeLessThanOrEqual(48);

  await expect(page.locator("#story-task-dock")).toHaveClass(/story-task-dock-merged/);
  await expect(page.locator("#story-task-dock .story-task-dock-stats")).toBeVisible();
  await expect(page.locator("#story-task-dock-summary .story-task-dock-headline > span")).toHaveCount(1);
  const summaryAlignment = await page.locator("#story-task-dock-summary").evaluate((summary) => {
    const items = [...summary.children].filter((element) => getComputedStyle(element).display !== "none");
    return {
      centerY: items.map((element) => Math.round(element.getBoundingClientRect().top + element.getBoundingClientRect().height / 2)),
      fontSize: items.map((element) => getComputedStyle(element).fontSize),
      lineHeight: items.map((element) => getComputedStyle(element).lineHeight),
    };
  });
  expect(new Set(summaryAlignment.centerY).size).toBe(1);
  expect(new Set(summaryAlignment.fontSize).size).toBe(1);
  expect(new Set(summaryAlignment.lineHeight).size).toBe(1);
  await expect(page.locator("#editor-stats-bar")).toHaveClass(/editor-stats-bar/);
  await expect(page.locator("#editor-stats-collapsed")).toBeHidden();

  const bottomDetailsToggle = page.locator('#story-task-dock-controls button[aria-controls*="story-task-dock-content"]');
  await expect(page.locator("#story-task-dock-controls button:visible")).toHaveCount(1);
  await expect(bottomDetailsToggle).toHaveClass(/story-task-dock-control-merged/);
  await bottomDetailsToggle.click();
  await expect(page.locator("#story-task-dock-content")).toHaveClass(/story-task-dock-content-unified/);
  await expect(page.locator("#story-bottom-detail-tabs")).toHaveAttribute("role", "tablist");
  await expect(page.locator("#story-bottom-detail-tabs [role='tab']")).toHaveCount(2);
  await expect(page.locator("#story-task-dock-stats")).toBeHidden();
  await expect(page.locator("#story-task-dock-summary-content")).toBeVisible();
  await expect(page.locator("#editor-stats-details")).toBeHidden();
  await expect(page.locator("#story-task-dock-header .story-task-dock-stats")).toBeHidden();
  await expect(page.locator("#story-task-dock-content")).toBeVisible();
  await expect(bottomDetailsToggle).toHaveAttribute("aria-expanded", "true");

  await page.locator("#story-bottom-detail-tab-stats").click();
  await expect(page.locator("#story-task-dock-stats")).toBeVisible();
  await expect(page.locator("#story-task-dock-summary-content")).toBeHidden();
  await expect(page.locator("#story-bottom-detail-tab-stats")).toHaveAttribute("aria-selected", "true");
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

test("侧栏文件夹折叠图标不泄漏模板属性文本", async ({ page, request }) => {
  const projectId = `ui-sidebar-folder-icon-${Date.now()}`;
  expect((await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "侧栏图标回归" },
  })).ok()).toBeTruthy();
  expect((await request.post(`/api/folders?project_id=${encodeURIComponent(projectId)}`, {
    data: { path: "第一卷" },
  })).ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");

  const folder = page.locator('.folder-item[data-path="第一卷"]');
  await expect(folder).toBeVisible();
  await expect(folder).not.toContainText('class="flex-shrink-0 w-4 h-4');
  await expect(folder.locator('span[aria-hidden="true"]')).toHaveCount(1);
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
  const projectRoot = page.locator("#sidebar-project-root");
  await expect(projectRoot).toHaveClass(/sidebar-project-root/);
  await expect(projectRoot).toHaveCSS("border-width", "0px");
  await expect(projectRoot).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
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
  await expect(page.locator("#story-map-agent-entry")).toBeVisible();
  await expect(page.locator("#story-setting-generation")).toHaveCount(0);
  await expect(page.locator("#story-workspace .story-overview-secondary")).toHaveCount(5);
});

test("设置与故事地图导航标记当前位置", async ({ page, request }) => {
  const projectId = `ui-nav-state-${Date.now()}`;
  const response = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "导航状态回归" },
  });
  expect(response.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");

  await page.locator('button[data-nav-icon="settings"]').click();
  const settingsNav = page.locator("#settings-section-nav");
  const settingsButtons = settingsNav.locator(".settings-section-nav-item");
  await expect(settingsButtons.first()).toHaveClass(/is-active/);
  await expect(settingsButtons.first()).toHaveAttribute("aria-current", "true");
  await settingsButtons.nth(1).click();
  await expect(settingsButtons.nth(1)).toHaveClass(/is-active/);
  await expect(settingsButtons.nth(1)).toHaveAttribute("aria-current", "true");
  await expect(settingsButtons.first()).not.toHaveClass(/is-active/);
  await page.locator(".settings-page-scroll").evaluate((element) => element.scrollTo(0, element.scrollHeight));
  await expect(settingsButtons.last()).toHaveClass(/is-active/);
  await expect(settingsButtons.last()).toHaveAttribute("aria-current", "true");

  await page.locator('button[data-nav-icon="story-overview"]').click();
  const storyNav = page.locator("#story-overview-nav");
  const storyButtons = storyNav.locator(".story-overview-nav-item");
  await expect(storyButtons.first()).toHaveClass(/is-active/);
  await expect(storyButtons.first()).toHaveAttribute("aria-current", "true");
  await storyButtons.nth(1).click();
  await expect(storyButtons.nth(1)).toHaveClass(/is-active/);
  await expect(storyButtons.nth(1)).toHaveAttribute("aria-current", "true");
  await expect(storyButtons.first()).not.toHaveClass(/is-active/);
  await page.locator("#story-workspace .story-workspace-scroll").nth(1).evaluate((element) => element.scrollTo(0, element.scrollHeight));
  await expect(storyButtons.nth(4)).toHaveClass(/is-active/);
  await expect(storyButtons.nth(4)).toHaveAttribute("aria-current", "true");
});

test("编辑器正文列保持可读宽度且移动端格式按钮可触摸", async ({ page, request }) => {
  const projectId = `ui-editor-density-${Date.now()}`;
  const notePath = `密度-${Date.now()}.md`;
  expect((await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "编辑器密度回归" },
  })).ok()).toBeTruthy();
  const content = "# 第一章\n\n顾宁站在潮湿的码头边，等待雾散。";
  expect((await request.post(`/api/notes/${encodeURIComponent(notePath)}?project_id=${encodeURIComponent(projectId)}`, {
    data: { content },
  })).ok()).toBeTruthy();
  expect((await request.post(`/api/story/chapters?project_id=${encodeURIComponent(projectId)}`, {
    data: { note_path: notePath, title: "密度章节", content, status: "drafting" },
  })).ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto(`/${notePath.slice(0, -3).split("/").map(encodeURIComponent).join("/")}`);
  const editor = page.locator(".editor-wrapper");
  await expect(editor).toHaveClass(/editor-readable-width/);
  await expect.poll(() => editor.evaluate((element) => getComputedStyle(element).getPropertyValue("--editor-readable-measure").trim())).toBe("78ch");
  await expect(page.locator("#editor-semantic-gutter")).toHaveClass(/editor-semantic-gutter/);

  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(() => page.locator(".format-btn").first().evaluate((element) => Math.round(element.getBoundingClientRect().width))).toBeGreaterThanOrEqual(40);
  await expect.poll(() => page.locator(".format-btn").first().evaluate((element) => Math.round(element.getBoundingClientRect().height))).toBeGreaterThanOrEqual(40);
  await expect(page.locator(".editor-format-toolbar")).toHaveCSS("overflow-x", "auto");
});

test("故事提交历史默认收起并可从正典变更直达展开", async ({ page, request }) => {
  const projectId = `ui-story-history-${Date.now()}`;
  const response = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "提交历史渐进披露回归" },
  });
  expect(response.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.locator('button[data-nav-icon="story-overview"]').click();

  const history = page.locator("#story-history-disclosure");
  await expect(history).toBeVisible();
  await expect(history).not.toHaveAttribute("open", "");
  await history.locator("summary").click();
  await expect.poll(() => history.evaluate((element) => element.open)).toBe(true);

  await history.locator("summary").click();
  await expect(history).not.toHaveAttribute("open", "");
  await page.getByRole("button", { name: "查看 Story Commit", exact: true }).click();
  await expect.poll(() => history.evaluate((element) => element.open)).toBe(true);
  await expect(page.locator("#story-story-control")).toBeInViewport();
});

test("设置与故事地图的移动导航保持单行可横向浏览", async ({ page, request }) => {
  const projectId = `ui-mobile-nav-${Date.now()}`;
  const response = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "移动导航回归" },
  });
  expect(response.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.setViewportSize({ width: 390, height: 844 });

  const settingsTab = page.locator('.mobile-bottom-tab[aria-label="设置"]');
  await settingsTab.click();
  await expect(settingsTab).toHaveAttribute("aria-current", "page");
  const settingsNav = page.locator("#settings-section-nav");
  await expect(settingsNav).toHaveCSS("overflow-x", "auto");
  await expect(settingsNav).toHaveCSS("flex-wrap", "nowrap");
  await expect(settingsNav.locator(".settings-section-nav-item").first()).toHaveCSS("min-height", "40px");

  const storyTab = page.locator('.mobile-bottom-tab[aria-label="故事地图"]');
  await storyTab.click();
  await expect(storyTab).toHaveAttribute("aria-current", "page");
  const storyNav = page.locator("#story-overview-nav");
  await expect(storyNav).toHaveCSS("overflow-x", "auto");
  await expect(storyNav).toHaveCSS("flex-wrap", "nowrap");
  await expect(storyNav.locator(".story-overview-nav-item").first()).toHaveCSS("min-height", "40px");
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
