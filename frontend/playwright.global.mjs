import { execFileSync, spawn } from "node:child_process";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = fileURLToPath(new URL("../", import.meta.url));
const previewScript = resolve(repoRoot, "scripts/preview.mjs");
const port = 4173;

async function waitForPreview() {
  for (let attempt = 0; attempt < 60; attempt += 1) {
    try {
      const response = await fetch(`http://127.0.0.1:${port}/`, { headers: { connection: "close" } });
      await response.body?.cancel();
      if (response.ok) return;
    } catch (_) {
      // The preview process may still be starting.
    }
    await new Promise((resolvePromise) => setTimeout(resolvePromise, 100));
  }
  throw new Error(`static preview did not start on port ${port}`);
}

export default async function globalSetup() {
  const preview = spawn(process.execPath, [previewScript, "--port", String(port)], {
    cwd: repoRoot,
    stdio: "ignore",
  });
  preview.unref();
  await waitForPreview();

  return async () => {
    if (preview.exitCode !== null) return;
    try {
      preview.kill();
    } catch (_) {
      // The process may already have exited.
    }
    if (process.platform === "win32") {
      try {
        execFileSync("taskkill", ["/PID", String(preview.pid), "/T", "/F"], { stdio: "ignore" });
      } catch (_) {
        // The process may have exited between kill attempts.
      }
    }
  };
}
