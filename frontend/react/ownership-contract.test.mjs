import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const frontendRoot = join(here, "..");

test("React/legacy ownership contract exists and names every visible surface", async () => {
  const contractUrl = pathToFileURL(join(here, "ownership-contract.mjs")).href;
  const contract = await import(contractUrl);
  const surfaces = contract.VISIBLE_SURFACES;

  assert.ok(Array.isArray(surfaces), "VISIBLE_SURFACES must be an array");
  assert.ok(surfaces.length >= 10, "the Stage 0 matrix must cover the current workspace surfaces");

  const ids = surfaces.map((surface) => surface.id);
  assert.equal(new Set(ids).size, ids.length, "surface ids must be unique");
  for (const surface of surfaces) {
    assert.match(surface.id, /^[a-z0-9-]+$/);
    assert.ok(["react", "legacy", "adapter"].includes(surface.owner), `${surface.id} has an invalid owner`);
    assert.ok(surface.source, `${surface.id} must name its source or mount`);
    assert.ok(surface.behaviorContract, `${surface.id} must name its behavior contract`);
  }

  assert.deepEqual(contract.RUNTIME_FILES, {
    reactEntry: "react/main.tsx",
    legacyController: "app.js",
    staticHost: "index.html",
  });

  assert.equal(contract.REACT_ENTRYPOINTS.length, 1, "the workspace must have one React entrypoint");
  const hostSource = await readFile(join(frontendRoot, "index.html"), "utf8");
  for (const surface of surfaces.filter((item) => item.owner === "react")) {
    assert.ok(surface.mountId, `${surface.id} must name its React mount root`);
    const mountCount = hostSource.match(new RegExp(`id=["']${surface.mountId}["']`, "g"))?.length || 0;
    assert.equal(mountCount, 1, `${surface.id} must have exactly one static mount root`);
  }

  for (const surface of surfaces) {
    const sourcePath = surface.source.split(/[ +]/, 1)[0].split("#", 1)[0];
    await readFile(join(frontendRoot, sourcePath), "utf8");
  }

  const appSource = await readFile(join(frontendRoot, "app.js"), "utf8");
  assert.equal(contract.REACT_ENTRYPOINTS.includes("react/main.tsx"), true);
  assert.equal(appSource.includes("createRoot("), false, "legacy controller must not mount React directly");

  for (const file of [
    "react/agent/AgentChrome.tsx",
    "react/agent/AgentWorkspace.tsx",
    "react/app/ReactApp.tsx",
    "react/app/WorkspaceNav.tsx",
    "react/app/SettingsChrome.tsx",
    "react/app/EditorSurface.tsx",
    "react/app/DocumentEditor.tsx",
    "react/app/TaskDock.tsx",
    "react/app/StoryWorkspaceChrome.tsx",
    "react/app/StoryProjectSetup.tsx",
    "react/app/StorySidebarPanels.tsx",
    "react/app/GlobalDialogs.tsx",
    "react/app/GlobalInteractions.tsx",
    "react/app/StoryChaptersPanel.tsx",
    "react/app/StoryWorkspaceContent.tsx",
    "react/app/StoryToolsPanel.tsx",
    "react/app/StoryDeliveryPanel.tsx",
    "react/app/WorkspaceFilePanel.tsx",
    "react/app/SettingsPage.tsx",
  ]) {
    const source = await readFile(join(frontendRoot, file), "utf8");
    assert.doesNotMatch(source, /(?:from\s+|import\s*\()?["'][^"']*app\.js["']/, `${file} must not import app.js`);
    assert.doesNotMatch(source, /\bfetch\s*\(/, `${file} must use a typed service boundary instead of fetch`);
  }
});

test("the workspace uses one React root and one workspace observer", async () => {
  const mainSource = await readFile(join(frontendRoot, "react/main.tsx"), "utf8");
  assert.equal((mainSource.match(/createRoot\(/g) || []).length, 1, "main.tsx must mount one AppShell root");
  assert.equal((mainSource.match(/ensureWorkspaceObserver\(\);/g) || []).length, 1, "main.tsx must start one workspace observer");
});

test("global interactions have a React owner and typed service boundary", async () => {
  const hostSource = await readFile(join(frontendRoot, "index.html"), "utf8");
  const appSource = await readFile(join(frontendRoot, "react/app/ReactApp.tsx"), "utf8");
  assert.equal((hostSource.match(/id=["']react-global-interactions-root["']/g) || []).length, 1, "global interactions need one static React mount");
  assert.match(appSource, /GlobalInteractions/);
  const source = await readFile(join(frontendRoot, "react/app/GlobalInteractions.tsx"), "utf8");
  assert.doesNotMatch(source, /\bfetch\s*\(/, "global interactions must use settings/project services");
});

test("story sidebar panels have one React mount and no raw network boundary", async () => {
  const hostSource = await readFile(join(frontendRoot, "index.html"), "utf8");
  assert.equal((hostSource.match(/id=["']react-story-sidebar-root["']/g) || []).length, 1, "story sidebar needs one static React mount");
  const source = await readFile(join(frontendRoot, "react/app/StorySidebarPanels.tsx"), "utf8");
  assert.doesNotMatch(source, /\bfetch\s*\(/, "story sidebar must use typed services");
  assert.match(source, /deleteEntity|deleteRelationship/);
});
