import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

import {
  NARRATIVE_STEPS,
  createNarrativeState,
  deriveNarrativeStep,
  narrativeStatusLabel,
} from "./narrative-director.js";
import {
  createWorkspaceUiState,
  setWorkspaceFocusMode,
  toggleWorkspaceSurface,
} from "./workspace-ui.js";

test("the narrative director keeps the five author-controlled steps", async () => {
  assert.deepEqual(NARRATIVE_STEPS.map((step) => step.id), ["cards", "directions", "outline", "draft", "audit"]);
  const html = await readFile(new URL("./index.html", import.meta.url), "utf8");
  assert.match(html, /id="narrative-director"/);
  assert.match(html, /aria-label="叙事导演步骤"/);
});

test("narrative state advances only when a staged artifact exists", () => {
  const state = createNarrativeState("ch-001");
  assert.equal(deriveNarrativeStep(state), "cards");
  state.cardSet = { id: "card-set-1", cards: [] };
  assert.equal(deriveNarrativeStep(state), "directions");
  state.directions = [{ id: "direction-1" }];
  assert.equal(deriveNarrativeStep(state), "directions");
  state.decision = { id: "decision-1" };
  assert.equal(deriveNarrativeStep(state), "outline");
  state.outline = { id: "outline-1" };
  assert.equal(deriveNarrativeStep(state), "draft");
  state.draft = { id: "draft-1" };
  assert.equal(deriveNarrativeStep(state), "audit");
});

test("provider and stale states remain visible in plain language", () => {
  assert.equal(narrativeStatusLabel("queued"), "等待运行");
  assert.equal(narrativeStatusLabel("running"), "生成中");
  assert.equal(narrativeStatusLabel("provider_unavailable"), "模型未配置");
  assert.equal(narrativeStatusLabel("generation_stale"), "会话已过期");
  assert.equal(narrativeStatusLabel("outcome_unknown"), "需要人工确认");
});

test("DemoAdapter accepts the same narrative payload shape as HostAdapter", async () => {
  const app = await readFile(new URL("./app.js", import.meta.url), "utf8");
  assert.match(app, /async generateOutline\(sessionId, payload = \{\}\) \{\s*const decisionId = payload\.decision_id;/);
  assert.match(app, /async generateDraft\(sessionId, payload = \{\}\) \{\s*const outlineId = payload\.draft_run_id;/);
  assert.match(app, /async generateAudit\(sessionId, payload = \{\}\) \{\s*const draftId = payload\.draft_run_id;/);
});

test("staging a draft keeps the captured generation revision fresh", async () => {
  const app = await readFile(new URL("./app.js", import.meta.url), "utf8");
  assert.match(app, /function stageNarrativeDraft\(\) \{[\s\S]*if \(chapterDirty && !confirm\(/);
  assert.match(app, /function stageNarrativeDraft\(\) \{[\s\S]*clearTimeout\(autosaveTimer\)[\s\S]*chapterDirty = false;[\s\S]*setSaveState\("草稿待审"\)/);
});

test("the workspace shell exposes glass surfaces and author-controlled rail toggles", async () => {
  const html = await readFile(new URL("./index.html", import.meta.url), "utf8");
  const css = await readFile(new URL("./styles.css", import.meta.url), "utf8");
  const app = await readFile(new URL("./app.js", import.meta.url), "utf8");
  assert.match(html, /id="btn-toggle-left"[^>]+aria-controls="left"/);
  assert.match(html, /id="btn-toggle-right"[^>]+aria-controls="right"/);
  assert.match(html, /id="btn-focus-mode"[^>]+aria-pressed="false"/);
  assert.match(css, /--glass-(regular|blur|border)/);
  assert.match(css, /prefers-reduced-transparency/);
  assert.match(app, /function applyWorkspaceUiState\(/);
  assert.match(app, /workspaceUiState\.focusMode/);
});

test("workspace surface state is reversible and focus mode closes both rails", () => {
  let state = createWorkspaceUiState();
  state = toggleWorkspaceSurface(state, "left");
  assert.equal(state.leftOpen, false);
  state = toggleWorkspaceSurface(state, "left");
  assert.equal(state.leftOpen, true);
  state = setWorkspaceFocusMode(state, true);
  assert.deepEqual(state, { leftOpen: false, rightOpen: false, focusMode: true });
  state = setWorkspaceFocusMode(state, false);
  assert.deepEqual(state, { leftOpen: true, rightOpen: true, focusMode: false });
});
