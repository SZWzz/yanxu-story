import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const root = new URL("../", import.meta.url);

test("desktop build scripts fail before copying or bundling after an external command fails", async () => {
  const powershell = await readFile(new URL("scripts/build-desktop.ps1", root), "utf8");
  const shell = await readFile(new URL("scripts/build-desktop.sh", root), "utf8");

  assert.ok((powershell.match(/\$LASTEXITCODE/g) || []).length >= 4);
  assert.doesNotMatch(powershell, /\$isWindows\s*=/i);
  assert.match(powershell, /\$platformIsWindows\s*=/);
  assert.match(powershell, /Get-FileHash/);
  assert.match(shell, /run_checked python3 -m PyInstaller/);
  assert.match(shell, /run_checked npm --prefix frontend run build/);
  assert.match(shell, /run_checked npm --prefix frontend run tauri:build/);
  assert.match(shell, /cmp -s \"\$binary\" \"\$destination\"/);
});

test("PyInstaller onedir spec keeps the executable separate for COLLECT", async () => {
  const spec = await readFile(new URL("packaging/storyos-engine.spec", root), "utf8");

  assert.match(spec, /exclude_binaries\s*=\s*True/);
});

test("macOS bundle identifier does not collide with the .app bundle suffix", async () => {
  const config = JSON.parse(await readFile(new URL("frontend/src-tauri/tauri.conf.json", root), "utf8"));

  assert.doesNotMatch(config.identifier, /\.app$/);
});
