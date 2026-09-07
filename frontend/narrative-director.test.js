import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

import {
  NARRATIVE_STEPS,
  canStartNarrativeTask,
  createNarrativeState,
  deriveNarrativeStep,
  narrativeStatusLabel,
  invalidateNarrativeDownstream,
} from "./narrative-director.js";
import {
  createWorkspaceUiState,
  createInspectorSectionState,
  normalizeWorkspaceUiState,
  setInspectorSectionExpanded,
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

test("RAG settings expose local-first privacy controls and a separate connection test", async () => {
  const html = await readFile(new URL("./index.html", import.meta.url), "utf8");
  const app = await readFile(new URL("./app.js", import.meta.url), "utf8");
  assert.match(html, /id="settings-rag-enabled"/);
  assert.match(html, /id="settings-rag-mode"/);
  assert.match(html, /id="settings-rag-index-status"/);
  assert.match(html, /id="btn-rebuild-rag-index"/);
  assert.match(html, /id="btn-test-rag-reranker"/);
  assert.match(html, /id="btn-cancel-rag-index"/);
  assert.match(html, /id="btn-retry-rag-index"/);
  assert.match(html, /自动 · 本地优先/);
  assert.match(html, /不会自行上传正文/);
  assert.match(html, /API Key.*项目数据库/);
  assert.match(app, /api\("\/api\/settings\/rag"\)/);
  assert.match(app, /post\("\/api\/settings\/rag\/test"/);
  assert.match(app, /post\("\/api\/settings\/rag\/reranker\/test"/);
  assert.match(app, /post\("\/api\/rag\/index\/rebuild"/);
  assert.match(app, /storyos:rag-rebuild-job/);
  assert.match(app, /api\/narrative\/jobs\/.*\/cancel/);
  assert.match(app, /api\/narrative\/jobs\/.*\/retry/);
  assert.match(app, /function clearSavedRagKey\(/);
});

test("DemoAdapter accepts the same narrative payload shape as HostAdapter", async () => {
  const app = await readFile(new URL("./app.js", import.meta.url), "utf8");
  assert.match(app, /async generateOutline\(sessionId, payload = \{\}\) \{\s*const decisionId = payload\.decision_id;/);
  assert.match(app, /async generateDraft\(sessionId, payload = \{\}\) \{\s*const outlineId = payload\.draft_run_id;/);
  assert.match(app, /async generateAudit\(sessionId, payload = \{\}\) \{\s*const draftId = payload\.draft_run_id;/);
});

test("HostAdapter supplies durable idempotency keys for narrative jobs", async () => {
  const app = await readFile(new URL("./app.js", import.meta.url), "utf8");
  assert.match(app, /narrative-directions-\$\{sessionId\}/);
  assert.match(app, /narrative-outline-\$\{sessionId\}/);
  assert.match(app, /narrative-draft-\$\{sessionId\}/);
  assert.match(app, /narrative-audit-\$\{sessionId\}/);
});

test("draft review stays read-only and guards acceptance", async () => {
  const app = await readFile(new URL("./app.js", import.meta.url), "utf8");
  assert.doesNotMatch(app, /function stageNarrativeDraft\(/);
  assert.match(app, /data-director-current-body/);
  assert.match(app, /function showApplyMessage\(/);
  assert.match(app, /const editorState = editorSession\.getState\(\);[\s\S]*if \(editorState\.dirty \|\| editorState\.saving\)/);
  assert.match(app, /setNarrativeApplyBusy\(true\)/);
});

test("the workspace shell exposes glass surfaces and author-controlled rail toggles", async () => {
  const html = await readFile(new URL("./index.html", import.meta.url), "utf8");
  const css = await readFile(new URL("./styles.css", import.meta.url), "utf8");
  const app = await readFile(new URL("./app.js", import.meta.url), "utf8");
  assert.match(html, /id="btn-toggle-left"[^>]+aria-controls="left"/);
  assert.match(html, /id="btn-toggle-right"[^>]+aria-controls="right"/);
  assert.match(html, /id="btn-focus-mode"[^>]+aria-pressed="false"/);
  assert.match(html, /id="status"[^>]+role="status"[^>]+aria-live="polite"/);
  assert.match(html, /id="narrative-status"[^>]+role="status"[^>]+aria-live="polite"/);
  assert.match(css, /--glass-(regular|blur|border)/);
  assert.match(css, /prefers-reduced-transparency/);
  assert.match(app, /function applyWorkspaceUiState\(/);
  assert.match(app, /workspaceUiState\.focusMode/);
});

test("the workspace shell follows the story-space design with a resource rail and document tabs", async () => {
  const html = await readFile(new URL("./index.html", import.meta.url), "utf8");
  const css = await readFile(new URL("./styles.css", import.meta.url), "utf8");
  const app = await readFile(new URL("./app.js", import.meta.url), "utf8");
  assert.match(html, /id="workspace-rail"/);
  assert.match(html, /id="story-space-tree"/);
  assert.match(html, /id="document-tabs"/);
  assert.match(html, /id="workspace-home"/);
  assert.match(css, /\.workspace-rail/);
  assert.match(css, /#document-tabs/);
  assert.match(app, /function renderWorkspaceExplorer\(/);
  assert.match(app, /function setDocumentView\(/);
});

test("workspace surface state is reversible and focus mode closes both rails", () => {
  let state = createWorkspaceUiState({ rightOpen: true });
  state = toggleWorkspaceSurface(state, "left");
  assert.equal(state.leftOpen, false);
  state = toggleWorkspaceSurface(state, "left");
  assert.equal(state.leftOpen, true);
  state = setWorkspaceFocusMode(state, true);
  assert.deepEqual(
    { leftOpen: state.leftOpen, rightOpen: state.rightOpen, focusMode: state.focusMode },
    { leftOpen: false, rightOpen: false, focusMode: true },
  );
  state = setWorkspaceFocusMode(state, false);
  assert.deepEqual(
    { leftOpen: state.leftOpen, rightOpen: state.rightOpen, focusMode: state.focusMode },
    { leftOpen: true, rightOpen: true, focusMode: false },
  );
});

test("inspector sections keep progressive disclosure state", () => {
  let state = createInspectorSectionState();
  assert.equal(state.graph, true);
  assert.equal(state.insights, false);
  assert.equal(state.threads, false);
  assert.equal(state.findings, true);
  state = setInspectorSectionExpanded(state, "insights", true);
  assert.equal(state.insights, true);
  assert.equal(setInspectorSectionExpanded(state, "unknown", true).unknown, undefined);
  assert.deepEqual(createInspectorSectionState({ graph: false, findings: false }), {
    graph: false,
    insights: false,
    threads: false,
    findings: false,
  });
});

test("mobile rail toggles can be exclusive", () => {
  let state = normalizeWorkspaceUiState(createWorkspaceUiState({ leftOpen: true, rightOpen: false }), { narrow: true });
  state = toggleWorkspaceSurface(state, "right", { narrow: true });
  assert.deepEqual(
    { leftOpen: state.leftOpen, rightOpen: state.rightOpen, focusMode: state.focusMode },
    { leftOpen: false, rightOpen: true, focusMode: false },
  );
  const narrowFocus = normalizeWorkspaceUiState(setWorkspaceFocusMode(state, true), { narrow: true });
  assert.deepEqual(
    { leftOpen: narrowFocus.leftOpen, rightOpen: narrowFocus.rightOpen, focusMode: narrowFocus.focusMode },
    { leftOpen: false, rightOpen: false, focusMode: true },
  );
  const narrowRestored = normalizeWorkspaceUiState(setWorkspaceFocusMode(state, false), { narrow: true });
  assert.deepEqual(
    { leftOpen: narrowRestored.leftOpen, rightOpen: narrowRestored.rightOpen, focusMode: narrowRestored.focusMode },
    { leftOpen: false, rightOpen: true, focusMode: false },
  );
});

test("the inspector exposes native disclosure sections and mobile drawer behavior", async () => {
  const html = await readFile(new URL("./index.html", import.meta.url), "utf8");
  const css = await readFile(new URL("./styles.css", import.meta.url), "utf8");
  const app = await readFile(new URL("./app.js", import.meta.url), "utf8");
  assert.match(html, /<details id="inspector-graph"/);
  assert.match(html, /<details id="inspector-insights"/);
  assert.match(html, /<details id="inspector-threads"/);
  assert.match(html, /<details id="inspector-findings"/);
  assert.match(css, /@media \(max-width: 820px\)[\s\S]*position: absolute/);
  assert.match(app, /function applyInspectorSectionState\(/);
  assert.match(app, /INSPECTOR_SECTIONS_STORAGE_KEY/);
});

test("mobile drawers expose a scrim that closes temporary context surfaces", async () => {
  const html = await readFile(new URL("./index.html", import.meta.url), "utf8");
  const css = await readFile(new URL("./styles.css", import.meta.url), "utf8");
  const app = await readFile(new URL("./app.js", import.meta.url), "utf8");
  assert.match(html, /id="workspace-scrim"[^>]+aria-label=/);
  assert.match(css, /#layout\.drawer-open #workspace-scrim/);
  assert.match(app, /workspace-scrim/);
  assert.match(app, /leftOpen: false, rightOpen: false/);
});

test("narrative task state blocks duplicate generation while work is active", () => {
  const state = createNarrativeState("ch-001");
  assert.equal(canStartNarrativeTask(state), true);
  state.busyTask = "draft";
  assert.equal(canStartNarrativeTask(state), false);
  state.busyTask = null;
  state.jobs.audit = { id: "job-1", status: "running" };
  assert.equal(canStartNarrativeTask(state), false);
  state.jobs.audit.status = "outcome_unknown";
  assert.equal(canStartNarrativeTask(state), true);
});

test("narrative UI persists jobs and exposes recovery actions", async () => {
  const app = await readFile(new URL("./app.js", import.meta.url), "utf8");
  assert.match(app, /function persistNarrativeJobs\(/);
  assert.match(app, /function restoreNarrativeJobs\(/);
  assert.match(app, /data-director-refresh/);
  assert.match(app, /ArrowRight|ArrowLeft/);
  assert.match(app, /canStartNarrativeTask\(/);
  assert.match(app, /e\.key === "Escape"[\s\S]*isNarrowWorkspace\(\)[\s\S]*leftOpen: false, rightOpen: false/);
});

test("narrative async work is scoped and recovery remains non-destructive", async () => {
  const app = await readFile(new URL("./app.js", import.meta.url), "utf8");
  const html = await readFile(new URL("./index.html", import.meta.url), "utf8");
  assert.match(app, /narrativeContextVersion/);
  assert.match(app, /narrativeOperationIsCurrent\(/);
  assert.match(app, /if \(!narrativeOperationIsCurrent\(context\)\) return false/);
  assert.match(app, /const restoredJobs = await restoreNarrativeJobs\(chapter\.id, session\.id\)[\s\S]*if \(!narrativeOperationIsCurrent\(context\)\) return;[\s\S]*narrativeState\.jobs = restoredJobs/);
  assert.match(app, /function persistDetachedNarrativeJob\(/);
  assert.match(app, /function storedNarrativeJobRecords\(/);
  assert.match(app, /function narrativeJobMatchesSession\(/);
  assert.match(app, /context_version: contextVersion/);
  assert.match(app, /context_epoch: contextEpoch/);
  assert.match(app, /existing\.context_epoch === contextEpoch/);
  assert.match(app, /existing\.context_version > contextVersion/);
  assert.match(app, /persistDetachedNarrativeJob\(context, taskKey, job\)/);
  assert.match(app, /restoreNarrativeJobs\(chapter\.id, session\.id\)/);
  assert.match(app, /const candidates = storedNarrativeJobRecords\(item\)/);
  assert.match(app, /if \(!narrativeJobMatchesSession\(current, context\.sessionId\)\) throw/);
  assert.match(app, /let hydrated = retried/);
  assert.match(app, /async function drawNarrativeCards\(\) \{[\s\S]*narrativeActionDisabled\(\)/);
  assert.match(app, /recovery_unavailable/);
  assert.match(app, /decision = await host\.chooseDirection[\s\S]*invalidateNarrativeDownstream/);
  assert.match(app, /invalidateNarrativeDownstream[\s\S]*persistNarrativeJobs\(\)/);
  assert.match(app, /narrativeState\.error = null[\s\S]*applyNarrativeJobResult/);
  assert.match(html, /id="workspace-scrim"[^>]+tabindex="-1"[^>]+aria-hidden="true"/);
  assert.doesNotMatch(html, /id="narrative-content"[^>]+aria-live=/);
});

test("upstream narrative choices invalidate downstream artifacts", () => {
  const state = {
    ...createNarrativeState("ch-001"),
    cardSet: { id: "cards" },
    directions: [{ id: "direction-1" }],
    selectedDirectionId: "direction-1",
    decision: { id: "decision-1" },
    outline: { id: "outline-1" },
    draft: { id: "draft-1" },
    audit: { id: "audit-1" },
    jobs: {
      directions: { id: "job-directions", status: "succeeded" },
      outline: { id: "job-outline", status: "succeeded" },
      draft: { id: "job-draft", status: "succeeded" },
      audit: { id: "job-audit", status: "succeeded" },
    },
  };
  const next = invalidateNarrativeDownstream(state, "directions");
  assert.equal(next.decision, null);
  assert.equal(next.outline, null);
  assert.equal(next.draft, null);
  assert.equal(next.audit, null);
  assert.equal(next.jobs.directions.id, "job-directions");
  assert.equal(next.jobs.outline, undefined);
  assert.equal(next.jobs.audit, undefined);
});
