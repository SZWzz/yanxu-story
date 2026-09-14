import { test, expect } from "@playwright/test";

test("PydanticAI runtime restores a completed safe trace with explicit phases", async ({ page, request }) => {
  test.setTimeout(60_000);
  const runtimeUiErrors = [];
  page.on("console", (message) => {
    if (message.type() === "error" && /Alpine Expression Error|ReferenceError|TypeError/.test(message.text())) {
      runtimeUiErrors.push(message.text());
    }
  });
  page.on("pageerror", (error) => runtimeUiErrors.push(error.message));
  const projectId = `runtime-browser-${Date.now()}`;
  const projectResponse = await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `Runtime browser ${projectId}` },
  });
  expect(projectResponse.ok()).toBeTruthy();

  const sessionResponse = await request.post("/api/agent/sessions", {
    params: { project_id: projectId },
    data: { title: "Runtime browser trace" },
  });
  expect(sessionResponse.ok()).toBeTruthy();
  const session = await sessionResponse.json();

  const runResponse = await request.post(`/api/agent/sessions/${session.id}/runtime-runs`, {
    params: { project_id: projectId },
    data: {
      project_id: projectId,
      content: "读取当前故事上下文",
      provider: "fake",
      model: "story-test",
      reasoning_effort: "high",
      request_id: `runtime-browser-run-${Date.now()}`,
    },
  });
  expect(runResponse.status()).toBe(202);
  const created = await runResponse.json();

  let run;
  for (let attempt = 0; attempt < 60; attempt += 1) {
    const response = await request.get(`/api/agent/runtime-runs/${created.run_id}`, {
      params: { project_id: projectId },
    });
    run = await response.json();
    if (["succeeded", "failed", "canceled", "outcome_unknown"].includes(run.status)) break;
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  expect(run.status).toBe("succeeded");

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/");
  await page.locator("#agent-toggle").click();

  const panel = page.locator("#agent-panel");
  await expect(panel).toBeVisible();
  const runtimeCard = panel.locator(".agent-runtime-result").first();
  await expect(runtimeCard).toBeVisible();
  await expect(runtimeCard.locator(".agent-codex-run-status")).toHaveText("已完成");
  await expect(runtimeCard.locator(".agent-codex-run-meta")).toContainText("fake · story-test · 推理 high");
  await expect(runtimeCard.locator(".agent-codex-run-subtitle")).toContainText("已根据当前上下文整理模型响应");
  await expect(runtimeCard.locator(".agent-codex-run-subtitle")).not.toHaveText("running");

  const trace = runtimeCard.locator(".agent-codex-trace");
  await trace.locator("summary").click();
  await expect(trace.locator(".agent-codex-step-list")).toHaveAttribute("aria-label", "Agent Runtime 事件");
  await expect(trace).toContainText("排队");
  await expect(trace).toContainText("处理中");
  await expect(trace).toContainText("已就绪");
  await expect(trace).toContainText("已完成");
  await expect(runtimeCard).not.toContainText("raw_response");
  await expect(runtimeCard).not.toContainText("chain_of_thought");
  await expect(panel).toHaveAttribute("aria-busy", "false");

  await page.setViewportSize({ width: 390, height: 844 });
  await page.reload();
  await page.locator("#agent-toggle").click();
  await expect(page.locator("#agent-panel")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBeTruthy();
  await expect(page.locator("#agent-panel")).toHaveAttribute("aria-busy", "false");
  expect(runtimeUiErrors).toEqual([]);
});
