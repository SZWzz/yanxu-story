import { test, expect } from "@playwright/test";

const session = {
  id: "agent_session_browser",
  project_id: "default",
  chapter_id: null,
  context: {},
  authorization_mode: "ask",
};

function sseEvent(sequence, type, turnId, payload = {}, status = "running") {
  return [
    `id: ${sequence}`,
    `event: ${type}`,
    `data: ${JSON.stringify({
      sequence,
      session_id: session.id,
      turn_id: turnId,
      run_id: "agent_run_browser",
      attempt_id: "agent_attempt_browser",
      type,
      status,
      payload,
    })}`,
    "",
  ].join("\n");
}

function projectScopedSession(route, source = session) {
  const projectId = new URL(route.request().url()).searchParams.get("project_id") || source.project_id;
  return { ...source, project_id: projectId };
}

async function routeAgentFixtures(page) {
  await page.addInitScript(() => {
    localStorage.removeItem("storyProjectId");
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith("storyide.agent.v2.session.")) localStorage.removeItem(key);
    }
  });
  await page.route("**/api/agent/sessions?project_id=*", async (route) => {
    const scopedSession = projectScopedSession(route);
    if (route.request().method() === "POST") {
      await route.fulfill({ json: scopedSession });
      return;
    }
    await route.fulfill({ json: { project_id: scopedSession.project_id, sessions: [] } });
  });
  await page.route("**/api/agent/sessions/agent_session_browser?project_id=*", async (route) => {
    const scopedSession = projectScopedSession(route);
    await route.fulfill({
      json: { session: scopedSession, turns: [], events: [], last_sequence: 0 },
    });
  });
}

test("Agent opens as an empty conversation surface without canned messages", async ({ page }) => {
  await routeAgentFixtures(page);
  await page.goto("/");

  await page.locator("#agent-toggle").click();

  await expect(page.locator("#agent-panel")).toBeVisible();
  await expect(page.locator("#agent-messages")).toBeVisible();
  await expect(page.locator("[data-agent-empty]")).toBeVisible();
  await expect(page.locator("[data-agent-role='assistant']")).toHaveCount(0);
  await expect(page.locator("#agent-messages")).not.toContainText("你好");
  await expect(page.locator("#agent-runtime")).toHaveCount(0);
  await expect(page.locator("#agent-input")).toBeVisible();
});

test("Agent 状态层级与窄屏输入控件保持清晰可操作", async ({ page }) => {
  await routeAgentFixtures(page);
  await page.goto("/");
  await page.locator("#agent-toggle").click();

  const panel = page.locator("#agent-panel");
  await expect(panel).toHaveAttribute("aria-busy", "false");
  await expect(page.locator("[data-agent-panel-status]")).toContainText("就绪");
  await expect(page.locator("[data-agent-context]")).toBeVisible();
  await expect(page.locator("[data-agent-model]")).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(() => panel.evaluate((element) => Math.round(element.getBoundingClientRect().width))).toBe(390);
  await expect.poll(() => page.locator("#agent-close").evaluate((element) => Math.round(element.getBoundingClientRect().width))).toBeGreaterThanOrEqual(40);
  await expect.poll(() => page.locator("#agent-send").evaluate((element) => Math.round(element.getBoundingClientRect().width))).toBeGreaterThanOrEqual(40);
  await expect.poll(() => page.locator("#agent-send").evaluate((element) => Math.round(element.getBoundingClientRect().height))).toBeGreaterThanOrEqual(40);
});

test("Agent 面板采用参考库式上下文入口与 prompt bar 层级", async ({ page }) => {
  await routeAgentFixtures(page);
  await page.goto("/");
  await page.locator("#agent-toggle").click();

  await expect(page.locator(".agent-panel-heading-mark")).toHaveCount(1);
  const contextTrigger = page.locator("#agent-context-trigger");
  await expect(contextTrigger).toHaveCount(1);
  await expect(contextTrigger).toHaveAttribute("aria-controls", "editor-story-context-drawer");
  await expect(contextTrigger).toHaveClass(/agent-context-trigger/);
  await expect(page.locator(".agent-composer-shell")).toHaveCount(1);
  await expect(page.locator(".agent-composer-toolbar")).toHaveCount(1);
  await expect(page.locator(".agent-composer-shell textarea#agent-input")).toHaveCount(1);
  await expect(page.locator(".agent-compact-select")).toHaveCount(2);
  await expect(page.locator(".agent-composer-context-row .agent-compact-select")).toHaveCount(2);
  await expect(page.locator(".agent-panel > .agent-session-toolbar")).toHaveCount(0);
  await expect(page.locator(".agent-panel > .agent-authorization-toolbar")).toHaveCount(0);
  await expect(page.locator(".agent-composer-context-row #agent-session-select")).toHaveClass(/agent-compact-select-control/);
  await expect(page.locator(".agent-composer-context-row #agent-authorization-mode")).toHaveClass(/agent-compact-select-control/);
  await expect(page.locator(".agent-composer-context")).toHaveClass(/agent-composer-icon-button/);
  await expect(page.locator(".agent-composer-context .sr-only")).toHaveCount(1);
  await expect(page.locator(".agent-composer-context-row .agent-composer-icon-select")).toHaveCount(2);
  await expect(page.locator(".agent-composer-control-icon")).toHaveCount(3);

  const authorizationSelect = page.locator("#agent-authorization-mode");
  const authorizationIconSelect = page.locator(".agent-composer-icon-select[data-kind='authorization']");
  await authorizationSelect.click({ force: true });
  await expect.poll(() => authorizationIconSelect.evaluate((element) => Math.round(element.getBoundingClientRect().width))).toBeGreaterThanOrEqual(180);

  await expect(contextTrigger).toHaveAttribute("aria-expanded", "false");
  await contextTrigger.click();
  await expect(contextTrigger).toHaveAttribute("aria-expanded", "true");
  await expect(page.locator("#story-context-rail")).toBeVisible();
  await page.locator(".agent-composer-context").click();
  await expect(contextTrigger).toHaveAttribute("aria-expanded", "false");
});

test("Agent 直接复用 Beautiful UI 的消息壳层并保留可访问操作", async ({ page }) => {
  await routeAgentFixtures(page);
  const turn = {
    id: "agent_turn_beautiful_ui_shell",
    session_id: session.id,
    project_id: session.project_id,
    request_id: "beautiful-ui-shell-request",
    prompt: "整理当前章节的方向",
    status: "succeeded",
    assistant_text: "当前章节已经完成方向整理。",
    pending_interaction: null,
    created_at: "2026-09-18T08:20:00.000Z",
  };
  await page.route("**/api/agent/sessions?*", async (route) => {
    const scopedSession = projectScopedSession(route);
    await route.fulfill({
      json: { project_id: scopedSession.project_id, sessions: [scopedSession] },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_browser?*", async (route) => {
    const scopedSession = projectScopedSession(route);
    await route.fulfill({
      json: {
        session: scopedSession,
        turns: [{ ...turn, project_id: scopedSession.project_id }],
        events: [],
        last_sequence: 0,
      },
    });
  });

  await page.goto("/");
  await page.locator("#agent-toggle").click();

  await expect(page.locator("#agent-panel")).toHaveAttribute("data-agent-ui", "beautiful-ui");
  await expect(page.locator("#agent-new-session")).toHaveClass(/agent-panel-icon-button/);
  await expect(page.locator("#agent-new-session")).toHaveAttribute("aria-label", /.+/);
  await expect(page.locator("[data-agent-assistant-message]")).toHaveCount(1);
  await expect(page.locator("[data-agent-assistant-eyebrow]")).toContainText("Agent");
  await expect(page.locator("[data-agent-role='assistant']")).toContainText("当前章节已经完成方向整理。");
});

test("Agent 长对话提供历史折叠与跳转最新操作", async ({ page }) => {
  await routeAgentFixtures(page);
  const firstTurn = {
    id: "agent_turn_history_1",
    session_id: session.id,
    project_id: session.project_id,
    request_id: "history-request-1",
    prompt: "检查第一章的人物关系",
    status: "succeeded",
    assistant_text: "第一轮已经完成关系检查。",
    pending_interaction: null,
    created_at: "2026-09-18T08:00:00.000Z",
  };
  const latestTurn = {
    id: "agent_turn_history_2",
    session_id: session.id,
    project_id: session.project_id,
    request_id: "history-request-2",
    prompt: "继续整理第二章方向",
    status: "succeeded",
    assistant_text: "最新一轮已经完成第二章方向整理。",
    pending_interaction: null,
    created_at: "2026-09-18T08:05:00.000Z",
  };
  await page.route("**/api/agent/sessions?*", async (route) => {
    const scopedSession = projectScopedSession(route);
    await route.fulfill({
      json: {
        project_id: scopedSession.project_id,
        sessions: [scopedSession],
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_browser?*", async (route) => {
    const scopedSession = projectScopedSession(route);
    await route.fulfill({
      json: {
        session: scopedSession,
        turns: [
          { ...firstTurn, project_id: scopedSession.project_id },
          { ...latestTurn, project_id: scopedSession.project_id },
        ],
        events: [],
        last_sequence: 0,
      },
    });
  });

  await page.goto("/");
  await page.locator("#agent-toggle").click();

  await expect(page.locator("[data-agent-history-toolbar]")).toBeVisible();
  await expect(page.locator("[data-agent-latest]")).toBeVisible();
  await expect(page.locator("[data-agent-collapse-completed]")).toBeVisible();
  const turns = page.locator("[data-agent-turn]");
  await expect(turns).toHaveCount(2);
  await expect(turns.nth(0).locator("[data-agent-turn-content]")).toBeHidden();
  await expect(turns.nth(1).locator("[data-agent-turn-content]")).toBeVisible();

  await turns.nth(0).locator("[data-agent-turn-toggle]").click();
  await expect(turns.nth(0).locator("[data-agent-turn-content]")).toBeVisible();

  await page.locator("[data-agent-collapse-completed]").click();
  await expect(turns.nth(0).locator("[data-agent-turn-content]")).toBeHidden();
  await expect(turns.nth(1).locator("[data-agent-turn-content]")).toBeVisible();

  await page.locator("[data-agent-latest]").click();
  await expect.poll(() => page.locator("#agent-messages").evaluate((element) => element.scrollTop + element.clientHeight >= element.scrollHeight - 1)).toBe(true);
});

test("Agent 上滑查看历史时新事件不会强制跳回最新", async ({ page }) => {
  await routeAgentFixtures(page);
  const turn = {
    id: "agent_turn_scroll_anchor",
    session_id: session.id,
    project_id: session.project_id,
    request_id: "scroll-anchor-request",
    prompt: "继续整理长段落",
    status: "succeeded",
    assistant_text: Array.from({ length: 36 }, (_, index) => `历史内容第 ${index + 1} 段。`).join("\n\n"),
    pending_interaction: null,
    created_at: "2026-09-18T08:10:00.000Z",
  };
  await page.route("**/api/agent/sessions?*", async (route) => {
    const scopedSession = projectScopedSession(route);
    await route.fulfill({
      json: { project_id: scopedSession.project_id, sessions: [scopedSession] },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_browser?*", async (route) => {
    const scopedSession = projectScopedSession(route);
    await route.fulfill({
      json: {
        session: scopedSession,
        turns: [{ ...turn, project_id: scopedSession.project_id }],
        events: [],
        last_sequence: 0,
      },
    });
  });

  await page.goto("/");
  await page.locator("#agent-toggle").click();
  const messages = page.locator("#agent-messages");
  await expect.poll(() => messages.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(true);
  await messages.evaluate((element) => {
    element.scrollTop = 0;
    element.dispatchEvent(new Event("scroll", { bubbles: true }));
  });

  await page.evaluate((turnId) => {
    window.$root.applyAgentEvent({
      sequence: 1,
      turn_id: turnId,
      type: "assistant_message_delta",
      status: "succeeded",
      payload: { text_delta: "\n\n新追加的内容。" },
    });
  }, turn.id);
  await expect.poll(() => messages.evaluate((element) => element.scrollTop)).toBe(0);

  await page.locator("[data-agent-latest]").click();
  await expect.poll(() => messages.evaluate((element) => element.scrollTop + element.clientHeight >= element.scrollHeight - 1)).toBe(true);
});

test("Agent restores a running turn with a visible stop control after reload", async ({ page }) => {
  await routeAgentFixtures(page);
  const runningTurn = {
    id: "agent_turn_running",
    session_id: session.id,
    project_id: "default",
    request_id: "running-request",
    prompt: "继续当前章节",
    status: "running",
    assistant_text: "",
    pending_interaction: null,
    created_at: new Date().toISOString(),
  };
  await page.route("**/api/agent/sessions?project_id=*", async (route) => {
    const scopedSession = projectScopedSession(route);
    await route.fulfill({
      json: {
        project_id: scopedSession.project_id,
        sessions: [scopedSession],
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_browser?*", async (route) => {
    const scopedSession = projectScopedSession(route);
    await route.fulfill({
      json: {
        session: scopedSession,
        turns: [{ ...runningTurn, project_id: scopedSession.project_id }],
        events: [
          {
            sequence: 1,
            session_id: scopedSession.id,
            turn_id: runningTurn.id,
            run_id: "agent_run_running",
            attempt_id: "agent_attempt_running",
            type: "run_started",
            status: "running",
            payload: {},
            created_at: runningTurn.created_at,
          },
        ],
        last_sequence: 1,
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_browser/events/stream?*", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: sseEvent(2, "heartbeat", runningTurn.id, {}, "running"),
    });
  });

  await page.goto("/");
  await page.locator("#agent-toggle").click();

  await expect(page.locator("#agent-stop")).toBeVisible();
  await expect(page.locator("#agent-stop")).toHaveText("停止");
  await expect(page.locator(".agent-turn-status")).toContainText("已等待");
  await expect(page.locator("#agent-input")).toBeDisabled();
  await expect(page.locator("#agent-send")).toBeDisabled();
});

test("Agent restores a completed answer from the durable completion event", async ({ page }) => {
  await routeAgentFixtures(page);
  await page.route("**/api/agent/sessions?*", async (route) => {
    const scopedSession = projectScopedSession(route);
    await route.fulfill({
      json: {
        project_id: scopedSession.project_id,
        sessions: [scopedSession],
      },
    });
  });
  const createdAt = new Date().toISOString();
  const completedTurn = {
    id: "agent_turn_completed_event",
    session_id: session.id,
    project_id: session.project_id,
    request_id: "completed-event-request",
    prompt: "执行工具并总结",
    status: "succeeded",
    // Older turns can have an empty projection even though the completion
    // event already contains the answer.
    assistant_text: "",
    pending_interaction: null,
    created_at: createdAt,
  };
  await page.route("**/api/agent/sessions/agent_session_browser?*", async (route) => {
    const scopedSession = projectScopedSession(route);
    await route.fulfill({
      json: {
        session: scopedSession,
        turns: [{ ...completedTurn, project_id: scopedSession.project_id }],
        events: [{
          sequence: 1,
          session_id: scopedSession.id,
          turn_id: completedTurn.id,
          run_id: "agent_run_completed_event",
          attempt_id: "agent_attempt_completed_event",
          type: "assistant_message_completed",
          status: "succeeded",
          payload: { text: "工具完成后的最终回答。" },
          created_at: createdAt,
        }],
        last_sequence: 1,
      },
    });
  });

  await page.goto("/");
  await page.locator("#agent-toggle").click();

  await expect(page.locator("[data-agent-role='assistant']")).toContainText("工具完成后的最终回答。");
});

test("Agent explains a legacy completed turn that has no answer", async ({ page }) => {
  await routeAgentFixtures(page);
  await page.route("**/api/agent/sessions?*", async (route) => {
    const scopedSession = projectScopedSession(route);
    await route.fulfill({
      json: { project_id: scopedSession.project_id, sessions: [scopedSession] },
    });
  });
  const createdAt = new Date().toISOString();
  const silentTurn = {
    id: "agent_turn_silent_legacy",
    session_id: session.id,
    project_id: session.project_id,
    request_id: "silent-legacy-request",
    prompt: "执行工具后告诉我结果",
    status: "succeeded",
    assistant_text: "",
    pending_interaction: null,
    created_at: createdAt,
  };
  await page.route("**/api/agent/sessions/agent_session_browser?*", async (route) => {
    const scopedSession = projectScopedSession(route);
    await route.fulfill({
      json: {
        session: scopedSession,
        turns: [{ ...silentTurn, project_id: scopedSession.project_id }],
        events: [
          {
            sequence: 1,
            session_id: scopedSession.id,
            turn_id: silentTurn.id,
            type: "run_finished",
            status: "succeeded",
            payload: { has_answer: false },
            created_at: createdAt,
          },
        ],
        last_sequence: 1,
      },
    });
  });

  await page.goto("/");
  await page.locator("#agent-toggle").click();

  const notice = page.locator("[data-agent-no-answer]");
  await expect(notice).toBeVisible();
  await expect(notice).toContainText("没有返回可显示的回答");
  await expect(notice.locator("[data-agent-restore-empty-answer]")).toBeVisible();
  await notice.locator("[data-agent-restore-empty-answer]").click();
  await expect(page.locator("#agent-input")).toHaveValue("执行工具后告诉我结果");
});

test("Agent exposes project-scoped memory status separately from the session", async ({ page }) => {
  await routeAgentFixtures(page);
  await page.route("**/api/agent/memory?limit=8&project_id=*", async (route) => {
    await route.fulfill({
      json: {
        project_id: "default",
        agent: { id: "agent_default", name: "StoryIDE Agent", memory_revision: 3 },
        short_term: { status: "available", content: "最近一次交互", size_bytes: 24 },
        memories: [{ id: "memory_1", status: "active", kind: "preference" }],
        candidates: [],
      },
    });
  });
  await page.goto("/");

  await page.locator("#agent-toggle").click();

  await expect(page.locator("[data-agent-memory]")).toBeVisible();
  await expect(page.locator("[data-agent-memory]")).toContainText("Agent 记忆");
  await expect(page.locator("[data-agent-memory]")).toContainText("短期");
  await expect(page.locator("[data-agent-memory]")).toContainText("长期");
});

test("Agent exposes authorization modes without a second review queue", async ({ page, request }) => {
  const projectId = `agentreview${Date.now()}`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `Agent 审阅回归 ${projectId}` },
  });
  expect(projectResponse.ok()).toBeTruthy();
  const proposalResponse = await request.post(`/api/story/proposals?project_id=${encodeURIComponent(projectId)}`, {
    data: {
      kind: "character_candidate",
      payload: { name: "顾宁", summary: "补写顾宁的人物动机" },
      source_revision: "chapter-1:2",
      commit_message: "补写顾宁的人物动机",
    },
  });
  expect(proposalResponse.ok()).toBeTruthy();

  await routeAgentFixtures(page);
  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.locator("#agent-toggle").click();

  await expect(page.locator("#agent-authorization-mode")).toBeVisible();
  await expect(page.locator("[data-agent-review-queue]")).toHaveCount(0);
  await expect(page.locator("#agent-messages")).not.toContainText("待审阅");
});

test("Agent makes the authorization boundary explicit when full access is selected", async ({ page }) => {
  await routeAgentFixtures(page);
  let authorizationMode = "ask";
  await page.route("**/api/agent/sessions/agent_session_browser/authorization?project_id=*", async (route) => {
    if (route.request().method() === "PATCH") {
      authorizationMode = route.request().postDataJSON()?.authorization_mode || "ask";
    }
    await route.fulfill({ json: { ...projectScopedSession(route), authorization_mode: authorizationMode } });
  });
  await page.route("**/api/agent/sessions/agent_session_browser?*", async (route) => {
    await route.fulfill({
      json: {
        session: { ...projectScopedSession(route), authorization_mode: authorizationMode },
        turns: [],
        events: [],
        last_sequence: 0,
      },
    });
  });

  await page.goto("/");
  await page.locator("#agent-toggle").click();
  await page.locator("#agent-authorization-mode").selectOption("full");

  await expect(page.locator("#agent-authorization-mode")).toHaveValue("full");
  await expect(page.locator("[data-agent-authorization-effective]")).toContainText("仅对后续任务生效");
  await expect(page.locator("[data-agent-authorization-boundary]")).toContainText("项目路径");
});

test("Agent shows the optimistic user turn before the message request resolves and streams the answer", async ({ page }) => {
  await routeAgentFixtures(page);
  let postedBody;
  await page.route("**/api/agent/sessions/agent_session_browser/messages?project_id=*", async (route) => {
    postedBody = route.request().postDataJSON();
    await new Promise((resolve) => setTimeout(resolve, 250));
    await route.fulfill({
      status: 202,
      json: {
        created: true,
        session: projectScopedSession(route),
        turn: {
          id: "agent_turn_browser",
          session_id: session.id,
          project_id: "default",
          request_id: postedBody.request_id,
          prompt: postedBody.content,
          status: "queued",
          assistant_text: "",
          pending_interaction: null,
        },
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_browser/events/stream?project_id=*&after=0", async (route) => {
    const turnId = "agent_turn_browser";
    const body = [
      sseEvent(1, "run_queued", turnId, { request_id: "request-browser" }, "queued"),
      sseEvent(2, "run_started", turnId, {}, "running"),
      sseEvent(3, "assistant_message_delta", turnId, { text_delta: "这是" }, "running"),
      sseEvent(4, "assistant_message_delta", turnId, { text_delta: "模型回答。" }, "running"),
      sseEvent(5, "assistant_message_completed", turnId, { text: "这是模型回答。" }, "succeeded"),
      sseEvent(6, "run_finished", turnId, { has_answer: true }, "succeeded"),
    ].join("\n");
    await route.fulfill({ status: 200, contentType: "text/event-stream", body });
  });
  await page.goto("/");
  await page.locator("#agent-toggle").click();
  await page.locator("#agent-input").fill("请回答");

  const send = page.locator("#agent-send");
  await send.click();
  await expect(page.locator("[data-agent-role='user']")).toContainText("请回答");
  await expect(page.locator("[data-agent-role='user']")).toHaveAttribute("data-agent-status", /submitting|queued|running/);
  await expect.poll(() => postedBody?.content).toBe("请回答");
  expect(postedBody).not.toHaveProperty("intent");
  expect(postedBody).not.toHaveProperty("arguments");
  expect(postedBody).not.toHaveProperty("provider");
  expect(postedBody).not.toHaveProperty("model");
  expect(postedBody).not.toHaveProperty("reasoning_effort");
  await expect(page.locator("[data-agent-role='assistant']")).toContainText("这是模型回答。");
  await expect(page.locator("[data-agent-role='assistant']")).toHaveCount(1);
  await expect(page.locator("[data-agent-role='runtime']")).toHaveCount(0);
});

test("Agent reconnects the session stream from its last cursor", async ({ page }) => {
  await routeAgentFixtures(page);
  let attempts = 0;
  await page.route("**/api/agent/sessions/agent_session_browser/messages?project_id=*", async (route) => {
    const body = route.request().postDataJSON();
    await route.fulfill({
      status: 202,
      json: {
        created: true,
        session: projectScopedSession(route),
        turn: {
          id: "agent_turn_reconnect",
          session_id: session.id,
          project_id: "default",
          request_id: body.request_id,
          prompt: body.content,
          status: "queued",
          assistant_text: "",
          pending_interaction: null,
        },
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_browser/events/stream?project_id=*&after=*", async (route) => {
    attempts += 1;
    if (attempts === 1) {
      await route.abort();
      return;
    }
    const body = [
      sseEvent(1, "run_started", "agent_turn_reconnect", {}, "running"),
      sseEvent(2, "assistant_message_completed", "agent_turn_reconnect", { text: "断线后恢复的回答。" }, "succeeded"),
      sseEvent(3, "run_finished", "agent_turn_reconnect", { has_answer: true }, "succeeded"),
    ].join("\n");
    await route.fulfill({ status: 200, contentType: "text/event-stream", body });
  });

  await page.goto("/");
  await page.locator("#agent-toggle").click();
  await page.locator("#agent-input").fill("请在断线后继续");
  await page.locator("#agent-send").click();
  await expect(page.locator("[data-agent-role='assistant']")).toContainText("断线后恢复的回答。");
  await expect.poll(() => attempts).toBeGreaterThan(1);
});

test("Agent exposes a failed turn with recovery actions and can retry it", async ({ page }) => {
  await routeAgentFixtures(page);
  let retryCount = 0;
  await page.route("**/api/agent/sessions/agent_session_browser?*", async (route) => {
    const successful = retryCount > 0;
    await route.fulfill({
      json: {
        session: projectScopedSession(route),
        turns: [{
          id: "agent_turn_failed",
          session_id: session.id,
          project_id: "default",
          request_id: "request-failed",
          prompt: "请检查模型",
          status: successful ? "succeeded" : "failed",
          assistant_text: successful ? "检查完成。" : "",
          pending_interaction: null,
          error_code: successful ? null : "provider_unavailable",
          error_message: successful ? "" : "模型服务暂时不可用。",
        }],
        events: [],
        last_sequence: 0,
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_browser/messages?project_id=*", async (route) => {
    await route.fulfill({
      status: 202,
      json: {
        created: true,
        session: projectScopedSession(route),
        turn: {
          id: "agent_turn_failed",
          session_id: session.id,
          project_id: "default",
          request_id: "request-failed",
          prompt: "请检查模型",
          status: "queued",
          assistant_text: "",
          pending_interaction: null,
        },
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_browser/turns/agent_turn_failed/retry?project_id=*", async (route) => {
    retryCount += 1;
    await route.fulfill({
      status: 200,
      json: {
        id: "agent_turn_failed",
        session_id: session.id,
        project_id: "default",
        request_id: "request-failed",
        prompt: "请检查模型",
        status: "queued",
        assistant_text: "",
        pending_interaction: null,
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_browser/events/stream?project_id=*&after=0", async (route) => {
    const body = [
      sseEvent(1, "run_queued", "agent_turn_failed", {}, "queued"),
      sseEvent(2, "run_started", "agent_turn_failed", {}, "running"),
      sseEvent(3, "run_failed", "agent_turn_failed", { code: "provider_unavailable", message: "模型服务暂时不可用。", retryable: true }, "failed"),
    ].join("\n");
    await route.fulfill({ status: 200, contentType: "text/event-stream", body });
  });
  await page.route("**/api/agent/sessions/agent_session_browser/events/stream?project_id=*&after=3", async (route) => {
    const body = [
      sseEvent(4, "run_retry", "agent_turn_failed", {}, "queued"),
      sseEvent(5, "run_started", "agent_turn_failed", {}, "running"),
      sseEvent(6, "assistant_message_delta", "agent_turn_failed", { text_delta: "检查完成。" }, "running"),
      sseEvent(7, "assistant_message_completed", "agent_turn_failed", { text: "检查完成。" }, "succeeded"),
      sseEvent(8, "run_finished", "agent_turn_failed", { has_answer: true }, "succeeded"),
    ].join("\n");
    await route.fulfill({ status: 200, contentType: "text/event-stream", body });
  });

  await page.goto("/");
  await page.locator("#agent-toggle").click();
  await page.locator("#agent-input").fill("请检查模型");
  await page.locator("#agent-send").click();
  await expect(page.locator("[data-agent-role='user']")).toContainText("请检查模型");
  await expect(page.locator(".agent-turn-error")).toContainText("模型服务暂时不可用");
  await expect(page.locator("[data-agent-turn-error-code]")).toContainText("provider_unavailable");
  await expect(page.locator(".agent-turn-error")).toContainText("重试");
  await page.locator(".agent-turn-error button").first().click();
  await expect(page.locator("[data-agent-role='assistant']")).toContainText("检查完成。");
  await expect(page.locator(".agent-turn-error")).toBeHidden();
});

test("Agent exposes existing sessions and can switch the active conversation", async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.removeItem("storyProjectId");
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith("storyide.agent.v2.session.")) localStorage.removeItem(key);
    }
  });
  const firstSession = { ...session, id: "agent_session_one" };
  const secondSession = { ...session, id: "agent_session_two" };
  await page.route("**/api/agent/sessions?project_id=*", async (route) => {
    const projectId = new URL(route.request().url()).searchParams.get("project_id") || "default";
    await route.fulfill({
      json: {
        project_id: projectId,
        sessions: [
          { ...firstSession, project_id: projectId },
          { ...secondSession, project_id: projectId },
        ],
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_one?*", async (route) => {
    const scopedSession = projectScopedSession(route, firstSession);
    await route.fulfill({
      json: {
        session: scopedSession,
        turns: [{ id: "turn-one", request_id: "request-one", prompt: "第一轮", status: "succeeded", assistant_text: "第一轮回答。" }],
        events: [],
        last_sequence: 0,
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_two?*", async (route) => {
    const scopedSession = projectScopedSession(route, secondSession);
    await route.fulfill({
      json: {
        session: scopedSession,
        turns: [{ id: "turn-two", request_id: "request-two", prompt: "第二轮", status: "succeeded", assistant_text: "第二轮回答。" }],
        events: [],
        last_sequence: 0,
      },
    });
  });

  await page.goto("/");
  await page.locator("#agent-toggle").click();
  await expect(page.locator("#agent-session-select")).toBeVisible();
  await expect(page.locator("#agent-messages")).toContainText("第一轮回答。");
  await page.locator("#agent-session-select").selectOption("agent_session_two");
  await expect(page.locator("#agent-messages")).toContainText("第二轮回答。");
  await expect(page.locator("#agent-messages")).not.toContainText("第一轮回答。");
});

test("Agent new chat creates a fresh session instead of reusing the latest one", async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.removeItem("storyProjectId");
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith("storyide.agent.v2.session.")) localStorage.removeItem(key);
    }
  });
  const oldSession = { ...session, id: "agent_session_old" };
  const freshSession = { ...session, id: "agent_session_new" };
  let createCount = 0;
  await page.route("**/api/agent/sessions?project_id=*", async (route) => {
    const projectId = new URL(route.request().url()).searchParams.get("project_id") || "default";
    if (route.request().method() === "POST") {
      createCount += 1;
      await route.fulfill({ json: { ...freshSession, project_id: projectId } });
      return;
    }
    await route.fulfill({ json: { project_id: projectId, sessions: [{ ...oldSession, project_id: projectId }] } });
  });
  await page.route("**/api/agent/sessions/agent_session_old?*", async (route) => {
    const scoped = projectScopedSession(route, oldSession);
    await route.fulfill({
      json: {
        session: scoped,
        turns: [{ id: "old-turn", request_id: "old-request", prompt: "旧任务", status: "succeeded", assistant_text: "旧回答" }],
        events: [],
        last_sequence: 0,
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_new?*", async (route) => {
    await route.fulfill({ json: { session: projectScopedSession(route, freshSession), turns: [], events: [], last_sequence: 0 } });
  });

  await page.goto("/");
  await page.locator("#agent-toggle").click();
  await expect(page.locator("#agent-messages")).toContainText("旧回答");
  await page.locator("#agent-new-session").click();
  await expect(page.locator("#agent-session-select")).toHaveValue("agent_session_new");
  await expect(page.locator("#agent-messages")).not.toContainText("旧回答");
  await expect(page.locator("[data-agent-empty]")).toBeVisible();
  expect(createCount).toBe(1);
});

test("Agent shows approval details and resumes after the author approves", async ({ page }) => {
  await routeAgentFixtures(page);
  let resolved = false;
  await page.route("**/api/agent/sessions/agent_session_browser?*", async (route) => {
    await route.fulfill({
      json: {
        session: projectScopedSession(route),
        turns: [{
          id: "agent_turn_approval",
          session_id: session.id,
          project_id: "default",
          request_id: "request-approval",
          prompt: "准备一份草稿",
          status: resolved ? "succeeded" : "waiting_user",
          assistant_text: resolved ? "草稿已准备好。" : "",
          pending_interaction: resolved ? null : {
            kind: "approval",
            items: [{
              tool_name: "write_file",
              tool_call_id: "call-write-file",
              args: { path: "draft.md", mode: "replace" },
              preview: {
                summary: "写入一份新的草稿文件",
                target: "draft.md",
                before: "旧草稿",
                after: "新草稿",
                changed_fields: ["content"],
                risk: "medium",
              },
            }],
          },
          error_message: "",
        }],
        events: [],
        last_sequence: resolved ? 9 : 5,
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_browser/messages?project_id=*", async (route) => {
    await route.fulfill({
      status: 202,
      json: {
        created: true,
        session: projectScopedSession(route),
        turn: {
          id: "agent_turn_approval",
          session_id: session.id,
          project_id: "default",
          request_id: "request-approval",
          prompt: "准备一份草稿",
          status: "queued",
          assistant_text: "",
          pending_interaction: null,
        },
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_browser/turns/agent_turn_approval/interaction?project_id=*", async (route) => {
    resolved = route.request().postDataJSON()?.approved === true;
    await route.fulfill({
      json: {
        id: "agent_turn_approval",
        session_id: session.id,
        project_id: "default",
        request_id: "request-approval",
        prompt: "准备一份草稿",
        status: "queued",
        assistant_text: "",
        pending_interaction: null,
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_browser/events/stream?project_id=*&after=0", async (route) => {
    const body = [
      sseEvent(1, "run_queued", "agent_turn_approval", {}, "queued"),
      sseEvent(2, "run_started", "agent_turn_approval", {}, "running"),
      sseEvent(3, "tool_requested", "agent_turn_approval", { tool_name: "write_file", args: { path: "draft.md" } }, "running"),
      sseEvent(4, "approval_required", "agent_turn_approval", { approvals: [{ tool_name: "write_file", tool_call_id: "call-write-file", args: { path: "draft.md" } }] }, "waiting_user"),
      sseEvent(5, "run_waiting", "agent_turn_approval", { kind: "approval" }, "waiting_user"),
    ].join("\n");
    await route.fulfill({ status: 200, contentType: "text/event-stream", body });
  });
  await page.route("**/api/agent/sessions/agent_session_browser/events/stream?project_id=*&after=5", async (route) => {
    const body = [
      sseEvent(6, "run_started", "agent_turn_approval", {}, "running"),
      sseEvent(7, "tool_finished", "agent_turn_approval", { tool_name: "write_file", outcome: "success", result: { path: "draft.md" } }, "running"),
      sseEvent(8, "assistant_message_completed", "agent_turn_approval", { text: "草稿已准备好。" }, "succeeded"),
      sseEvent(9, "run_finished", "agent_turn_approval", { has_answer: true }, "succeeded"),
    ].join("\n");
    await route.fulfill({ status: 200, contentType: "text/event-stream", body });
  });

  await page.goto("/");
  await page.locator("#agent-toggle").click();
  await page.locator("#agent-input").fill("准备一份草稿");
  await page.locator("#agent-send").click();
  await expect(page.locator("[data-agent-role='approval']")).toContainText("write_file");
  await expect(page.locator("[data-agent-role='approval']")).toContainText("draft.md");
  await expect(page.locator("[data-agent-approval-before]")).toContainText("旧草稿");
  await expect(page.locator("[data-agent-approval-after]")).toContainText("新草稿");
  await expect(page.locator("[data-agent-approval-fields]")).toContainText("content");
  await page.locator("[data-agent-role='approval'] button").first().click();
  await expect(page.locator("[data-agent-role='assistant']")).toContainText("草稿已准备好。");
  await expect(page.locator("[data-agent-role='approval']")).toHaveCount(0);
});

test("Agent shows the actual question and answer options instead of hiding them in raw arguments", async ({ page }) => {
  await routeAgentFixtures(page);
  let resolved = false;
  let submitted;
  const question = "世界设定冲突时，你希望保留哪一条？";

  await page.route("**/api/agent/sessions/agent_session_browser?*", async (route) => {
    const scopedSession = projectScopedSession(route);
    await route.fulfill({
      json: {
        session: scopedSession,
        turns: [{
          id: "agent_turn_question",
          session_id: session.id,
          project_id: scopedSession.project_id,
          request_id: "request-question",
          prompt: "整理世界设定",
          status: resolved ? "succeeded" : "waiting_user",
          assistant_text: resolved ? "已按你的选择继续。" : "",
          pending_interaction: resolved ? null : {
            kind: "question",
            items: [{
              kind: "question",
              tool_name: "ask_user_question",
              tool_call_id: "call-question",
              args: {
                question,
                options: ["保留示例世界", "保留玄黄界"],
              },
              metadata: { question, options: ["保留示例世界", "保留玄黄界"] },
            }],
          },
          error_message: "",
        }],
        events: [],
        last_sequence: 0,
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_browser/messages?project_id=*", async (route) => {
    const scopedSession = projectScopedSession(route);
    await route.fulfill({
      status: 202,
      json: {
        created: true,
        session: scopedSession,
        turn: {
          id: "agent_turn_question",
          session_id: session.id,
          project_id: scopedSession.project_id,
          request_id: route.request().postDataJSON().request_id,
          prompt: "整理世界设定",
          status: "queued",
          assistant_text: "",
          pending_interaction: null,
        },
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_browser/turns/agent_turn_question/interaction?project_id=*", async (route) => {
    submitted = route.request().postDataJSON();
    resolved = true;
    await route.fulfill({
      json: {
        id: "agent_turn_question",
        session_id: session.id,
        project_id: projectScopedSession(route).project_id,
        request_id: "request-question",
        prompt: "整理世界设定",
        status: "succeeded",
        assistant_text: "已按你的选择继续。",
        pending_interaction: null,
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_browser/events/stream?*", async (route) => {
    const body = resolved ? "" : [
      sseEvent(1, "run_queued", "agent_turn_question", {}, "queued"),
      sseEvent(2, "run_started", "agent_turn_question", {}, "running"),
      sseEvent(3, "user_question_required", "agent_turn_question", {
        calls: [{
          tool_name: "ask_user_question",
          tool_call_id: "call-question",
          args: { question, options: ["保留示例世界", "保留玄黄界"] },
        }],
      }, "waiting_user"),
      sseEvent(4, "run_waiting", "agent_turn_question", { kind: "question" }, "waiting_user"),
    ].join("\n");
    await route.fulfill({ status: 200, contentType: "text/event-stream", body });
  });

  await page.goto("/");
  await page.locator("#agent-toggle").click();
  await page.locator("#agent-input").fill("整理世界设定");
  await page.locator("#agent-send").click();

  const card = page.locator("[data-agent-role='question']");
  await expect(card).toContainText(question);
  await expect(card.locator("[data-agent-question]")).toHaveText(question);
  await expect(card.locator("[data-agent-question-option]")).toHaveCount(2);
  await expect(card).not.toContainText("ask_user_question");
  await expect(card.locator("details.agent-interaction-args")).not.toHaveAttribute("open", "");

  await card.locator("[data-agent-question-option]").filter({ hasText: "保留示例世界" }).click();
  await expect.poll(() => submitted?.answer).toBe("保留示例世界");
});

test("Agent exposes reconciliation actions for an unknown canonical chapter write", async ({ page }) => {
  await routeAgentFixtures(page);
  await page.route("**/api/agent/sessions/agent_session_browser/messages?project_id=*", async (route) => {
    const scoped = projectScopedSession(route);
    await route.fulfill({
      json: {
        created: true,
        session: scoped,
        turn: {
          id: "agent_turn_unknown_chapter",
          session_id: session.id,
          project_id: scoped.project_id,
          request_id: "request-unknown-chapter",
          prompt: "写入本章正文",
          status: "outcome_unknown",
          assistant_text: "",
          pending_interaction: null,
          error_code: "outcome_unknown",
          error_message: "写入结果未知，请先核对章节状态。",
        },
      },
    });
  });
  await page.route("**/api/agent/sessions/agent_session_browser/turns/agent_turn_unknown_chapter/operations?project_id=*", async (route) => {
    await route.fulfill({
      json: {
        operations: [{
          operation_id: "op-unknown-chapter",
          tool_name: "write_chapter",
          status: "outcome_unknown",
          preview: { target: "第一章：时间错乱", chapter_id: "chapter-1" },
        }],
      },
    });
  });

  await page.goto("/");
  await page.locator("#agent-toggle").click();
  await page.locator("#agent-input").fill("写入本章正文");
  await page.locator("#agent-send").click();

  const error = page.locator("[data-agent-turn-error]");
  await expect(error).toContainText("写入结果未知");
  await expect(error).toContainText("第一章：时间错乱");
  await expect(error.locator("button").filter({ hasText: "核对为已执行" })).toBeVisible();
  await expect(error.locator("button").filter({ hasText: "核对为未执行" })).toBeVisible();
});
