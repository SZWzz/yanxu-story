import { test, expect } from "@playwright/test";
import { createServer } from "node:net";
import { spawn } from "node:child_process";
import { execFileSync } from "node:child_process";
import { mkdir, rm } from "node:fs/promises";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = fileURLToPath(new URL("../../", import.meta.url));
const python = process.env.STORYOS_PYTHON || "C:\\Users\\shenz\\.cache\\codex-runtimes\\codex-primary-runtime\\dependencies\\python\\python.exe";
const token = "browser-settings-regression-token";

test("demo settings expose local-first RAG controls without cloud defaults", async ({ page }) => {
  await page.goto("/?demo=1");
  await expect(page.locator("#editor")).toBeEnabled();
  await page.locator("#btn-settings").click();
  await expect(page.locator("#settings-rag-title")).toBeVisible();
  await expect(page.locator("#settings-rag-mode")).toHaveValue("auto");
  await expect(page.locator("#settings-rag-enabled")).toBeChecked();
  await expect(page.locator("#settings-rag-mode-status")).toContainText("演示模式");
  await expect(page.locator("#settings-rag-api-key")).toHaveValue("");
  await expect(page.locator("#settings-rag-index-status")).toContainText("尚未建立");
  await page.locator("#settings-rag-mode").selectOption("cloud");
  await page.locator("#settings-rag-base-url").fill("https://embedding.example/v1");
  await page.locator("#btn-test-rag-settings").click();
  await expect(page.locator("#settings-feedback.success")).toContainText("演示向量连接可用");
  await page.locator("#btn-test-rag-reranker").click();
  await expect(page.locator("#settings-feedback.success")).toContainText("演示 Reranker 可用");
  await page.locator("#btn-rebuild-rag-index").click();
  await expect(page.locator("#settings-feedback.success")).toContainText("向量索引已重建");
  await expect(page.locator("#settings-rag-index-status")).toContainText("2 个片段");
});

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
  for (let attempt = 0; attempt < 60; attempt += 1) {
    try {
      const response = await fetch(`http://127.0.0.1:${port}/health`);
      if (response.ok) return;
    } catch (_) {
      // The temporary engine may still be starting.
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error("temporary StoryOS engine did not start");
}

async function forwardRequest(route, port, paths) {
  const request = route.request();
  const url = new URL(request.url());
  paths.push(`${request.method()} ${url.pathname}`);
  const response = await fetch(`http://127.0.0.1:${port}${url.pathname}${url.search}`, {
    method: request.method(),
    headers: { ...request.headers(), authorization: `Bearer ${token}` },
    body: ["GET", "HEAD"].includes(request.method()) ? undefined : request.postData(),
  });
  await route.fulfill({
    status: response.status,
    headers: Object.fromEntries(response.headers.entries()),
    body: Buffer.from(await response.arrayBuffer()),
  });
}

async function stopEngine(engine) {
  if (!engine || engine.exitCode !== null) return;
  if (process.platform === "win32") {
    try { engine.kill(); } catch (_) { /* process may already be exiting */ }
    try { execFileSync("taskkill", ["/PID", String(engine.pid), "/T", "/F"], { stdio: "ignore" }); } catch (_) { /* best effort */ }
  } else {
    engine.kill("SIGTERM");
  }
  engine.stdout?.destroy();
  engine.stderr?.destroy();
  engine.unref();
}

async function withEngine(page, project, callback) {
  const port = await freePort();
  const engine = spawn(python, ["-m", "storyos", "--project", project, "--port", String(port), "--token", token], { cwd: repoRoot, stdio: "ignore" });
  const paths = [];
  try {
    await waitForEngine(port);
    const created = await fetch(`http://127.0.0.1:${port}/api/v1/chapters`, {
      method: "POST",
      headers: { "content-type": "application/json", authorization: `Bearer ${token}` },
      body: JSON.stringify({ title: "真实健康检查章节", body: "正文" }),
    });
    expect(created.ok).toBeTruthy();
    await page.route("**/api/**", (route) => forwardRequest(route, port, paths));
    await page.goto("/");
    await expect(page.locator("#editor")).toBeEnabled();
    await callback({ port, paths });
  } finally {
    await page.unroute("**/api/**").catch(() => {});
    await stopEngine(engine);
  }
}

test("a real local model without a key is not labeled as demo mode", async ({ page }, testInfo) => {
  test.skip(!existsSync(python), `bundled Python is unavailable at ${python}`);
  const project = join(testInfo.outputDir, "settings-model-project");
  await mkdir(project, { recursive: true });
  try {
    await withEngine(page, project, async () => {
      await page.locator("#btn-settings").click();
      await page.locator("#settings-base-url").fill("http://127.0.0.1:11434/v1");
      await page.locator("#settings-model").fill("local-model");
      await page.locator("#btn-save-settings").click();
      await expect(page.locator("#settings-feedback.success")).toContainText("模型配置");
      await expect(page.locator("#settings-feedback")).not.toContainText("演示模式");
      await expect(page.locator("#settings-mode")).toContainText("本地模型");
      await page.locator("#btn-test-settings").click();
      await expect(page.locator("#settings-feedback.error")).toBeVisible();
      await expect(page.locator("#settings-mode")).toContainText("连接失败");
    });
  } finally {
    await rm(project, { recursive: true, force: true });
  }
});

test("workspace health checks the real engine and reports its chapter count", async ({ page }, testInfo) => {
  test.skip(!existsSync(python), `bundled Python is unavailable at ${python}`);
  const project = join(testInfo.outputDir, "settings-health-project");
  await mkdir(project, { recursive: true });
  try {
    await withEngine(page, project, async ({ paths }) => {
      await page.locator("#btn-settings").click();
      paths.length = 0;
      await page.locator("#btn-health").click();
      await expect(page.locator("#health-results")).toContainText("1 个章节");
      expect(paths.some((path) => path.includes("/api/v1/health"))).toBeTruthy();
    });
  } finally {
    await rm(project, { recursive: true, force: true });
  }
});

test("export delivers the generated manuscript as a browser download", async ({ page }, testInfo) => {
  test.skip(!existsSync(python), `bundled Python is unavailable at ${python}`);
  const project = join(testInfo.outputDir, "settings-export-project");
  await mkdir(project, { recursive: true });
  try {
    await withEngine(page, project, async () => {
      const downloadPromise = page.waitForEvent("download");
      await page.locator("#btn-export").click();
      const download = await downloadPromise;
      expect(download.suggestedFilename()).toMatch(/\.md$/);
      await expect(page.locator("#status")).toContainText("已下载");
    });
  } finally {
    await rm(project, { recursive: true, force: true });
  }
});
