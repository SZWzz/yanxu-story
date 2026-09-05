/* StoryOS Lite — Slice 1 章节编辑 + Slice 2 正典/图谱/检索 */
const $ = (sel) => document.querySelector(sel);

const DEMO = new URLSearchParams(globalThis.location.search).get("demo") === "1";

function jsonError(code, message) {
  const error = new Error(message);
  error.code = code;
  return error;
}

class DemoAdapter {
  constructor() {
    this.project = { id: "demo-project", project_id: "demo-project", title: "雾港来信", schema_version: 1, workspace_revision: 7 };
    this.setup = { status: "skipped", current_step: 4, template_id: "mystery", draft: { story_profile: { premise: "一封迟到十年的信，把沈遥带回了雾港。" }, characters: [], world_anchor: {}, relations: [], first_chapter: {} } };
    this.chapters = [
      { id: "ch-001", title: "第一章 雨停之前", pov: "沈遥", status: "draft", objective: "找到信的寄件人", forbidden: "沈遥不能立刻相信顾宁", body: "雨在凌晨四点停下。\n\n沈遥站在没有亮灯的码头，听见雾里传来一个十年前的名字。", revision: "demo-rev-001" },
      { id: "ch-002", title: "第二章 回声", pov: "沈遥", status: "draft", objective: "确认旧档案仍然存在", forbidden: "不解释全部真相", body: "她把那句话写在手心，直到潮气把墨水化开。", revision: "demo-rev-002" },
    ];
    this.entities = [
      { id: "e-shen", name: "沈遥", type: "character", definition: "从北城回到雾港的档案修复师" },
      { id: "e-gu", name: "顾宁", type: "character", definition: "掌管旧码头的船务人" },
      { id: "e-port", name: "旧码头", type: "location", definition: "潮汐会带走秘密的地方" },
      { id: "e-letter", name: "迟到的信", type: "item", definition: "落款来自十年前" },
      { id: "e-thread", name: "十年前的失踪案", type: "thread", definition: "仍未闭合的伏笔" },
    ];
    this.relations = [
      { id: "r-1", from: "沈遥", to: "顾宁", type: "怀疑", source_ref: "ch-001#p1", evidence_count: 1 },
      { id: "r-2", from: "沈遥", to: "旧码头", type: "返回", source_ref: "ch-001#p1", evidence_count: 2 },
      { id: "r-3", from: "迟到的信", to: "十年前的失踪案", type: "指向", source_ref: "ch-001#p2", evidence_count: 1 },
    ];
    this.threads = [{ id: "thread-1", name: "十年前的失踪案", status: "open", is_mentioned: true, last_seen: 1, payload: { title: "十年前的失踪案", state: "open", progress: "已出现信件线索" } }];
    this.cards = [];
    this.snapshots = [];
    this.settings = { base_url: "", model: "", has_api_key: false, api_key_hint: "" };
  }
  chapter(id) { return this.chapters.find((item) => item.id === id); }
  chapterView(chapter) { return { ...chapter, current_revision_id: chapter.revision }; }
  graph() {
    const degree = Object.fromEntries(this.entities.map((e) => [e.name, 0]));
    this.relations.forEach((edge) => { degree[edge.from] = (degree[edge.from] || 0) + 1; degree[edge.to] = (degree[edge.to] || 0) + 1; });
    return { nodes: this.entities.map((e) => ({ ...e, degree: degree[e.name] || 0, mention_count: e.name === "沈遥" ? 4 : 1, last_seen: 1, is_mentioned: true, aliases: [] })), edges: this.relations, focus: null, chapter_no: 1, stats: { node_count: this.entities.length, edge_count: this.relations.length, mentioned_count: this.entities.length, unreferenced_edge_count: 0, supported_edge_count: this.relations.length, strong_edge_count: 1 }, insights: [{ severity: "change", title: "关系出现新证据", message: "沈遥与顾宁的关系在本章首次进入正文。" }] };
  }
  summary(chapterId) { const chapter = this.chapter(chapterId); return { chapter_id: chapterId, summary: chapter?.body?.split(/\n+/).filter(Boolean).slice(0, 2).join(" ") || "尚无正文摘要。", key_events: ["沈遥回到旧码头", "迟到的信出现"], open_threads: ["十年前的失踪案"], demo: true }; }
  async request(path, options = {}) {
    const method = (options.method || "GET").toUpperCase();
    const body = options.body ? JSON.parse(options.body) : {};
    const url = new URL(path, globalThis.location.origin);
    if (method === "GET" && url.pathname === "/api/state") return { project: this.project, chapters: this.chapters.map((c, i) => ({ ...this.chapterView(c), display_order: i + 1 })), entities: this.entities, relations: this.relations, setup: { ...this.setup, needs_onboarding: false }, demo_mode: true };
    if (method === "GET" && url.pathname === "/api/templates") return { templates: [{ id: "mystery", name: "悬疑调查", label: "线索", description: "从一个不该出现的证据开始。", focus: ["证据", "关系", "代价"] }, { id: "literary", name: "人物关系", label: "人物", description: "先让人物的选择推动故事。", focus: ["欲望", "缺口", "张力"] }, { id: "fantasy", name: "规则奇幻", label: "世界", description: "从一条必须遵守的规则开始。", focus: ["规则", "阵营", "禁忌"] }, { id: "light-novel", name: "轻小说", label: "节奏", description: "快速建立角色和首章冲突。", focus: ["角色", "冲突", "钩子"] }] };
    if (method === "GET" && url.pathname === "/api/chapter") { const chapter = this.chapter(url.searchParams.get("id")); if (!chapter) throw jsonError("not_found", "章节不存在"); return this.chapterView(chapter); }
    if (method === "GET" && url.pathname === "/api/summary") return this.summary(url.searchParams.get("id"));
    if (method === "GET" && url.pathname === "/api/settings") return { ...this.settings, demo_mode: true };
    if (method === "GET" && url.pathname === "/api/health") return { ok: true, chapter_count: this.chapters.length, checks: [{ ok: true, label: "工作区", detail: "演示工作区已就绪" }, { ok: true, label: "章节索引", detail: `${this.chapters.length} 个章节可编辑` }] };
    if (method === "GET" && url.pathname === "/api/graph") return this.graph();
    if (method === "GET" && url.pathname === "/api/threads") return { threads: this.threads };
    if (method === "GET" && url.pathname === "/api/search") { const q = url.searchParams.get("q") || ""; const hits = this.chapters.flatMap((c) => c.body.includes(q) || c.title.includes(q) ? [{ source: c.id, score: 1, snippet: c.body.slice(0, 100) }] : []); return { hits }; }
    if (method === "GET" && url.pathname === "/api/cards") return { cards: this.cards.filter((c) => c.chapter_id === url.searchParams.get("chapter")) };
    if (method === "GET" && url.pathname === "/api/snapshots") return { snapshots: this.snapshots };
    if (method === "POST" && url.pathname === "/api/setup") { this.setup = { ...this.setup, ...body, draft: body.draft || this.setup.draft, needs_onboarding: false }; this.project.title = body.project_title || this.project.title; return { setup: this.setup }; }
    if (method === "POST" && url.pathname === "/api/chapter/new") { const id = `ch-${String(this.chapters.length + 1).padStart(3, "0")}`; const chapter = { id, title: body.title || `第 ${this.chapters.length + 1} 章`, pov: body.pov || "", status: "draft", objective: body.objective || "", forbidden: body.forbidden || "", body: "", revision: `demo-rev-${Date.now()}` }; this.chapters.push(chapter); this.project.workspace_revision += 1; return this.chapterView(chapter); }
    if (method === "POST" && url.pathname === "/api/chapter/save") { const chapter = this.chapter(body.id); if (!chapter) throw jsonError("not_found", "章节不存在"); Object.assign(chapter, { title: body.title || chapter.title, pov: body.pov || "", status: body.status || "draft", objective: body.objective || "", forbidden: body.forbidden || "", body: body.body || "", revision: `demo-rev-${Date.now()}` }); this.project.workspace_revision += 1; return this.chapterView(chapter); }
    if (method === "POST" && url.pathname === "/api/summary") return this.summary(body.chapter_id);
    if (method === "POST" && url.pathname === "/api/settings") { this.settings = { ...this.settings, base_url: body.base_url || "", model: body.model || "", has_api_key: Boolean(body.api_key) && !body.clear_api_key, api_key_hint: body.api_key ? "••••" : this.settings.api_key_hint }; return { ...this.settings, demo_mode: true }; }
    if (method === "POST" && url.pathname === "/api/settings/test") return { ok: true, message: "演示连接可用", model: body.model || "未配置" };
    if (method === "POST" && url.pathname === "/api/graph/ask") return { ok: true, answer: "演示关系：沈遥怀疑顾宁；迟到的信指向十年前的失踪案。" };
    if (method === "POST" && url.pathname === "/api/canon/entity") { const entity = { id: `e-${Date.now()}`, name: body.name, type: body.type || "character", definition: body.definition || "" }; this.entities.push(entity); return entity; }
    if (method === "POST" && url.pathname === "/api/canon/relation") { const relation = { id: `r-${Date.now()}`, from: body.from, to: body.to, type: body.type || "相关", source_ref: body.source_ref || "", evidence_count: 1 }; this.relations.push(relation); return relation; }
    if (method === "POST" && url.pathname === "/api/canon/fact") return { ok: true };
    if (method === "POST" && url.pathname === "/api/graph/extract") return { ok: true, demo: true, proposals: [{ id: "proposal-demo", type: "relation", status: "pending", payload: { from: "沈遥", to: "顾宁", type: "怀疑" } }] };
    if (method === "POST" && url.pathname === "/api/cards") { this.cards = ["观察", "升级", "反转"].map((axis, index) => ({ id: `card-${Date.now()}-${index}`, chapter_id: body.chapter_id, title: `候选 ${index + 1}`, variation_axis: axis, plot: ["沈遥先观察信封上的潮痕。", "顾宁提出一个交换条件。", "信的日期被证实是伪造的。"][index], consequences: ["线索推进"], risks: ["需要后续回收"], status: "candidate", demo: true })); return { cards: this.cards, demo: true }; }
    if (method === "POST" && url.pathname === "/api/cards/action") { const card = this.cards.find((c) => c.id === body.card_id); if (card) card.status = body.action; return { ok: true }; }
    if (method === "POST" && url.pathname === "/api/draft") return { draft: "她没有拆信，只把信封翻到背面，确认那枚已经停用的邮戳。", demo: true };
    if (method === "POST" && url.pathname === "/api/audit") return { id: `audit-${Date.now()}`, findings: [{ rule_key: "demo.source", severity: "warning", message: "“迟到的信”尚未绑定正典来源。", source_span: "迟到的信", suggestion: "确认信件的来源章节。" }], suppressed: 0, demo: true };
    if (method === "POST" && url.pathname === "/api/audit/dismiss") return { ok: true };
    if (method === "POST" && url.pathname === "/api/commit") { const snapshot = { id: `snapshot-${Date.now()}`, chapter_id: body.chapter_id, created_at: new Date().toISOString() }; this.snapshots.push(snapshot); return { id: snapshot.id, files: 1, promoted_facts: 0 }; }
    if (method === "POST" && url.pathname === "/api/rollback") return { rolled_back_to: body.snapshot_id, snapshots_kept: this.snapshots.length };
    if (method === "POST" && url.pathname === "/api/export") return { files: this.chapters.length, path: "演示模式：未写入磁盘" };
    throw jsonError("not_found", `演示适配器未实现 ${method} ${url.pathname}`);
  }
}

const TAURI = Boolean(globalThis.__TAURI__?.core?.invoke);

function candidateToCard(candidate) {
  const payload = candidate.payload || {};
  return {
    ...payload,
    id: candidate.id,
    status: candidate.status,
    title: payload.title || `Candidate ${candidate.id}`,
    variation_axis: payload.variation_axis || payload.axis || "candidate",
    plot: payload.plot || payload.body || "",
    consequences: Array.isArray(payload.consequences) ? payload.consequences : [],
    risks: Array.isArray(payload.risks) ? payload.risks : [],
  };
}

function desktopInvoke(command, args) {
  const invoke = globalThis.__TAURI__?.core?.invoke;
  if (!invoke) throw jsonError("desktop_unavailable", "桌面宿主尚未加载");
  return invoke(command, args);
}

function desktopOperation(path, options = {}) {
  const parsed = new URL(path, globalThis.location.origin);
  const method = (options.method || "GET").toUpperCase();
  const payload = options.body ? JSON.parse(options.body) : {};
  if (parsed.pathname === "/api/state" && method === "GET") return ["workspace.state", {}];
  if (parsed.pathname === "/api/templates" && method === "GET") return ["templates.list", {}];
  if (parsed.pathname === "/api/setup" && method === "POST") return ["setup.update", payload];
  if (parsed.pathname === "/api/imports/preview" && method === "POST") return ["import.preview", payload];
  if (parsed.pathname.startsWith("/api/imports/") && method === "GET") {
    const importId = parsed.pathname.slice("/api/imports/".length).replace(/\/$/, "");
    return ["import.get", { import_id: importId }];
  }
  if (parsed.pathname.startsWith("/api/imports/") && parsed.pathname.endsWith("/apply") && method === "POST") {
    const importId = parsed.pathname.slice("/api/imports/".length, -"/apply".length).replace(/\/$/, "");
    return ["import.apply", { ...payload, import_id: importId }];
  }
  if (parsed.pathname === "/api/chapter" && method === "GET") return ["chapter.get", { chapter_id: parsed.searchParams.get("id") }];
  if (parsed.pathname === "/api/chapter/save" && method === "POST") return ["chapter.save", { ...payload, chapter_id: payload.id, contract: payload.contract || { objective: payload.objective || "", forbidden: payload.forbidden || "", exit_state: payload.exit_state || "" } }];
  if (parsed.pathname === "/api/chapter/new" && method === "POST") return ["chapters.create", { ...payload, contract: payload.contract || { objective: payload.objective || "", forbidden: payload.forbidden || "", exit_state: payload.exit_state || "" } }];
  if (parsed.pathname === "/api/search" && method === "GET") return ["search", Object.fromEntries(parsed.searchParams.entries())];
  if (parsed.pathname === "/api/graph" && method === "GET") return ["graph", Object.fromEntries(parsed.searchParams.entries())];
  if (parsed.pathname === "/api/threads" && method === "GET") return ["threads.list", {}];
  if (parsed.pathname === "/api/cards" && method === "GET") return ["candidates.list", { chapter_id: parsed.searchParams.get("chapter") }];
  if (parsed.pathname === "/api/cards/action" && method === "POST") {
    if (payload.action === "accepted") return ["candidate.apply", {
      candidate_id: payload.card_id,
      expected_revision_id: payload.chapter_revision_id,
      selection: { body: payload.body || "" },
      idempotency_key: `lite-card-${payload.card_id}-accepted`,
    }];
    if (payload.action === "rejected") return ["candidate.reject", { candidate_id: payload.card_id, reason: "author rejected" }];
  }
  if (parsed.pathname === "/api/canon/entity" && method === "POST") return ["entity.create", { name: payload.name, type: payload.type, definition: payload.definition, aliases: payload.aliases || [] }];
  if (parsed.pathname === "/api/canon/relation" && method === "POST") return ["relation.create", { from: payload.from, to: payload.to, type: payload.type, valid_from: payload.valid_from, valid_to: payload.valid_to, source_ref: payload.source_ref }];
  if (parsed.pathname === "/api/canon/fact" && method === "POST") return ["fact.create", { subject: payload.subject, predicate: payload.predicate, object: payload.object, valid_from: payload.valid_from, valid_to: payload.valid_to, source_ref: payload.source_ref, status: payload.status || "proposed" }];
  if (parsed.pathname === "/api/settings" && method === "GET") return ["settings.get", {}];
  if (parsed.pathname === "/api/settings" && method === "POST") return ["settings.update", payload];
  if (parsed.pathname === "/api/settings/test" && method === "POST") return ["settings.test", payload];
  if (parsed.pathname === "/api/audit" && method === "POST") return ["audit.create", payload];
  if (parsed.pathname === "/api/snapshots" && method === "GET") return ["versions.list", {}];
  if (parsed.pathname === "/api/commit" && method === "POST") return ["commit.create", payload];
  if (parsed.pathname === "/api/rollback" && method === "POST") return ["version.restore", { ...payload, version_id: payload.snapshot_id }];
  if (parsed.pathname === "/api/export" && method === "POST") return ["export.create", { kind: "manuscript", format: "markdown" }];
  if (parsed.pathname === "/api/health" && method === "GET") return ["project.get", {}];
  return null;
}

async function desktopRequest(path, options = {}) {
  const operation = desktopOperation(path, options);
  const method = (options.method || "GET").toUpperCase();
  if (!operation) {
    if (path.startsWith("/api/summary") && method === "GET") {
      const id = new URL(path, globalThis.location.origin).searchParams.get("id");
      const result = await desktopInvoke("engine_request", { request: { operation: "chapter.get", payload: { chapter_id: id } } });
      const body = result.chapter?.body || "";
      return { chapter_id: id, summary: body.split(/\n+/).filter(Boolean).slice(0, 2).join(" "), key_events: [], open_threads: [], demo: false };
    }
    if (path === "/api/summary" && method === "POST") return { chapter_id: JSON.parse(options.body || "{}").chapter_id, summary: "摘要将在任务完成后更新。", key_events: [], open_threads: [], demo: false };
    if (path === "/api/settings" || path === "/api/settings/test") return path.endsWith("test") ? { ok: true, message: "引擎已连接", model: "" } : { base_url: "", model: "", has_api_key: false, demo_mode: false };
    if (path === "/api/cards" && method === "GET") return { cards: [] };
    if (path === "/api/cards" && method === "POST") return { cards: [], status: "provider_unavailable" };
    if (path === "/api/graph/ask" && method === "POST") return { ok: false, status: "provider_unavailable", answer: "Model provider is not configured." };
    if (path === "/api/graph/extract" && method === "POST") return { ok: false, status: "provider_unavailable", proposals: { facts: [], relations: [], threads: [] } };
    if (path === "/api/draft" && method === "POST") return { draft: "", status: "provider_unavailable" };
    throw jsonError("unsupported_legacy_route", `Desktop bridge route is not implemented: ${path}`);
  }
  const [name, payload] = operation;
  const result = await desktopInvoke("engine_request", { request: { operation: name, payload } });
  if (path.startsWith("/api/chapter?id=")) return result.chapter;
  if (path === "/api/chapter/new") return result.chapter;
  if (path === "/api/canon/entity") return result.entity;
  if (path === "/api/canon/relation") return result.relation;
  if (path === "/api/canon/fact") return result.fact;
  if (path === "/api/graph") {
    const nodes = result.nodes || [];
    const names = new Map(nodes.map((node) => [node.id, node.name]));
    const edges = (result.edges || []).map((edge) => ({ ...edge, from: names.get(edge.from) || edge.from, to: names.get(edge.to) || edge.to }));
    return { ...result, edges, stats: { node_count: nodes.length, edge_count: edges.length, mentioned_count: nodes.filter((node) => node.is_mentioned).length, unreferenced_edge_count: edges.filter((edge) => !edge.source_ref).length, supported_edge_count: edges.filter((edge) => edge.source_ref).length, strong_edge_count: edges.filter((edge) => edge.evidence_count > 1).length }, insights: [] };
  }
  if (path === "/api/threads") return { threads: (result.threads || []).map((thread) => ({ id: thread.id, name: thread.payload?.title || thread.payload?.name || thread.id, is_mentioned: false, last_seen: null })) };
  if (path.startsWith("/api/cards?")) return { cards: (result.candidates || []).map(candidateToCard) };
  if (path === "/api/templates") return result;
  if (path === "/api/imports/preview" || path.startsWith("/api/imports/")) return result;
  if (path === "/api/audit") {
    const audit = result.audit || {};
    return { id: audit.id, findings: audit.report?.findings || [], suppressed: 0, pending: audit.report?.mode === "manual_record" };
  }
  if (path === "/api/snapshots") {
    return { snapshots: (result.commits || []).map((item) => ({ id: item.id, chapter_id: item.commit?.chapter_id || "" })) };
  }
  if (path === "/api/commit") {
    const commit = result.commit || {};
    return { ...commit, id: commit.id, files: 1, promoted_facts: (commit.selected_proposal_ids || []).length };
  }
  if (path === "/api/rollback") {
    const commit = result.commit || {};
    return { rolled_back_to: commit.restored_from || commit.target_commit_id || "", snapshots_kept: 1, commit_id: commit.id };
  }
  if (path === "/api/export") return { files: 1, path: result.artifact?.id || "artifact" };
  if (path === "/api/settings" || path === "/api/settings/test") return result.settings ? { ...result.settings, demo_mode: !result.settings.has_api_key } : result;
  return result;
}

class HostAdapter {
  async request(path, options = {}) {
    if (TAURI) return desktopRequest(path, options);
    const parsed = new URL(path, globalThis.location.origin);
    const method = (options.method || "GET").toUpperCase();
    const payload = options.body ? JSON.parse(options.body) : {};
    const token = document.querySelector('meta[name="storyos-token"]')?.content;
    const requestV1 = async (v1Path, v1Method = method, v1Payload = payload) => {
      const response = await fetch(v1Path, { method: v1Method, headers: { Accept: "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(v1Method !== "GET" ? { "Content-Type": "application/json" } : {}) }, body: v1Method !== "GET" ? JSON.stringify(v1Payload) : undefined });
      const json = await response.json();
      if (!response.ok) throw jsonError(json.error?.code || "request_failed", json.error?.message || "请求失败");
      return json;
    };
    if (parsed.pathname === "/api/state" && method === "GET") {
      const [project, chapters, graph, threads, setup] = await Promise.all([requestV1("/api/v1/project"), requestV1("/api/v1/chapters"), requestV1("/api/v1/graph"), requestV1("/api/v1/threads"), requestV1("/api/v1/setup")]);
      return { project, chapters: chapters.chapters, entities: graph.nodes, relations: graph.edges, setup: setup.setup, demo_mode: false, threads: threads.threads };
    }
    if (parsed.pathname === "/api/templates") return requestV1("/api/v1/templates");
    if (parsed.pathname === "/api/setup" && method === "POST") return requestV1("/api/v1/setup", "PUT", payload);
    if (parsed.pathname === "/api/imports/preview" && method === "POST") return requestV1("/api/v1/imports/preview", "POST", payload);
    if (parsed.pathname.startsWith("/api/imports/") && method === "GET") {
      const importId = parsed.pathname.slice("/api/imports/".length).replace(/\/$/, "");
      return requestV1(`/api/v1/imports/${encodeURIComponent(importId)}`);
    }
    if (parsed.pathname.startsWith("/api/imports/") && parsed.pathname.endsWith("/apply") && method === "POST") {
      const importId = parsed.pathname.slice("/api/imports/".length, -"/apply".length).replace(/\/$/, "");
      return requestV1(`/api/v1/imports/${encodeURIComponent(importId)}/apply`, "POST", payload);
    }
    if (parsed.pathname === "/api/chapter" && method === "GET") return (await requestV1(`/api/v1/chapters/${encodeURIComponent(parsed.searchParams.get("id"))}`)).chapter;
    if (parsed.pathname === "/api/chapter/save" && method === "POST") {
      const current = await requestV1(`/api/v1/chapters/${encodeURIComponent(payload.id)}`);
      return (await requestV1(`/api/v1/chapters/${encodeURIComponent(payload.id)}`, "PUT", { expected_revision_id: current.chapter.current_revision_id, expected_contract_revision_id: current.chapter.current_contract_revision_id || "", title: payload.title, pov: payload.pov, body: payload.body, contract: payload.contract || { objective: payload.objective || "", forbidden: payload.forbidden || "", exit_state: payload.exit_state || "" } })).revision;
    }
    if (parsed.pathname === "/api/chapter/new" && method === "POST") return (await requestV1("/api/v1/chapters", "POST", { title: payload.title, pov: payload.pov, body: "", contract: payload.contract || { objective: payload.objective || "", forbidden: payload.forbidden || "", exit_state: payload.exit_state || "" } })).chapter;
    if (parsed.pathname === "/api/search" && method === "GET") return requestV1(`/api/v1/search?${parsed.searchParams.toString()}`);
    if (parsed.pathname === "/api/summary" && method === "GET") {
      const chapterId = parsed.searchParams.get("id");
      const chapter = (await requestV1(`/api/v1/chapters/${encodeURIComponent(chapterId)}`)).chapter;
      const lines = String(chapter.body || "").split(/\n+/).filter(Boolean);
      return { chapter_id: chapterId, summary: lines.slice(0, 2).join(" ") || "尚无正文摘要。", key_events: [], open_threads: [], demo: false };
    }
    if (parsed.pathname === "/api/summary" && method === "POST") return { chapter_id: payload.chapter_id, summary: "摘要将在模型任务完成后更新。", key_events: [], open_threads: [], demo: false };
    if (parsed.pathname === "/api/graph" && method === "GET") {
      const graph = await requestV1(`/api/v1/graph?hops=${parsed.searchParams.get("hops") || "2"}`);
      const nodes = (graph.nodes || []).map((node) => ({ ...node, mention_count: node.mention_count || 0, degree: node.degree || 0, is_mentioned: Boolean(node.is_mentioned), aliases: node.aliases || [] }));
      const names = new Map(nodes.map((node) => [node.id, node.name]));
      const edges = (graph.edges || []).map((edge) => ({ ...edge, from: names.get(edge.from) || edge.from, to: names.get(edge.to) || edge.to, source_ref: edge.source_ref || "", source_refs: edge.source_refs || [], evidence_count: edge.evidence_count || 0 }));
      return { nodes, edges, focus: null, chapter_no: Number(parsed.searchParams.get("chapter") || 1), stats: { node_count: nodes.length, edge_count: edges.length, mentioned_count: nodes.filter((node) => node.is_mentioned).length, unreferenced_edge_count: edges.filter((edge) => !edge.source_ref).length, supported_edge_count: edges.filter((edge) => edge.source_ref).length, strong_edge_count: edges.filter((edge) => (edge.evidence_count || 0) > 1).length }, insights: [] };
    }
    if (parsed.pathname === "/api/threads" && method === "GET") {
      const result = await requestV1("/api/v1/threads");
      return { threads: (result.threads || []).map((thread) => ({ id: thread.id, name: thread.payload?.title || thread.payload?.name || thread.id, is_mentioned: false, last_seen: null })) };
    }
    if (parsed.pathname === "/api/cards" && method === "GET") {
      const result = await requestV1(`/api/v1/candidates?chapter_id=${encodeURIComponent(parsed.searchParams.get("chapter") || "")}`);
      return { cards: (result.candidates || []).map(candidateToCard) };
    }
    if (parsed.pathname === "/api/cards/action" && method === "POST") {
      if (payload.action === "accepted") {
        return requestV1(`/api/v1/candidates/${encodeURIComponent(payload.card_id)}/apply`, "POST", {
          expected_revision_id: payload.chapter_revision_id,
          selection: { body: payload.body || "" },
          idempotency_key: `lite-card-${payload.card_id}-accepted`,
        });
      }
      if (payload.action === "rejected") {
        return requestV1(`/api/v1/candidates/${encodeURIComponent(payload.card_id)}/reject`, "POST", { reason: "author rejected" });
      }
      return { ok: true, status: "manual_review" };
    }
    if (parsed.pathname === "/api/canon/entity" && method === "POST") return (await requestV1("/api/v1/entities", "POST", { name: payload.name, type: payload.type, definition: payload.definition, aliases: payload.aliases || [] })).entity;
    if (parsed.pathname === "/api/canon/relation" && method === "POST") return (await requestV1("/api/v1/relations", "POST", { from: payload.from, to: payload.to, type: payload.type, valid_from: payload.valid_from, valid_to: payload.valid_to, source_ref: payload.source_ref })).relation;
    if (parsed.pathname === "/api/canon/fact" && method === "POST") return (await requestV1("/api/v1/facts", "POST", { subject: payload.subject, predicate: payload.predicate, object: payload.object, valid_from: payload.valid_from, valid_to: payload.valid_to, source_ref: payload.source_ref, status: payload.status || "proposed" })).fact;
    if (parsed.pathname === "/api/audit" && method === "POST") {
      const result = await requestV1("/api/v1/audits", "POST", {
        chapter_revision_id: payload.chapter_revision_id,
        selected_proposal_ids: payload.selected_proposal_ids || [],
        report: payload.report || { findings: [], mode: "manual_record" },
      });
      const audit = result.audit || {};
      return { id: audit.id, findings: audit.report?.findings || [], suppressed: 0, pending: audit.report?.mode === "manual_record" };
    }
    if (parsed.pathname === "/api/snapshots" && method === "GET") {
      const result = await requestV1("/api/v1/versions");
      return { snapshots: (result.commits || []).map((item) => ({ id: item.id, chapter_id: item.commit?.chapter_id || "" })) };
    }
    if (parsed.pathname === "/api/commit" && method === "POST") {
      const result = await requestV1("/api/v1/commits", "POST", payload);
      const commit = result.commit || {};
      return { ...commit, id: commit.id, files: 1, promoted_facts: (commit.selected_proposal_ids || []).length };
    }
    if (parsed.pathname === "/api/rollback" && method === "POST") {
      const result = await requestV1(`/api/v1/versions/${encodeURIComponent(payload.snapshot_id)}/restore`, "POST", {
        expected_workspace_revision: payload.expected_workspace_revision,
        idempotency_key: payload.idempotency_key,
      });
      const commit = result.commit || {};
      return { rolled_back_to: commit.restored_from || commit.target_commit_id || "", snapshots_kept: 1, commit_id: commit.id };
    }
    if (parsed.pathname === "/api/graph/ask" && method === "POST") return { ok: false, status: "provider_unavailable", answer: "Model provider is not configured." };
    if (parsed.pathname === "/api/graph/extract" && method === "POST") return { ok: false, status: "provider_unavailable", demo: false, proposals: { facts: [], relations: [], threads: [] } };
    if (parsed.pathname === "/api/cards" && method === "POST") return { cards: [], status: "provider_unavailable" };
    if (parsed.pathname === "/api/cards/action" && method === "POST") return { ok: true, status: "manual_review" };
    if (parsed.pathname === "/api/draft" && method === "POST") return { draft: "", status: "provider_unavailable" };
    if (parsed.pathname === "/api/export" && method === "POST") return { ...(await requestV1("/api/v1/exports", "POST", { kind: "manuscript", format: "markdown" })).artifact, files: 1, path: "artifact" };
    if (parsed.pathname === "/api/settings" && method === "GET") { const result = await requestV1("/api/v1/settings/model"); return { ...result.settings, demo_mode: !result.settings.has_api_key }; }
    if (parsed.pathname === "/api/settings" && method === "POST") { const result = await requestV1("/api/v1/settings/model", "PUT", payload); return { ...result.settings, demo_mode: !result.settings.has_api_key }; }
    if (parsed.pathname === "/api/settings/test" && method === "POST") return requestV1("/api/v1/settings/model/test", "POST", payload);
    if (parsed.pathname === "/api/health" && method === "GET") return { ok: true, chapter_count: 0, checks: [{ ok: true, label: "引擎", detail: "V1 引擎已连接" }] };
    if (parsed.pathname === "/api/cards" && method === "GET") return { cards: [] };
    throw jsonError("unsupported_legacy_route", `当前引擎暂未兼容 ${parsed.pathname}`);
  }
}

const host = DEMO ? new DemoAdapter() : new HostAdapter();

let currentChapterId = null;
let entityNames = new Set();
let settingsClearKey = false;
let chapterDirty = false;
let autosaveTimer = null;
let savePromise = null;
let setupTemplates = [];
let setupStep = 1;
let setupDraft = null;
let setupProjectTitle = "";
let setupActive = false;
let setupSaving = false;

const SETUP_STEPS = [
  { title: "故事种子", description: "先说清楚这是什么故事" },
  { title: "核心人物", description: "让主线从人物选择开始" },
  { title: "世界锚点", description: "只固定当前需要的规则" },
  { title: "关系与首章", description: "准备第一次真正写作" },
];

function setStatus(msg) { $("#status").textContent = msg; }

function setSaveState(label, tone = "") {
  const indicator = $("#save-state");
  indicator.textContent = label;
  indicator.className = `save-state${tone ? ` ${tone}` : ""}`;
}

function markChapterDirty() {
  if (!currentChapterId) return;
  chapterDirty = true;
  setSaveState("未保存", "dirty");
  if (autosaveTimer) clearTimeout(autosaveTimer);
  autosaveTimer = setTimeout(() => {
    saveChapter({ automatic: true }).catch((error) => {
      setStatus("自动保存失败: " + error.message);
    });
  }, 1400);
}

function escapeHTML(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[char]));
}

async function api(path, options) {
  try {
    return await host.request(path, options);
  } catch (error) {
    if (error?.code) throw error;
    throw new Error(`无法连接本地服务：${error.message}`);
  }
}

function post(path, body) {
  return api(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

// ---------- 故事骨架向导 ----------

function emptySetupDraft() {
  return {
    story_profile: { genre: "", tone: "", pov: "", premise: "" },
    characters: [],
    world_anchor: { time_place: "", rules: "", factions: "", taboos_costs: "" },
    relations: [],
    first_chapter: {
      title: "", pov: "", objective: "", conflict: "", forbidden: "", exit_state: "",
    },
  };
}

function normalizeSetupDraft(raw) {
  const base = emptySetupDraft();
  const source = raw && typeof raw === "object" ? raw : {};
  return {
    story_profile: { ...base.story_profile, ...(source.story_profile || {}) },
    characters: Array.isArray(source.characters) ? source.characters.map((item) => ({ ...item })) : [],
    world_anchor: { ...base.world_anchor, ...(source.world_anchor || {}) },
    relations: Array.isArray(source.relations) ? source.relations.map((item) => ({ ...item })) : [],
    first_chapter: { ...base.first_chapter, ...(source.first_chapter || {}) },
  };
}

function setupField({ id, label, value = "", placeholder = "", multiline = false, help = "" }) {
  const control = multiline
    ? `<textarea id="${id}" rows="3" placeholder="${escapeHTML(placeholder)}">${escapeHTML(value)}</textarea>`
    : `<input id="${id}" value="${escapeHTML(value)}" placeholder="${escapeHTML(placeholder)}">`;
  return `<label class="setup-field"><span>${escapeHTML(label)}</span>${control}${help ? `<small>${escapeHTML(help)}</small>` : ""}</label>`;
}

function setupStepHeader(number, title, description) {
  return `<div class="setup-step-header"><span class="setup-step-number">${String(number).padStart(2, "0")}</span><div><h2>${escapeHTML(title)}</h2><p>${escapeHTML(description)}</p></div></div>`;
}

function setSetupFeedback(message, tone = "") {
  const box = $("#setup-feedback");
  box.textContent = message;
  box.className = `setup-feedback${tone ? ` ${tone}` : ""}`;
}

function showWorkspaceSurface() {
  setupActive = false;
  $("#onboarding-view").classList.add("hidden");
  $("#layout").classList.remove("hidden");
  $("#footer-actions").classList.remove("hidden");
  $("#btn-open-setup")?.classList.remove("hidden");
}

function showOnboardingSurface() {
  setupActive = true;
  $("#onboarding-view").classList.remove("hidden");
  $("#layout").classList.add("hidden");
  $("#footer-actions").classList.add("hidden");
  $("#btn-open-setup")?.classList.add("hidden");
}

function renderSetupStepper() {
  $("#project-title").textContent = setupProjectTitle || "StoryOS Lite";
  const nav = $("#setup-stepper");
  nav.innerHTML = "";
  SETUP_STEPS.forEach((step, index) => {
    const number = index + 1;
    const button = document.createElement("button");
    button.type = "button";
    button.className = `setup-step${number === setupStep ? " active" : ""}${number < setupStep ? " complete" : ""}`;
    button.innerHTML = `<span class="setup-step-dot">${number < setupStep ? "✓" : number}</span><span><b>${escapeHTML(step.title)}</b><small>${escapeHTML(step.description)}</small></span>`;
    button.onclick = () => goSetupStep(number).catch((error) => setSetupFeedback(error.message, "error"));
    nav.appendChild(button);
    if (number < SETUP_STEPS.length) {
      const line = document.createElement("span");
      line.className = `setup-step-line${number < setupStep ? " complete" : ""}`;
      nav.appendChild(line);
    }
  });
  $("#setup-progress-label").textContent = `第 ${setupStep} 步 / ${SETUP_STEPS.length}`;
  const selected = setupTemplates.find((item) => item.id === setupDraft.template_id);
  $("#setup-template-label").textContent = selected ? `模板 · ${selected.name}` : "";
}

function renderSetupStep() {
  renderSetupStepper();
  const content = $("#setup-step-content");
  const profile = setupDraft.story_profile;
  if (setupStep === 1) {
    const cards = setupTemplates.map((template) => {
      const selected = template.id === setupDraft.template_id ? " selected" : "";
      const focus = (template.focus || []).map(escapeHTML).join(" · ");
      return `<button type="button" class="setup-template${selected}" data-template-id="${escapeHTML(template.id)}"><span class="setup-template-top"><b>${escapeHTML(template.name)}</b><i>${escapeHTML(template.label || "")}</i></span><span class="setup-template-description">${escapeHTML(template.description)}</span><span class="setup-template-focus">${focus}</span></button>`;
    }).join("");
    content.innerHTML = setupStepHeader(1, "先选一个起点", "模板只决定提问重点，不会替你写死故事。") +
      `<div class="setup-template-grid">${cards}</div>` +
      `<div class="setup-divider"></div><div class="setup-form-grid">` +
      setupField({ id: "setup-project-title", label: "项目名称", value: setupProjectTitle, placeholder: "例如：雨夜来客" }) +
      setupField({ id: "setup-premise", label: "一句话故事种子", value: profile.premise, placeholder: "谁在什么处境下，必须做什么？", multiline: true, help: "先写一个能推动人物行动的句子，后面可以继续改。" }) +
      setupField({ id: "setup-genre", label: "类型", value: profile.genre, placeholder: "例如：悬疑、都市、奇幻" }) +
      setupField({ id: "setup-tone", label: "基调", value: profile.tone, placeholder: "例如：克制、紧张、轻盈" }) +
      setupField({ id: "setup-pov", label: "默认视角", value: profile.pov, placeholder: "例如：林昭 / 第一人称" }) +
      `</div><p class="setup-tip">建议先完成项目名和故事种子，其他内容可以在写作过程中补齐。</p>`;
    content.querySelectorAll("[data-template-id]").forEach((button) => {
      button.onclick = () => {
        readSetupForm();
        setupDraft.template_id = button.dataset.templateId;
        renderSetupStep();
        setSetupFeedback("已选择模板，下一步建立核心人物。");
      };
    });
  } else if (setupStep === 2) {
    if (!setupDraft.characters.length) setupDraft.characters.push({ role: "主角" });
    const rows = setupDraft.characters.map((character, index) => `<article class="setup-character-item" data-character-index="${index}">
      <div class="setup-item-heading"><span class="setup-item-number">${String(index + 1).padStart(2, "0")}</span><strong>${index === 0 ? "主角 / 核心人物" : "关键人物"}</strong><button type="button" class="ghost setup-remove" data-remove-character="${index}">移除</button></div>
      <div class="setup-form-grid setup-form-grid--compact">
        <label class="setup-field"><span>姓名</span><input data-field="name" value="${escapeHTML(character.name || "")}" placeholder="例如：林昭"></label>
        <label class="setup-field"><span>角色定位</span><input data-field="role" value="${escapeHTML(character.role || "")}" placeholder="主角、对立者、引路人"></label>
        <label class="setup-field"><span>核心欲望</span><textarea data-field="want" rows="2" placeholder="他现在最想得到什么？">${escapeHTML(character.want || "")}</textarea></label>
        <label class="setup-field"><span>内在缺口</span><textarea data-field="need" rows="2" placeholder="他真正缺少或不愿面对什么？">${escapeHTML(character.need || "")}</textarea></label>
        <label class="setup-field"><span>信念 / 缺陷</span><textarea data-field="belief" rows="2" placeholder="什么原则会推动或限制他？">${escapeHTML(character.belief || "")}</textarea></label>
        <label class="setup-field"><span>公开人设</span><textarea data-field="public_profile" rows="2" placeholder="别人眼中的他">${escapeHTML(character.public_profile || "")}</textarea></label>
        <label class="setup-field"><span>隐藏秘密</span><textarea data-field="secret" rows="2" placeholder="可留空，写作中再决定">${escapeHTML(character.secret || "")}</textarea></label>
        <label class="setup-field"><span>声线标记</span><input data-field="voice" value="${escapeHTML(character.voice || "")}" placeholder="口头禅、节奏或动作"></label>
      </div>
    </article>`).join("");
    content.innerHTML = setupStepHeader(2, "先把人立住", "不用写完整人物小传，只记录会影响行动和对白的锚点。") +
      `<div id="setup-character-list">${rows}</div><button type="button" id="btn-add-character" class="ghost setup-add">＋ 添加关键人物</button><p class="setup-tip">至少保留一个人物即可继续。关系会在下一步和首章中变得具体。</p>`;
    content.querySelectorAll("[data-remove-character]").forEach((button) => {
      button.onclick = () => {
        const index = Number(button.dataset.removeCharacter);
        readSetupForm();
        setupDraft.characters.splice(index, 1);
        renderSetupStep();
      };
    });
    $("#btn-add-character").onclick = () => {
      readSetupForm();
      setupDraft.characters.push({ role: "关键人物" });
      renderSetupStep();
      const first = $("#setup-character-list article:last-child input");
      first?.focus();
    };
  } else if (setupStep === 3) {
    const world = setupDraft.world_anchor;
    content.innerHTML = setupStepHeader(3, "只固定必要的世界", "先写会影响当前故事的规则，百科全书可以以后再建。") +
      `<div class="setup-form-stack">` +
      setupField({ id: "setup-time-place", label: "时间与地点", value: world.time_place, placeholder: "故事从什么时代、什么地方开始？", multiline: true }) +
      setupField({ id: "setup-rules", label: "关键规则", value: world.rules, placeholder: "人物必须遵守什么？能力、技术或社会规则是什么？", multiline: true }) +
      setupField({ id: "setup-factions", label: "阵营 / 组织", value: world.factions, placeholder: "哪些人或组织拥有不同利益？", multiline: true }) +
      setupField({ id: "setup-taboos-costs", label: "禁忌与代价", value: world.taboos_costs, placeholder: "做出选择会付出什么代价？有什么不能碰的线？", multiline: true }) +
      `</div><p class="setup-tip">没有复杂世界观也没关系。一句话地点或一条限制，已经足够支撑第一章。</p>`;
  } else {
    if (!setupDraft.relations.length) setupDraft.relations.push({});
    const names = setupDraft.characters.map((character) => String(character.name || "").trim()).filter(Boolean);
    const options = (selected) => `<option value="">选择人物</option>${names.map((name) => `<option value="${escapeHTML(name)}"${name === selected ? " selected" : ""}>${escapeHTML(name)}</option>`).join("")}`;
    const relationRows = setupDraft.relations.map((relation, index) => `<div class="setup-relation-row" data-relation-index="${index}">
      <select data-field="from" aria-label="关系起点">${options(relation.from)}</select><span class="setup-arrow">→</span><select data-field="to" aria-label="关系终点">${options(relation.to)}</select>
      <input data-field="type" value="${escapeHTML(relation.type || "")}" placeholder="关系类型，例如：怀疑">
      <input data-field="tension" value="${escapeHTML(relation.tension || "")}" placeholder="当前张力">
      <button type="button" class="ghost setup-remove" data-remove-relation="${index}">移除</button>
    </div>`).join("");
    const chapter = setupDraft.first_chapter;
    content.innerHTML = setupStepHeader(4, "准备第一次写作", "关系给出张力，首章契约给出方向。") +
      `<section class="setup-subsection"><div class="setup-subsection-heading"><h3>人物关系</h3><span>只记录当前有效的关系</span></div><div id="setup-relation-list">${relationRows}</div><button type="button" id="btn-add-relation" class="ghost setup-add">＋ 添加关系</button></section>` +
      `<section class="setup-subsection"><div class="setup-subsection-heading"><h3>首章契约</h3><span>写作时仍可继续修改</span></div><div class="setup-form-grid setup-form-grid--compact">` +
      setupField({ id: "setup-chapter-title", label: "章节标题", value: chapter.title, placeholder: "例如：雨夜来客" }) +
      setupField({ id: "setup-chapter-pov", label: "本章 POV", value: chapter.pov || profile.pov, placeholder: "本章由谁感知" }) +
      setupField({ id: "setup-chapter-objective", label: "章节目标", value: chapter.objective, placeholder: "本章结束时，故事必须发生什么？", multiline: true }) +
      setupField({ id: "setup-chapter-conflict", label: "主要阻力", value: chapter.conflict, placeholder: "谁或什么在阻止他？", multiline: true }) +
      setupField({ id: "setup-chapter-forbidden", label: "禁止事项", value: chapter.forbidden, placeholder: "逗号分隔，例如：主角不能知道真相" , multiline: true }) +
      setupField({ id: "setup-chapter-exit", label: "结尾状态", value: chapter.exit_state, placeholder: "这一章结束后，局面发生什么变化？", multiline: true }) +
      `</div></section><p class="setup-tip">完成后会创建一份空白首章草稿，正文仍由你自己决定从哪里开始。</p>`;
    content.querySelectorAll("[data-remove-relation]").forEach((button) => {
      button.onclick = () => {
        const index = Number(button.dataset.removeRelation);
        readSetupForm();
        setupDraft.relations.splice(index, 1);
        renderSetupStep();
      };
    });
    $("#btn-add-relation").onclick = () => {
      readSetupForm();
      setupDraft.relations.push({});
      renderSetupStep();
    };
  }
  $("#btn-setup-back").disabled = setupStep === 1 || setupSaving;
  $("#btn-setup-next").disabled = setupSaving;
  $("#btn-setup-next").textContent = setupStep === SETUP_STEPS.length ? "完成设定并进入首章" : "保存并继续";
}

function readSetupForm() {
  if (!setupDraft) return;
  const value = (id) => ($(id)?.value || "").trim();
  if (setupStep === 1) {
    setupProjectTitle = value("#setup-project-title") || setupProjectTitle;
    setupDraft.story_profile = {
      ...setupDraft.story_profile,
      premise: value("#setup-premise"), genre: value("#setup-genre"),
      tone: value("#setup-tone"), pov: value("#setup-pov"),
    };
  } else if (setupStep === 2) {
    setupDraft.characters = [...document.querySelectorAll("#setup-character-list .setup-character-item")].map((item) => {
      const character = {};
      item.querySelectorAll("[data-field]").forEach((input) => { character[input.dataset.field] = input.value.trim(); });
      return character;
    }).filter((character) => Object.values(character).some(Boolean));
  } else if (setupStep === 3) {
    setupDraft.world_anchor = {
      time_place: value("#setup-time-place"), rules: value("#setup-rules"),
      factions: value("#setup-factions"), taboos_costs: value("#setup-taboos-costs"),
    };
  } else if (setupStep === 4) {
    setupDraft.relations = [...document.querySelectorAll("#setup-relation-list .setup-relation-row")].map((item) => {
      const relation = {};
      item.querySelectorAll("[data-field]").forEach((input) => { relation[input.dataset.field] = input.value.trim(); });
      return relation;
    }).filter((relation) => Object.values(relation).some(Boolean));
    setupDraft.first_chapter = {
      title: value("#setup-chapter-title"), pov: value("#setup-chapter-pov"),
      objective: value("#setup-chapter-objective"), conflict: value("#setup-chapter-conflict"),
      forbidden: value("#setup-chapter-forbidden"), exit_state: value("#setup-chapter-exit"),
    };
  }
}

async function persistSetup(status = "in_progress", step = setupStep) {
  if (setupSaving) return null;
  setupSaving = true;
  $("#btn-setup-next").disabled = true;
  $("#btn-setup-back").disabled = true;
  try {
    const result = await post("/api/setup", {
      project_title: setupProjectTitle,
      template_id: setupDraft.template_id || "light-novel",
      current_step: Math.min(4, Math.max(1, step)),
      status,
      draft: setupDraft,
    });
    setupDraft = normalizeSetupDraft(result.setup?.draft || setupDraft);
    if (result.setup?.template_id) setupDraft.template_id = result.setup.template_id;
    setSetupFeedback(status === "completed" ? "故事骨架已保存" : "已保存，可随时继续。");
    return result;
  } finally {
    setupSaving = false;
    renderSetupStep();
  }
}

async function goSetupStep(target) {
  if (target === setupStep || setupSaving) return;
  readSetupForm();
  await persistSetup("in_progress", setupStep);
  setupStep = Math.min(SETUP_STEPS.length, Math.max(1, target));
  setSetupFeedback("");
  renderSetupStep();
}

function validateSetup() {
  const errors = [];
  if (!setupProjectTitle.trim()) errors.push("项目名称");
  if (!setupDraft.story_profile.premise.trim()) errors.push("一句话故事种子");
  if (!setupDraft.characters.some((character) => String(character.name || "").trim())) errors.push("至少一个人物姓名");
  if (!setupDraft.first_chapter.title.trim()) errors.push("首章标题");
  if (!setupDraft.first_chapter.objective.trim()) errors.push("首章目标");
  return errors;
}

async function completeSetup() {
  readSetupForm();
  const missing = validateSetup();
  if (missing.length) {
    setSetupFeedback(`还需要填写：${missing.join("、")}`, "warning");
    return;
  }
  setSetupFeedback("正在保存故事骨架并准备首章…");
  const result = await persistSetup("completed", SETUP_STEPS.length);
  const chapter = setupDraft.first_chapter;
  try {
    const created = await post("/api/chapter/new", {
      title: chapter.title,
      pov: chapter.pov || setupDraft.story_profile.pov || setupDraft.characters[0].name,
      objective: chapter.objective,
      forbidden: chapter.forbidden,
    });
    showWorkspaceSurface();
    await refreshState();
    await openChapter(created.id);
    setStatus(`已创建 ${created.id}，开始写作吧`);
  } catch (error) {
    showWorkspaceSurface();
    await refreshState();
    setStatus(`故事骨架已保存，但首章创建失败：${error.message}`);
  }
  return result;
}

async function skipSetup() {
  if (!confirm("先进入编辑器？之后可以从顶栏“故事骨架”继续补齐。")) return;
  readSetupForm();
  await persistSetup("skipped", setupStep);
  showWorkspaceSurface();
  await refreshState();
  setStatus("已跳过故事骨架向导");
}

async function openSetup() {
  const state = await api("/api/state");
  if (!setupTemplates.length) {
    setupTemplates = (await api("/api/templates")).templates || [];
  }
  setupDraft = normalizeSetupDraft(state.setup?.draft);
  setupDraft.template_id = state.setup?.template_id || setupDraft.template_id || "light-novel";
  setupProjectTitle = state.project.title || "";
  setupStep = Math.min(4, Math.max(1, Number(state.setup?.current_step || 1)));
  showOnboardingSurface();
  renderSetupStep();
  setSetupFeedback("");
}

async function prepareOnboarding(state) {
  if (!setupTemplates.length) setupTemplates = (await api("/api/templates")).templates || [];
  setupDraft = normalizeSetupDraft(state.setup?.draft);
  setupDraft.template_id = state.setup?.template_id || setupDraft.template_id || "light-novel";
  setupProjectTitle = state.project.title || "";
  setupStep = Math.min(4, Math.max(1, Number(state.setup?.current_step || 1)));
  showOnboardingSurface();
  renderSetupStep();
  setSetupFeedback("");
}

async function handleSetupNext() {
  if (setupStep === SETUP_STEPS.length) {
    await completeSetup();
    return;
  }
  readSetupForm();
  await persistSetup("in_progress", setupStep);
  setupStep += 1;
  setSetupFeedback("");
  renderSetupStep();
}

async function handleSetupBack() {
  if (setupStep <= 1 || setupSaving) return;
  readSetupForm();
  await persistSetup("in_progress", setupStep);
  setupStep -= 1;
  setSetupFeedback("");
  renderSetupStep();
}

// ---------- 状态与章节 ----------

async function refreshState() {
  const state = await api("/api/state");
  $("#project-title").textContent = state.project.title || "StoryOS Lite";
  $("#demo-badge").classList.toggle("hidden", !state.demo_mode);
  entityNames = new Set(state.entities.map((entity) => entity.name));

  const list = $("#chapter-list");
  list.innerHTML = "";
  for (const ch of state.chapters) {
    const li = document.createElement("li");
    li.dataset.id = ch.id;
    if (ch.id === currentChapterId) li.classList.add("active");
    const cid = document.createElement("span");
    cid.className = "cid";
    cid.textContent = ch.id;
    const title = document.createTextNode(ch.title || "未命名");
    const chip = document.createElement("span");
    chip.className = `chip ${ch.status}`;
    chip.textContent = ch.status;
    li.append(cid, title, chip);
    li.onclick = () => openChapter(ch.id);
    list.appendChild(li);
  }

  const elist = $("#entity-list");
  elist.innerHTML = "";
  for (const e of state.entities) {
    const li = document.createElement("li");
    const dot = document.createElement("span");
    dot.className = "dot";
    dot.style.backgroundColor = TYPE_COLORS[e.type] || "#9a9ca8";
    const name = document.createTextNode(e.name);
    const type = document.createElement("span");
    type.className = "etype";
    type.textContent = ENTITY_TYPES[e.type] || e.type;
    li.append(dot, name, type);
    li.onclick = () => { $("#graph-focus").value = e.name; refreshGraph(); };
    elist.appendChild(li);
  }
  if (state.setup?.needs_onboarding) {
    await prepareOnboarding(state);
  } else {
    showWorkspaceSurface();
    if (!currentChapterId && state.chapters.length) {
      await openChapter(state.chapters[0].id);
    }
  }
}

async function openChapter(id) {
  if (currentChapterId && currentChapterId !== id && chapterDirty) {
    if (!confirm("当前章节有未保存内容，先保存后再切换？")) return;
    await saveChapter();
  }
  const ch = await api(`/api/chapter?id=${encodeURIComponent(id)}`);
  currentChapterId = ch.id;
  $("#f-title").value = ch.title;
  $("#f-pov").value = ch.pov;
  $("#f-status").value = ch.status;
  $("#c-objective").value = ch.objective || "";
  $("#c-forbidden").value = ch.forbidden || "";
  $("#editor").value = ch.body;
  $("#editor").disabled = false;
  $("#chapter-meta").classList.remove("hidden");
  $("#contract-bar").classList.remove("hidden");
  chapterDirty = false;
  if (autosaveTimer) clearTimeout(autosaveTimer);
  setSaveState("已保存");
  const no = parseInt(id.split("-")[1], 10);
  if (!Number.isNaN(no)) $("#graph-chapter").value = no;
  setStatus(`已打开 ${ch.id}`);
  updateWordCount();
  loadSummary().catch((error) => setStatus("摘要加载失败: " + error.message));
  document.querySelectorAll("#chapter-list li").forEach((li) =>
    li.classList.toggle("active", li.dataset.id === id));
  loadCards().catch(() => {});
  refreshGraph().catch(() => {});
}

function saveChapter({ automatic = false } = {}) {
  if (!currentChapterId || (automatic && !chapterDirty)) return Promise.resolve();
  if (savePromise) return savePromise;
  savePromise = (async () => {
    setSaveState("保存中");
    try {
      await post("/api/chapter/save", {
        id: currentChapterId,
        title: $("#f-title").value,
        pov: $("#f-pov").value,
        status: $("#f-status").value,
        objective: $("#c-objective").value,
        forbidden: $("#c-forbidden").value,
        body: $("#editor").value,
      });
      chapterDirty = false;
      if (autosaveTimer) clearTimeout(autosaveTimer);
      setSaveState("已保存");
      setStatus(`${automatic ? "已自动保存" : "已保存"} ${currentChapterId} · ${new Date().toLocaleTimeString()}`);
      await refreshState();
    } catch (error) {
      setSaveState("保存失败", "error");
      throw error;
    }
  })();
  savePromise = savePromise.finally(() => { savePromise = null; });
  return savePromise;
}

async function newChapter() {
  if (chapterDirty) await saveChapter();
  const title = prompt("章节标题", "未命名章节");
  if (title === null) return;
  const pov = prompt("POV 角色 (可留空)", "") || "";
  const ch = await post("/api/chapter/new", { title, pov });
  await refreshState();
  openChapter(ch.id);
}

// ---------- 章节摘要 ----------

function renderSummary(data) {
  const area = $("#summary-area");
  area.classList.remove("hidden");
  $("#chapter-summary").textContent = data.summary || "尚未生成摘要。";
  const meta = [];
  if (data.demo) meta.push("本地摘要");
  if (data.fallback) meta.push("模型失败后降级");
  if (data.created_at) meta.push(new Date(data.created_at * 1000).toLocaleTimeString());
  $("#summary-meta").textContent = meta.length ? ` · ${meta.join(" · ")}` : "";

  const eventBox = $("#summary-events");
  eventBox.textContent = "";
  if (data.key_events?.length) {
    const title = document.createElement("span");
    title.className = "summary-list-title";
    title.textContent = "关键事件";
    eventBox.appendChild(title);
    for (const event of data.key_events) {
      const item = document.createElement("span");
      item.className = "summary-tag";
      item.textContent = event;
      eventBox.appendChild(item);
    }
  }

  const threadBox = $("#summary-threads");
  threadBox.textContent = "";
  if (data.open_threads?.length) {
    const title = document.createElement("span");
    title.className = "summary-list-title";
    title.textContent = "未完线索";
    threadBox.appendChild(title);
    for (const thread of data.open_threads) {
      const item = document.createElement("span");
      item.className = "summary-tag thread";
      item.textContent = thread;
      threadBox.appendChild(item);
    }
  }
}

async function loadSummary() {
  if (!currentChapterId) {
    $("#summary-area").classList.add("hidden");
    return;
  }
  const data = await api(`/api/summary?id=${encodeURIComponent(currentChapterId)}`);
  renderSummary(data);
}

async function generateSummary() {
  if (!currentChapterId) return;
  const buttons = [$("#btn-summary"), $("#btn-summary-refresh")];
  buttons.forEach((button) => { button.disabled = true; button.textContent = "生成中"; });
  setStatus("正在生成章节摘要…");
  try {
    const result = await post("/api/summary", { chapter_id: currentChapterId });
    renderSummary(result);
    setStatus(result.fallback ? "模型不可用，已生成本地摘要" :
      (result.demo ? "已生成本地摘要" : "章节摘要已更新"));
  } finally {
    buttons.forEach((button, index) => {
      button.disabled = false;
      button.textContent = index === 0 ? "生成摘要" : "更新";
    });
  }
}

// ---------- 设置 ----------

function setSettingsFeedback(message, tone = "") {
  const feedback = $("#settings-feedback");
  feedback.textContent = message;
  feedback.className = `settings-feedback${tone ? ` ${tone}` : ""}`;
}

function renderSettings(data) {
  $("#settings-base-url").value = data.base_url || "";
  $("#settings-model").value = data.model || "";
  $("#settings-api-key").value = "";
  settingsClearKey = false;
  $("#settings-mode").textContent = data.has_api_key ? "模型已配置" : "演示模式";
  $("#settings-mode").className = `settings-state${data.has_api_key ? " ready" : ""}`;
  $("#settings-key-status").textContent = data.has_api_key
    ? `已保存 Key：${data.api_key_hint} · 留空可保持不变`
    : "当前未配置 Key。";
  setSettingsFeedback("");
}

async function openSettings() {
  const data = await api("/api/settings");
  renderSettings(data);
  $("#layout").classList.add("hidden");
  $("#onboarding-view").classList.add("hidden");
  $("#settings-view").classList.remove("hidden");
  $("#btn-settings").setAttribute("aria-expanded", "true");
  $("#settings-base-url").focus();
  checkHealth().catch((error) => renderHealthError(error));
}

function closeSettings() {
  $("#settings-view").classList.add("hidden");
  if (setupActive) showOnboardingSurface();
  else showWorkspaceSurface();
  $("#btn-settings").setAttribute("aria-expanded", "false");
  setStatus("已返回编辑器");
}

function settingsPayload() {
  return {
    base_url: $("#settings-base-url").value.trim(),
    model: $("#settings-model").value.trim(),
    api_key: $("#settings-api-key").value,
    clear_api_key: settingsClearKey,
  };
}

async function saveSettings(event) {
  event?.preventDefault();
  const button = $("#btn-save-settings");
  button.disabled = true;
  button.textContent = "保存中";
  setSettingsFeedback("正在保存…");
  try {
    const result = await post("/api/settings", settingsPayload());
    renderSettings(result);
    await refreshState();
    setSettingsFeedback(result.demo_mode ? "已保存，当前为演示模式。" : "已保存，模型配置立即生效。", "success");
    setStatus(result.demo_mode ? "设置已保存 · 演示模式" : "设置已保存 · 模型已启用");
  } catch (error) {
    setSettingsFeedback(error.message, "error");
  } finally {
    button.disabled = false;
    button.textContent = "保存设置";
  }
}

async function testSettings() {
  const button = $("#btn-test-settings");
  button.disabled = true;
  button.textContent = "测试中";
  setSettingsFeedback("正在请求模型…");
  try {
    const result = await post("/api/settings/test", settingsPayload());
    setSettingsFeedback(`${result.message} · ${result.model}`, "success");
  } catch (error) {
    setSettingsFeedback(`连接失败：${error.message}`, "error");
  } finally {
    button.disabled = false;
    button.textContent = "测试连接";
  }
}

function clearSavedKey() {
  if (!confirm("清除已保存的 API Key？保存设置后，模型将回到演示模式。")) return;
  settingsClearKey = true;
  $("#settings-api-key").value = "";
  $("#settings-key-status").textContent = "保存后将清除已保存 Key。";
  setSettingsFeedback("已标记为清除，点击“保存设置”后生效。", "warning");
}

function renderHealthError(error) {
  const list = $("#health-results");
  list.textContent = "";
  const item = document.createElement("li");
  item.className = "health-item error";
  item.textContent = `检查失败：${error.message}`;
  list.appendChild(item);
}

async function checkHealth() {
  const button = $("#btn-health");
  button.disabled = true;
  button.textContent = "检查中";
  const list = $("#health-results");
  list.textContent = "";
  const loading = document.createElement("li");
  loading.className = "dim";
  loading.textContent = "正在检查项目文件…";
  list.appendChild(loading);
  try {
    const result = await api("/api/health");
    list.textContent = "";
    const summary = document.createElement("li");
    summary.className = `health-item ${result.ok ? "success" : "error"}`;
    summary.textContent = result.ok
      ? `工作区正常 · ${result.chapter_count} 个章节`
      : "发现需要处理的问题";
    list.appendChild(summary);
    for (const check of result.checks) {
      const item = document.createElement("li");
      item.className = `health-check ${check.ok ? "ok" : "error"}`;
      item.textContent = `${check.ok ? "✓" : "!"} ${check.label}：${check.detail}`;
      list.appendChild(item);
    }
  } catch (error) {
    renderHealthError(error);
    throw error;
  } finally {
    button.disabled = false;
    button.textContent = "检查工作区";
  }
}

// ---------- 正典 ----------

const ENTITY_TYPES = { character: "人物", location: "地点", item: "道具", event: "事件", thread: "伏笔" };

async function newEntity() {
  const name = prompt("实体名称");
  if (!name) return;
  const type = prompt("类型: character/location/item/event/thread", "character") || "character";
  const definition = prompt("一句话定义 (可留空)", "") || "";
  await post("/api/canon/entity", { name, type, definition });
  setStatus(`已新增实体 ${name}`);
  refreshState();
  refreshGraph().catch(() => {});
}

async function newRelation() {
  const from = prompt("关系起点 (实体名)");
  if (!from) return;
  const to = prompt("关系终点 (实体名)");
  if (!to) return;
  const type = prompt("关系类型 (如 怀疑/同盟/效忠)", "相关") || "相关";
  const validFrom = parseInt(prompt("生效章节号", "1") || "1", 10);
  const validToRaw = prompt("失效章节号 (留空=持续有效)", "") || "";
  const sourceRef = prompt("来源引用 (如 ch-003#p4, 可留空)", "") || "";
  await post("/api/canon/relation", {
    from, to, type, valid_from: validFrom,
    valid_to: validToRaw ? parseInt(validToRaw, 10) : null,
    source_ref: sourceRef,
  });
  setStatus(`已新增关系 ${from} → ${to}`);
  refreshState();
  refreshGraph().catch(() => {});
}

// ---------- 图谱 (SVG, 稳定环形布局 + 规则洞察) ----------

const TYPE_COLORS = {
  character: "#8aa8ff", location: "#8ecf8a", item: "#e3b062",
  event: "#c2a4f5", thread: "#ef7f8d",
};

async function refreshGraph() {
  const chapter = Math.max(1, parseInt($("#graph-chapter").value || "1", 10));
  const focus = $("#graph-focus").value.trim();
  const hops = parseInt($("#graph-hops").value || "2", 10);
  const selectedTypes = new Set(
    [...document.querySelectorAll("#graph-types input:checked")].map((input) => input.value));
  const params = new URLSearchParams({ chapter: String(chapter), hops: String(hops) });
  if (focus) params.set("focus", focus);
  if (selectedTypes.size && selectedTypes.size < Object.keys(ENTITY_TYPES).length) {
    params.set("types", [...selectedTypes].join(","));
  }
  const button = $("#btn-graph");
  button.disabled = true;
  button.textContent = "加载中";
  try {
    const [g, threadData] = await Promise.all([
      api(`/api/graph?${params}`),
      api(`/api/threads?chapter=${chapter}`),
    ]);
    renderGraph(g);
    renderGraphSummary(g.stats);
    renderInsights(g.insights, g);
    renderThreadTracker(threadData.threads);
  } finally {
    button.disabled = false;
    button.textContent = "刷新";
  }
}

function renderGraph(g) {
  const svg = $("#graph");
  svg.innerHTML = "";
  $("#node-info").classList.add("hidden");
  const ns = "http://www.w3.org/2000/svg";
  const cx = 140, cy = 140, radius = 105;
  const pos = {};
  const orderedNodes = [...g.nodes].sort((a, b) =>
    (a.distance ?? 99) - (b.distance ?? 99) || a.name.localeCompare(b.name, "zh-CN"));
  orderedNodes.forEach((n) => {
    if (n.name === g.focus) {
      pos[n.name] = [cx, cy];
    } else {
      const others = orderedNodes.filter((x) => x.name !== g.focus);
      const k = others.indexOf(n);
      const angle = (2 * Math.PI * k) / Math.max(others.length, 1) - Math.PI / 2;
      pos[n.name] = [cx + radius * Math.cos(angle), cy + radius * Math.sin(angle)];
    }
  });
  for (const e of g.edges) {
    if (!pos[e.from] || !pos[e.to]) continue;
    const line = document.createElementNS(ns, "line");
    line.setAttribute("x1", pos[e.from][0]); line.setAttribute("y1", pos[e.from][1]);
    line.setAttribute("x2", pos[e.to][0]); line.setAttribute("y2", pos[e.to][1]);
    line.setAttribute("class", `edge edge-${e.evidence_status || (e.source_ref ? "supported" : "unreferenced")}`);
    line.setAttribute("stroke-width", 1.3 + Math.min(2.5, Math.max(0, e.evidence_count - 1) * 0.7));
    svg.appendChild(line);
    const label = document.createElementNS(ns, "text");
    label.setAttribute("x", (pos[e.from][0] + pos[e.to][0]) / 2);
    label.setAttribute("y", (pos[e.from][1] + pos[e.to][1]) / 2 - 3);
    label.setAttribute("class", "edge-label");
    label.textContent = e.type;
    svg.appendChild(label);
  }
  for (const n of orderedNodes) {
    const [x, y] = pos[n.name];
    const nodeRadius = Math.min(15, 9 + Math.min(4, n.degree || 0));
    if (n.is_mentioned) {
      const ring = document.createElementNS(ns, "circle");
      ring.setAttribute("cx", x); ring.setAttribute("cy", y);
      ring.setAttribute("r", nodeRadius + 4);
      ring.setAttribute("class", "node-ring");
      svg.appendChild(ring);
    }
    const circle = document.createElementNS(ns, "circle");
    circle.setAttribute("cx", x); circle.setAttribute("cy", y);
    circle.setAttribute("r", n.name === g.focus ? nodeRadius + 2 : nodeRadius);
    circle.setAttribute("fill", TYPE_COLORS[n.type] || "#8a8b95");
    circle.setAttribute("class", "node");
    circle.setAttribute("tabindex", "0");
    circle.setAttribute("role", "button");
    circle.setAttribute("aria-label", `${n.name}，${ENTITY_TYPES[n.type] || n.type}，关系 ${n.degree} 条`);
    circle.onclick = () => showNodeInfo(n, g);
    circle.onkeydown = (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        showNodeInfo(n, g);
      }
    };
    svg.appendChild(circle);
    const label = document.createElementNS(ns, "text");
    label.setAttribute("x", x); label.setAttribute("y", y + 24);
    label.setAttribute("class", "node-label");
    label.textContent = n.name;
    svg.appendChild(label);
  }
  if (!g.nodes.length) {
    const t = document.createElementNS(ns, "text");
    t.setAttribute("x", cx); t.setAttribute("y", cy);
    t.setAttribute("class", "node-label");
    t.textContent = "暂无节点";
    svg.appendChild(t);
  }
  svg.setAttribute("aria-label", g.nodes.length
    ? `第 ${g.chapter_no} 章关系图，${g.stats.node_count} 个实体，${g.stats.edge_count} 条关系`
    : "当前章节暂无可显示的关系节点");
}

function showNodeInfo(node, g) {
  const box = $("#node-info");
  const refs = [...new Set(g.edges
    .filter((e) => e.from === node.name || e.to === node.name)
    .map((e) => `${e.type}（${(e.source_refs || (e.source_ref ? [e.source_ref] : [])).join("、") || "无来源"}）`))];
  box.textContent = "";
  const heading = document.createElement("div");
  heading.className = "node-heading";
  heading.textContent = `${node.name} · ${ENTITY_TYPES[node.type] || node.type}`;
  box.appendChild(heading);
  if (node.definition) {
    const definition = document.createElement("div");
    definition.className = "node-definition";
    definition.textContent = node.definition;
    box.appendChild(definition);
  }
  const metrics = document.createElement("div");
  metrics.className = "node-metrics";
  metrics.textContent = `本章出现 ${node.mention_count} 次 · 关系 ${node.degree} 条 · ` +
    `最近出现 ${node.last_seen ? `第 ${node.last_seen} 章` : "未出现"}`;
  box.appendChild(metrics);
  if (node.aliases?.length) {
    const aliases = document.createElement("div");
    aliases.className = "node-source";
    aliases.textContent = `别名：${node.aliases.join("、")}`;
    box.appendChild(aliases);
  }
  if (refs.length) {
    const source = document.createElement("div");
    source.className = "node-source";
    source.textContent = `关系来源：${refs.join("；")}`;
    box.appendChild(source);
  }
  const focusButton = document.createElement("button");
  focusButton.className = "ghost node-focus-button";
  focusButton.textContent = "设为焦点";
  focusButton.onclick = () => {
    $("#graph-focus").value = node.name;
    refreshGraph().catch((error) => setStatus("图谱失败: " + error.message));
  };
  box.appendChild(focusButton);
  box.classList.remove("hidden");
}

function renderGraphSummary(stats) {
  const summary = $("#graph-summary");
  summary.textContent = "";
  const values = [
    ["实体", stats?.node_count ?? 0],
    ["关系", stats?.edge_count ?? 0],
    ["本章触达", stats?.mentioned_count ?? 0],
    ["待补来源", stats?.unreferenced_edge_count ?? 0],
    ["有来源", stats?.supported_edge_count ?? 0],
    ["多来源", stats?.strong_edge_count ?? 0],
  ];
  for (const [label, value] of values) {
    const item = document.createElement("span");
    item.className = "summary-item";
    item.textContent = `${label} ${value}`;
    summary.appendChild(item);
  }
}

async function askGraph() {
  const input = $("#graph-question-input");
  const question = input.value.trim();
  if (!question) {
    $("#graph-answer").textContent = "先输入一个关于实体或关系的问题。";
    input.focus();
    return;
  }
  const button = $("#btn-graph-question");
  button.disabled = true;
  button.textContent = "查询中";
  $("#graph-answer").textContent = "正在查找当前章节的正典关系…";
  try {
    const result = await post("/api/graph/ask", {
      chapter_no: Math.max(1, parseInt($("#graph-chapter").value || "1", 10)),
      question,
    });
    $("#graph-answer").textContent = result.answer;
    setStatus(result.ok ? "图谱回答已生成" : "图谱未找到可用实体");
  } finally {
    button.disabled = false;
    button.textContent = "询问";
  }
}

function renderInsights(insights, graph) {
  const list = $("#graph-insights");
  list.textContent = "";
  if (!insights?.length) {
    const empty = document.createElement("li");
    empty.className = "dim insight-empty";
    empty.textContent = "当前关系没有明显变化。继续写作后再刷新图谱。";
    list.appendChild(empty);
    return;
  }
  for (const insight of insights.slice(0, 5)) {
    const item = document.createElement("li");
    item.className = `insight sev-${insight.severity}`;
    const head = document.createElement("div");
    head.className = "insight-head";
    const badge = document.createElement("span");
    badge.className = "insight-badge";
    badge.textContent = insight.severity === "warning" ? "核对" : "变化";
    const title = document.createElement("b");
    title.textContent = insight.title;
    head.append(badge, title);
    const message = document.createElement("div");
    message.className = "insight-message";
    message.textContent = insight.message;
    item.append(head, message);
    const ref = (insight.refs || []).find((id) => graph.nodes.some((node) => node.id === id));
    if (ref) {
      const node = graph.nodes.find((candidate) => candidate.id === ref);
      const action = document.createElement("button");
      action.className = "insight-action";
      action.textContent = `聚焦 ${node.name}`;
      action.onclick = () => {
        $("#graph-focus").value = node.name;
        refreshGraph().catch((error) => setStatus("图谱失败: " + error.message));
      };
      item.appendChild(action);
    } else if (insight.action === "clear_focus") {
      const action = document.createElement("button");
      action.className = "insight-action";
      action.textContent = "清除焦点";
      action.onclick = () => {
        $("#graph-focus").value = "";
        refreshGraph().catch((error) => setStatus("图谱失败: " + error.message));
      };
      item.appendChild(action);
    }
    list.appendChild(item);
  }
}

function renderThreadTracker(threads) {
  const list = $("#thread-tracker");
  list.textContent = "";
  if (!threads.length) {
    const empty = document.createElement("li");
    empty.className = "dim tracker-empty";
    empty.textContent = "尚未登记伏笔实体。";
    list.appendChild(empty);
    return;
  }
  for (const thread of threads.slice(0, 8)) {
    const item = document.createElement("li");
    item.className = `thread-item${thread.is_mentioned ? " touched" : ""}`;
    item.tabIndex = 0;
    item.role = "button";
    item.setAttribute("aria-label", `${thread.name}，${thread.is_mentioned ? "本章触达" : "伏笔追踪"}`);
    const name = document.createElement("span");
    name.className = "thread-name";
    name.textContent = thread.name;
    const meta = document.createElement("span");
    meta.className = "thread-meta";
    meta.textContent = thread.is_mentioned
      ? "本章触达"
      : thread.last_seen ? `最近第 ${thread.last_seen} 章` : "尚未触达";
    item.append(name, meta);
    item.onclick = () => {
      $("#graph-focus").value = thread.name;
      refreshGraph().catch((error) => setStatus("图谱失败: " + error.message));
    };
    item.onkeydown = (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        item.click();
      }
    };
    list.appendChild(item);
  }
}

function proposalRow(kind, proposal, chapterNo) {
  const row = document.createElement("article");
  row.className = "proposal";
  const title = document.createElement("div");
  title.className = "proposal-title";
  title.textContent = kind === "fact"
    ? `${proposal.subject} · ${proposal.predicate} = ${proposal.object}`
    : kind === "relation"
      ? `${proposal.from} → ${proposal.to} · ${proposal.type}`
      : `${proposal.name} · ${proposal.type}`;
  const source = document.createElement("div");
  source.className = "proposal-source";
  source.textContent = `证据：${proposal.source_span}`;
  row.append(title, source);
  if (proposal.rationale) {
    const rationale = document.createElement("div");
    rationale.className = "proposal-rationale";
    rationale.textContent = proposal.rationale;
    row.appendChild(rationale);
  }
  if (proposal.confidence !== null && proposal.confidence !== undefined) {
    const confidence = document.createElement("span");
    confidence.className = "proposal-confidence";
    confidence.textContent = `置信度 ${Math.round(proposal.confidence * 100)}%`;
    row.appendChild(confidence);
  }
  const action = document.createElement("button");
  action.className = "ghost proposal-action";
  if (kind === "thread") {
    action.textContent = "请手动登记";
    action.disabled = true;
  } else if (kind === "relation" && (!entityNames.has(proposal.from) || !entityNames.has(proposal.to))) {
    action.textContent = "先登记实体";
    action.disabled = true;
  } else {
    action.textContent = "加入正典";
    action.onclick = async () => {
      action.disabled = true;
      try {
        if (kind === "relation") {
          await post("/api/canon/relation", {
            from: proposal.from, to: proposal.to, type: proposal.type,
            valid_from: chapterNo, source_ref: currentChapterId,
          });
        } else {
          await post("/api/canon/fact", {
            subject: proposal.subject, predicate: proposal.predicate,
            object: proposal.object, valid_from: chapterNo,
            source_ref: currentChapterId, status: "proposed",
          });
        }
        action.textContent = "已加入";
        setStatus(kind === "relation"
          ? "已加入关系正典"
          : "已加入事实候选，请提交章节后生效");
        refreshGraph().catch(() => {});
      } catch (error) {
        action.disabled = false;
        setStatus("加入失败: " + error.message);
      }
    };
  }
  row.appendChild(action);
  return row;
}

function renderProposals(result) {
  const box = $("#graph-proposals");
  box.textContent = "";
  box.classList.remove("hidden");
  if (result.demo) {
    const note = document.createElement("div");
    note.className = "proposal-note";
    note.textContent = "演示模式，未配置模型，当前没有候选提取结果。";
    box.appendChild(note);
    return;
  }
  if (!result.ok) {
    const error = document.createElement("div");
    error.className = "proposal-error";
    error.textContent = `候选提取失败，图谱仍可用：${result.error || "未知错误"}`;
    box.appendChild(error);
    return;
  }
  const chapterNo = parseInt($("#graph-chapter").value || "1", 10);
  const proposals = result.proposals || {};
  for (const [kind, label] of [["facts", "事实"], ["relations", "关系"], ["threads", "伏笔"]]) {
    for (const proposal of proposals[kind] || []) {
      const heading = document.createElement("div");
      heading.className = "proposal-kind";
      heading.textContent = label;
      const row = proposalRow(kind.slice(0, -1), proposal, chapterNo);
      box.append(heading, row);
    }
  }
  if (!box.children.length) {
    const empty = document.createElement("div");
    empty.className = "proposal-note";
    empty.textContent = "本章暂未提取到可确认候选。";
    box.appendChild(empty);
  }
}

async function extractGraphCandidates() {
  if (!currentChapterId) {
    setStatus("请先打开一个章节");
    return;
  }
  const button = $("#btn-extract");
  button.disabled = true;
  button.textContent = "提取中";
  const box = $("#graph-proposals");
  box.classList.remove("hidden");
  box.textContent = "正在读取本章正文和正典上下文…";
  try {
    const result = await post("/api/graph/extract", { chapter_id: currentChapterId });
    renderProposals(result);
    setStatus(result.demo ? "演示模式未生成模型候选" :
      (result.ok ? "候选提取完成，请逐条确认" : "候选提取失败，图谱仍可用"));
  } finally {
    button.disabled = false;
    button.textContent = "提取候选";
  }
}

// ---------- 检索 ----------

async function doSearch() {
  const q = $("#search-input").value.trim();
  if (!q) return;
  const data = await api(`/api/search?q=${encodeURIComponent(q)}`);
  const ul = $("#search-results");
  ul.innerHTML = "";
  for (const h of data.hits) {
    const li = document.createElement("li");
    const source = document.createElement("div");
    source.className = "hit-source";
    source.textContent = `${h.source} · ${h.score}`;
    const snippet = document.createElement("div");
    snippet.className = "hit-snippet";
    snippet.textContent = h.snippet;
    li.append(source, snippet);
    ul.appendChild(li);
  }
  if (!data.hits.length) {
    const empty = document.createElement("li");
    empty.className = "dim";
    empty.textContent = "无结果";
    ul.appendChild(empty);
  }
  setStatus(`检索 "${q}": ${data.hits.length} 条`);
}

// ---------- 事件绑定 ----------

$("#btn-save").onclick = () => saveChapter().catch((e) => setStatus("保存失败: " + e.message));
$("#btn-summary").onclick = () => generateSummary().catch((e) => setStatus("摘要失败: " + e.message));
$("#btn-summary-refresh").onclick = () => generateSummary().catch((e) => setStatus("摘要失败: " + e.message));
$("#btn-settings").onclick = () => openSettings().catch((e) => setStatus("设置加载失败: " + e.message));
$("#btn-open-setup").onclick = () => openSetup().catch((e) => setStatus("故事骨架加载失败: " + e.message));
$("#btn-setup-next").onclick = () => handleSetupNext().catch((e) => setSetupFeedback(e.message, "error"));
$("#btn-setup-back").onclick = () => handleSetupBack().catch((e) => setSetupFeedback(e.message, "error"));
$("#btn-setup-skip").onclick = () => skipSetup().catch((e) => setSetupFeedback(e.message, "error"));
$("#btn-close-settings").onclick = closeSettings;
$("#settings-form").addEventListener("submit", (event) => saveSettings(event));
$("#btn-test-settings").onclick = () => testSettings().catch((e) => setSettingsFeedback(e.message, "error"));
$("#btn-clear-key").onclick = clearSavedKey;
$("#btn-health").onclick = () => checkHealth().catch(() => {});
$("#settings-api-key").addEventListener("input", () => {
  if (!$("#settings-api-key").value) return;
  settingsClearKey = false;
  $("#settings-key-status").textContent = "将使用新 Key 覆盖当前 Key。";
});
$("#btn-new-chapter").onclick = () => newChapter().catch((e) => setStatus("新建失败: " + e.message));
$("#btn-new-entity").onclick = () => newEntity().catch((e) => setStatus("失败: " + e.message));
$("#btn-new-relation").onclick = () => newRelation().catch((e) => setStatus("失败: " + e.message));
$("#btn-graph").onclick = () => refreshGraph().catch((e) => setStatus("图谱失败: " + e.message));
$("#btn-graph-question").onclick = () => askGraph().catch((e) => setStatus("图谱问答失败: " + e.message));
$("#graph-question-input").addEventListener("keydown", (event) => {
  if (event.key === "Enter") askGraph().catch((e) => setStatus("图谱问答失败: " + e.message));
});
$("#btn-extract").onclick = () => extractGraphCandidates().catch((e) => setStatus("提取失败: " + e.message));
$("#btn-search").onclick = () => doSearch().catch((e) => setStatus("检索失败: " + e.message));
$("#search-input").addEventListener("keydown", (e) => { if (e.key === "Enter") doSearch(); });
$("#editor").addEventListener("input", markChapterDirty);
$("#f-title").addEventListener("input", markChapterDirty);
$("#f-pov").addEventListener("input", markChapterDirty);
$("#f-status").addEventListener("change", markChapterDirty);
$("#graph-hops").onchange = () => refreshGraph().catch((e) => setStatus("图谱失败: " + e.message));
document.querySelectorAll("#graph-types input").forEach((input) => {
  input.onchange = () => refreshGraph().catch((e) => setStatus("图谱失败: " + e.message));
});
document.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key === "s") {
    e.preventDefault();
    saveChapter().catch((err) => setStatus("保存失败: " + err.message));
  }
});
window.addEventListener("beforeunload", (event) => {
  if (!chapterDirty) return;
  event.preventDefault();
  event.returnValue = "";
});

// ---------- 字数统计 ----------

function updateWordCount() {
  const n = ($("#editor").value || "").replace(/\s/g, "").length;
  $("#wordcount").textContent = currentChapterId ? `字数 ${n}` : "";
}
$("#editor").addEventListener("input", updateWordCount);

// ---------- 候选卡 (Slice 3) ----------

const ACTION_LABELS = {
  accepted: "采用", partially_applied: "局部采用",
  branched: "保留分支", rejected: "拒绝",
};

async function generateCards() {
  if (!currentChapterId) return;
  setStatus("正在抽卡…");
  const forbidden = $("#c-forbidden").value.split(/[,，]/).map((s) => s.trim()).filter(Boolean);
  const result = await post("/api/cards", {
    chapter_id: currentChapterId,
    pov: $("#f-pov").value,
    objective: $("#c-objective").value,
    forbidden, count: 3,
  });
  if (result.status === "provider_unavailable") {
    renderCards([]);
    setStatus("Model provider is not configured; candidate cards were not generated.");
    return;
  }
  setStatus(result.demo ? "Generated 3 demo cards" : "Candidate cards generated");
  renderCards(result.cards);
}

function renderCards(cards) {
  const area = $("#cards-area");
  area.innerHTML = "";
  for (const c of cards) {
    const div = document.createElement("div");
    div.className = "card" + (c.unverified ? " unverified" : "");
    div.innerHTML =
      `<div class="card-head"><b>${escapeHTML(c.title)}</b>` +
      `<span class="card-axis">${escapeHTML(c.variation_axis)}${c.demo ? " · 演示" : ""}${c.unverified ? " · 未通过校验" : ""}</span></div>` +
      `<div class="card-plot">${escapeHTML(c.plot)}</div>` +
      (c.consequences.length ? `<div class="card-meta"><b>后果</b> ${escapeHTML(c.consequences.join("、"))}</div>` : "") +
      (c.risks.length ? `<div class="card-meta"><b>风险</b> ${escapeHTML(c.risks.join("、"))}</div>` : "") +
      `<div class="card-actions"></div><div class="card-status">状态: ${escapeHTML(c.status)}</div>`;
    const actions = div.querySelector(".card-actions");
    if (c.status === "candidate") {
      for (const [action, label] of Object.entries(ACTION_LABELS)) {
        const btn = document.createElement("button");
        btn.textContent = label;
        btn.onclick = async () => {
          const chapter = await api(`/api/chapter?id=${encodeURIComponent(currentChapterId)}`);
          await post("/api/cards/action", {
            card_id: c.id,
            action,
            chapter_revision_id: chapter.current_revision_id || chapter.revision,
            body: c.body || c.plot || "",
          });
          div.querySelector(".card-status").textContent = `状态: ${action}`;
          actions.remove();
          setStatus(`卡片 ${c.id} → ${action} (正典未改动)`);
        };
        actions.appendChild(btn);
      }
      const draftBtn = document.createElement("button");
      draftBtn.textContent = "生成草稿";
      draftBtn.onclick = async () => {
        const out = await post("/api/draft", { card_id: c.id });
        $("#editor").value += ($("#editor").value ? "\n\n" : "") + out.draft;
        if (out.status === "provider_unavailable") {
          setStatus("Model provider is not configured; draft generation is unavailable.");
          return;
        }
        setStatus(out.demo ? "Inserted demo draft" : "Draft inserted; review before saving");
      };
      actions.appendChild(draftBtn);
    }
    area.appendChild(div);
  }
}

async function loadCards() {
  if (!currentChapterId) { $("#cards-area").innerHTML = ""; return; }
  const data = await api(`/api/cards?chapter=${encodeURIComponent(currentChapterId)}`);
  renderCards(data.cards);
}

// ---------- 审查 (Slice 4) ----------

const DISMISS_LABELS = { once: "本次忽略", chapter: "本章忽略", intent: "作者有意", whitelist: "加入白名单" };

async function runAudit() {
  if (!currentChapterId) return;
  setStatus("Running version-bound review...");
  const chapter = await api(`/api/chapter?id=${encodeURIComponent(currentChapterId)}`);
  const report = await post("/api/audit", {
    chapter_id: currentChapterId,
    chapter_revision_id: chapter.current_revision_id || chapter.revision,
    selected_proposal_ids: [],
    report: { findings: [], mode: "manual_record" },
  });
  renderFindings(report);
  if (report.pending) {
    setStatus("Review record saved; rule checks are not enabled yet.");
    return;
  }
  setStatus(`Review complete: ${report.findings.length} findings` +
    (report.suppressed ? `, ${report.suppressed} waived` : "") +
    (report.demo ? " (demo mode)" : ""));
}
function renderFindings(report) {
  const ul = $("#findings");
  ul.innerHTML = "";
  for (const f of report.findings) {
    const li = document.createElement("li");
    li.className = `finding sev-${f.severity}`;
    li.innerHTML =
      `<div class="f-head"><span class="sev">${escapeHTML(f.severity)}</span>${escapeHTML(f.message)}</div>` +
      (f.source_span ? `<div class="f-span">${escapeHTML(f.source_span)}</div>` : "") +
      (f.suggestion ? `<div class="f-sug">建议: ${escapeHTML(f.suggestion)}</div>` : "") +
      `<div class="f-actions"></div>`;
    const actions = li.querySelector(".f-actions");
    for (const [scope, label] of Object.entries(DISMISS_LABELS)) {
      const btn = document.createElement("button");
      btn.textContent = label;
      btn.onclick = async () => {
        await post("/api/audit/dismiss", {
          rule_key: f.rule_key, scope, chapter_id: currentChapterId,
        });
        li.remove();
        setStatus(`已豁免: ${label}`);
      };
      actions.appendChild(btn);
    }
    ul.appendChild(li);
  }
  if (!report.findings.length) {
    const empty = document.createElement("li");
    empty.className = "dim";
    empty.textContent = "未发现问题";
    ul.appendChild(empty);
  }
}

// ---------- 提交 / 回滚 / 导出 (Slice 5) ----------

async function commitCanon() {
  if (!currentChapterId) return;
  await saveChapter();
  const chapter = await api(`/api/chapter?id=${encodeURIComponent(currentChapterId)}`);
  const state = await api("/api/state");
  const revisionId = chapter.current_revision_id || chapter.revision;
  const audit = await post("/api/audit", {
    chapter_id: currentChapterId,
    chapter_revision_id: revisionId,
    selected_proposal_ids: [],
    report: { findings: [], mode: "manual_record" },
  });
  const m = await post("/api/commit", {
    chapter_id: currentChapterId,
    chapter_revision_id: revisionId,
    audit_id: audit.id,
    selected_proposal_ids: [],
    expected_workspace_revision: state.project.workspace_revision,
    idempotency_key: `lite-commit-${currentChapterId}-${revisionId}`,
  });
  setStatus(`Committed ${m.id}: ${m.files ?? Object.keys(m.file_hashes || {}).length} files; ` +
    `${m.promoted_facts || 0} facts promoted`);
}
async function rollbackCanon() {
  const data = await api("/api/snapshots");
  if (!data.snapshots.length) { setStatus("No snapshots yet"); return; }
  const menu = data.snapshots.map((s) => `${s.id} (chapter ${s.chapter_id || "-"})`).join("\n");
  const pick = prompt(`Enter a snapshot id to restore:\n${menu}`, data.snapshots.at(-1).id);
  if (!pick) return;
  const state = await api("/api/state");
  const snapshotId = pick.trim();
  const out = await post("/api/rollback", {
    snapshot_id: snapshotId,
    expected_workspace_revision: state.project.workspace_revision,
    idempotency_key: `lite-restore-${snapshotId}-${state.project.workspace_revision}`,
  });
  setStatus(`Restored ${out.rolled_back_to}; ${out.snapshots_kept} snapshot retained`);
  currentChapterId = null;
  await refreshState();
}
async function exportProject() {
  const out = await post("/api/export", {});
  setStatus(`已导出 ${out.files} 个文件 → ${out.path}`);
}

$("#btn-cards").onclick = () => generateCards().catch((e) => setStatus("抽卡失败: " + e.message));
$("#btn-audit").onclick = () => runAudit().catch((e) => setStatus("审查失败: " + e.message));
$("#btn-commit").onclick = () => commitCanon().catch((e) => setStatus("提交失败: " + e.message));
$("#btn-rollback").onclick = () => rollbackCanon().catch((e) => setStatus("回滚失败: " + e.message));
$("#btn-export").onclick = () => exportProject().catch((e) => setStatus("导出失败: " + e.message));

async function desktopBoot() {
  if (!TAURI) return true;
  const current = await desktopInvoke("engine_status");
  if (current.running) return true;
  const started = await desktopInvoke("choose_and_start_engine");
  if (!started) {
    setStatus("未选择项目");
    return false;
  }
  return true;
}

desktopBoot().then((ready) => {
  if (!ready) return null;
  return refreshState();
}).then(() => {
  if (!setupActive && currentChapterId) return refreshGraph();
  return null;
}).catch((e) => setStatus("加载失败: " + e.message));
