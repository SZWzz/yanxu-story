import { test, expect } from "@playwright/test";
import { createServer } from "node:http";
import { spawn } from "node:child_process";
import { mkdir, rm } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = fileURLToPath(new URL("../../", import.meta.url));
const python = process.env.STORYOS_PYTHON || "python";
const token = "browser-writing-journey-token-012345678901234567890123";

function freePort() {
  return new Promise((resolve, reject) => {
    const probe = createServer();
    probe.once("error", reject);
    probe.listen(0, "127.0.0.1", () => {
      const port = probe.address().port;
      probe.close(() => resolve(port));
    });
  });
}

async function waitForEngine(port) {
  for (let attempt = 0; attempt < 80; attempt += 1) {
    try {
      const response = await fetch(`http://127.0.0.1:${port}/health`);
      if (response.ok) return;
    } catch (_) {
      // The sidecar may still be opening its SQLite project.
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error("writing journey engine did not start");
}

function providerServer(requests) {
  return createServer((request, response) => {
    const chunks = [];
    request.on("data", (chunk) => chunks.push(chunk));
    request.on("end", () => {
      const payload = JSON.parse(Buffer.concat(chunks).toString("utf8"));
      const prompt = String(payload.messages?.[0]?.content || "");
      let content;
      if (prompt.startsWith("Build a chapter outline")) {
        content = { beats: [{ title: "雾中的选择", purpose: "让线索转成行动" }], exit_state: "沈遥决定进入封存库", proposals: [] };
      } else if (prompt.startsWith("Write a chapter draft")) {
        content = "沈遥把潮汐表压在信封上，沿着没有灯的堤岸走向封存库。";
      } else if (prompt.startsWith("Audit this draft")) {
        content = { findings: [], proposals: [] };
      } else {
        content = { options: [{ title: "沿着潮汐追查", logline: "沈遥把旧信和潮汐表放在同一张桌上。", beats: ["找到潮汐表", "决定进入封存库"], character_impacts: [], thread_impacts: [], risks: [], canon_proposals: [], next_hook: "封存库在午夜开放。" }] };
      }
      requests.push({ model: payload.model, prompt });
      const body = Buffer.from(JSON.stringify({ choices: [{ message: { content: typeof content === "string" ? content : JSON.stringify(content) } }], usage: { total_tokens: 7 } }));
      response.writeHead(200, { "content-type": "application/json", "content-length": body.length });
      response.end(body);
    });
  });
}

async function stopProcess(process) {
  if (!process || process.exitCode !== null) return;
  process.kill("SIGTERM");
  await new Promise((resolve) => setTimeout(resolve, 300));
  process.kill("SIGKILL").catch?.(() => {});
}

async function engineRequest(port, path, method, body) {
  const response = await fetch(`http://127.0.0.1:${port}${path}`, {
    method,
    headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const json = await response.json();
  expect(response.ok).toBeTruthy();
  return json;
}

test("real browser journey reaches the provider, canon gate and backup restore", async ({ page }, testInfo) => {
  const project = join(testInfo.outputDir, "writing-journey-project");
  await mkdir(project, { recursive: true });
  const enginePort = await freePort();
  const provider = providerServer([]);
  const providerPort = await new Promise((resolve) => provider.listen(0, "127.0.0.1", () => resolve(provider.address().port)));
  const providerRequests = [];
  await new Promise((resolve) => provider.close(resolve));
  const activeProvider = providerServer(providerRequests);
  const activeProviderPort = await new Promise((resolve) => activeProvider.listen(providerPort, "127.0.0.1", () => resolve(activeProvider.address().port)));
  const engine = spawn(python, ["-m", "storyos", "--project", project, "--port", String(enginePort), "--token", token], { cwd: repoRoot, stdio: "ignore" });
  try {
    await waitForEngine(enginePort);
    const source = "# 第一章 雨停之前\n雨在凌晨四点停下。沈遥站在没有亮灯的码头。\n\n# 第二章 旧档案\n顾宁把一枚生锈的钥匙放在桌上。\n\n# 第三章 潮汐表\n潮汐表指向午夜，封存库的门即将打开。";
    const preview = await engineRequest(enginePort, "/api/v1/imports/preview", "POST", { content: source });
    await engineRequest(enginePort, `/api/v1/imports/${preview.import_id}/apply`, "POST", { selected_ordinals: [1, 2, 3], idempotency_key: "browser-writing-import" });

    await page.route("**/api/**", async (route) => {
      const request = route.request();
      const url = new URL(request.url());
      const response = await fetch(`http://127.0.0.1:${enginePort}${url.pathname}${url.search}`, {
        method: request.method(),
        headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
        body: ["GET", "HEAD"].includes(request.method()) ? undefined : request.postData(),
      });
      await route.fulfill({ status: response.status, headers: Object.fromEntries(response.headers.entries()), body: Buffer.from(await response.arrayBuffer()) });
    });
    await page.goto("/");
    await expect(page.locator("#editor")).toBeEnabled();
    await page.locator("#btn-settings").click();
    await page.locator("#settings-base-url").fill(`http://127.0.0.1:${activeProviderPort}/v1`);
    await page.locator("#settings-model").fill("journey-stub");
    await page.locator("#btn-save-settings").click();
    await expect(page.locator("#settings-feedback.success")).toBeVisible();
    await page.locator("#btn-close-settings").click();

    await page.locator("#workspace-nav-settings").click();
    await page.locator("#btn-open-director").click();
    await page.locator("#btn-director-draw").click();
    await page.locator("#btn-director-generate-directions").click();
    await expect(page.locator("[data-director-select]").first()).toBeVisible({ timeout: 15000 });
    await page.locator("[data-director-select]").first().click();
    await page.locator("#btn-director-generate-outline").click();
    await expect(page.locator("#btn-director-generate-draft")).toBeVisible({ timeout: 15000 });
    await page.locator("#btn-director-generate-draft").click();
    await expect(page.locator("#btn-director-generate-audit")).toBeVisible({ timeout: 15000 });
    await page.locator("#btn-director-generate-audit").click();
    await expect(page.locator("#btn-director-apply-draft")).toBeVisible({ timeout: 15000 });
    await page.locator("#btn-director-apply-draft").click();
    await expect(page.locator("#btn-director-apply-draft")).toBeDisabled();

    const result = await page.evaluate(async () => {
      const get = async (path) => (await fetch(path)).json();
      const post = async (path, body) => (await fetch(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) })).json();
      const chapters = await get("/api/v1/chapters");
      const chapter = chapters.chapters[0];
      const first = await post("/api/v1/entities", { name: "沈遥", type: "character" });
      const second = await post("/api/v1/entities", { name: "顾宁", type: "character" });
      const fact = await post("/api/v1/proposals", { proposal_type: "fact", payload: { subject: "沈遥", predicate: "enters", object: "封存库" }, input_revision: chapter.current_revision_id });
      const relation = await post("/api/v1/proposals", { proposal_type: "relation", payload: { from: "沈遥", to: "顾宁", type: "怀疑" }, input_revision: chapter.current_revision_id });
      const audit = await post("/api/v1/audits", { run_rules: true, chapter_revision_id: chapter.current_revision_id, selected_proposal_ids: [fact.proposal.id, relation.proposal.id] });
      const project = await get("/api/v1/project");
      const commit = await post("/api/v1/commits", { chapter_id: chapter.id, chapter_revision_id: chapter.current_revision_id, audit_id: audit.audit.id, selected_proposal_ids: [fact.proposal.id, relation.proposal.id], expected_workspace_revision: project.workspace_revision, idempotency_key: "browser-writing-commit" });
      const backup = await post("/api/v1/exports", { kind: "backup" });
      const restored = await post("/api/v1/backups/restore", { artifact_id: backup.artifact.id, target_name: "browser-restored" });
      return { first, second, commit, restored };
    });
    expect(result.commit.commit.id).toContain("commit-");
    expect(result.restored.restore.chapters).toBe(3);
    expect(providerRequests.map((item) => item.prompt).filter((prompt) => prompt.startsWith("You are StoryIDE")).length).toBe(1);
    expect(providerRequests.map((item) => item.prompt).filter((prompt) => prompt.startsWith("Build a chapter outline")).length).toBe(1);
    expect(providerRequests.map((item) => item.prompt).filter((prompt) => prompt.startsWith("Write a chapter draft")).length).toBe(1);
    expect(providerRequests.map((item) => item.prompt).filter((prompt) => prompt.startsWith("Audit this draft")).length).toBe(1);
  } finally {
    await page.unroute("**/api/**").catch(() => {});
    await stopProcess(engine);
    await new Promise((resolve) => activeProvider.close(resolve));
    await rm(project, { recursive: true, force: true });
  }
});
