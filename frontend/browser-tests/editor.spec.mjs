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
const token = "browser-test-token-0.1.1-storyos";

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
      // The Python process may still be importing the application package.
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error("temporary StoryOS engine did not start");
}

async function forwardRequest(route, port) {
  const request = route.request();
  const url = new URL(request.url());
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
    try {
      engine.kill();
    } catch (_) {
      // Fall back to the process-tree terminator below.
    }
    try {
      execFileSync("taskkill", ["/PID", String(engine.pid), "/T", "/F"], { stdio: "ignore" });
    } catch (_) {
      // The process may have exited between the guard and taskkill.
    }
  } else {
    engine.kill("SIGTERM");
  }
  engine.stdout?.destroy();
  engine.stderr?.destroy();
  engine.unref();
  await new Promise((resolve) => {
    if (engine.exitCode !== null) {
      resolve();
      return;
    }
    const timer = setTimeout(resolve, 1000);
    engine.once("close", () => {
      clearTimeout(timer);
      resolve();
    });
  });
}

test("a later edit is persisted after the earlier delayed save", async ({ page }, testInfo) => {
  test.skip(!existsSync(python), `bundled Python is unavailable at ${python}`);
  const port = await freePort();
  const project = join(testInfo.outputDir, "project");
  await mkdir(project, { recursive: true });
  const engine = spawn(python, ["-m", "storyos_v1", "--project", project, "--port", String(port), "--token", token], {
    cwd: repoRoot,
    stdio: ["ignore", "pipe", "pipe"],
  });
  let engineOutput = "";
  engine.stdout.on("data", (chunk) => { engineOutput += chunk; });
  engine.stderr.on("data", (chunk) => { engineOutput += chunk; });

  try {
    await waitForEngine(port);
    const created = await fetch(`http://127.0.0.1:${port}/api/v1/chapters`, {
      method: "POST",
      headers: { "content-type": "application/json", authorization: `Bearer ${token}` },
      body: JSON.stringify({ title: "延迟保存测试", pov: "沈遥", body: "" }),
    });
    expect(created.ok, engineOutput).toBeTruthy();
    const createdPayload = await created.json();
    const chapterId = createdPayload.chapter.id;

    let releaseFirst;
    const firstRequest = new Promise((resolve) => { releaseFirst = resolve; });
    const saveBodies = [];
    await page.route("**/api/**", (route) => forwardRequest(route, port));
    await page.route("**/api/v1/chapters/**", async (route) => {
      if (route.request().method() !== "PUT") {
        await forwardRequest(route, port);
        return;
      }
      saveBodies.push(JSON.parse(route.request().postData() || "{}"));
      if (saveBodies.length === 1) {
        await firstRequest;
      }
      await forwardRequest(route, port);
    });
    await page.goto("/");
    const editor = page.locator("#editor");
    await expect(editor).toBeEnabled();
    await editor.fill("A");
    await page.locator("#btn-save").click();
    await expect.poll(() => saveBodies.length).toBe(1);

    await editor.fill("B");
    releaseFirst();
    await expect.poll(() => saveBodies.length).toBe(2);
    expect(saveBodies.map((body) => body.body)).toEqual(["A", "B"]);

    await expect.poll(async () => {
      const response = await fetch(`http://127.0.0.1:${port}/api/v1/chapters/${chapterId}`, {
        headers: { authorization: `Bearer ${token}` },
      });
      return (await response.json()).chapter.body;
    }).toBe("B");
    await expect(page.locator("#save-state")).toHaveText("已保存");
  } finally {
    await page.close().catch(() => {});
    await stopEngine(engine);
    await rm(project, { recursive: true, force: true });
  }
});
