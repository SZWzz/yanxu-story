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
  await expect(page.locator('script[src*="/app.js"]')).toHaveAttribute("src", /v=0\.3\.2&ui=53/);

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

test("故事侧栏入口点击后进入对应工作区", async ({ page, request }) => {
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
  ]) {
    await page.locator(`button[data-nav-icon="story-${module}"]`).click();
    await expect(page.locator(`#story-${module}-panel`), label).toBeVisible();
  }

  await page.locator('button[data-nav-icon="story-graph"]').click();
  await expect(page.locator("#graph-overlay"), "统一图谱").toBeVisible();
  await expect(page.locator("#story-graph-panel")).toBeHidden();
});

test("章节编辑器内联故事上下文，普通页面保留全局 fallback", async ({ page, request }) => {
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
  const chapterResponse = await request.post(`/api/story/chapters?project_id=${encodeURIComponent(projectId)}`, {
    data: { note_path: notePath, title: "第一章", content: "# 第一章\n\n正文内容。", status: "drafting" },
  });
  expect(chapterResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => {
    localStorage.setItem("storyProjectId", id);
    localStorage.setItem("storyContextOpen", "false");
    localStorage.removeItem("storyContextPosition");
  }, projectId);
  const noteUrl = `/${notePath.slice(0, -3).split("/").map(encodeURIComponent).join("/")}`;
  await page.goto(noteUrl);
  await expect(page.locator("#note-editor")).toHaveValue("# 第一章\n\n正文内容。");

  await expect(page.locator("#editor-story-actions")).toBeVisible();
  await expect(page.locator("#editor-story-context")).toBeVisible();
  await expect(page.locator(".story-context-toggle-wrap")).toHaveCount(0);
  await expect(page.locator("#story-context-rail")).toBeHidden();

  await page.locator("#editor-story-context").click();
  const inlineContext = page.locator("#editor-story-context-drawer");
  await expect(inlineContext).toBeVisible();
  await expect(inlineContext).toContainText("本章上下文");
  await expect(inlineContext).toContainText("本章涉及设定");
  await expect(page.locator("#note-editor")).toHaveValue("# 第一章\n\n正文内容。");

  await page.locator("#editor-story-context").click();
  await expect(inlineContext).toBeHidden();

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(noteUrl);
  await expect(page.locator("#editor-story-actions")).toBeVisible();
  await page.locator("#editor-story-context").click();
  await expect(page.locator("#editor-story-context-drawer")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBeTruthy();

  await page.goto("/");
  await expect(page.locator("#agent-toggle")).toBeVisible();
  await page.locator("#agent-toggle").click();
  await page.locator("#agent-panel").getByRole("button", { name: "查看故事上下文", exact: true }).click();
  await expect(page.locator("#story-context-rail")).toBeVisible();
});

test("全局 Agent 统一页面上下文并把抽卡作为工具结果展示", async ({ page, request }) => {
  const projectId = `agentui${Date.now()}`;
  const notePath = `第一章-${Date.now()}.md`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `Agent 回归 ${projectId}` },
  });
  expect(projectResponse.ok()).toBeTruthy();
  await request.post(`/api/notes/${encodeURIComponent(notePath)}?project_id=${encodeURIComponent(projectId)}`, {
    data: { content: "# 第一章\n\n雨落在灯塔上。" },
  });
  const chapterResponse = await request.post(`/api/story/chapters?project_id=${encodeURIComponent(projectId)}`, {
    data: { note_path: notePath, title: "第一章", content: "# 第一章\n\n雨落在灯塔上。", status: "drafting" },
  });
  expect(chapterResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto(`/${notePath.slice(0, -3).split("/").map(encodeURIComponent).join("/")}`);
  await expect(page.locator("#editor-agent")).toHaveCount(0);
  await expect(page.locator("#agent-toggle")).toBeVisible();
  await page.locator("#agent-toggle").click();
  await expect(page.locator("#agent-panel")).toBeVisible();
  await expect(page.locator("#agent-panel")).toContainText("Agent");
  await expect(page.locator("#agent-panel")).toContainText("第一章");

  await page.locator("#agent-input").fill("给本章抽三张卡");
  const messageResponse = page.waitForResponse((response) =>
    response.request().method() === "POST" && response.url().includes("/api/agent/sessions/") && response.url().includes("/messages"),
  );
  await page.locator("#agent-panel").getByRole("button", { name: "发送", exact: true }).click();
  expect((await messageResponse).ok()).toBeTruthy();
  await expect(page.locator("#agent-panel")).toContainText("已生成 3 张卡片");
  await expect(page.locator("#agent-panel").locator(".agent-tool-result")).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator("#agent-panel").locator("button[title=\"关闭 Agent\"]").click();
  await page.locator("#agent-toggle").click();
  await expect(page.locator("#agent-panel")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBeTruthy();
});

test("Agent 抽屉具备焦点恢复、会话选择器和默认主题可读性", async ({ page }) => {
  await page.goto("/");
  await page.locator("#agent-toggle").click();
  await expect(page.locator("#agent-panel")).toBeVisible();
  await expect(page.locator("#agent-panel")).toHaveAttribute("role", "dialog");
  await expect(page.locator("#agent-panel")).toHaveAttribute("aria-modal", "true");
  await expect(page.locator("#agent-input")).toBeFocused();
  expect(await page.evaluate(() => {
    const ids = [...document.querySelectorAll("[id]")].map((element) => element.id).filter(Boolean);
    return ids.length === new Set(ids).size;
  })).toBeTruthy();
  expect(await page.evaluate(() => [...document.querySelectorAll("#app-main > *")]
    .filter((element) => element.id !== "agent-panel" && !element.contains(document.querySelector("#agent-panel")) && !element.classList.contains("story-context-backdrop"))
    .every((element) => element.inert))).toBeTruthy();

  for (let index = 0; index < 8; index += 1) {
    await page.keyboard.press("Tab");
    await expect(page.locator("#agent-panel")).toContainText("Agent");
    expect(await page.evaluate(() => Boolean(document.activeElement?.closest("#agent-panel")))).toBeTruthy();
  }

  const contrast = await page.locator("#agent-toggle").evaluate((element) => {
    const parse = (value) => value.match(/\d+/g).slice(0, 3).map(Number).map((part) => part / 255);
    const luminance = (rgb) => {
      const linear = rgb.map((channel) => (channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4));
      return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
    };
    const background = luminance(parse(getComputedStyle(element).backgroundColor));
    const foreground = luminance(parse(getComputedStyle(element).color));
    return (Math.max(background, foreground) + 0.05) / (Math.min(background, foreground) + 0.05);
  });
  expect(contrast).toBeGreaterThanOrEqual(4.5);

  await page.locator("#agent-panel").getByRole("button", { name: "关闭 Agent", exact: true }).click();
  await expect(page.locator("#agent-toggle")).toBeFocused();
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
  await page.locator("#agent-toggle").click();
  await page.locator("#agent-panel").getByRole("button", { name: "查看故事上下文", exact: true }).click();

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
  const removableName = `待删除故事 ${removableId}`;
  const remainingName = `保留故事 ${remainingId}`;
  for (const [projectId, name] of [[removableId, removableName], [remainingId, remainingName]]) {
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
  await expect(page.locator('[role="alertdialog"]')).toContainText(removableName);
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
  await expect(context).toContainText(remainingName);
  await expect(context).not.toContainText(removableName);
});

test("设置页按工作区、设备偏好和后端状态分组呈现", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "设置" }).first().click();

  await expect(page.locator("#settings-workspace-card")).toBeVisible();
  await expect(page.locator("#app-main.settings-focus-layout")).toBeVisible();
  await expect(page.locator("#settings-page-header")).toBeVisible();
  await expect(page.locator("#settings-page-header")).toContainText("设置");
  await expect(page.locator("#settings-section-nav")).toBeVisible();
  await expect(page.locator("#main-content-area")).toBeHidden();
  await expect(page.locator("#settings-model-grid")).toBeVisible();
  await expect(page.locator("#settings-global-notice")).toHaveCount(1);
  await expect(page.locator("#settings-unsaved-indicator")).toContainText("设置已同步");
  await expect(page.locator("#settings-ai-api")).toBeVisible();
  await expect(page.locator("#settings-rag")).toBeVisible();
  await expect(page.locator("#settings-device-preferences")).toBeVisible();
  await expect(page.locator("#settings-creation-preferences")).toBeVisible();
  await expect(page.locator("#settings-backend-status")).toBeVisible();
  await expect(page.locator("#settings-backend-status")).toContainText("后端与功能状态");
  await expect(page.locator("#settings-backend-status")).toContainText(/已连接|连接异常|读取中/);
  await expect(page.locator("#settings-workspace-card")).toContainText(/当前工作区|尚未选择故事项目/);
  await expect(page.locator("#settings-ai-api")).toContainText("AI API");
  await expect(page.locator("#settings-ai-api")).not.toContainText("全局配置");
  await expect(page.locator("#settings-rag")).toContainText("RAG");
  await expect(page.locator("#settings-rag")).not.toContainText("全局配置");
  await expect(page.locator("#settings-embedding")).toBeVisible();
  await expect(page.locator("#settings-embedding")).toContainText("Embedding 模型");
  await expect(page.locator("#settings-embedding-provider")).toBeVisible();
  await expect(page.locator("#settings-embedding-provider option[value='builtin-local']")).toHaveCount(1);
  await expect(page.locator("#settings-embedding")).toContainText("内置本地模型");
  await expect(page.locator("#settings-embedding-model")).toBeVisible();
  await expect(page.locator("#settings-embedding button[type='submit']")).toHaveText("保存 Embedding 配置");
  await expect(page.locator("a[href*='ko-fi.com']")).toHaveCount(0);
  await expect(page.locator("#settings-ai-provider")).toBeVisible();
  for (const provider of ["openai", "deepseek", "glm", "opencode-go", "minimax", "grok"]) {
    await expect(page.locator("#settings-ai-provider option[value='" + provider + "']")).toHaveCount(1);
  }
  await page.locator("#settings-ai-provider").selectOption("opencode-go");
  await expect(page.locator("#settings-ai-base-url")).toHaveValue("https://opencode.ai/zen/go/v1");
  await expect(page.locator("#settings-ai-model")).toHaveValue("deepseek-v4.1-flash");
  await expect(page.locator("#settings-ai-model option[value='deepseek-v4.1-flash']")).toHaveCount(1);
  await expect(page.locator("#settings-ai-model option[value='kimi-k2.5']")).toHaveCount(1);
  await page.locator("#settings-ai-provider").selectOption("deepseek");
  await expect(page.locator("#settings-ai-model option[value='deepseek-v4-pro']")).toHaveCount(1);
  await page.locator("#settings-ai-provider").selectOption("opencode-go");
  await expect(page.locator("#settings-ai-api")).toContainText("User-Agent");
  await expect(page.locator("#settings-ai-api")).toContainText("上下文窗口");
  await expect(page.locator("#settings-rag-max-results")).toBeVisible();

  // Settings is a workspace surface, so re-clicking its rail entry must not
  // collapse the only visible content area into a blank canvas.
  await page.getByRole("button", { name: "设置" }).first().click();
  await expect(page.locator("#settings-page-header")).toBeVisible();
  await expect(page.locator("#settings-workspace-card")).toBeVisible();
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

test("编辑器直接抽取本章卡片并在全局 Agent 中完成选择", async ({ page, request }) => {
  const projectId = `director${Date.now()}`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `导演回归 ${projectId}` },
  });
  expect(projectResponse.ok()).toBeTruthy();
  const chapterResponse = await request.post(`/api/story/chapters?project_id=${encodeURIComponent(projectId)}`, {
    data: { note_path: "01.md", title: "第一章", content: "雾从河面升起。", status: "drafting" },
  });
  expect(chapterResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.locator('button[data-nav-icon="story-overview"]').click();
  await page.locator("#story-chapters").getByRole("button", { name: "打开正文" }).click();
  await expect(page.locator("#note-editor")).toHaveValue("雾从河面升起。");
  await expect(page.locator("#editor-story-actions")).toBeVisible();
  await page.locator("#editor-story-draw-cards").click();
  await expect(page.locator("#agent-panel")).toBeVisible();
  await expect(page.locator("#agent-panel")).toContainText("已生成 3 张卡片");
  await expect(page.locator("#agent-panel")).toContainText("叙事卡片集");
  const cardSchema = await page.evaluate(() => {
    const message = window.$root.agentMessages.find((item) => (
      item.content?.type === "tool_result" && ["draw_cards", "plan_workflow"].includes(item.content.tool_name)
    ));
    return message?.content?.result?.card_schema;
  });
  expect(cardSchema?.version).toBe(1);
  expect(cardSchema?.fields.map((field) => field.source)).toEqual(["title", "type", "premise"]);
  expect(cardSchema?.actions.map((action) => action.id)).toEqual(["select_card", "lock_card", "replace_card"]);
  await expect(page.locator("#agent-panel .agent-card")).toHaveCount(3);
  await expect(page.locator("#agent-panel .agent-card-action")).toHaveCount(9);
  const selectCard = page.locator("#agent-panel").getByRole("button", { name: "选择", exact: true }).first();
  await expect(selectCard).toBeVisible();
  await selectCard.click();
  await expect(page.locator("#agent-panel")).toContainText("已选择");

  await page.locator("#agent-input").fill("看看当前故事上下文");
  const contextResponse = page.waitForResponse((response) =>
    response.request().method() === "POST" && response.url().includes("/api/agent/sessions/") && response.url().includes("/messages"),
  );
  await page.locator("#agent-panel").getByRole("button", { name: "发送", exact: true }).click();
  expect((await contextResponse).ok()).toBeTruthy();
  await expect(page.locator("#agent-panel")).toContainText("已整理");
  const chapterSource = page.locator("#agent-panel button").filter({ hasText: "第一章" }).last();
  await expect(chapterSource).toBeVisible();
  await chapterSource.click();
  await expect(page.locator("#agent-panel")).toBeHidden();
  await expect(page.locator("#note-editor")).toHaveValue("雾从河面升起。");
});

test("AI 设定候选入口保持作者确认边界并显式呈现离线状态", async ({ page, request }) => {
  const projectId = `setting-ai${Date.now()}`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `设定候选回归 ${projectId}` },
  });
  expect(projectResponse.ok()).toBeTruthy();
  const settingsResponse = await request.put("/api/story/model-settings", {
    data: { provider: "offline" },
  });
  expect(settingsResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.locator('button[data-nav-icon="story-overview"]').click();
  const panel = page.locator("#story-setting-generation");
  await expect(panel).toBeVisible();
  await panel.locator("#story-setting-instruction").fill("生成一个人物和一个世界锚点");
  await panel.getByRole("button", { name: "生成候选" }).click();
  await expect(panel).toContainText("failed");
  await expect(page.locator("#story-workspace")).toContainText("0 个设定");
});

test("小说交付在预检通过后生成可下载的有序文件", async ({ page, request }) => {
  const projectId = `delivery${Date.now()}`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `交付回归 ${projectId}` },
  });
  expect(projectResponse.ok()).toBeTruthy();
  const chapterResponse = await request.post(`/api/story/chapters?project_id=${encodeURIComponent(projectId)}`, {
    data: { note_path: "01.md", title: "第一章", content: "交付正文。", status: "completed" },
  });
  expect(chapterResponse.ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.locator('button[data-nav-icon="story-overview"]').click();
  await page.locator("#story-workspace-delivery").click();
  await expect(page.locator("#story-delivery")).toBeVisible();
  await expect(page.locator("#story-delivery")).toContainText("ready");
  await page.locator("#story-delivery").getByRole("button", { name: "生成交付文件" }).click();
  const downloadLink = page.locator("#story-delivery a").first();
  await expect(downloadLink).toBeVisible();
  await expect(downloadLink).toContainText("markdown");

  await page.reload();
  await page.locator('button[data-nav-icon="story-overview"]').click();
  await page.locator("#story-workspace-delivery").click();
  await expect(page.locator("#story-delivery a").first()).toContainText("markdown");
});
