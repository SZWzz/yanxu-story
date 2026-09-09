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
  await expect(page.locator('script[src*="/app.js"]')).toHaveAttribute("src", /v=0\.3\.2&ui=18/);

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

test("故事能力入口集中在左侧上部且图标语义不重复", async ({ page }) => {
  await page.goto("/");

  const rail = page.locator(".icon-rail");
  for (const label of ["项目概览", "世界设定", "人物", "关系与事实", "故事线", "检索与上下文", "统一图谱"]) {
    await expect(rail.locator(`button[aria-label="${label}"]`)).toBeVisible();
  }

  const navigationIcons = await rail.locator("[data-nav-icon]").evaluateAll((elements) =>
    elements.map((element) => ({
      name: element.dataset.navIcon,
      role: element.dataset.iconRole,
      y: element.getBoundingClientRect().top,
    })),
  );
  expect(new Set(navigationIcons.map((icon) => icon.role)).size).toBe(navigationIcons.length);
  const settings = navigationIcons.find((icon) => icon.name === "settings");
  expect(settings).toBeTruthy();
  for (const icon of navigationIcons.filter((item) => item.name !== "settings")) {
    expect(icon.y).toBeLessThan(settings.y);
  }
});

test("故事侧栏入口点击后切换到对应面板", async ({ page, request }) => {
  const projectId = `sidebar${Date.now()}`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `侧栏回归 ${projectId}` },
  });
  expect(projectResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");

  await page.locator('button[data-nav-icon="story-overview"]').click();
  await expect(page.locator("#story-workspace")).toBeVisible();
  await expect(page.locator("#story-workspace")).toContainText("项目概览");
  await page.locator("#story-workspace").getByRole("button", { name: "返回文档", exact: true }).click();
  await expect(page.locator("#story-workspace")).toBeHidden();

  for (const [module, label] of [
    ["world", "世界设定"],
    ["entities", "人物"],
    ["relations", "关系与事实"],
    ["threads", "故事线"],
    ["rag", "检索与上下文"],
    ["graph", "统一图谱"],
  ]) {
    await page.locator(`button[data-nav-icon="story-${module}"]`).click();
    await expect(page.locator(`#story-${module}-panel`), label).toBeVisible();
  }
});

test("故事上下文入口是可拖动悬浮球且不占用编辑器标题栏", async ({ page, request }) => {
  const projectId = `contextfloat${Date.now()}`;
  const notePath = `第一章-${Date.now()}.md`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `上下文悬浮球回归 ${projectId}` },
  });
  expect(projectResponse.ok()).toBeTruthy();

  const noteResponse = await request.post(`/api/notes/${encodeURIComponent(notePath)}?project_id=${encodeURIComponent(projectId)}`, {
    data: { content: "# 第一章\n\n正文内容。" },
  });
  expect(noteResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => {
    localStorage.setItem("storyProjectId", id);
    localStorage.setItem("storyContextOpen", "false");
    localStorage.removeItem("storyContextPosition");
  }, projectId);
  const noteUrl = `/${notePath.slice(0, -3).split("/").map(encodeURIComponent).join("/")}`;
  await page.goto(noteUrl);
  await expect(page.locator("#note-editor")).toHaveValue("# 第一章\n\n正文内容。");

  const wrapper = page.locator(".story-context-toggle-wrap");
  const toggle = page.locator("#story-context-toggle");
  await expect(wrapper).toHaveCSS("position", "fixed");
  await expect(toggle).toHaveAttribute("aria-label", "打开故事上下文");
  await expect(page.locator("#editor-toolbar #story-context-toggle")).toHaveCount(0);

  const before = await toggle.boundingBox();
  expect(before).not.toBeNull();
  const startX = before.x + before.width / 2;
  const startY = before.y + before.height / 2;
  const targetX = Math.max(12, before.x - 120);
  const targetY = before.y + 90;
  await page.mouse.move(startX, startY);
  await page.mouse.down();
  await page.mouse.move(targetX + before.width / 2, targetY + before.height / 2, { steps: 6 });
  await page.mouse.up();

  await expect.poll(async () => {
    const box = await wrapper.boundingBox();
    return box ? { x: Math.round(box.x), y: Math.round(box.y) } : null;
  }).toEqual({ x: Math.round(targetX), y: Math.round(targetY) });
  await expect(toggle).toBeVisible();
  await expect(page.locator("#story-context-rail")).toHaveClass(/story-context-rail-collapsed/);
  await expect.poll(() => page.evaluate(() => {
    const position = JSON.parse(localStorage.getItem("storyContextPosition") || "null");
    return position ? { left: Math.round(position.left), top: Math.round(position.top) } : null;
  })).toEqual({ left: Math.round(targetX), top: Math.round(targetY) });
});

test("故事上下文新建人物和世界会同步到对应 Markdown", async ({ page, request }) => {
  const projectId = `contextrecords${Date.now()}`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `上下文结构化创建回归 ${projectId}` },
  });
  expect(projectResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => {
    localStorage.setItem("storyProjectId", id);
    localStorage.setItem("storyContextOpen", "false");
  }, projectId);
  await page.goto("/");
  await page.locator("#story-context-toggle").click();

  const rail = page.locator("#story-context-rail");
  await expect(rail).toBeVisible();
  const settingsSection = rail.locator('details:has(select[aria-label="设定类型"])').first();
  await settingsSection.locator("summary").click();
  const settingsForm = settingsSection.locator('form:has(select[aria-label="设定类型"])');

  await settingsForm.locator("select").selectOption("character");
  await settingsForm.locator('input[aria-label="名称"]').fill("顾宁");
  await settingsForm.locator('textarea[aria-label="简短摘要"]').fill("灯塔守望者");
  const personResponse = page.waitForResponse((response) =>
    response.request().method() === "POST" && response.url().includes("/api/story/entities"),
  );
  await settingsForm.getByRole("button", { name: "添加设定", exact: true }).click();
  expect((await personResponse).ok()).toBeTruthy();

  await settingsForm.locator("select").selectOption("world");
  await settingsForm.locator('input[aria-label="名称"]').fill("潮汐世界");
  await settingsForm.locator('textarea[aria-label="简短摘要"]').fill("潮汐决定航路");
  const worldResponse = page.waitForResponse((response) =>
    response.request().method() === "POST" && response.url().includes("/api/story/entities"),
  );
  await settingsForm.getByRole("button", { name: "添加设定", exact: true }).click();
  expect((await worldResponse).ok()).toBeTruthy();

  await expect.poll(async () => {
    const [peopleResponse, worldResponse] = await Promise.all([
      request.get(`/api/notes/${encodeURIComponent("人物.md")}?project_id=${encodeURIComponent(projectId)}`),
      request.get(`/api/notes/${encodeURIComponent("世界.md")}?project_id=${encodeURIComponent(projectId)}`),
    ]);
    const people = peopleResponse.ok() ? await peopleResponse.json() : {};
    const world = worldResponse.ok() ? await worldResponse.json() : {};
    return {
      people: people.content || "",
      world: world.content || "",
    };
  }).toEqual(expect.objectContaining({
    people: expect.stringContaining("### 顾宁"),
    world: expect.stringContaining("- 潮汐世界：潮汐决定航路"),
  }));
  await expect(page.locator('.note-item[data-path="人物.md"]')).toBeVisible();
  await expect(page.locator('.note-item[data-path="世界.md"]')).toBeVisible();
});

test("左侧人物、世界和关系面板删除会同步移除 Markdown 条目", async ({ page, request }) => {
  const projectId = `deletestory${Date.now()}`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `故事设定删除回归 ${projectId}` },
  });
  expect(projectResponse.ok()).toBeTruthy();

  const createEntity = async (kind, name) => {
    const response = await request.post(`/api/story/entities?project_id=${encodeURIComponent(projectId)}`, {
      data: { kind, name },
    });
    expect(response.ok()).toBeTruthy();
    return response.json();
  };
  const person = await createEntity("character", "顾宁");
  const otherPerson = await createEntity("character", "林澈");
  const world = await createEntity("world", "潮汐世界");
  const relationshipResponse = await request.post(`/api/story/relationships?project_id=${encodeURIComponent(projectId)}`, {
    data: {
      source_entity_id: person.id,
      target_entity_id: otherPerson.id,
      relation_type: "friend",
    },
  });
  expect(relationshipResponse.ok()).toBeTruthy();
  const relationship = await relationshipResponse.json();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");

  const relationsPanel = page.locator("#story-relations-panel");
  await page.locator('button[data-nav-icon="story-relations"]').click();
  await expect(relationsPanel).toBeVisible();
  await expect(relationsPanel).toContainText("顾宁");
  await relationsPanel.getByRole("button", { name: "删除关系", exact: true }).click();
  await expect(page.getByRole("alertdialog")).toContainText("顾宁");
  const deleteRelationshipResponse = page.waitForResponse((response) =>
    response.request().method() === "DELETE" && response.url().includes(`/api/story/relationships/${relationship.id}`),
  );
  await page.getByRole("alertdialog").getByRole("button", { name: "删除关系", exact: true }).click();
  expect((await deleteRelationshipResponse).ok()).toBeTruthy();
  await expect.poll(async () => (await request.get(
    `/api/story/relationships/${relationship.id}?project_id=${encodeURIComponent(projectId)}`,
  )).status()).toBe(404);
  const relationDocument = await (await request.get(
    `/api/notes/${encodeURIComponent("关系.md")}?project_id=${encodeURIComponent(projectId)}`,
  )).json();
  expect(relationDocument.content).not.toContain(`<!-- storyide:relationship:${relationship.id} -->`);

  const worldPanel = page.locator("#story-world-panel");
  await page.locator('button[data-nav-icon="story-world"]').click();
  await expect(worldPanel).toBeVisible();
  await expect(worldPanel).toContainText("潮汐世界");
  await worldPanel.getByRole("button", { name: "删除设定", exact: true }).click();
  await expect(page.getByRole("alertdialog")).toContainText("潮汐世界");
  const deleteWorldResponse = page.waitForResponse((response) =>
    response.request().method() === "DELETE" && response.url().includes(`/api/story/entities/${world.id}`),
  );
  await page.getByRole("alertdialog").getByRole("button", { name: "删除设定", exact: true }).click();
  expect((await deleteWorldResponse).ok()).toBeTruthy();
  await expect.poll(async () => (await request.get(
    `/api/story/entities/${world.id}?project_id=${encodeURIComponent(projectId)}`,
  )).status()).toBe(404);
  const worldDocument = await (await request.get(
    `/api/notes/${encodeURIComponent("世界.md")}?project_id=${encodeURIComponent(projectId)}`,
  )).json();
  expect(worldDocument.content).not.toContain(`<!-- storyide:entity:${world.id} -->`);

  const entitiesPanel = page.locator("#story-entities-panel");
  await page.locator('button[data-nav-icon="story-entities"]').click();
  await expect(entitiesPanel).toBeVisible();
  await expect(entitiesPanel).toContainText("顾宁");
  await entitiesPanel.locator(`[data-story-entity-id="${person.id}"]`).getByRole("button", { name: "删除设定", exact: true }).click();
  await expect(page.getByRole("alertdialog")).toContainText("顾宁");
  const deletePersonResponse = page.waitForResponse((response) =>
    response.request().method() === "DELETE" && response.url().includes(`/api/story/entities/${person.id}`),
  );
  await page.getByRole("alertdialog").getByRole("button", { name: "删除设定", exact: true }).click();
  expect((await deletePersonResponse).ok()).toBeTruthy();
  await expect.poll(async () => (await request.get(
    `/api/story/entities/${person.id}?project_id=${encodeURIComponent(projectId)}`,
  )).status()).toBe(404);
  const peopleDocument = await (await request.get(
    `/api/notes/${encodeURIComponent("人物.md")}?project_id=${encodeURIComponent(projectId)}`,
  )).json();
  expect(peopleDocument.content).not.toContain(`<!-- storyide:entity:${person.id} -->`);
});

test("新建章节在项目根目录创建 Markdown 并同步 Story 元数据", async ({ page, request }) => {
  const projectId = `chapter${Date.now()}`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `章节入口回归 ${projectId}` },
  });
  expect(projectResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.locator("#global-new-button").click();
  await page.getByRole("menuitem", { name: "新建章节" }).click();
  await page.locator("#create-name-modal-input").fill("第一章");
  await page.getByRole("button", { name: "创建", exact: true }).click();

  await expect.poll(async () => {
    const [documentsResponse, chaptersResponse] = await Promise.all([
      request.get(`/api/notes?project_id=${encodeURIComponent(projectId)}`),
      request.get(`/api/story/chapters?project_id=${encodeURIComponent(projectId)}`),
    ]);
    const documents = await documentsResponse.json();
    const chapters = await chaptersResponse.json();
    const chapter = (chapters.chapters || [])[0];
    return {
      folder: documents.project_root?.id === projectId,
      note: (documents.notes || []).some((note) => note.path === "第一章.md"),
      chapterPath: chapter?.note_path || "",
    };
  }).toEqual({ folder: true, note: true, chapterPath: "第一章.md" });
});

test("从文件夹入口新建章节会创建在当前文件夹并同步 Story 元数据", async ({ page, request }) => {
  const projectId = `folderchapter${Date.now()}`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `文件夹章节回归 ${projectId}` },
  });
  expect(projectResponse.ok()).toBeTruthy();

  const folderResponse = await request.post(`/api/folders?project_id=${encodeURIComponent(projectId)}`, {
    data: { path: "第一卷" },
  });
  expect(folderResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  const folder = page.locator('.folder-item[data-path="第一卷"]');
  await expect(folder).toBeVisible();
  await folder.hover();
  await folder.locator(".hover-buttons button").first().click();
  await page.getByRole("menuitem", { name: "新建章节" }).click();
  await page.locator("#create-name-modal-input").fill("第二章");
  await page.getByRole("button", { name: "创建", exact: true }).click();
  await expect(page.locator("#create-name-modal-input")).toBeHidden();

  // Once a chapter in the folder is open, the global + New action keeps the
  // same folder context instead of silently falling back to the project root.
  await page.locator("#global-new-button").click();
  await page.getByRole("menuitem", { name: "新建章节" }).click();
  await page.locator("#create-name-modal-input").fill("第三章");
  await page.getByRole("button", { name: "创建", exact: true }).click();

  await expect.poll(async () => {
    const [documentsResponse, chaptersResponse] = await Promise.all([
      request.get(`/api/notes?project_id=${encodeURIComponent(projectId)}`),
      request.get(`/api/story/chapters?project_id=${encodeURIComponent(projectId)}`),
    ]);
    const documents = await documentsResponse.json();
    const chapters = await chaptersResponse.json();
    const notePaths = new Set((documents.notes || []).map((note) => note.path));
    const chapterPaths = new Set((chapters.chapters || []).map((chapter) => chapter.note_path));
    return {
      notes: ["第一卷/第二章.md", "第一卷/第三章.md"].every((path) => notePaths.has(path)),
      chapters: ["第一卷/第二章.md", "第一卷/第三章.md"].every((path) => chapterPaths.has(path)),
    };
  }).toEqual({ notes: true, chapters: true });
});

test("无项目新建章节会在项目创建后继续进入章节命名", async ({ page }) => {
  await page.route("**/api/story/projects", async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ projects: [], unclaimed_projects: [] }),
      });
      return;
    }
    await route.continue();
  });

  await page.goto("/");
  await page.locator("#global-new-button").click();
  await page.getByRole("menuitem", { name: "新建章节" }).click();
  await expect(page.locator("#story-project-setup")).toBeVisible();

  const projectId = `chapterfollowup${Date.now()}`;
  await page.locator("#story-project-setup-id").fill(projectId);
  await page.locator("#story-project-setup-name").fill("章节续接回归");
  await page.locator("#story-project-setup").getByRole("button", { name: "创建并打开项目", exact: true }).click();

  await expect(page.locator("#create-name-modal-input")).toBeVisible();
  await expect(page.locator("#create-name-modal-input")).toHaveAttribute("placeholder", "章节标题");
});

test("项目管理可以在确认后删除当前项目并切换到剩余项目", async ({ page, request }) => {
  const removableId = `remove${Date.now()}`;
  const remainingId = `keep${Date.now()}`;
  for (const [projectId, name] of [[removableId, "待删除故事"], [remainingId, "保留故事"]]) {
    const response = await request.post("/api/story/projects", {
      data: { project_id: projectId, name },
    });
    expect(response.ok()).toBeTruthy();
  }
  const noteResponse = await request.post(`/api/notes/正文.md?project_id=${removableId}`, {
    data: { content: "这份文档会随着项目一起删除。" },
  });
  expect(noteResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), removableId);
  await page.goto("/");
  await page.locator('button[data-nav-icon="story-overview"]').click();
  await expect(page.locator("#story-workspace")).toBeVisible();
  await page.locator("#story-workspace").getByRole("button", { name: "返回文档", exact: true }).click();

  const context = page.locator("#story-context-rail");
  await expect(context).toContainText("删除项目");
  await context.getByRole("button", { name: "删除项目", exact: true }).click();
  await expect(page.locator('[role="alertdialog"]')).toContainText("待删除故事");
  await page.getByRole("button", { name: "永久删除项目", exact: true }).click();

  await expect.poll(async () => {
    const response = await request.get("/api/story/projects");
    const payload = await response.json();
    const projectIds = (payload.projects || []).map((project) => project.id);
    return {
      removed: !projectIds.includes(removableId),
      remaining: projectIds.includes(remainingId),
    };
  }).toEqual({ removed: true, remaining: true });
  await expect(context).toContainText("保留故事");
  await expect(context).not.toContainText("待删除故事");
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

test("四个规则面板不会把空模板伪装成已识别内容", async ({ page, request }) => {
  const projectId = `emptyrules${Date.now()}`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `空规则回归 ${projectId}` },
  });
  expect(projectResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");

  for (const [module, label] of [
    ["world", "世界设定"],
    ["entities", "人物"],
    ["relations", "关系与事实"],
    ["threads", "故事线"],
  ]) {
    await page.locator(`button[data-nav-icon="story-${module}"]`).click();
    const panel = page.locator(`#story-${module}-panel`);
    await expect(panel, label).toBeVisible();
    await panel.getByRole("button", { name: "打开文档", exact: true }).click();
    await expect(panel).toContainText("文档已存在，尚无条目");
    await expect(panel).toContainText("已识别 0 条");
    await expect(panel).not.toContainText("规则文档已读取");
  }
});

test("手写规则 Markdown 保存后同步更新侧栏摘要", async ({ page, request }) => {
  const projectId = `rules${Date.now()}`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `规则文档回归 ${projectId}` },
  });
  expect(projectResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.locator('button[data-nav-icon="story-entities"]').click();
  const panel = page.locator("#story-entities-panel");
  await panel.getByRole("button", { name: "打开文档" }).click();
  await expect(panel).toContainText("文档已存在，尚无条目");
  await expect(panel).toContainText("已识别 0 条");

  const content = [
    "---",
    "story_role: entities",
    "format_version: 1",
    "---",
    "",
    "# 人物设定",
    "",
    "## 人物",
    "",
    "### 顾宁",
    "- 类型：character",
    "- 别名：阿宁",
    "- 简介：灯塔守望者",
  ].join("\n");
  await page.locator("#note-editor").fill(content);
  await expect.poll(async () => {
    const draftEntities = await request.get(`/api/story/entities?project_id=${projectId}&status=`);
    return (await draftEntities.json()).entities.map((entity) => entity.name);
  }, { timeout: 5000 }).toEqual([]);
  // Autosave persists the draft Markdown, while rule import commits at an
  // explicit boundary. Blur models the author finishing the edit and guards
  // against importing intermediate IME values as separate entities.
  await page.locator("#note-editor").blur();

  await expect.poll(async () => panel.innerText(), { timeout: 5000 }).toContain("顾宁");
  await expect(panel).toContainText("已读取并识别");

  const structuredEntities = await request.get(`/api/story/entities?project_id=${projectId}&status=`);
  expect(structuredEntities.ok()).toBeTruthy();
  const structuredPayload = await structuredEntities.json();
  expect(structuredPayload.entities).toEqual(
    expect.arrayContaining([
      expect.objectContaining({
        name: "顾宁",
        kind: "character",
        aliases: ["阿宁"],
        summary: "灯塔守望者",
      }),
    ]),
  );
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

  await page.locator('button[aria-label="项目概览"]').click();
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

  await page.locator('button[aria-label="项目概览"]').click();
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
