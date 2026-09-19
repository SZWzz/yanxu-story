import { test, expect } from "@playwright/test";

async function routeAgentFixtures(page) {
  const session = {
    id: "agent_session_react_browser",
    project_id: "default",
    chapter_id: null,
    context: {},
    authorization_mode: "ask",
  };

  await page.addInitScript(() => {
    localStorage.removeItem("storyProjectId");
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith("storyide.agent.v2.session.")) localStorage.removeItem(key);
    }
  });

  await page.route("**/api/agent/sessions?project_id=*&*", async (route) => {
    await route.fulfill({ json: { project_id: "default", sessions: [session] } });
  });
  await page.route("**/api/agent/sessions?project_id=default", async (route) => {
    if (route.request().method() === "POST") {
      await route.fulfill({ json: session });
      return;
    }
    await route.fulfill({ json: { project_id: "default", sessions: [session] } });
  });
  await page.route("**/api/agent/sessions/agent_session_react_browser?project_id=default", async (route) => {
    await route.fulfill({ json: { session, turns: [], events: [], last_sequence: 0 } });
  });
}

test("React Agent chrome mounts over the legacy header and bridges host actions", async ({ page }) => {
  await routeAgentFixtures(page);
  await page.goto("/");
  await page.locator("#agent-toggle").click();

  const panel = page.locator("#agent-panel");
  const reactHeader = page.locator("[data-react-agent-header]");
  await expect(reactHeader).toBeVisible();
  await expect(panel).toHaveAttribute("data-agent-react-ready", "true");
  await expect(page.locator("#agent-legacy-header")).toBeHidden();
  await expect(reactHeader).toContainText("Agent");
  await expect(reactHeader.locator("button[data-react-agent-action='new-session']")).toHaveAttribute("aria-label", /.+/);

  await page.evaluate(() => {
    window.__storyideReactAgentEvents = [];
    window.addEventListener("storyide:agent:new-session", () => {
      window.__storyideReactAgentEvents.push("new-session");
    }, { once: true });
  });
  await reactHeader.locator("button[data-react-agent-action='new-session']").click();
  await expect.poll(() => page.evaluate(() => window.__storyideReactAgentEvents)).toEqual(["new-session"]);
});

test("React Agent bundle failure keeps the Alpine header usable", async ({ page }) => {
  await routeAgentFixtures(page);
  await page.route("**/static/agent-react.js*", async (route) => {
    await route.fulfill({ status: 404, contentType: "text/plain", body: "missing" });
  });
  await page.goto("/");
  await page.locator("#agent-toggle").click();

  await expect(page.locator("#agent-panel")).toBeVisible();
  await expect(page.locator("#agent-legacy-header")).toBeVisible();
  await expect(page.locator("#agent-legacy-new-session")).toBeVisible();
  await expect(page.locator("[data-react-agent-header]")).toHaveCount(0);
});

test("React Agent owns the conversation projection and composer contract", async ({ page }) => {
  await routeAgentFixtures(page);
  await page.goto("/");
  await page.locator("#agent-toggle").click();

  await expect(page.locator("[data-react-agent-conversation]")).toBeVisible();
  await expect(page.locator("[data-agent-empty]")).toBeVisible();
  await expect(page.locator("[data-agent-react-composer]")).toBeVisible();
  await expect(page.locator("#agent-input")).toBeVisible();
  await expect(page.locator("#agent-messages")).toHaveCount(1);
  await expect(page.locator("#agent-legacy-messages")).toHaveCount(0);

  await page.locator("#agent-input").fill("React composer contract");
  await expect(page.locator("#agent-send")).toBeEnabled();
});

test("React owns the task dock projection without a duplicate Alpine dock", async ({ page, request }) => {
  const projectId = `react-task-dock-${Date.now()}`;
  const notePath = `React任务坞-${Date.now()}.md`;
  expect((await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "React 任务坞回归" },
  })).ok()).toBeTruthy();
  expect((await request.post(`/api/notes/${encodeURIComponent(notePath)}?project_id=${encodeURIComponent(projectId)}`, {
    data: { content: "# 第一章\n\n正文内容。" },
  })).ok()).toBeTruthy();
  expect((await request.post(`/api/story/chapters?project_id=${encodeURIComponent(projectId)}`, {
    data: { note_path: notePath, title: "第一章", content: "# 第一章\n\n正文内容。", status: "drafting" },
  })).ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto(`/${notePath.slice(0, -3).split("/").map(encodeURIComponent).join("/")}`);

  await expect(page.locator("[data-react-task-dock]")).toBeVisible();
  await expect(page.locator("#story-task-dock:not([data-react-task-dock])")).toHaveCount(0);
  await expect(page.locator("[data-react-task-dock] #story-task-dock-content .story-task-dock-toggle")).toHaveCount(4);
});
