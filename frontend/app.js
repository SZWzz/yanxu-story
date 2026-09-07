import {
  NARRATIVE_STEPS,
  canStartNarrativeTask,
  createNarrativeState,
  deriveNarrativeStep,
  draftPreviewBody,
  invalidateNarrativeDownstream,
  isNarrativeJobTerminal,
  narrativeStatusLabel,
} from "./narrative-director.js";
import {
  createInspectorSectionState,
  createWorkspaceUiState,
  activateDocumentRef,
  closeDocumentRef,
  createDocumentRef,
  normalizeWorkspaceUiState,
  setInspectorSectionExpanded,
  setWorkspaceFocusMode,
  toggleWorkspaceSurface,
  upsertDocumentRef,
} from "./workspace-ui.js";
import { createEditorSession } from "./editor-session.js";
import {
  createEditorDocumentStore,
  createTextEditorAdapter,
} from "./editor-document.js";
import { analyzeSemanticDocument } from "./story-language-service.js";
import { bindDirectorWorkspace, closeDirectorWorkspace, openDirectorWorkspace } from "./director-workspace.js";
import { EntityPicker } from "./entity-picker.js";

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
      { id: "ch-001", title: "第一章 雨停之前", pov: "沈遥", pov_entity_id: "e-shen", status: "draft", objective: "找到信的寄件人", forbidden: "沈遥不能立刻相信顾宁", body: "雨在凌晨四点停下。\n\n沈遥站在没有亮灯的码头，听见雾里传来一个十年前的名字。", revision: "demo-rev-001" },
      { id: "ch-002", title: "第二章 回声", pov: "沈遥", pov_entity_id: "e-shen", status: "draft", objective: "确认旧档案仍然存在", forbidden: "不解释全部真相", body: "她把那句话写在手心，直到潮气把墨水化开。", revision: "demo-rev-002" },
    ];
    this.entities = [
      { id: "e-shen", name: "沈遥", type: "character", definition: "从北城回到雾港的档案修复师" },
      { id: "e-gu", name: "顾宁", type: "character", definition: "掌管旧码头的船务人" },
      { id: "e-port", name: "旧码头", type: "location", definition: "潮汐会带走秘密的地方" },
      { id: "e-letter", name: "迟到的信", type: "item", definition: "落款来自十年前" },
      { id: "e-thread", name: "十年前的失踪案", type: "thread", definition: "仍未闭合的伏笔" },
    ];
    this.relations = [
      { id: "r-1", from: "沈遥", from_entity_id: "e-shen", to: "顾宁", to_entity_id: "e-gu", type: "怀疑", source_ref: "ch-001#p1", evidence_count: 1 },
      { id: "r-2", from: "沈遥", from_entity_id: "e-shen", to: "旧码头", to_entity_id: "e-port", type: "返回", source_ref: "ch-001#p1", evidence_count: 2 },
      { id: "r-3", from: "迟到的信", from_entity_id: "e-letter", to: "十年前的失踪案", to_entity_id: "e-thread", type: "指向", source_ref: "ch-001#p2", evidence_count: 1 },
    ];
    this.threads = [{ id: "thread-1", name: "十年前的失踪案", status: "open", is_mentioned: true, last_seen: 1, payload: { title: "十年前的失踪案", state: "open", progress: "已出现信件线索" } }];
    this.cards = [];
    this.narrativeCardSets = [];
    this.narrativeSessions = [];
    this.narrativeJobs = new Map();
    this.narrativeJobSequence = 0;
    this.snapshots = [];
    this.storyAnalyses = [];
    this.settings = { base_url: "", model: "", has_api_key: false, api_key_hint: "", storage_scope: "project", secret_storage: "process-memory", model_status: "unconfigured" };
    this.ragSettings = {
      enabled: true, mode: "auto", profile: "local-lite", model: "Qwen3-Embedding-0.6B",
      dimensions: 1024, base_url: "", model_path: "", reranker_model: "",
      has_api_key: false, api_key_hint: "", rag_status: "local_first_unverified", storage_scope: "project", secret_storage: "process-memory",
    };
    this.ragIndex = { active: null, indexes: [] };
  }
  chapter(id) { return this.chapters.find((item) => item.id === id); }
  chapterView(chapter) { return { ...chapter, current_revision_id: chapter.revision }; }
  _setupDraftWithStableReferences(rawDraft) {
    const draft = {
      ...(rawDraft || {}),
      characters: Array.isArray(rawDraft?.characters) ? rawDraft.characters.map((item) => ({ ...item })) : [],
      relations: Array.isArray(rawDraft?.relations) ? rawDraft.relations.map((item) => ({ ...item })) : [],
      first_chapter: { ...(rawDraft?.first_chapter || {}) },
    };
    const byName = new Map();
    draft.characters = draft.characters.map((character, index) => {
      const name = String(character.name || "").trim();
      if (!name) return character;
      let entity = this.entities.find((item) => item.id === character.entity_id && item.type === "character");
      if (!entity) entity = this.entities.find((item) => item.type === "character" && item.name === name);
      if (!entity) {
        entity = { id: `e-setup-${this.entities.length + index + 1}`, name, type: "character", definition: String(character.role || "") };
        this.entities.push(entity);
      }
      byName.set(name, entity);
      return { ...character, entity_id: entity.id };
    });
    const resolve = (id, name) => {
      const label = String(name || "").trim();
      const entity = this.entities.find((item) => item.id === id && item.type === "character") || byName.get(label);
      return entity ? { id: entity.id, name: entity.name } : { id: "", name: label };
    };
    draft.relations = draft.relations.map((relation) => {
      const from = resolve(relation.from_entity_id, relation.from);
      const to = resolve(relation.to_entity_id, relation.to);
      return { ...relation, from_entity_id: from.id, to_entity_id: to.id, from: from.name, to: to.name };
    });
    const pov = resolve(draft.first_chapter.pov_entity_id, draft.first_chapter.pov);
    if (pov.id) draft.first_chapter = { ...draft.first_chapter, pov_entity_id: pov.id, pov: pov.name };
    return draft;
  }
  _narrativeJob(task, input, artifact) {
    const id = `job-demo-narrative-${++this.narrativeJobSequence}`;
    const job = {
      id, task, status: "succeeded", input, attempt: 1,
      result: { task, artifact, provider: "demo", model: "demo-narrative", usage: { total_tokens: 0 } },
      error: null,
    };
    this.narrativeJobs.set(id, job);
    return job;
  }
  _narrativeSession(id) { return this.narrativeSessions.find((item) => item.id === id); }
  _narrativeDraft(session, kind, result) {
    const draft = { id: `draft-demo-${session.drafts.length + 1}`, generation_id: session.id, kind, input_fingerprint: `demo-${kind}-${session.drafts.length + 1}`, result, model_call_id: null, status: "ready", created_at: new Date().toISOString() };
    session.drafts.push(draft);
    return draft;
  }
  async createCardSet(payload) {
    const chapter = this.chapter(payload.chapter_id);
    if (!chapter || chapter.revision !== payload.expected_revision_id) throw jsonError("card_stale", "章节已经变化，请重新抽卡。");
    const library = [
      { type: "event", title: "突发事件", instruction: "让一个外部事件打破当前平衡。" },
      { type: "conflict", title: "正面冲突", instruction: "让章节目标与阻力立刻相撞。" },
      { type: "revelation", title: "揭示", instruction: "揭开一条改变判断、但保留悬念的信息。" },
      { type: "cost", title: "必须付出的代价", instruction: "让推进目标消耗资源、关系或安全感。" },
      { type: "image", title: "回响意象", instruction: "用一个具体意象承载主题，并在结尾留下回声。" },
    ];
    const count = Math.max(1, Math.min(5, Number(payload.count || 5)));
    const cards = library.slice(0, count).map((item, position) => ({ ...item, id: `card-demo-${Date.now()}-${position}`, position, locked: false, status: "ready" }));
    const cardSet = { id: `card-set-demo-${Date.now()}`, chapter_id: chapter.id, input_fingerprint: `demo-card-${chapter.revision}-${count}`, input: { chapter_revision_id: chapter.revision, contract_revision_id: null, head_commit_id: null, seed: payload.seed ?? 7, count, card_types: library.map((item) => item.type) }, status: "ready", created_at: new Date().toISOString(), cards };
    this.narrativeCardSets.push(cardSet);
    return cardSet;
  }
  async getCardSet(cardSetId) { return this.narrativeCardSets.find((item) => item.id === cardSetId) || null; }
  async setCardLock(cardSetId, cardId, locked) {
    const cardSet = await this.getCardSet(cardSetId);
    const card = cardSet?.cards.find((item) => item.id === cardId);
    if (!card) throw jsonError("not_found", "卡牌不存在。");
    card.locked = Boolean(locked);
    return cardSet;
  }
  async createNarrativeSession(payload) {
    const cardSet = await this.getCardSet(payload.card_set_id);
    const chapter = this.chapter(payload.chapter_id);
    if (!cardSet || !chapter || cardSet.chapter_id !== chapter.id) throw jsonError("not_found", "叙事会话不存在。");
    const session = { id: `generation-demo-${Date.now()}`, chapter_id: chapter.id, card_set_id: cardSet.id, mode: "direction", status: "ready", chapter_revision_id: chapter.revision, contract_revision_id: null, head_commit_id: null, workspace_revision: this.project.workspace_revision, card_set_fingerprint: cardSet.input_fingerprint, context: { manifest: { chapters: [chapter.id], cards: cardSet.cards.map((card) => card.id) }, visible_sources: [], model_input: `${chapter.title}\n${chapter.body}` }, context_fingerprint: `demo-context-${chapter.revision}`, input_fingerprint: `demo-generation-${chapter.revision}`, directions: [], decision: null, drafts: [], audit: null };
    this.narrativeSessions.push(session);
    return session;
  }
  async getNarrativeSession(sessionId) { return this._narrativeSession(sessionId) || null; }
  async generateDirections(sessionId, payload = {}) {
    const session = this._narrativeSession(sessionId);
    if (!session) throw jsonError("not_found", "叙事会话不存在。");
    session.directions = [
      { id: "direction-demo-1", position: 0, title: "先拆信封", logline: "沈遥不读内容，先追查一枚已经停用的邮戳。", beats: ["在码头确认邮戳来源", "顾宁提出交换条件", "线索指向旧档案室"], character_impacts: ["沈遥暂时夺回主动权"], thread_impacts: ["失踪案出现可验证的入口"], risks: ["可能错过信中的时效信息"], canon_proposals: [], next_hook: "旧档案室今晚会被清空。", status: "ready" },
      { id: "direction-demo-2", position: 1, title: "逼顾宁开口", logline: "沈遥把信作为筹码，逼顾宁承认自己见过寄件人。", beats: ["当面展示信封", "提出无法回避的问题", "得到一段被删掉的地址"], character_impacts: ["顾宁被迫暴露立场"], thread_impacts: ["顾宁与失踪案的关联加深"], risks: ["关系破裂后将失去码头线人"], canon_proposals: [], next_hook: "顾宁给出的地址属于一个不存在的门牌。", status: "ready" },
      { id: "direction-demo-3", position: 2, title: "让日期说谎", logline: "沈遥证明信上的日期是伪造的，而伪造者知道她会回来。", beats: ["比对邮戳与潮汐记录", "发现纸张来自旧档案室", "决定在夜里回到封存库"], character_impacts: ["沈遥承认自己也是被等待的人"], thread_impacts: ["失踪案从过去回到现在"], risks: ["行动会触发封存库的警报"], canon_proposals: [], next_hook: "封存库里有一封写给沈遥的空白信。", status: "ready" },
    ];
    session.status = "ready";
    return this._narrativeJob("chapter.direction.generate", { ...payload, generation_id: sessionId }, { directions: session.directions });
  }
  async chooseDirection(sessionId, payload) {
    const session = this._narrativeSession(sessionId);
    if (!session || !payload.selected_ids?.length) throw jsonError("invalid_payload", "请选择一条剧情方向。");
    session.decision = { id: `decision-demo-${Date.now()}`, selected_ids: payload.selected_ids, locked_beats: payload.locked_beats || [], merged_payload: payload.merged_payload || null, decision_fingerprint: `demo-decision-${payload.selected_ids.join("-")}`, created_at: new Date().toISOString() };
    return session.decision;
  }
  async generateOutline(sessionId, payload = {}) {
    const decisionId = payload.decision_id;
    const session = this._narrativeSession(sessionId);
    if (!session?.decision || session.decision.id !== decisionId) throw jsonError("invalid_payload", "请先选择剧情方向。");
    const outline = { beats: [{ title: "邮戳与潮汐", purpose: "让线索获得可验证的证据" }, { title: "交换条件", purpose: "让顾宁把关系变成选择" }, { title: "封存库的门", purpose: "把章节推向下一章的行动" }], exit_state: "沈遥决定在夜里进入封存库。", proposals: [] };
    const draft = this._narrativeDraft(session, "outline", outline);
    return this._narrativeJob("chapter.outline.generate", { ...payload, generation_id: sessionId, decision_id: decisionId }, { draft });
  }
  async generateDraft(sessionId, payload = {}) {
    const outlineId = payload.draft_run_id;
    const session = this._narrativeSession(sessionId);
    const outline = session?.drafts.find((item) => item.id === outlineId && item.kind === "outline");
    if (!outline) throw jsonError("not_found", "大纲不存在。");
    const draft = this._narrativeDraft(session, "draft", "她没有拆信，只把信封翻到背面，确认那枚已经停用的邮戳。顾宁站在雾里，没有问她从哪里回来。\n\n沈遥把邮戳的日期和潮汐表放在一起，终于看见那场失踪从未真正结束。今晚，封存库的门会为她打开。");
    return this._narrativeJob("chapter.draft.generate", { ...payload, generation_id: sessionId, outline_id: outlineId }, { draft });
  }
  async generateAudit(sessionId, payload = {}) {
    const draftId = payload.draft_run_id;
    const session = this._narrativeSession(sessionId);
    const draft = session?.drafts.find((item) => item.id === draftId && item.kind === "draft");
    if (!draft) throw jsonError("not_found", "草稿不存在。");
    const audit = { findings: [{ rule_id: "continuity.timeline", severity: "warning", message: "封存库的开放时间尚未在正典中确认。", source_refs: [] }], proposals: [{ proposal_type: "fact", payload: { subject: "封存库", predicate: "opens_at", object: "午夜" }, source_refs: [] }] };
    session.audit = audit;
    return this._narrativeJob("chapter.continuity.audit", { ...payload, generation_id: sessionId, draft_id: draftId }, { audit });
  }
  async getNarrativeJob(jobId) { return this.narrativeJobs.get(jobId) || null; }
  async cancelNarrativeJob(jobId) { const job = await this.getNarrativeJob(jobId); if (job) job.status = "canceled"; return job; }
  async retryNarrativeJob(jobId) { return this.getNarrativeJob(jobId); }
  async applyNarrativeDraft(draftId, payload) {
    const session = this.narrativeSessions.find((item) => item.drafts.some((draft) => draft.id === draftId));
    const draft = session?.drafts.find((item) => item.id === draftId);
    const chapter = session && this.chapter(session.chapter_id);
    if (!draft || draft.kind !== "draft" || !chapter || chapter.revision !== payload.expected_revision_id) throw jsonError("generation_stale", "章节已经变化，请重新生成。");
    if (draft.status !== "applied") {
      chapter.body = draft.result;
      chapter.revision = `demo-rev-${Date.now()}`;
      draft.status = "applied";
      this.project.workspace_revision += 1;
    }
    return { revision: { id: chapter.revision, chapter_id: chapter.id, body: chapter.body, workspace_revision: this.project.workspace_revision }, draft_run_id: draftId, proposals: [] };
  }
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
    if (method === "GET" && url.pathname === "/api/settings/rag") return { ...this.ragSettings, demo_mode: true };
    if (method === "GET" && url.pathname === "/api/rag/index") return { index: { ...this.ragIndex, demo_mode: true } };
    if (method === "GET" && url.pathname === "/api/health") return { ok: true, chapter_count: this.chapters.length, checks: [{ ok: true, label: "工作区", detail: "演示工作区已就绪" }, { ok: true, label: "章节索引", detail: `${this.chapters.length} 个章节可编辑` }] };
    if (method === "GET" && url.pathname === "/api/entity-types") return {
      entity_types: [
        { id: "character", label: "人物", group: "story" }, { id: "faction", label: "势力", group: "world" },
        { id: "organization", label: "组织", group: "world" }, { id: "location", label: "地点", group: "world" },
        { id: "item", label: "物件", group: "world" }, { id: "event", label: "事件", group: "story" },
        { id: "thread", label: "伏笔", group: "story" }, { id: "world_rule", label: "世界规则", group: "world" },
        { id: "term", label: "术语", group: "world" },
      ],
      relation_types: [
        { id: "romantic", label: "恋爱", direction: "symmetric" }, { id: "spouse", label: "夫妻", direction: "symmetric" },
        { id: "ex_spouse", label: "前任夫妻", direction: "symmetric" }, { id: "parent_child", label: "亲子", direction: "directed" },
        { id: "friend", label: "朋友", direction: "symmetric" }, { id: "rival", label: "对手/敌对", direction: "directed" },
        { id: "mentor", label: "师徒/指导", direction: "directed" }, { id: "member_of", label: "成员", direction: "directed" },
        { id: "leader_of", label: "领导", direction: "directed" }, { id: "allied_with", label: "盟友", direction: "symmetric" },
        { id: "hostile_to", label: "敌对", direction: "directed" }, { id: "informant_of", label: "线人", direction: "directed" },
        { id: "returns", label: "返回", direction: "directed" }, { id: "怀疑", label: "怀疑", direction: "directed" },
        { id: "相关", label: "相关", direction: "directed" },
      ],
    };
    if (method === "GET" && url.pathname === "/api/entities") {
      const query = (url.searchParams.get("query") || "").toLocaleLowerCase();
      const types = new Set((url.searchParams.get("types") || "").split(",").filter(Boolean));
      const status = url.searchParams.get("status") || "active";
      const entities = this.entities.filter((entity) => (!types.size || types.has(entity.type)) && (status === "all" || (entity.status || "active") === status) && (!query || [entity.name, entity.definition, ...(entity.aliases || [])].some((value) => String(value).toLocaleLowerCase().includes(query)))).map((entity) => ({ ...entity, project_id: this.project.project_id, label: entity.name, aliases: entity.aliases || [], status: entity.status || "active", visibility: "public", matched_by: query && (entity.aliases || []).some((alias) => alias.toLocaleLowerCase().includes(query)) ? "alias" : query ? "label" : null }));
      return { entities, next_cursor: null };
    }
    if (method === "GET" && url.pathname === "/api/relations") {
      const fromId = url.searchParams.get("from_id");
      const toId = url.searchParams.get("to_id");
      return { relations: this.relations.filter((relation) => (!fromId || relation.from_entity_id === fromId || relation.from === this.entities.find((item) => item.id === fromId)?.name) && (!toId || relation.to_entity_id === toId || relation.to === this.entities.find((item) => item.id === toId)?.name)) };
    }
    if (method === "GET" && url.pathname === "/api/story-settings/analyses") return { analyses: this.storyAnalyses };
    if (method === "GET" && url.pathname === "/api/graph") return this.graph();
    if (method === "GET" && url.pathname === "/api/threads") return { threads: this.threads };
    if (method === "GET" && url.pathname === "/api/proposals") return { proposals: [] };
    if (method === "GET" && url.pathname === "/api/search") { const q = url.searchParams.get("q") || ""; const hits = this.chapters.flatMap((c) => c.body.includes(q) || c.title.includes(q) ? [{ source: c.id, score: 1, snippet: c.body.slice(0, 100) }] : []); return { hits }; }
    if (method === "GET" && url.pathname === "/api/cards") return { cards: this.cards.filter((c) => c.chapter_id === url.searchParams.get("chapter")) };
    if (method === "GET" && url.pathname === "/api/snapshots") return { snapshots: this.snapshots };
    if (method === "GET" && url.pathname === "/api/snapshot-diff") return { restore_scope: "demo", chapters: [], state_changes: [] };
    if (method === "POST" && url.pathname === "/api/setup") { const draft = this._setupDraftWithStableReferences(body.draft || this.setup.draft); this.setup = { ...this.setup, ...body, draft, needs_onboarding: false }; this.project.title = body.project_title || this.project.title; return { setup: this.setup }; }
    if (method === "POST" && url.pathname === "/api/chapter/new") { const id = `ch-${String(this.chapters.length + 1).padStart(3, "0")}`; const chapter = { id, title: body.title || `第 ${this.chapters.length + 1} 章`, pov: body.pov || "", pov_entity_id: body.pov_entity_id || null, status: "draft", objective: body.objective || "", forbidden: body.forbidden || "", body: "", revision: `demo-rev-${Date.now()}` }; this.chapters.push(chapter); this.project.workspace_revision += 1; return this.chapterView(chapter); }
    if (method === "POST" && url.pathname === "/api/chapter/save") { const chapter = this.chapter(body.id); if (!chapter) throw jsonError("not_found", "章节不存在"); Object.assign(chapter, { title: body.title || chapter.title, pov: body.pov || "", pov_entity_id: body.pov_entity_id ?? chapter.pov_entity_id ?? null, status: body.status || "draft", objective: body.objective || "", forbidden: body.forbidden || "", body: body.body || "", revision: `demo-rev-${Date.now()}` }); this.project.workspace_revision += 1; return this.chapterView(chapter); }
    if (method === "POST" && url.pathname === "/api/summary") return this.summary(body.chapter_id);
    if (method === "POST" && url.pathname === "/api/settings") { this.settings = { ...this.settings, base_url: body.base_url || "", model: body.model || "", has_api_key: Boolean(body.api_key) && !body.clear_api_key, api_key_hint: body.api_key ? "••••" : this.settings.api_key_hint }; return { ...this.settings, demo_mode: true }; }
    if (method === "POST" && url.pathname === "/api/settings/test") return { ok: true, message: "演示连接可用", model: body.model || "未配置" };
    if (method === "POST" && url.pathname === "/api/settings/rag") {
      this.ragSettings = {
        ...this.ragSettings,
        ...body,
        enabled: body.enabled !== undefined ? Boolean(body.enabled) : this.ragSettings.enabled,
        dimensions: Number(body.dimensions || this.ragSettings.dimensions),
        has_api_key: Boolean(body.api_key) && !body.clear_api_key ? true : (body.clear_api_key ? false : this.ragSettings.has_api_key),
        api_key_hint: body.api_key ? "••••" : (body.clear_api_key ? "" : this.ragSettings.api_key_hint),
        rag_status: body.enabled === false ? "disabled" : (body.mode === "cloud" ? "cloud_unverified" : "local_first_unverified"),
      };
      delete this.ragSettings.api_key;
      delete this.ragSettings.clear_api_key;
      return { ...this.ragSettings, demo_mode: true };
    }
    if (method === "POST" && url.pathname === "/api/settings/rag/test") return { ok: true, message: "演示向量连接可用", provider: "demo", model: body.model || this.ragSettings.model, dimensions: Number(body.dimensions || this.ragSettings.dimensions) };
    if (method === "POST" && url.pathname === "/api/settings/rag/reranker/test") return { ok: true, message: "演示 Reranker 可用", provider: "demo", model: body.reranker_model || this.ragSettings.reranker_model || "demo-reranker" };
    if (method === "POST" && url.pathname === "/api/rag/index/rebuild") {
      const active = {
        index_generation: `demo-rag-${Date.now()}`, provider: "demo", model: body.model || this.ragSettings.model,
        dimensions: Number(body.dimensions || this.ragSettings.dimensions), normalization: "none",
        content_sha256: "demo-content", model_revision: "demo", chunker_version: body.chunker_version || "v1",
        status: "ready", activated: true, stale: false, chunk_count: this.chapters.length,
      };
      this.ragIndex = { active, indexes: [active] };
      return { index: { ...this.ragIndex, demo_mode: true } };
    }
    if (method === "POST" && url.pathname === "/api/graph/ask") return { ok: true, answer: "演示关系：沈遥怀疑顾宁；迟到的信指向十年前的失踪案。" };
    if (method === "POST" && url.pathname === "/api/canon/entity") { const entity = { id: `e-${Date.now()}`, name: body.name, type: body.type || "character", definition: body.definition || "", aliases: body.aliases || [], profile: body.profile || {}, status: "active" }; this.entities.push(entity); return entity; }
    if (method === "POST" && url.pathname === "/api/canon/relation") { const from = this.entities.find((item) => item.id === body.from_entity_id) || this.entities.find((item) => item.name === body.from); const to = this.entities.find((item) => item.id === body.to_entity_id) || this.entities.find((item) => item.name === body.to); const relation = { id: `r-${Date.now()}`, from: from?.name || body.from, to: to?.name || body.to, from_entity_id: from?.id, to_entity_id: to?.id, type: body.type || "相关", direction: body.direction || "directed", status: body.status || "canon", visibility: body.visibility || "public", valid_from: body.valid_from ?? null, valid_to: body.valid_to ?? null, source_ref: body.source_ref || "", evidence_count: 1 }; this.relations.push(relation); return relation; }
    if (method === "POST" && url.pathname === "/api/story-settings/validate") { const analysis = { id: `analysis-demo-${Date.now()}`, kind: "story-settings-deterministic", status: "completed", workspace_revision: this.project.workspace_revision, input_fingerprint: `demo-${this.project.workspace_revision}`, relation_count: this.relations.length, finding_count: 0, findings: [] }; this.storyAnalyses.unshift(analysis); return { analysis, findings: [] }; }
    if (method === "POST" && url.pathname === "/api/story-settings/analyses") { const analysis = { id: `analysis-demo-ai-${Date.now()}`, kind: "story-settings-ai", status: "completed", workspace_revision: this.project.workspace_revision, input_fingerprint: `demo-ai-${this.project.workspace_revision}`, findings: [{ id: `finding-demo-${Date.now()}`, code: "provider_demo", severity: "info", message: "演示模式未调用外部模型。", source: {} }] }; this.storyAnalyses.unshift(analysis); return { analysis, job: { id: `job-demo-${Date.now()}`, task: "story.settings.analyze", status: "succeeded", input: {}, attempt: 1 } }; }
    if (method === "POST" && url.pathname === "/api/canon/fact") return { ok: true };
    if (method === "POST" && url.pathname === "/api/graph/extract") return { ok: true, demo: true, proposals: [{ id: "proposal-demo", type: "relation", status: "pending", payload: { from: "沈遥", to: "顾宁", type: "怀疑" } }] };
    if (method === "POST" && url.pathname === "/api/cards") { this.cards = ["观察", "升级", "反转"].map((axis, index) => ({ id: `card-${Date.now()}-${index}`, chapter_id: body.chapter_id, title: `候选 ${index + 1}`, variation_axis: axis, plot: ["沈遥先观察信封上的潮痕。", "顾宁提出一个交换条件。", "信的日期被证实是伪造的。"][index], consequences: ["线索推进"], risks: ["需要后续回收"], status: "candidate", demo: true })); return { cards: this.cards, demo: true }; }
    if (method === "POST" && url.pathname === "/api/cards/action") { const card = this.cards.find((c) => c.id === body.card_id); if (card) card.status = body.action; return { ok: true }; }
    if (method === "POST" && url.pathname === "/api/draft") return { draft: "她没有拆信，只把信封翻到背面，确认那枚已经停用的邮戳。", demo: true };
    if (method === "POST" && url.pathname === "/api/audit") return { id: `audit-${Date.now()}`, findings: [{ rule_key: "demo.source", severity: "warning", message: "“迟到的信”尚未绑定正典来源。", source_span: "迟到的信", suggestion: "确认信件的来源章节。" }], suppressed: 0, demo: true, pending: true, status: "unverified" };
    if (method === "POST" && url.pathname === "/api/audit/dismiss") return { ok: true };
    if (method === "POST" && url.pathname === "/api/commit") { const snapshot = { id: `snapshot-${Date.now()}`, chapter_id: body.chapter_id, created_at: new Date().toISOString() }; this.snapshots.push(snapshot); return { id: snapshot.id, files: 1, promoted_facts: 0 }; }
    if (method === "POST" && url.pathname === "/api/rollback") return { rolled_back_to: body.snapshot_id, snapshots_kept: this.snapshots.length };
    if (method === "POST" && url.pathname === "/api/export") return { files: this.chapters.length, path: "演示模式：未写入磁盘" };
    if (method === "POST" && url.pathname === "/api/backup") return { files: 0, path: "演示模式：未写入磁盘", demo: true };
    if (method === "POST" && url.pathname === "/api/backup/restore") return { target_name: body.target_name, recovery_jobs: 0, demo: true };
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
  if (parsed.pathname === "/api/narrative/card-sets" && method === "POST") return ["card_set.create", payload];
  if (parsed.pathname.startsWith("/api/narrative/card-sets/")) {
    const tail = parsed.pathname.slice("/api/narrative/card-sets/".length).replace(/\/$/, "");
    if (method === "GET" && tail && !tail.includes("/")) return ["card_set.get", { card_set_id: tail }];
    if (method === "POST" && tail.endsWith("/lock")) {
      const cardPath = tail.slice(0, -"/lock".length).replace(/\/$/, "");
      const [cardSetId, cardId] = cardPath.split("/cards/");
      return ["card.lock", { ...payload, card_set_id: cardSetId, card_id: cardId }];
    }
    if (method === "POST" && tail.endsWith("/replace")) {
      const cardPath = tail.slice(0, -"/replace".length).replace(/\/$/, "");
      const [cardSetId, cardId] = cardPath.split("/cards/");
      return ["card.replace", { ...payload, card_set_id: cardSetId, card_id: cardId }];
    }
  }
  if (parsed.pathname === "/api/narrative/sessions" && method === "POST") return ["narrative.session.create", payload];
  if (parsed.pathname.startsWith("/api/narrative/sessions/")) {
    const tail = parsed.pathname.slice("/api/narrative/sessions/".length).replace(/\/$/, "");
    const [generationId, action] = tail.split("/");
    if (method === "GET" && generationId && !action) return ["narrative.session.get", { generation_id: generationId }];
    if (method === "POST" && action && ["directions", "decision", "outline", "draft", "audit"].includes(action)) return [`narrative.${action === "directions" ? "directions.generate" : action === "decision" ? "direction.decide" : `${action}.generate`}`, { ...payload, generation_id: generationId }];
  }
  if (parsed.pathname.startsWith("/api/narrative/drafts/") && parsed.pathname.endsWith("/apply") && method === "POST") {
    const draftId = parsed.pathname.slice("/api/narrative/drafts/".length, -"/apply".length).replace(/\/$/, "");
    return ["narrative.draft.apply", { ...payload, draft_run_id: draftId }];
  }
  if (parsed.pathname.startsWith("/api/narrative/jobs/")) {
    const tail = parsed.pathname.slice("/api/narrative/jobs/".length).replace(/\/$/, "");
    if (tail.endsWith("/cancel") && method === "POST") return ["job.cancel", { ...payload, job_id: tail.slice(0, -"/cancel".length) }];
    if (tail.endsWith("/retry") && method === "POST") return ["job.retry", { ...payload, job_id: tail.slice(0, -"/retry".length) }];
    if (tail.endsWith("/events") && method === "GET") return ["job.events", { job_id: tail.slice(0, -"/events".length), after: parsed.searchParams.get("after") || "0" }];
    if (method === "GET") return ["job.get", { job_id: tail }];
  }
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
  if (parsed.pathname === "/api/entity-types" && method === "GET") return ["entity-types.list", {}];
  if (parsed.pathname === "/api/entities" && method === "GET") return ["entities.list", Object.fromEntries(parsed.searchParams.entries())];
  if (parsed.pathname.startsWith("/api/entities/") && method === "GET") return ["entity.get", { entity_id: parsed.pathname.slice("/api/entities/".length).replace(/\/$/, "") }];
  if (parsed.pathname.startsWith("/api/entities/") && method === "PATCH") return ["entity.update", { ...payload, entity_id: parsed.pathname.slice("/api/entities/".length).replace(/\/$/, "") }];
  if (parsed.pathname === "/api/relations" && method === "GET") return ["relations.list", Object.fromEntries(parsed.searchParams.entries())];
  if (parsed.pathname === "/api/story-settings/validate" && method === "POST") return ["story-settings.validate", payload];
  if (parsed.pathname === "/api/story-settings/analyses" && method === "GET") return ["story-settings.analyses", {}];
  if (parsed.pathname === "/api/story-settings/analyses" && method === "POST") return ["story-settings.analyze", payload];
  if (parsed.pathname === "/api/graph" && method === "GET") return ["graph", Object.fromEntries(parsed.searchParams.entries())];
  if (parsed.pathname === "/api/threads" && method === "GET") return ["threads.list", {}];
  if (parsed.pathname === "/api/proposals" && method === "GET") return ["proposals.list", {}];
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
  if (parsed.pathname === "/api/canon/entity" && method === "POST") return ["entity.create", { name: payload.name, type: payload.type, definition: payload.definition, aliases: payload.aliases || [], profile: payload.profile || {} }];
  if (parsed.pathname === "/api/canon/relation" && method === "POST") return ["relation.create", { from: payload.from, to: payload.to, from_entity_id: payload.from_entity_id, to_entity_id: payload.to_entity_id, type: payload.type, valid_from: payload.valid_from, valid_to: payload.valid_to, source_ref: payload.source_ref, direction: payload.direction, status: payload.status, visibility: payload.visibility, source_type: payload.source_type, confidence: payload.confidence }];
  if (parsed.pathname === "/api/canon/fact" && method === "POST") return ["fact.create", { subject: payload.subject, subject_id: payload.subject_id, predicate: payload.predicate, object: payload.object, object_id: payload.object_id, valid_from: payload.valid_from, valid_to: payload.valid_to, source_ref: payload.source_ref, status: payload.status || "proposed" }];
  if (parsed.pathname === "/api/settings" && method === "GET") return ["settings.get", {}];
  if (parsed.pathname === "/api/settings" && method === "POST") return ["settings.update", payload];
  if (parsed.pathname === "/api/settings/test" && method === "POST") return ["settings.test", payload];
  if (parsed.pathname === "/api/settings/rag" && method === "GET") return ["rag.settings.get", {}];
  if (parsed.pathname === "/api/settings/rag" && method === "POST") return ["rag.settings.update", payload];
  if (parsed.pathname === "/api/settings/rag/test" && method === "POST") return ["rag.settings.test", payload];
  if (parsed.pathname === "/api/settings/rag/reranker/test" && method === "POST") return ["rag.settings.reranker.test", payload];
  if (parsed.pathname === "/api/rag/index" && method === "GET") return ["rag.index.status", {}];
  if (parsed.pathname === "/api/rag/index/rebuild" && method === "POST") return ["rag.index.rebuild", payload];
  if (parsed.pathname === "/api/audit" && method === "POST") return ["audit.create", payload];
  if (parsed.pathname === "/api/audit/dismiss" && method === "POST") return ["finding.waive", payload];
  if (parsed.pathname === "/api/snapshots" && method === "GET") return ["versions.list", {}];
  if (parsed.pathname === "/api/snapshot-diff" && method === "GET") return ["version.diff", { version_id: parsed.searchParams.get("id") }];
  if (parsed.pathname === "/api/backup" && method === "POST") return ["backup.create", {}];
  if (parsed.pathname === "/api/backup/restore" && method === "POST") return ["backup.restore", payload];
  if (parsed.pathname === "/api/commit" && method === "POST") return ["commit.create", payload];
  if (parsed.pathname === "/api/rollback" && method === "POST") return ["version.restore", { ...payload, version_id: payload.snapshot_id }];
  if (parsed.pathname === "/api/export" && method === "POST") return ["export.create", { kind: "manuscript", format: "markdown" }];
  if (parsed.pathname === "/api/health" && method === "GET") return ["workspace.health", {}];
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
    if (path === "/api/settings/rag" || path === "/api/settings/rag/test" || path === "/api/settings/rag/reranker/test") return path.endsWith("/reranker/test") ? { ok: true, message: "引擎已连接", model: "", provider: "", dimensions: 0 } : path.endsWith("/test") ? { ok: true, message: "引擎已连接", model: "", dimensions: 1024 } : { enabled: true, mode: "auto", profile: "local-lite", model: "Qwen3-Embedding-0.6B", dimensions: 1024, base_url: "", model_path: "", reranker_model: "", has_api_key: false, demo_mode: false };
    if (path === "/api/rag/index" || path === "/api/rag/index/rebuild") return { index: { active: null, indexes: [] } };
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
  if (path === "/api/entity-types" || path === "/api/entities" || path === "/api/relations" || path === "/api/story-settings/validate" || path === "/api/story-settings/analyses") return result;
  if (path.startsWith("/api/entities/")) return result;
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
    return { id: audit.id, findings: audit.report?.findings || [], proposals: audit.report?.proposals || [], suppressed: 0, pending: audit.report?.status !== "completed", status: audit.status, context_fingerprint: audit.report?.context_fingerprint, selected_proposal_ids: audit.report?.selected_proposal_ids || [] };
  }
  if (path === "/api/proposals") return result;
  if (path === "/api/audit/dismiss") return result;
  if (path === "/api/snapshots") {
    return { snapshots: (result.commits || []).map((item) => ({ id: item.id, chapter_id: item.commit?.chapter_id || "" })) };
  }
  if (path.startsWith("/api/snapshot-diff")) return result;
  if (path === "/api/commit") {
    const commit = result.commit || {};
    return { ...commit, id: commit.id, files: 1, promoted_facts: (commit.selected_proposal_ids || []).length };
  }
  if (path === "/api/rollback") {
    const commit = result.commit || {};
    return { rolled_back_to: commit.restored_from || commit.target_commit_id || "", snapshots_kept: 1, commit_id: commit.id };
  }
  if (path === "/api/export") return { files: 1, path: result.artifact?.id || "artifact", artifact_id: result.artifact?.id || null };
  if (path === "/api/backup") return { ...result.artifact, artifact_id: result.artifact?.id || null, files: 1 };
  if (path === "/api/backup/restore") return result.restore || result;
  if (path === "/api/settings" || path === "/api/settings/test" || path === "/api/settings/rag" || path === "/api/settings/rag/test" || path === "/api/settings/rag/reranker/test") return result.settings ? { ...result.settings, demo_mode: Boolean(result.settings.demo_mode) } : result;
  if (path === "/api/rag/index" || path === "/api/rag/index/rebuild") return result.index ? { index: { ...result.index, demo_mode: Boolean(result.index.demo_mode) } } : result;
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
    if (parsed.pathname === "/api/narrative/card-sets" && method === "POST") return requestV1("/api/v1/card-sets", "POST", payload);
    if (parsed.pathname.startsWith("/api/narrative/card-sets/") && method === "GET") {
      const cardSetId = parsed.pathname.slice("/api/narrative/card-sets/".length).replace(/\/$/, "");
      return requestV1(`/api/v1/card-sets/${encodeURIComponent(cardSetId)}`);
    }
    if (parsed.pathname.startsWith("/api/narrative/card-sets/") && method === "POST") {
      const tail = parsed.pathname.slice("/api/narrative/card-sets/".length).replace(/\/$/, "");
      if (tail.endsWith("/lock")) {
        const cardPath = tail.slice(0, -"/lock".length).replace(/\/$/, "");
        const [cardSetId, cardId] = cardPath.split("/cards/");
        return requestV1(`/api/v1/card-sets/${encodeURIComponent(cardSetId)}/cards/${encodeURIComponent(cardId)}/lock`, "POST", payload);
      }
    }
    if (parsed.pathname === "/api/narrative/sessions" && method === "POST") return requestV1("/api/v1/narrative/sessions", "POST", payload);
    if (parsed.pathname.startsWith("/api/narrative/sessions/")) {
      const tail = parsed.pathname.slice("/api/narrative/sessions/".length).replace(/\/$/, "");
      const [sessionId, action] = tail.split("/");
      if (method === "GET" && sessionId && !action) return requestV1(`/api/v1/narrative/sessions/${encodeURIComponent(sessionId)}`);
      if (method === "POST" && action && ["directions", "decision", "outline", "draft", "audit"].includes(action)) return requestV1(`/api/v1/narrative/sessions/${encodeURIComponent(sessionId)}/${action}`, "POST", payload);
    }
    if (parsed.pathname.startsWith("/api/narrative/drafts/") && parsed.pathname.endsWith("/apply") && method === "POST") {
      const draftId = parsed.pathname.slice("/api/narrative/drafts/".length, -"/apply".length).replace(/\/$/, "");
      return requestV1(`/api/v1/narrative/drafts/${encodeURIComponent(draftId)}/apply`, "POST", payload);
    }
    if (parsed.pathname.startsWith("/api/narrative/jobs/")) {
      const tail = parsed.pathname.slice("/api/narrative/jobs/".length).replace(/\/$/, "");
      if (tail.endsWith("/cancel") && method === "POST") return requestV1(`/api/v1/jobs/${encodeURIComponent(tail.slice(0, -"/cancel".length))}/cancel`, "POST", payload);
      if (tail.endsWith("/retry") && method === "POST") return requestV1(`/api/v1/jobs/${encodeURIComponent(tail.slice(0, -"/retry".length))}/retry`, "POST", payload);
      if (tail.endsWith("/events") && method === "GET") return requestV1(`/api/v1/jobs/${encodeURIComponent(tail.slice(0, -"/events".length))}/events?after=${encodeURIComponent(parsed.searchParams.get("after") || "0")}`);
      if (method === "GET") return requestV1(`/api/v1/jobs/${encodeURIComponent(tail)}`);
    }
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
      const current = await requestV1(`/api/v1/chapters/${encodeURIComponent(payload.id)}`, "GET", {});
      return (await requestV1(`/api/v1/chapters/${encodeURIComponent(payload.id)}`, "PUT", { expected_revision_id: current.chapter.current_revision_id, expected_contract_revision_id: current.chapter.current_contract_revision_id || "", title: payload.title, pov: payload.pov, pov_entity_id: payload.pov_entity_id, body: payload.body, contract: payload.contract || { objective: payload.objective || "", forbidden: payload.forbidden || "", exit_state: payload.exit_state || "" } })).revision;
    }
    if (parsed.pathname === "/api/chapter/new" && method === "POST") return (await requestV1("/api/v1/chapters", "POST", { title: payload.title, pov: payload.pov, pov_entity_id: payload.pov_entity_id, body: "", contract: payload.contract || { objective: payload.objective || "", forbidden: payload.forbidden || "", exit_state: payload.exit_state || "" } })).chapter;
    if (parsed.pathname === "/api/search" && method === "GET") return requestV1(`/api/v1/search?${parsed.searchParams.toString()}`);
    if (parsed.pathname === "/api/entity-types" && method === "GET") return requestV1("/api/v1/entity-types");
    if (parsed.pathname === "/api/entities" && method === "GET") return requestV1(`/api/v1/entities?${parsed.searchParams.toString()}`);
    if (parsed.pathname.startsWith("/api/entities/") && method === "GET") return requestV1(`/api/v1/entities/${encodeURIComponent(parsed.pathname.slice("/api/entities/".length))}`);
    if (parsed.pathname.startsWith("/api/entities/") && method === "PATCH") return requestV1(`/api/v1/entities/${encodeURIComponent(parsed.pathname.slice("/api/entities/".length))}`, "PATCH", payload);
    if (parsed.pathname === "/api/relations" && method === "GET") return requestV1(`/api/v1/relations?${parsed.searchParams.toString()}`);
    if (parsed.pathname === "/api/story-settings/validate" && method === "POST") return requestV1("/api/v1/story-settings/validate", "POST", payload);
    if (parsed.pathname === "/api/story-settings/analyses" && method === "GET") return requestV1("/api/v1/story-settings/analyses");
    if (parsed.pathname === "/api/story-settings/analyses" && method === "POST") return requestV1("/api/v1/story-settings/analyses", "POST", payload);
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
    if (parsed.pathname === "/api/canon/entity" && method === "POST") return (await requestV1("/api/v1/entities", "POST", { name: payload.name, type: payload.type, definition: payload.definition, aliases: payload.aliases || [], profile: payload.profile || {} })).entity;
    if (parsed.pathname === "/api/canon/relation" && method === "POST") return (await requestV1("/api/v1/relations", "POST", { from: payload.from, to: payload.to, from_entity_id: payload.from_entity_id, to_entity_id: payload.to_entity_id, type: payload.type, valid_from: payload.valid_from, valid_to: payload.valid_to, source_ref: payload.source_ref, direction: payload.direction, status: payload.status, visibility: payload.visibility, source_type: payload.source_type, confidence: payload.confidence })).relation;
    if (parsed.pathname === "/api/canon/fact" && method === "POST") return (await requestV1("/api/v1/facts", "POST", { subject: payload.subject, subject_id: payload.subject_id, predicate: payload.predicate, object: payload.object, object_id: payload.object_id, valid_from: payload.valid_from, valid_to: payload.valid_to, source_ref: payload.source_ref, status: payload.status || "proposed" })).fact;
    if (parsed.pathname === "/api/audit" && method === "POST") {
      const result = await requestV1("/api/v1/audits", "POST", {
        chapter_revision_id: payload.chapter_revision_id,
        selected_proposal_ids: payload.selected_proposal_ids || [],
        run_rules: payload.run_rules === true,
        report: payload.run_rules === true ? undefined : (payload.report || { findings: [], mode: "manual_record" }),
      });
      const audit = result.audit || {};
      return { id: audit.id, findings: audit.report?.findings || [], proposals: audit.report?.proposals || [], suppressed: 0, pending: audit.report?.status !== "completed", status: audit.status, context_fingerprint: audit.report?.context_fingerprint, selected_proposal_ids: audit.report?.selected_proposal_ids || [] };
    }
    if (parsed.pathname === "/api/proposals" && method === "GET") return requestV1("/api/v1/proposals");
    if (parsed.pathname === "/api/audit/dismiss" && method === "POST") return requestV1(`/api/v1/findings/${encodeURIComponent(payload.finding_id)}/waivers`, "POST", { scope: payload.scope === "project" ? "project" : "chapter", reason: payload.reason || "作者确认" });
    if (parsed.pathname === "/api/snapshots" && method === "GET") {
      const result = await requestV1("/api/v1/versions");
      return { snapshots: (result.commits || []).map((item) => ({ id: item.id, chapter_id: item.commit?.chapter_id || "" })) };
    }
    if (parsed.pathname === "/api/snapshot-diff" && method === "GET") return requestV1(`/api/v1/versions/${encodeURIComponent(parsed.searchParams.get("id") || "")}/diff`);
    if (parsed.pathname === "/api/backup" && method === "POST") { const result = await requestV1("/api/v1/exports", "POST", { kind: "backup" }); return { ...result.artifact, artifact_id: result.artifact?.id || null, files: 1 }; }
    if (parsed.pathname === "/api/backup/restore" && method === "POST") { const result = await requestV1("/api/v1/backups/restore", "POST", payload); return result.restore || result; }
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
    if (parsed.pathname === "/api/export" && method === "POST") { const result = await requestV1("/api/v1/exports", "POST", { kind: "manuscript", format: "markdown" }); return { ...result.artifact, files: 1, path: "artifact", artifact_id: result.artifact?.id || null }; }
    if (parsed.pathname === "/api/settings" && method === "GET") { const result = await requestV1("/api/v1/settings/model"); return { ...result.settings, demo_mode: Boolean(result.settings.demo_mode) }; }
    if (parsed.pathname === "/api/settings" && method === "POST") { const result = await requestV1("/api/v1/settings/model", "PUT", payload); return { ...result.settings, demo_mode: Boolean(result.settings.demo_mode) }; }
    if (parsed.pathname === "/api/settings/test" && method === "POST") return requestV1("/api/v1/settings/model/test", "POST", payload);
    if (parsed.pathname === "/api/settings/rag" && method === "GET") { const result = await requestV1("/api/v1/settings/rag"); return { ...result.settings, demo_mode: Boolean(result.settings.demo_mode) }; }
    if (parsed.pathname === "/api/settings/rag" && method === "POST") { const result = await requestV1("/api/v1/settings/rag", "PUT", payload); return { ...result.settings, demo_mode: Boolean(result.settings.demo_mode) }; }
    if (parsed.pathname === "/api/settings/rag/test" && method === "POST") return requestV1("/api/v1/settings/rag/test", "POST", payload);
    if (parsed.pathname === "/api/settings/rag/reranker/test" && method === "POST") return requestV1("/api/v1/settings/rag/reranker/test", "POST", payload);
    if (parsed.pathname === "/api/rag/index" && method === "GET") return requestV1("/api/v1/rag/index");
    if (parsed.pathname === "/api/rag/index/rebuild" && method === "POST") return requestV1("/api/v1/rag/index/rebuild", "POST", payload);
    if (parsed.pathname === "/api/health" && method === "GET") return requestV1("/api/v1/health");
    if (parsed.pathname === "/api/cards" && method === "GET") return { cards: [] };
    throw jsonError("unsupported_legacy_route", `当前引擎暂未兼容 ${parsed.pathname}`);
  }
  async downloadArtifact(artifactId) {
    if (!artifactId) throw jsonError("artifact_missing", "导出未返回文件标识。");
    if (TAURI) {
      const destination = await desktopInvoke("save_artifact", { artifact_id: artifactId });
      if (!destination) throw jsonError("export_canceled", "已取消导出。");
      return destination;
    }
    const token = document.querySelector('meta[name="storyos-token"]')?.content;
    const response = await fetch(`/api/v1/artifacts/${encodeURIComponent(artifactId)}`, {
      headers: { Accept: "application/octet-stream", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    });
    if (!response.ok) {
      let message = "文件下载失败";
      try { message = (await response.json()).error?.message || message; } catch (_) { /* preserve safe fallback */ }
      throw jsonError("artifact_download_failed", message);
    }
    const disposition = response.headers.get("content-disposition") || "";
    const filename = disposition.match(/filename="([^"]+)"/i)?.[1] || `storyos-export-${Date.now()}.md`;
    const objectUrl = URL.createObjectURL(await response.blob());
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = filename;
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(objectUrl), 0);
    return filename;
  }
  async _narrative(path, method = "GET", payload = {}) {
    const result = await this.request(path, { method, body: method === "GET" ? undefined : JSON.stringify(payload) });
    return result;
  }
  async createCardSet(payload) { return (await this._narrative("/api/narrative/card-sets", "POST", payload)).card_set; }
  async getCardSet(cardSetId) { return (await this._narrative(`/api/narrative/card-sets/${encodeURIComponent(cardSetId)}`)).card_set; }
  async setCardLock(cardSetId, cardId, locked) { return (await this._narrative(`/api/narrative/card-sets/${encodeURIComponent(cardSetId)}/cards/${encodeURIComponent(cardId)}/lock`, "POST", { locked })).card_set; }
  async createNarrativeSession(payload) { return (await this._narrative("/api/narrative/sessions", "POST", payload)).session; }
  async getNarrativeSession(sessionId) { return (await this._narrative(`/api/narrative/sessions/${encodeURIComponent(sessionId)}`)).session; }
  async generateDirections(sessionId, payload = {}) { return (await this._narrative(`/api/narrative/sessions/${encodeURIComponent(sessionId)}/directions`, "POST", { ...payload, idempotency_key: payload.idempotency_key || `narrative-directions-${sessionId}` })).job; }
  async chooseDirection(sessionId, payload) { return (await this._narrative(`/api/narrative/sessions/${encodeURIComponent(sessionId)}/decision`, "POST", payload)).decision; }
  async generateOutline(sessionId, payload = {}) { return (await this._narrative(`/api/narrative/sessions/${encodeURIComponent(sessionId)}/outline`, "POST", { ...payload, idempotency_key: payload.idempotency_key || `narrative-outline-${sessionId}` })).job; }
  async generateDraft(sessionId, payload = {}) { return (await this._narrative(`/api/narrative/sessions/${encodeURIComponent(sessionId)}/draft`, "POST", { ...payload, idempotency_key: payload.idempotency_key || `narrative-draft-${sessionId}` })).job; }
  async generateAudit(sessionId, payload = {}) { return (await this._narrative(`/api/narrative/sessions/${encodeURIComponent(sessionId)}/audit`, "POST", { ...payload, idempotency_key: payload.idempotency_key || `narrative-audit-${sessionId}` })).job; }
  async getNarrativeJob(jobId) { return (await this._narrative(`/api/narrative/jobs/${encodeURIComponent(jobId)}`)).job; }
  async cancelNarrativeJob(jobId) { return (await this._narrative(`/api/narrative/jobs/${encodeURIComponent(jobId)}/cancel`, "POST", {})).job; }
  async retryNarrativeJob(jobId, idempotencyKey) { return (await this._narrative(`/api/narrative/jobs/${encodeURIComponent(jobId)}/retry`, "POST", { idempotency_key: idempotencyKey })).job; }
  async applyNarrativeDraft(draftId, payload) { return this._narrative(`/api/narrative/drafts/${encodeURIComponent(draftId)}/apply`, "POST", payload); }
}

const host = DEMO ? new DemoAdapter() : new HostAdapter();

let currentChapterId = null;
let currentChapterRevisionId = null;
let currentChapterPovEntityId = null;
let workspaceStateSnapshot = null;
let currentDocumentView = "chapter";
let activeDocumentId = null;
let workspaceDocuments = [];
const workspaceDocumentState = new Map();
const editorDocumentStore = createEditorDocumentStore();
let editorAdapter = null;
let editorCompositionActive = false;
let semanticDocumentState = null;
let semanticAnalysisFrame = null;
let workspaceEntityFilter = "all";
let workspaceDockPanel = "problems";
const WORKSPACE_DOCUMENT_VIEWS = ["home", "chapter", "settings", "graph", "diagnostics", "control", "director", "entity"];
const WORKSPACE_CLOSABLE_DOCUMENTS = new Set(WORKSPACE_DOCUMENT_VIEWS);
let workspaceQuickSwitcherIndex = 0;
let workspaceQuickSwitcherItems = [];
let chapterPovPicker = null;
let currentAudit = null;
let entityNames = new Set();
let settingsClearKey = false;
let currentSettings = null;
let ragSettingsClearKey = false;
let currentRagSettings = null;
let storySettingsState = { entityTypes: [], relationTypes: [], entities: [], relations: [], analyses: [], workspaceRevision: null };
let storySettingsActiveTab = "overview";
let storySettingsFocusEntityId = null;
let storySettingsFromPicker = null;
let storySettingsToPicker = null;
let ragRebuildJobId = null;
let ragRebuildRetryJobId = null;
let ragRebuildPollToken = 0;
let autosaveTimer = null;
let navigationToken = 0;
let setupTemplates = [];
let setupStep = 1;
let setupDraft = null;
let setupProjectTitle = "";
let setupActive = false;
let setupSaving = false;
let setupPickers = new Map();
let narrativeState = createNarrativeState();
let narrativeContextVersion = 0;
const narrativeContextEpoch = globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`;
let narrativeApplyBusy = false;
let narrativeApplyMessage = "";
let workspaceUiState = createWorkspaceUiState();
let workspaceReturnFocus = null;
let workspacePane = "chapters";
let workspaceSidebarOpen = true;
const WORKSPACE_UI_STORAGE_KEY = "storyos:workspace-ui";
let inspectorSectionState = createInspectorSectionState();
const INSPECTOR_SECTIONS_STORAGE_KEY = "storyos:inspector-sections";
const RAG_REBUILD_JOB_STORAGE_KEY = "storyos:rag-rebuild-job";
const RAG_REBUILD_RETRY_STORAGE_KEY = "storyos:rag-rebuild-retry-job";

const SETUP_STEPS = [
  { title: "故事种子", description: "先说清楚这是什么故事" },
  { title: "核心人物", description: "让主线从人物选择开始" },
  { title: "世界锚点", description: "只固定当前需要的规则" },
  { title: "关系与首章", description: "准备第一次真正写作" },
];

function setStatus(msg) { $("#status").textContent = msg; }

const BASE_DOCUMENT_REFS = [
  { id: "home", kind: "home", label: "故事空间" },
  { id: "settings", kind: "settings", label: "故事设定" },
  { id: "graph", kind: "graph", label: "故事图谱" },
  { id: "diagnostics", kind: "diagnostics", label: "Story Test" },
  { id: "control", kind: "control", label: "Story Control" },
];

// Homepage 只把 MOC 入口作为初始文档；其余工具在用户打开时才生成 DocumentRef。
const INITIAL_DOCUMENT_REFS = BASE_DOCUMENT_REFS.filter((ref) => ref.id === "home");

const WORKSPACE_PANES = Object.freeze({
  overview: "故事空间",
  chapters: "章节",
  entities: "人物与世界",
  graph: "剧情结构",
  tools: "辅助工具",
  research: "研究资料",
  review: "审查与版本",
  system: "系统",
});

const WORKSPACE_PANE_BY_NAVIGATION = Object.freeze({
  home: "overview",
  chapters: "chapters",
  entities: "entities",
  settings: "tools",
  graph: "graph",
  diagnostics: "tools",
  director: "tools",
  control: "review",
  threads: "graph",
  timeline: "graph",
  research: "research",
});

const WORKSPACE_PANE_PRIMARY_RAIL = Object.freeze({
  overview: "workspace-nav-home",
  chapters: "workspace-nav-chapters",
  entities: "workspace-nav-entities",
  graph: "workspace-nav-graph",
  tools: "workspace-nav-settings",
  review: "workspace-nav-control-rail",
  research: "workspace-nav-research",
});

function mountWorkspaceDocuments() {
  const center = $("#center");
  if (!center) return;
  ["#story-settings-view", "#director-workspace"].forEach((selector) => {
    const surface = $(selector);
    if (surface && surface.parentElement !== center) center.appendChild(surface);
  });
}

function documentRefForId(id) {
  return workspaceDocuments.find((document) => document.id === id) || null;
}

function documentRefIdForChapter(chapterId) {
  return `chapter:${chapterId}`;
}

function documentRefForView(view, options = {}) {
  if (view === "chapter") {
    const chapterId = options.chapterId || currentChapterId;
    return chapterId ? { id: documentRefIdForChapter(chapterId), kind: "chapter", chapterId } : null;
  }
  if (view === "entity") {
    const entityId = options.entityId;
    return entityId ? { id: `entity:${entityId}`, kind: "entity", entityId, label: options.label } : null;
  }
  return BASE_DOCUMENT_REFS.find((document) => document.kind === view)
    || (view === "director" ? { id: "director", kind: "director", label: "叙事导演" } : null);
}

function ensureWorkspaceDocumentRef(raw) {
  workspaceDocuments = upsertDocumentRef(workspaceDocuments, raw);
  const baseOrder = new Map(BASE_DOCUMENT_REFS.map((document, index) => [document.id, index]));
  workspaceDocuments.sort((left, right) => {
    const leftRank = baseOrder.has(left.id) ? baseOrder.get(left.id) : BASE_DOCUMENT_REFS.length + 1;
    const rightRank = baseOrder.has(right.id) ? baseOrder.get(right.id) : BASE_DOCUMENT_REFS.length + 1;
    return leftRank - rightRank;
  });
  return documentRefForId(raw.id);
}

function documentTabId(ref) {
  if (ref.id === "home") return "tab-workspace-home";
  if (ref.id === "settings") return "tab-story-settings";
  if (ref.id === "graph") return "tab-graph";
  if (ref.id === "diagnostics") return "tab-diagnostics";
  if (ref.id === "control") return "tab-control";
  if (ref.id === "director") return "tab-director";
  if (ref.kind === "chapter") return ref.chapterId === workspaceStateSnapshot?.chapters?.[0]?.id ? "tab-current-chapter" : `tab-${ref.id}`;
  return `tab-${ref.id}`;
}

function documentDotClass(ref) {
  return ref.kind === "chapter" ? "document-tab-dot--chapter"
    : ref.kind === "settings" || ref.kind === "entity" ? "document-tab-dot--settings"
      : ref.kind === "graph" ? "document-tab-dot--graph"
        : ref.kind === "diagnostics" ? "document-tab-dot--diagnostics"
          : ref.kind === "control" || ref.kind === "director" ? "document-tab-dot--control" : "";
}

function renderDocumentTabs() {
  const list = $("#document-tab-list");
  if (!list) return;
  list.textContent = "";
  workspaceDocuments.forEach((ref) => {
    const item = document.createElement("div");
    item.className = `document-tab-item${ref.id === activeDocumentId ? " active" : ""}`;
    item.dataset.documentId = ref.id;
    const tab = document.createElement("button");
    tab.type = "button";
    tab.id = documentTabId(ref);
    tab.className = `document-tab${ref.id === activeDocumentId ? " active" : ""}`;
    tab.setAttribute("role", "tab");
    tab.dataset.documentId = ref.id;
    tab.dataset.documentView = ref.kind;
    tab.setAttribute("aria-selected", String(ref.id === activeDocumentId));
    const dot = document.createElement("span");
    dot.className = `document-tab-dot ${documentDotClass(ref)}`.trim();
    const label = document.createElement("span");
    label.className = "document-tab-label";
    if (ref.kind === "chapter" && ref.chapterId === workspaceStateSnapshot?.chapters?.[0]?.id) label.id = "tab-current-chapter-label";
    label.textContent = ref.label;
    tab.append(dot, label);
    if (ref.kind === "chapter" && workspaceDocumentState.get(ref.id)?.dirty) {
      const dirty = document.createElement("span");
      dirty.className = "document-tab-dirty";
      dirty.title = "有未保存内容";
      dirty.textContent = "•";
      tab.appendChild(dirty);
    }
    item.appendChild(tab);
    if (ref.closable !== false) {
      const close = document.createElement("button");
      close.type = "button";
      close.className = "document-tab-close";
      close.dataset.closeDocument = ref.id;
      close.setAttribute("aria-label", `关闭${ref.label}`);
      close.textContent = "×";
      item.appendChild(close);
    }
    list.appendChild(item);
  });
}

function setWorkspacePane(pane, { open = true } = {}) {
  if (!Object.hasOwn(WORKSPACE_PANES, pane)) return false;
  workspacePane = pane;
  if (open) workspaceSidebarOpen = true;
  const sidebar = $(".workspace-sidebar");
  const layout = $("#layout");
  if (sidebar) {
    sidebar.dataset.activePane = pane;
    sidebar.setAttribute("aria-label", `${WORKSPACE_PANES[pane]}资源面板`);
  }
  $("#workspace-pane-title")?.replaceChildren(document.createTextNode(WORKSPACE_PANES[pane]));
  $("#workspace-pane-close")?.setAttribute("aria-expanded", String(workspaceSidebarOpen));
  document.querySelectorAll("#story-space-tree > .workspace-tree-group[data-workspace-pane]").forEach((group) => {
    const active = group.dataset.workspacePane === pane;
    group.classList.toggle("hidden", !active);
    group.setAttribute("aria-hidden", String(!active));
  });
  document.querySelectorAll("#workspace-rail [data-workspace-pane]").forEach((button) => {
    const active = button.id === WORKSPACE_PANE_PRIMARY_RAIL[pane];
    button.classList.toggle("pane-active", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  layout?.classList.toggle("workspace-sidebar-collapsed", !workspaceSidebarOpen);
  return true;
}

function closeWorkspacePane() {
  workspaceSidebarOpen = false;
  setWorkspacePane(workspacePane, { open: false });
}

function updateDocumentTabs() {
  const activeRef = documentRefForId(activeDocumentId);
  const chapter = workspaceStateSnapshot?.chapters?.find((item) => item.id === currentChapterId);
  const breadcrumb = activeRef?.label || chapter?.title || $("#f-title")?.value || "当前章节";
  const current = $("#workspace-breadcrumb-current");
  if (current) current.textContent = breadcrumb;
  renderEditorToolbar();
  renderDocumentTabs();
  const activeRail = {
    home: "home",
    settings: "settings",
    entity: "settings",
    director: "settings",
    thread: "graph",
    graph: "graph",
    diagnostics: "diagnostics",
    timeline: "graph",
    research: "research",
    control: "review",
  }[activeRef?.kind] || "chapters";
  document.querySelectorAll("#workspace-rail [data-workspace-nav]").forEach((item) => {
    item.classList.toggle("active", item.dataset.workspaceNav === activeRail);
  });
  document.querySelectorAll("#story-space-tree [data-workspace-nav]").forEach((item) => {
    item.classList.toggle("active", item.dataset.workspaceNav === activeRail);
  });
  setWorkspacePane(workspacePane, { open: workspaceSidebarOpen });
}

function renderEditorToolbar() {
  const title = $("#editor-toolbar-title");
  const status = $("#editor-selection-status");
  if (!title || !status) return;
  title.textContent = $("#f-title")?.value || "正文";
  const viewState = editorAdapter?.getViewState?.();
  const start = viewState?.selectionStart || 0;
  const end = viewState?.selectionEnd || start;
  status.textContent = end > start ? `选中 ${end - start} 字` : `${(editorAdapter?.getText?.() || "").length} 字`;
  renderSemanticStatus();
}

function renderSemanticStatus() {
  const status = $("#editor-semantic-status");
  const details = $("#editor-semantic-details");
  if (!status || !details) return;
  if (!semanticDocumentState) {
    status.textContent = "语义检查";
    status.className = "editor-semantic-status";
    details.textContent = "输入显式 [[对象]] 链接后，这里会显示当前项目的解析结果。";
    return;
  }
  const { references, diagnostics, snapshot } = semanticDocumentState;
  const confirmed = references.filter((reference) => reference.state === "confirmed").length;
  const issueCount = diagnostics.length;
  status.textContent = issueCount ? `${issueCount} 个链接问题` : `${confirmed} 个已确认链接`;
  status.className = `editor-semantic-status${issueCount ? " has-warning" : ""}`;
  details.textContent = issueCount
    ? diagnostics.map((diagnostic) => diagnostic.message).join(" ")
    : `${references.length} 个显式 StoryLink · revision ${snapshot.documentRevision || "草稿"}`;
  status.title = details.textContent;
}

function analyzeCurrentChapterSemantics() {
  if (!currentChapterId || !workspaceStateSnapshot) {
    semanticDocumentState = null;
    renderSemanticStatus();
    return null;
  }
  const project = workspaceStateSnapshot.project || {};
  semanticDocumentState = analyzeSemanticDocument({
    projectId: project.id || project.project_id || workspaceStateSnapshot.project_id || "local-project",
    documentId: documentRefIdForChapter(currentChapterId),
    documentRevision: currentChapterRevisionId || "draft",
    canonCommitId: project.canon_commit_id || workspaceStateSnapshot.canon_commit_id || "working",
    text: chapterSnapshot().body,
    entities: workspaceStateSnapshot.entities || [],
  });
  renderSemanticStatus();
  return semanticDocumentState;
}

function scheduleSemanticAnalysis() {
  if (semanticAnalysisFrame != null) cancelAnimationFrame(semanticAnalysisFrame);
  semanticAnalysisFrame = requestAnimationFrame(() => {
    semanticAnalysisFrame = null;
    analyzeCurrentChapterSemantics();
  });
}

function workspaceDocumentTabItem(id) {
  return document.querySelector(`[data-document-id="${CSS.escape(id)}"]`)?.closest(".document-tab-item");
}

function ensureWorkspaceDocumentTab(view) {
  const ref = typeof view === "string" ? documentRefForView(view) : view;
  if (ref) ensureWorkspaceDocumentRef({ ...ref, label: ref.label || ref.kind });
}

function bindWorkspaceTreeGroups() {
  document.querySelectorAll(".workspace-tree-heading-button").forEach((heading) => {
    if (heading.dataset.bound === "true") return;
    heading.dataset.bound = "true";
    heading.onclick = () => {
      const group = heading.closest(".workspace-tree-group");
      if (!group) return;
      const collapsed = group.classList.toggle("is-collapsed");
      heading.setAttribute("aria-expanded", String(!collapsed));
    };
  });
}

function renderWorkspaceExplorer(state = workspaceStateSnapshot) {
  if (!state) return;
  const chapters = state.chapters || [];
  const entities = state.entities || [];
  const relations = state.relations || [];
  const worldTypes = new Set(["faction", "organization", "location", "item", "event", "world_rule", "term"]);
  const characterCount = entities.filter((item) => item.type === "character").length;
  const worldCount = entities.filter((item) => worldTypes.has(item.type)).length;
  const projectTitle = state.project?.title || "StoryOS Lite";
  $("#workspace-project-label")?.replaceChildren(document.createTextNode(projectTitle));
  $("#workspace-tree-chapter-count") && ($("#workspace-tree-chapter-count").textContent = String(chapters.length));
  $("#workspace-tree-chapter-count-label") && ($("#workspace-tree-chapter-count-label").textContent = String(chapters.length));
  $("#workspace-tree-entity-count") && ($("#workspace-tree-entity-count").textContent = String(entities.length));
  $("#workspace-tree-character-count") && ($("#workspace-tree-character-count").textContent = String(characterCount));
  $("#workspace-tree-world-count") && ($("#workspace-tree-world-count").textContent = String(worldCount));
  $("#workspace-tree-relation-count") && ($("#workspace-tree-relation-count").textContent = String(relations.length));
  renderWorkspaceEntities(state);
  renderWorkspaceDock(state);
  document.querySelectorAll("[data-entity-filter]").forEach((item) => item.classList.toggle("active", item.dataset.entityFilter === workspaceEntityFilter));
  updateDocumentTabs();
}

function renderWorkspaceEntities(state = workspaceStateSnapshot) {
  const list = $("#entity-list");
  if (!list || !state) return;
  const worldTypes = new Set(["faction", "organization", "location", "item", "event", "world_rule", "term"]);
  const entities = (state.entities || []).filter((entity) => {
    if (workspaceEntityFilter === "character") return entity.type === "character";
    if (workspaceEntityFilter === "world") return worldTypes.has(entity.type);
    return true;
  });
  list.innerHTML = "";
  for (const entity of entities) {
    const li = document.createElement("li");
    li.tabIndex = 0;
    li.role = "button";
    li.setAttribute("aria-label", `打开${ENTITY_TYPES[entity.type] || "设定对象"} ${entity.name}`);
    const dot = document.createElement("span");
    dot.className = "dot";
    dot.style.backgroundColor = TYPE_COLORS[entity.type] || "#9a9ca8";
    const name = document.createTextNode(entity.name);
    const type = document.createElement("span");
    type.className = "etype";
    type.textContent = ENTITY_TYPES[entity.type] || entity.type;
    li.append(dot, name, type);
    li.onclick = () => openWorkspaceResource({ kind: "entity", entity });
    li.onkeydown = (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        li.click();
      }
    };
    list.appendChild(li);
  }
  if (!entities.length) {
    const empty = document.createElement("li");
    empty.className = "dim workspace-tree-empty";
    empty.textContent = workspaceEntityFilter === "character" ? "还没有人物" : workspaceEntityFilter === "world" ? "还没有世界对象" : "还没有设定对象";
    list.appendChild(empty);
  }
}

function renderWorkspaceDock(state = workspaceStateSnapshot) {
  const findingCount = $("#findings")?.querySelectorAll(".finding").length || 0;
  const revision = state?.project?.workspace_revision ?? state?.workspace_revision;
  const taskStatus = narrativeState.busyTask ? "运行中" : narrativeState.status && narrativeState.status !== "idle" ? narrativeStatusLabel(narrativeState.status) : "空闲";
  $("#dock-problem-count") && ($("#dock-problem-count").textContent = String(findingCount));
  $("#workspace-tree-problem-count") && ($("#workspace-tree-problem-count").textContent = String(findingCount));
  $("#workspace-tree-tool-problem-count") && ($("#workspace-tree-tool-problem-count").textContent = String(findingCount));
  $("#dock-problem-summary") && ($("#dock-problem-summary").textContent = findingCount ? `${findingCount} 个问题待处理` : "尚未运行连续性审查");
  $("#dock-task-state") && ($("#dock-task-state").textContent = taskStatus);
  $("#workspace-tree-director-state") && ($("#workspace-tree-director-state").textContent = taskStatus);
  $("#dock-task-summary") && ($("#dock-task-summary").textContent = narrativeState.busyTask ? `当前任务：${narrativeState.busyTask}` : "没有正在运行的任务");
  $("#dock-output-detail") && ($("#dock-output-detail").textContent = revision == null ? "运行记录、图谱结果和导出状态会保留在当前项目中。" : `当前工作区 revision ${revision}，输出仍绑定当前 project_id。`);
  renderWorkspaceDiagnostics();
  renderWorkspaceControl(state);
}

function renderWorkspaceDiagnostics() {
  const list = $("#workspace-diagnostics-list");
  if (!list) return;
  const findings = [...document.querySelectorAll("#findings .finding")];
  const count = findings.length;
  $("#workspace-diagnostics-count") && ($("#workspace-diagnostics-count").textContent = String(count));
  $("#workspace-diagnostics-status") && ($("#workspace-diagnostics-status").textContent = count ? "需要复核" : "尚未运行");
  $("#workspace-diagnostics-chapter") && ($("#workspace-diagnostics-chapter").textContent = currentChapterId || "—");
  list.innerHTML = "";
  if (!count) {
    const empty = document.createElement("p");
    empty.className = "workspace-diagnostic-empty";
    empty.textContent = "运行 Story Test 后，问题和证据会显示在这里。";
    list.appendChild(empty);
    return;
  }
  findings.forEach((finding) => {
    const item = document.createElement("div");
    item.className = `finding ${[...finding.classList].filter((name) => name.startsWith("sev-")).join(" ")}`;
    item.textContent = finding.innerText;
    list.appendChild(item);
  });
}

function renderWorkspaceControl(state = workspaceStateSnapshot) {
  const projectTitle = state?.project?.title || "StoryOS Lite";
  const revision = state?.project?.workspace_revision ?? state?.workspace_revision;
  $("#workspace-control-project") && ($("#workspace-control-project").textContent = projectTitle);
  $("#workspace-control-revision") && ($("#workspace-control-revision").textContent = revision == null ? "工作区修订 —" : `工作区修订 ${revision}`);
}

function setWorkspaceDockPanel(panel) {
  if (!["problems", "tasks", "output", "control"].includes(panel)) return;
  workspaceDockPanel = panel;
  document.querySelectorAll("[data-workspace-panel]").forEach((tab) => {
    const active = tab.dataset.workspacePanel === panel;
    tab.classList.toggle("active", active);
    tab.setAttribute("aria-selected", String(active));
  });
  document.querySelectorAll("[data-workspace-panel-view]").forEach((view) => view.classList.toggle("hidden", view.dataset.workspacePanelView !== panel));
}

function workspaceQuickSwitcherEntries() {
  const chapter = workspaceStateSnapshot?.chapters?.find((item) => item.id === currentChapterId);
  const entries = [
    { id: "workspace-home", label: "故事空间", meta: "总览", kind: "document", view: "home" },
    { id: "current-chapter", label: chapter?.title || "当前章节", meta: "正文", kind: "document", view: "chapter" },
    { id: "story-settings", label: "故事设定", meta: "人物、世界与关系", kind: "document", view: "settings" },
    { id: "story-graph", label: "故事图谱", meta: "剧情结构", kind: "document", view: "graph" },
    { id: "story-test", label: "问题诊断", meta: "审查与版本", kind: "document", view: "diagnostics" },
    { id: "story-control", label: "Story Control", meta: "作者确认边界", kind: "document", view: "control" },
  ];
  (workspaceStateSnapshot?.chapters || []).forEach((item) => {
    entries.push({ id: `chapter:${item.id}`, label: item.title || item.id, meta: `${item.id} · 正文`, kind: "chapter", chapterId: item.id });
  });
  return entries;
}

function renderWorkspaceQuickSwitcher(query = "") {
  const list = $("#workspace-quick-switcher-list");
  if (!list) return;
  const normalized = query.trim().toLowerCase();
  workspaceQuickSwitcherItems = workspaceQuickSwitcherEntries().filter((item) => !normalized || `${item.label} ${item.meta}`.toLowerCase().includes(normalized));
  workspaceQuickSwitcherIndex = Math.min(workspaceQuickSwitcherIndex, Math.max(0, workspaceQuickSwitcherItems.length - 1));
  list.innerHTML = "";
  if (!workspaceQuickSwitcherItems.length) {
    const empty = document.createElement("div");
    empty.className = "workspace-quick-switcher-empty";
    empty.textContent = "没有匹配的故事文档";
    list.appendChild(empty);
    return;
  }
  workspaceQuickSwitcherItems.forEach((item, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `workspace-quick-switcher-item${index === workspaceQuickSwitcherIndex ? " active" : ""}`;
    button.setAttribute("role", "option");
    button.setAttribute("aria-selected", String(index === workspaceQuickSwitcherIndex));
    button.innerHTML = `<span>${escapeHTML(item.label)}</span><small>${escapeHTML(item.meta)}</small>`;
    button.onclick = () => activateWorkspaceQuickSwitcherItem(index);
    list.appendChild(button);
  });
}

function activateWorkspaceQuickSwitcherItem(index = workspaceQuickSwitcherIndex) {
  const item = workspaceQuickSwitcherItems[index];
  const dialog = $("#workspace-quick-switcher");
  if (!item) return;
  dialog?.close();
  if (item.kind === "chapter") {
    openChapter(item.chapterId).catch((error) => setStatus(`打开章节失败: ${error.message}`));
    return;
  }
  setDocumentView(item.view);
}

function openWorkspaceQuickSwitcher() {
  const dialog = $("#workspace-quick-switcher");
  const input = $("#workspace-quick-switcher-input");
  if (!dialog || !input) return;
  workspaceQuickSwitcherIndex = 0;
  input.value = "";
  renderWorkspaceQuickSwitcher();
  if (!dialog.open) dialog.showModal();
  requestAnimationFrame(() => input.focus());
}

function renderWorkspaceHome(state = workspaceStateSnapshot) {
  if (!state) return;
  const chapters = state.chapters || [];
  const entities = state.entities || [];
  const relations = state.relations || [];
  const activeChapter = chapters.find((item) => item.id === currentChapterId);
  const projectTitle = state.project?.title || "StoryOS Lite";
  $("#workspace-home-title") && ($("#workspace-home-title").textContent = `${projectTitle} · 故事空间`);
  $("#workspace-home-chapter-count") && ($("#workspace-home-chapter-count").textContent = String(chapters.length));
  $("#workspace-home-entity-count") && ($("#workspace-home-entity-count").textContent = String(entities.length));
  $("#workspace-home-relation-count") && ($("#workspace-home-relation-count").textContent = String(relations.length));
  $("#workspace-home-active-chapter") && ($("#workspace-home-active-chapter").textContent = activeChapter?.title || activeChapter?.id || "—");
  const revision = state.project?.workspace_revision ?? state.workspace_revision;
  $("#workspace-home-revision") && ($("#workspace-home-revision").textContent = revision == null ? "工作区修订 —" : `工作区修订 ${revision}`);
}

function workspaceSurfaceKind(ref) {
  if (!ref) return null;
  if (ref.kind === "entity") return "settings";
  if (ref.kind === "thread") return "graph";
  return ref.kind;
}

function setDocumentSurfaces(kind) {
  const surfaces = {
    home: "#workspace-home",
    chapter: "#chapter-surface",
    settings: "#story-settings-view",
    graph: "#workspace-graph-view",
    timeline: "#workspace-timeline-view",
    research: "#workspace-research-view",
    diagnostics: "#workspace-diagnostics-view",
    control: "#workspace-control-view",
    director: "#director-workspace",
  };
  Object.entries(surfaces).forEach(([surfaceKind, selector]) => {
    $(selector)?.classList.toggle("hidden", surfaceKind !== kind);
  });
}

function activateWorkspaceDocument(ref) {
  if (!ref) return false;
  workspaceDocuments = activateDocumentRef(workspaceDocuments, ref.id);
  activeDocumentId = ref.id;
  currentDocumentView = ref.kind;
  const surfaceKind = workspaceSurfaceKind(ref);
  setDocumentSurfaces(surfaceKind);
  if (surfaceKind !== "chapter") {
    semanticDocumentState = null;
    renderSemanticStatus();
  }
  if (surfaceKind === "home") renderWorkspaceHome();
  if (surfaceKind === "graph") {
    workspaceUiState = normalizeWorkspaceUiState({ ...workspaceUiState, rightOpen: true, focusMode: false }, { narrow: isNarrowWorkspace() });
    applyWorkspaceUiState();
    const graphInspector = $("#inspector-graph");
    if (graphInspector) graphInspector.open = true;
  }
  if (surfaceKind === "research") setWorkspaceDockPanel("output");
  if (surfaceKind === "diagnostics") renderWorkspaceDiagnostics();
  if (surfaceKind === "control") renderWorkspaceControl();
  updateDocumentTabs();
  return true;
}

function setDocumentView(view, options = {}) {
  const raw = documentRefForView(view, options);
  if (!raw) return false;
  const ref = ensureWorkspaceDocumentRef({
    ...raw,
    label: raw.label || (view === "chapter" ? workspaceStateSnapshot?.chapters?.find((item) => item.id === raw.chapterId)?.title : view),
  });
  activateWorkspaceDocument(ref);
  if (view === "chapter" && currentChapterId) analyzeCurrentChapterSemantics();
  if (view === "settings") {
    openStorySettings("overview").catch((error) => setStatus(`故事设定加载失败: ${error.message}`));
  }
  return true;
}

function setChapterContextExpanded(expanded) {
  const surface = $("#chapter-surface");
  const button = $("#btn-toggle-chapter-context");
  if (!surface || !button) return;
  const next = expanded === true;
  surface.classList.toggle("chapter-context-expanded", next);
  button.setAttribute("aria-expanded", String(next));
  button.textContent = next ? "收起信息" : "章节信息";
}

async function openWorkspaceDiagnostics() {
  await openWorkspaceChapter();
  if (!currentChapterId) return;
  setDocumentView("diagnostics");
  setStatus(`已打开 ${currentChapterId} 的问题诊断`);
}

async function openWorkspaceChapter() {
  const chapterId = currentChapterId || workspaceStateSnapshot?.chapters?.[0]?.id;
  if (!chapterId) {
    setDocumentView("home");
    setStatus("还没有章节，请先新建一个章节");
    return;
  }
  if (chapterId === currentChapterId) setDocumentView("chapter");
  else await openChapter(chapterId);
}

async function openWorkspaceGraph() {
  await openWorkspaceChapter();
  if (!currentChapterId) return;
  setDocumentView("graph");
  setStatus(`已打开 ${currentChapterId} 的关系图谱`);
}

function closeDocumentTab(documentId) {
  const target = documentRefForId(documentId);
  if (!target || target.closable === false) return;
  const result = closeDocumentRef(workspaceDocuments, documentId);
  workspaceDocuments = result.documents;
  if (documentId === activeDocumentId && result.activeId) {
    const fallback = fallbackWorkspaceDocumentView(documentId) || documentRefForId(result.activeId);
    activateWorkspaceDocument(fallback);
  } else {
    updateDocumentTabs();
    setStatus(`已关闭${target.label}标签`);
  }
}

function openWorkspaceTabViews() {
  return workspaceDocuments.map((document) => document.id);
}

function fallbackWorkspaceDocumentView(closingId) {
  const openIds = openWorkspaceTabViews().filter((id) => id !== closingId);
  const preferred = openIds.find((id) => id.startsWith("chapter:")) || openIds.find((id) => id === "home") || openIds[0];
  return documentRefForId(preferred);
}

function cycleWorkspaceDocument(direction = 1) {
  const ids = openWorkspaceTabViews();
  if (!ids.length) return;
  const currentIndex = Math.max(0, ids.indexOf(activeDocumentId));
  const nextIndex = (currentIndex + direction + ids.length) % ids.length;
  const ref = documentRefForId(ids[nextIndex]);
  if (ref?.kind === "chapter") openChapter(ref.chapterId).catch((error) => setStatus(`打开章节失败: ${error.message}`));
  else if (ref) activateWorkspaceDocument(ref);
}

async function createWorkspaceDocument() {
  await newChapter();
}

function openDirectorDocument(trigger = $("#btn-open-director")) {
  const returnFocus = isNarrowWorkspace() ? $("#btn-toggle-left") : trigger;
  if (isNarrowWorkspace()) {
    workspaceReturnFocus = returnFocus;
    updateWorkspaceUiState({ ...workspaceUiState, leftOpen: false, rightOpen: false, narrowSurface: null, focusMode: false });
  }
  setDocumentView("director");
  openDirectorWorkspace({ returnFocus });
  if (isNarrowWorkspace()) requestAnimationFrame(() => { $("#layout").scrollLeft = 0; });
}

function openWorkspaceResource(resource) {
  const kind = typeof resource === "string" ? resource : resource?.kind;
  if (kind === "chapter") {
    setWorkspacePane("chapters");
    return openChapter(resource.chapterId);
  }
  if (kind === "entity") {
    setWorkspacePane("entities");
    const entity = resource.entity || workspaceStateSnapshot?.entities?.find((item) => item.id === resource.entityId);
    if (!entity) return Promise.resolve(false);
    const ref = ensureWorkspaceDocumentRef({ id: `entity:${entity.id}`, kind: "entity", entityId: entity.id, label: entity.name });
    storySettingsFocusEntityId = entity.id;
    return openStorySettings("characters", { ref }).then(() => {
      setStatus(`已打开人物：${entity.name}`);
      return true;
    });
  }
  if (kind === "control") {
    setWorkspacePane("review");
    setDocumentView("control");
    setStatus("已打开 Story Control");
    return Promise.resolve(true);
  }
  if (kind === "threads") {
    setWorkspacePane("graph");
    const ref = ensureWorkspaceDocumentRef({ id: "threads", kind: "thread", label: "伏笔与证据" });
    activateWorkspaceDocument(ref);
    const threads = $("#inspector-threads");
    if (threads) threads.open = true;
    requestAnimationFrame(() => $("#inspector-threads")?.scrollIntoView({ behavior: "smooth", block: "start" }));
    setStatus("已打开伏笔与证据");
    return Promise.resolve(true);
  }
  if (kind === "timeline") {
    setWorkspacePane("graph");
    const ref = ensureWorkspaceDocumentRef({ id: "timeline", kind: "timeline", label: "时间线" });
    activateWorkspaceDocument(ref);
    setStatus("时间线已打开，当前项目还没有可展示的时间线数据");
    return Promise.resolve(true);
  }
  if (kind === "research") {
    setWorkspacePane("research");
    const ref = ensureWorkspaceDocumentRef({ id: "research", kind: "research", label: "研究资料" });
    activateWorkspaceDocument(ref);
    setStatus("研究资料入口已打开，当前项目还没有导入资料");
    return Promise.resolve(true);
  }
  return Promise.resolve(false);
}

function openWorkspaceTreeResource(resource) {
  return openWorkspaceResource(resource).catch((error) => setStatus(`打开资源失败: ${error.message}`));
}

function setSaveState(label, tone = "") {
  const indicator = $("#save-state");
  indicator.textContent = label;
  indicator.className = `save-state${tone ? ` ${tone}` : ""}`;
}

function persistWorkspaceUiState() {
  try {
    globalThis.localStorage?.setItem(WORKSPACE_UI_STORAGE_KEY, JSON.stringify(workspaceUiState));
  } catch (_) {
    // Layout preferences are optional and must not block writing.
  }
}

function restoreWorkspaceUiState() {
  try {
    const saved = globalThis.localStorage?.getItem(WORKSPACE_UI_STORAGE_KEY);
    if (saved) workspaceUiState = createWorkspaceUiState(JSON.parse(saved));
  } catch (_) {
    workspaceUiState = createWorkspaceUiState();
  }
}

function applyWorkspaceUiState() {
  const layout = $("#layout");
  if (!layout) return;
  layout.classList.toggle("left-rail-closed", !workspaceUiState.leftOpen);
  layout.classList.toggle("right-rail-closed", !workspaceUiState.rightOpen);
  layout.classList.toggle("focus-mode", workspaceUiState.focusMode);
  layout.classList.toggle(
    "drawer-open",
    isNarrowWorkspace() && !workspaceUiState.focusMode && (workspaceUiState.leftOpen || workspaceUiState.rightOpen),
  );
  const drawerOpen = isNarrowWorkspace() && !workspaceUiState.focusMode && (workspaceUiState.leftOpen || workspaceUiState.rightOpen);
  const scrim = $("#workspace-scrim");
  scrim?.setAttribute("aria-hidden", String(!drawerOpen));
  if (scrim) scrim.tabIndex = drawerOpen ? 0 : -1;
  document.body.classList.toggle("focus-mode", workspaceUiState.focusMode);

  const left = $("#left");
  const right = $("#right");
  const leftHidden = !workspaceUiState.leftOpen;
  const rightHidden = !workspaceUiState.rightOpen;
  const syncRail = (rail, hidden, trigger) => {
    if (!rail) return;
    if (hidden && rail.contains(document.activeElement)) trigger?.focus();
    rail.inert = hidden;
    rail.setAttribute("aria-hidden", String(hidden));
  };
  syncRail(left, leftHidden, $("#btn-toggle-left"));
  syncRail(right, rightHidden, $("#btn-toggle-right"));
  const center = $("#center");
  if (center) center.inert = drawerOpen;
  if (drawerOpen) {
    const activeRail = workspaceUiState.leftOpen ? left : right;
    const firstFocusable = activeRail?.querySelector("button:not([disabled]), a[href], input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex='-1'])");
    if (activeRail && !activeRail.contains(document.activeElement)) firstFocusable?.focus();
  } else if (workspaceReturnFocus && document.contains(workspaceReturnFocus)) {
    workspaceReturnFocus.focus();
    workspaceReturnFocus = null;
  }

  const leftButton = $("#btn-toggle-left");
  const rightButton = $("#btn-toggle-right");
  const focusButton = $("#btn-focus-mode");
  leftButton?.setAttribute("aria-expanded", String(workspaceUiState.leftOpen));
  leftButton?.setAttribute("aria-label", workspaceUiState.leftOpen ? "隐藏故事导航" : "显示故事导航");
  rightButton?.setAttribute("aria-expanded", String(workspaceUiState.rightOpen));
  rightButton?.setAttribute("aria-label", workspaceUiState.rightOpen ? "隐藏上下文检查器" : "显示上下文检查器");
  focusButton?.setAttribute("aria-pressed", String(workspaceUiState.focusMode));
  focusButton?.setAttribute("aria-label", workspaceUiState.focusMode ? "退出专注模式" : "进入专注模式");
  if (focusButton) focusButton.textContent = workspaceUiState.focusMode ? "退出专注" : "专注";
}

function updateWorkspaceUiState(next) {
  workspaceUiState = normalizeWorkspaceUiState(next, { narrow: isNarrowWorkspace() });
  applyWorkspaceUiState();
  persistWorkspaceUiState();
}

function workspaceDrawerFocusables() {
  const rail = workspaceUiState.leftOpen ? $("#left") : workspaceUiState.rightOpen ? $("#right") : null;
  if (!rail) return [];
  const trigger = workspaceUiState.leftOpen ? $("#btn-toggle-left") : $("#btn-toggle-right");
  return [
    ...rail.querySelectorAll("button:not([disabled]), a[href], input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex='-1'])"),
    trigger,
  ].filter(Boolean);
}

function isNarrowWorkspace() {
  return globalThis.matchMedia?.("(max-width: 820px)")?.matches === true;
}

function persistInspectorSectionState() {
  try {
    globalThis.localStorage?.setItem(INSPECTOR_SECTIONS_STORAGE_KEY, JSON.stringify(inspectorSectionState));
  } catch (_) {
    // Inspector preferences are optional and must not block writing.
  }
}

function restoreInspectorSectionState() {
  try {
    const saved = globalThis.localStorage?.getItem(INSPECTOR_SECTIONS_STORAGE_KEY);
    if (saved) inspectorSectionState = createInspectorSectionState(JSON.parse(saved));
  } catch (_) {
    inspectorSectionState = createInspectorSectionState();
  }
}

function applyInspectorSectionState() {
  document.querySelectorAll("#right details.inspector-section").forEach((section) => {
    const sectionId = section.id.replace(/^inspector-/, "");
    const expanded = inspectorSectionState[sectionId] === true;
    section.open = expanded;
    section.querySelector("summary")?.setAttribute("aria-expanded", String(expanded));
  });
}

function bindInspectorSectionControls() {
  document.querySelectorAll("#right details.inspector-section").forEach((section) => {
    section.addEventListener("toggle", () => {
      const sectionId = section.id.replace(/^inspector-/, "");
      inspectorSectionState = setInspectorSectionExpanded(inspectorSectionState, sectionId, section.open);
      section.querySelector("summary")?.setAttribute("aria-expanded", String(section.open));
      persistInspectorSectionState();
    });
  });
}

function syncWorkspaceDocumentState(documentRefId) {
  const documentState = editorDocumentStore.get(documentRefId);
  if (!documentState) return;
  workspaceDocumentState.set(documentRefId, {
    ...(workspaceDocumentState.get(documentRefId) || {}),
    dirty: documentState.dirty || documentState.saving,
    saving: documentState.saving,
    error: documentState.saveError,
    selectionStart: documentState.viewState.selectionStart,
    selectionEnd: documentState.viewState.selectionEnd,
    scrollTop: documentState.viewState.scrollTop,
  });
  updateDocumentTabs();
}

function rememberEditorViewState(viewState = editorAdapter?.getViewState?.()) {
  if (!currentChapterId || !viewState) return;
  const refId = documentRefIdForChapter(currentChapterId);
  if (editorDocumentStore.has(refId)) editorDocumentStore.setViewState(refId, viewState);
  syncWorkspaceDocumentState(refId);
  renderEditorToolbar();
}

function cacheCurrentChapterSnapshot(viewState = editorAdapter?.getViewState?.()) {
  if (!currentChapterId) return null;
  const refId = documentRefIdForChapter(currentChapterId);
  const snapshot = chapterSnapshot();
  if (!editorDocumentStore.has(refId)) {
    editorDocumentStore.open({
      documentRefId: refId,
      chapterId: currentChapterId,
      snapshot,
      sourceRevision: currentChapterRevisionId,
      viewState,
    });
  } else {
    const current = editorDocumentStore.get(refId);
    if (JSON.stringify(current.snapshot) !== JSON.stringify(snapshot)) {
      editorDocumentStore.update(refId, snapshot, viewState, { compositionActive: editorCompositionActive });
    } else {
      editorDocumentStore.setViewState(refId, viewState);
    }
  }
  syncWorkspaceDocumentState(refId);
  return editorDocumentStore.get(refId);
}

function markChapterDirty({ viewState } = {}) {
  if (!currentChapterId || narrativeApplyBusy) return;
  cacheCurrentChapterSnapshot(viewState);
  editorSession.edit(chapterSnapshot());
  if (autosaveTimer) clearTimeout(autosaveTimer);
  if (editorCompositionActive) return;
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

function chapterSnapshot() {
  return {
    id: currentChapterId,
    title: $("#f-title").value,
    pov: $("#f-pov").value,
    pov_entity_id: currentChapterPovEntityId,
    status: $("#f-status").value,
    objective: $("#c-objective").value,
    forbidden: $("#c-forbidden").value,
    body: editorAdapter?.getText?.() ?? $("#editor").value,
  };
}

const editorSession = createEditorSession({
  persist: async (snapshot) => {
    const previousRevision = currentChapterRevisionId;
    const result = await post("/api/chapter/save", snapshot);
    if (snapshot.id === currentChapterId) {
      currentChapterRevisionId = result?.id || result?.current_revision_id || result?.revision?.id || currentChapterRevisionId;
      if (currentAudit && currentAudit.revisionId === previousRevision && currentChapterRevisionId !== previousRevision) currentAudit = null;
      scheduleSemanticAnalysis();
    }
    return result;
  },
  onState: (state) => {
    if (state.saving) setSaveState("保存中");
    else if (state.error) setSaveState("保存失败", "error");
    else if (state.dirty) setSaveState("未保存", "dirty");
    else if (state.chapterId) setSaveState("已保存");
    if (state.chapterId) {
      const id = documentRefIdForChapter(state.chapterId);
      const documentState = editorDocumentStore.get(id);
      if (documentState) {
        const clean = !state.dirty && !state.saving;
        editorDocumentStore.set(id, {
          ...documentState,
          dirty: state.dirty || state.saving,
          saving: state.saving,
          saveError: state.error,
          committedSnapshot: clean ? documentState.snapshot : documentState.committedSnapshot,
          savedVersion: clean ? documentState.editVersion : documentState.savedVersion,
          sourceRevision: clean ? currentChapterRevisionId || documentState.sourceRevision : documentState.sourceRevision,
        });
      }
      syncWorkspaceDocumentState(id);
    }
  },
});

function editorIsDirty() {
  const state = editorSession.getState();
  return state.dirty || state.saving;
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

function closeSetupPickers() {
  setupPickers.forEach((picker) => picker.close());
  setupPickers = new Map();
}

function setupPickerValue(root) {
  const picker = root ? setupPickers.get(root) : null;
  const selected = picker?.selected;
  return {
    entity_id: selected?.id || "",
    name: selected?.name || selected?.label || picker?.input?.value?.trim() || "",
  };
}

function mountSetupPicker(root, selected = {}) {
  const picker = new EntityPicker(root, {
    types: ["character"],
    placeholder: "搜索人物名称、别名或定义",
    fetchOptions: async (query, types) => {
      const params = new URLSearchParams({ query, status: "active", limit: "50" });
      if (types?.length) params.set("types", types.join(","));
      return api(`/api/entities?${params}`);
    },
  });
  if (selected.name) picker.input.value = selected.name;
  if (selected.entity_id) {
    picker.choose({ id: selected.entity_id, name: selected.name, label: selected.name, type: "character" });
  }
  setupPickers.set(root, picker);
  return picker;
}

function mountChapterPovPicker(selected = {}) {
  const root = $("#f-pov-picker");
  if (!root) return null;
  if (!chapterPovPicker) {
    chapterPovPicker = new EntityPicker(root, {
      types: ["character"],
      placeholder: "搜索 POV 人物",
      fetchOptions: async (query, types) => {
        const params = new URLSearchParams({ query, status: "active", limit: "50" });
        if (types?.length) params.set("types", types.join(","));
        return api(`/api/entities?${params}`);
      },
      onChange: (entity) => {
        currentChapterPovEntityId = entity?.id || null;
        $("#f-pov").value = entity?.name || entity?.label || "";
        markChapterDirty();
      },
    });
  }
  chapterPovPicker.selected = selected.entity_id
    ? { id: selected.entity_id, name: selected.name || "", label: selected.name || "", type: "character" }
    : null;
  chapterPovPicker.input.value = selected.name || "";
  if (selected.entity_id) chapterPovPicker.input.dataset.entityId = selected.entity_id;
  else delete chapterPovPicker.input.dataset.entityId;
  currentChapterPovEntityId = selected.entity_id || null;
  $("#f-pov").value = selected.name || "";
  return chapterPovPicker;
}

function setSetupFeedback(message, tone = "") {
  const box = $("#setup-feedback");
  box.textContent = message;
  box.className = `setup-feedback${tone ? ` ${tone}` : ""}`;
}

function showWorkspaceSurface() {
  setupActive = false;
  $("#onboarding-view").classList.add("hidden");
  $("#settings-view").classList.add("hidden");
  $("#layout").classList.remove("hidden");
  $("#workspace-dock")?.classList.remove("hidden");
  $("#footer-actions").classList.remove("hidden");
  $("#btn-open-setup")?.classList.remove("hidden");
}

function showOnboardingSurface() {
  setupActive = true;
  $("#onboarding-view").classList.remove("hidden");
  $("#settings-view").classList.add("hidden");
  $("#story-settings-view").classList.add("hidden");
  $("#layout").classList.add("hidden");
  $("#workspace-dock")?.classList.add("hidden");
  $("#footer-actions").classList.add("hidden");
  $("#btn-open-setup")?.classList.add("hidden");
}

function showStorySettingsSurface() {
  showWorkspaceSurface();
  $("#story-settings-view").classList.remove("hidden");
  $("#btn-settings")?.setAttribute("aria-expanded", "false");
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
  closeSetupPickers();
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
    const relationRows = setupDraft.relations.map((relation, index) => `<div class="setup-relation-row" data-relation-index="${index}">
      <div class="setup-entity-picker" data-setup-picker="relation-from" aria-label="关系主体"></div><span class="setup-arrow">→</span><div class="setup-entity-picker" data-setup-picker="relation-to" aria-label="关系客体"></div>
      <input data-field="type" value="${escapeHTML(relation.type || "")}" placeholder="关系类型，例如：怀疑">
      <input data-field="tension" value="${escapeHTML(relation.tension || "")}" placeholder="当前张力">
      <button type="button" class="ghost setup-remove" data-remove-relation="${index}">移除</button>
    </div>`).join("");
    const chapter = setupDraft.first_chapter;
    content.innerHTML = setupStepHeader(4, "准备第一次写作", "关系给出张力，首章契约给出方向。") +
      `<section class="setup-subsection"><div class="setup-subsection-heading"><h3>人物关系</h3><span>只记录当前有效的关系</span></div><div id="setup-relation-list">${relationRows}</div><button type="button" id="btn-add-relation" class="ghost setup-add">＋ 添加关系</button></section>` +
      `<section class="setup-subsection"><div class="setup-subsection-heading"><h3>首章契约</h3><span>写作时仍可继续修改</span></div><div class="setup-form-grid setup-form-grid--compact">` +
      setupField({ id: "setup-chapter-title", label: "章节标题", value: chapter.title, placeholder: "例如：雨夜来客" }) +
      `<label class="setup-field"><span>本章 POV</span><div class="setup-entity-picker" data-setup-picker="chapter-pov" aria-label="本章 POV"></div><small>使用稳定人物引用，改名后仍指向同一对象。</small></label>` +
      setupField({ id: "setup-chapter-objective", label: "章节目标", value: chapter.objective, placeholder: "本章结束时，故事必须发生什么？", multiline: true }) +
      setupField({ id: "setup-chapter-conflict", label: "主要阻力", value: chapter.conflict, placeholder: "谁或什么在阻止他？", multiline: true }) +
      setupField({ id: "setup-chapter-forbidden", label: "禁止事项", value: chapter.forbidden, placeholder: "逗号分隔，例如：主角不能知道真相" , multiline: true }) +
      setupField({ id: "setup-chapter-exit", label: "结尾状态", value: chapter.exit_state, placeholder: "这一章结束后，局面发生什么变化？", multiline: true }) +
      `</div></section><p class="setup-tip">完成后会创建一份空白首章草稿，正文仍由你自己决定从哪里开始。</p>`;
    content.querySelectorAll("[data-setup-picker]").forEach((root) => {
      const row = root.closest("[data-relation-index]");
      if (root.dataset.setupPicker === "chapter-pov") {
        mountSetupPicker(root, { entity_id: chapter.pov_entity_id, name: chapter.pov || profile.pov });
      } else {
        const relation = setupDraft.relations[Number(row?.dataset.relationIndex)];
        const key = root.dataset.setupPicker === "relation-from" ? "from" : "to";
        mountSetupPicker(root, { entity_id: relation?.[`${key}_entity_id`], name: relation?.[key] });
      }
    });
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
      const index = Number(item.dataset.characterIndex);
      const character = { entity_id: setupDraft.characters[index]?.entity_id || "" };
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
      const from = setupPickerValue(item.querySelector('[data-setup-picker="relation-from"]'));
      const to = setupPickerValue(item.querySelector('[data-setup-picker="relation-to"]'));
      relation.from_entity_id = from.entity_id;
      relation.to_entity_id = to.entity_id;
      relation.from = from.name;
      relation.to = to.name;
      return relation;
    }).filter((relation) => Object.values(relation).some(Boolean));
    const pov = setupPickerValue(document.querySelector('[data-setup-picker="chapter-pov"]'));
    setupDraft.first_chapter = {
      title: value("#setup-chapter-title"), pov: pov.name, pov_entity_id: pov.entity_id,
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
      pov_entity_id: chapter.pov_entity_id || setupDraft.characters.find((character) => character.entity_id)?.entity_id,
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
  const preserveSettings = !$("#settings-view").classList.contains("hidden");
  const preserveStorySettings = !$("#story-settings-view").classList.contains("hidden");
  const state = await api("/api/state");
  workspaceStateSnapshot = state;
  INITIAL_DOCUMENT_REFS.forEach((ref) => ensureWorkspaceDocumentRef(ref));
  (state.chapters || []).forEach((chapter) => {
    const existing = documentRefForId(documentRefIdForChapter(chapter.id));
    if (existing) {
      workspaceDocuments = upsertDocumentRef(workspaceDocuments, { ...existing, label: chapter.title || chapter.id });
    }
  });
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
    li.onclick = () => openWorkspaceResource({ kind: "chapter", chapterId: ch.id });
    list.appendChild(li);
  }

  renderWorkspaceExplorer(state);
  renderWorkspaceHome(state);
  updateDocumentTabs();
  if (currentChapterId) scheduleSemanticAnalysis();
  if (state.setup?.needs_onboarding) {
    await prepareOnboarding(state);
  } else {
    if (!preserveSettings && !preserveStorySettings) showWorkspaceSurface();
    if (preserveStorySettings) loadStorySettings().catch((error) => setStorySettingsFeedback(`设定刷新失败：${error.message}`, "error"));
    if (!currentChapterId && state.chapters.length) {
      await openChapter(state.chapters[0].id);
    }
  }
}

async function openChapter(id) {
  if (narrativeApplyBusy) {
    showApplyMessage("正在接受草稿，请等待本章更新完成后再切换章节。");
    return false;
  }
  const token = ++navigationToken;
  const before = editorSession.getState();
  const originChapterId = currentChapterId;
  if (currentChapterId) {
    cacheCurrentChapterSnapshot(editorAdapter?.getViewState?.());
  }
  if (currentChapterId && (currentChapterId !== id || before.dirty || before.saving)) {
    if (before.dirty && !confirm("当前章节有未保存内容，先保存后再切换？")) return false;
    try {
      await editorSession.flush();
    } catch (error) {
      setStatus(`保存失败，未切换章节：${error.message}`);
      return false;
    }
  }
  const stableVersion = editorSession.getState().editVersion;
  const ch = await api(`/api/chapter?id=${encodeURIComponent(id)}`);
  if (token !== navigationToken) return false;
  const after = editorSession.getState();
  if (originChapterId === currentChapterId && (after.dirty || after.editVersion !== stableVersion)) {
    setStatus("保存后又有新修改，已停留在当前章节");
    return false;
  }
  if (currentChapterId !== ch.id) currentAudit = null;
  currentChapterId = ch.id;
  currentChapterRevisionId = ch.current_revision_id || ch.revision || null;
  const chapterRef = ensureWorkspaceDocumentRef({
    id: documentRefIdForChapter(ch.id),
    kind: "chapter",
    chapterId: ch.id,
    label: ch.title || ch.id,
  });
  const serverSnapshot = {
    id: ch.id,
    title: ch.title,
    pov: ch.pov,
    pov_entity_id: ch.pov_entity_id || null,
    status: ch.status,
    objective: ch.objective || "",
    forbidden: ch.forbidden || "",
    body: ch.body || "",
  };
  let documentState = editorDocumentStore.get(chapterRef.id);
  if (!documentState) {
    documentState = editorDocumentStore.open({
      documentRefId: chapterRef.id,
      chapterId: ch.id,
      snapshot: serverSnapshot,
      sourceRevision: currentChapterRevisionId,
    });
  } else if (!documentState.dirty && documentState.sourceRevision !== currentChapterRevisionId) {
    documentState = editorDocumentStore.replace(chapterRef.id, serverSnapshot, { sourceRevision: currentChapterRevisionId });
  }
  activateWorkspaceDocument(chapterRef);
  const snapshot = documentState.snapshot;
  $("#f-title").value = snapshot.title || "";
  mountChapterPovPicker({ entity_id: snapshot.pov_entity_id, name: snapshot.pov });
  $("#f-status").value = snapshot.status || "draft";
  $("#c-objective").value = snapshot.objective || "";
  $("#c-forbidden").value = snapshot.forbidden || "";
  editorAdapter?.setDocument(snapshot, documentState.viewState);
  editorAdapter?.setDisabled(false);
  $("#chapter-meta").classList.remove("hidden");
  $("#editor-toolbar").classList.remove("hidden");
  $("#contract-bar").classList.remove("hidden");
  setChapterContextExpanded(false);
  if (autosaveTimer) clearTimeout(autosaveTimer);
  editorCompositionActive = false;
  editorSession.replaceContext(ch.id, snapshot);
  if (documentState.dirty) editorSession.edit(snapshot);
  semanticDocumentState = null;
  analyzeCurrentChapterSemantics();
  syncWorkspaceDocumentState(chapterRef.id);
  const no = parseInt(id.split("-")[1], 10);
  if (!Number.isNaN(no)) $("#graph-chapter").value = no;
  setStatus(`已打开 ${ch.id}`);
  updateWordCount();
  loadSummary().catch((error) => setStatus("摘要加载失败: " + error.message));
  document.querySelectorAll("#chapter-list li").forEach((li) =>
    li.classList.toggle("active", li.dataset.id === id));
  renderWorkspaceExplorer(workspaceStateSnapshot);
  renderWorkspaceHome(workspaceStateSnapshot);
  updateDocumentTabs();
  requestAnimationFrame(() => editorAdapter?.setDocument(snapshot, documentState.viewState));
  loadCards().catch(() => {});
  restoreNarrativeDirector(ch).catch((error) => setStatus("叙事会话恢复失败: " + error.message));
  loadAuditProposals(currentChapterRevisionId).catch(() => {});
  refreshGraph().catch(() => {});
  return true;
}

function saveChapter({ automatic = false } = {}) {
  const state = editorSession.getState();
  if (!currentChapterId || (automatic && !state.dirty)) return Promise.resolve();
  const chapterId = currentChapterId;
  return editorSession.flush().then(() => {
    if (editorSession.getState().chapterId === chapterId && !editorSession.getState().dirty) {
      if (autosaveTimer) clearTimeout(autosaveTimer);
      const item = [...document.querySelectorAll("#chapter-list li")].find((entry) => entry.dataset.id === chapterId);
      if (item) {
        const titleNode = [...item.childNodes].find((node) => node.nodeType === Node.TEXT_NODE);
        if (titleNode) titleNode.textContent = $("#f-title").value || "未命名";
        const statusChip = item.querySelector(".chip");
        if (statusChip) statusChip.textContent = $("#f-status").value;
      }
      const documentRef = documentRefForId(documentRefIdForChapter(chapterId));
      if (documentRef) {
        workspaceDocuments = upsertDocumentRef(workspaceDocuments, {
          ...documentRef,
          label: $("#f-title").value || "未命名",
        });
      }
      updateDocumentTabs();
      setStatus(`${automatic ? "已自动保存" : "已保存"} ${chapterId} · ${new Date().toLocaleTimeString()}`);
    }
  });
}

async function newChapter() {
  if (narrativeApplyBusy) {
    showApplyMessage("正在接受草稿，请等待本章更新完成后再新建章节。");
    return false;
  }
  if (editorIsDirty()) await saveChapter();
  const title = prompt("章节标题", "未命名章节");
  if (title === null) return;
  const pov = prompt("POV 角色 (可留空)", "") || "";
  const ch = await post("/api/chapter/new", { title, pov });
  await refreshState();
  await openChapter(ch.id);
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
  currentSettings = { ...data };
  renderSettingsMode();
  renderSettingsStorage(data, currentRagSettings);
  $("#settings-key-status").textContent = data.has_api_key
    ? `已保存 Key：${data.api_key_hint} · 留空可保持不变`
    : "当前未配置 Key。";
  setSettingsFeedback("");
}

function renderSettingsMode() {
  const data = currentSettings || {};
  const configured = Boolean(data.base_url && data.model);
  const status = data.demo_mode
    ? "演示模式"
    : data.model_status === "available"
      ? "连接可用"
      : data.model_status === "failed"
        ? "连接失败"
        : !configured
          ? "未配置模型"
          : data.has_api_key
            ? "模型已配置 · 未测试"
            : "本地模型 · 未测试";
  $("#settings-mode").textContent = status;
  $("#settings-mode").className = `settings-state${configured && !data.demo_mode ? " ready" : ""}`;
}

function renderRagSettings(data) {
  $("#settings-rag-enabled").checked = data.enabled !== false;
  $("#settings-rag-mode").value = data.mode || "auto";
  $("#settings-rag-profile").value = data.profile || "local-lite";
  $("#settings-rag-model").value = data.model || "";
  $("#settings-rag-dimensions").value = data.dimensions || 1024;
  $("#settings-rag-base-url").value = data.base_url || "";
  $("#settings-rag-model-path").value = data.model_path || "";
  $("#settings-rag-reranker").value = data.reranker_model || "";
  $("#settings-rag-api-key").value = "";
  ragSettingsClearKey = false;
  currentRagSettings = { ...data };
  renderRagSettingsMode();
  renderSettingsStorage(currentSettings, currentRagSettings);
  $("#settings-rag-key-status").textContent = data.has_api_key
    ? `已保存 Key：${data.api_key_hint} · 留空可保持不变`
    : "当前未配置 Key。";
}

function renderSettingsStorage(modelData = {}, ragData = {}) {
  modelData = modelData || {};
  ragData = ragData || {};
  const modelScope = modelData.storage_scope === "project" ? "项目" : "当前进程";
  const ragScope = ragData.storage_scope === "project" ? "项目" : "当前进程";
  const modelSecret = modelData.secret_storage || "process-memory";
  const ragSecret = ragData.secret_storage || "process-memory";
  const durable = modelSecret !== "process-memory" && ragSecret !== "process-memory";
  $("#settings-storage-summary").textContent = `非敏感模型与 RAG 设置分别保存到${modelScope}；API Key 使用本机安全存储。`;
  $("#settings-storage-detail").textContent = durable
    ? `模型 Key：${modelSecret} · RAG Key：${ragSecret}。Key 不会进入正典快照、导出 ZIP 或项目数据库。`
    : `模型 Key：${modelSecret} · RAG Key：${ragSecret}。当前至少一个密钥库不可用，相关 Key 仅保留在当前进程；不会进入正典快照、导出 ZIP 或项目数据库。`;
}

function renderRagSettingsMode() {
  const data = currentRagSettings || {};
  const mode = data.mode === "cloud" ? "云端" : data.mode === "local" ? "本地" : "自动 · 本地优先";
  const status = data.demo_mode
    ? "演示模式"
    : data.rag_status === "available"
      ? `${mode} · 连接可用`
      : data.rag_status === "failed"
        ? `${mode} · 连接失败`
        : data.rag_status === "disabled"
          ? "已关闭"
          : data.rag_status === "cloud_unverified"
            ? "云端 · 未测试"
            : data.rag_status === "unconfigured"
              ? "云端 · 未配置"
              : `${mode} · 未测试`;
  $("#settings-rag-mode-status").textContent = status;
  $("#settings-rag-mode-status").className = `settings-state${data.rag_status === "available" && !data.demo_mode ? " ready" : ""}`;
}

function renderRagIndexStatus(data) {
  const active = data?.index?.active;
  const building = data?.index?.building;
  const status = $("#settings-rag-index-status");
  if (building && active) {
    status.textContent = `重建中 · 当前 ${active.chunk_count} 个片段可用`;
    status.className = "settings-rag-index-status building";
    return;
  }
  if (building) {
    status.textContent = `正在重建 · 已处理 ${building.chunk_count} 个片段`;
    status.className = "settings-rag-index-status building";
    return;
  }
  if (!active) {
    status.textContent = "尚未建立，当前使用确定性检索";
    status.className = "settings-rag-index-status";
    return;
  }
  if (active.stale) {
    status.textContent = `需要重建 · ${active.chunk_count} 个片段 · 内容已变化`;
    status.className = "settings-rag-index-status stale";
    return;
  }
  status.textContent = `${active.chunk_count} 个片段 · ${active.model} · 已就绪`;
  status.className = "settings-rag-index-status ready";
}

function loadRagRebuildJobId() {
  try {
    return globalThis.localStorage?.getItem(RAG_REBUILD_JOB_STORAGE_KEY) || "";
  } catch (_) {
    return "";
  }
}

function persistRagRebuildJobId(jobId) {
  ragRebuildJobId = jobId || null;
  try {
    if (ragRebuildJobId) globalThis.localStorage?.setItem(RAG_REBUILD_JOB_STORAGE_KEY, ragRebuildJobId);
    else globalThis.localStorage?.removeItem(RAG_REBUILD_JOB_STORAGE_KEY);
  } catch (_) {
    // Recovery is best effort; the current page still tracks the live job.
  }
  renderRagRebuildControls();
}

function persistRagRebuildRetryJobId(jobId) {
  ragRebuildRetryJobId = jobId || null;
  try {
    if (ragRebuildRetryJobId) globalThis.localStorage?.setItem(RAG_REBUILD_RETRY_STORAGE_KEY, ragRebuildRetryJobId);
    else globalThis.localStorage?.removeItem(RAG_REBUILD_RETRY_STORAGE_KEY);
  } catch (_) {
    // Recovery is best effort; the current page still tracks the retry action.
  }
  renderRagRebuildControls();
}

function renderRagRebuildControls() {
  const rebuild = $("#btn-rebuild-rag-index");
  const cancel = $("#btn-cancel-rag-index");
  const retry = $("#btn-retry-rag-index");
  if (!rebuild || !cancel || !retry) return;
  const running = Boolean(ragRebuildJobId);
  rebuild.disabled = running;
  rebuild.textContent = running ? "重建中" : "重建索引";
  cancel.classList.toggle("hidden", !running);
  cancel.disabled = false;
  retry.classList.toggle("hidden", running || !ragRebuildRetryJobId);
  retry.disabled = false;
}

function renderRagRebuildProgress(progress) {
  const completed = Number(progress?.completed);
  const total = Number(progress?.total);
  if (!Number.isFinite(completed) || !Number.isFinite(total)) return;
  const status = $("#settings-rag-index-status");
  if (!status) return;
  status.textContent = `重建中 · 已处理 ${completed}/${total} 个片段`;
  status.className = "settings-rag-index-status building";
}

async function watchRagRebuild(jobId) {
  const pollToken = ++ragRebuildPollToken;
  let job = null;
  for (let attempt = 0; attempt < 120; attempt += 1) {
    if (attempt) await new Promise((resolve) => setTimeout(resolve, 250));
    const jobResponse = await api(`/api/narrative/jobs/${encodeURIComponent(jobId)}`);
    job = jobResponse.job || jobResponse;
    if (pollToken !== ragRebuildPollToken) return job;
    if (job?.status === "running" || job?.status === "queued") {
      try {
        const events = await api(`/api/narrative/jobs/${encodeURIComponent(jobId)}/events?after=0`);
        const progress = [...(events.events || [])].reverse().find((event) => event.event_type === "progress")?.payload;
        renderRagRebuildProgress(progress);
      } catch (_) {
        // A status poll remains enough to recover the task if event replay is unavailable.
      }
      continue;
    }
    break;
  }
  if (pollToken !== ragRebuildPollToken) return job;
  if (!job || !["succeeded", "failed", "canceled", "outcome_unknown"].includes(job.status)) {
    throw new Error("索引重建仍在运行；刷新设置页可继续恢复任务。");
  }
  persistRagRebuildJobId(null);
  if (job.status === "succeeded") {
    persistRagRebuildRetryJobId(null);
    renderRagIndexStatus(await api("/api/rag/index"));
    setSettingsFeedback("本书向量索引已重建。", "success");
  } else if (job.status === "canceled") {
    persistRagRebuildRetryJobId(job.id);
    renderRagIndexStatus(await api("/api/rag/index"));
    setSettingsFeedback("索引重建已取消，当前索引未被替换。", "warning");
  } else {
    persistRagRebuildRetryJobId(job.id);
    const message = job.error?.message || `索引重建任务${job.status === "outcome_unknown" ? "结果未知，请人工确认" : "失败"}`;
    setSettingsFeedback(`索引重建失败：${message}`, "error");
  }
  return job;
}

async function recoverRagRebuildJob() {
  if (DEMO) return;
  const storedJobId = loadRagRebuildJobId();
  ragRebuildRetryJobId = (() => {
    try { return globalThis.localStorage?.getItem(RAG_REBUILD_RETRY_STORAGE_KEY) || null; } catch (_) { return null; }
  })();
  renderRagRebuildControls();
  if (!storedJobId) return;
  ragRebuildJobId = storedJobId;
  renderRagRebuildControls();
  setSettingsFeedback("正在恢复上次未完成的索引重建任务…");
  try {
    const response = await api(`/api/narrative/jobs/${encodeURIComponent(storedJobId)}`);
    const existingJob = response.job || response;
    if (existingJob.task && existingJob.task !== "rag.index.rebuild") {
      persistRagRebuildJobId(null);
      setSettingsFeedback("已清理过期的索引任务记录。", "warning");
      return;
    }
    await watchRagRebuild(storedJobId);
  } catch (error) {
    if (error.code === "not_found") {
      persistRagRebuildJobId(null);
      setSettingsFeedback("上次索引任务已不存在，当前索引状态保持不变。", "warning");
    } else {
      setSettingsFeedback(`索引重建任务仍在后台运行：${error.message}`, "warning");
    }
  } finally {
    renderRagRebuildControls();
  }
}

async function openSettings() {
  const [data, ragData, ragIndex] = await Promise.all([api("/api/settings"), api("/api/settings/rag"), api("/api/rag/index")]);
  renderSettings(data);
  renderRagSettings(ragData);
  renderRagIndexStatus(ragIndex);
  $("#layout").classList.add("hidden");
  $("#workspace-dock")?.classList.add("hidden");
  $("#onboarding-view").classList.add("hidden");
  $("#story-settings-view").classList.add("hidden");
  $("#settings-view").classList.remove("hidden");
  $("#btn-settings").setAttribute("aria-expanded", "true");
  $("#settings-base-url").focus();
  checkHealth().catch((error) => renderHealthError(error));
  recoverRagRebuildJob().catch((error) => setSettingsFeedback(error.message, "error"));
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

function ragSettingsPayload() {
  return {
    enabled: $("#settings-rag-enabled").checked,
    mode: $("#settings-rag-mode").value,
    profile: $("#settings-rag-profile").value,
    model: $("#settings-rag-model").value.trim(),
    dimensions: Number($("#settings-rag-dimensions").value || 1024),
    base_url: $("#settings-rag-base-url").value.trim(),
    model_path: $("#settings-rag-model-path").value.trim(),
    reranker_model: $("#settings-rag-reranker").value.trim(),
    api_key: $("#settings-rag-api-key").value,
    clear_api_key: ragSettingsClearKey,
  };
}

async function saveSettings(event) {
  event?.preventDefault();
  const button = $("#btn-save-settings");
  button.disabled = true;
  button.textContent = "保存中";
  setSettingsFeedback("正在保存…");
  try {
    const [result, ragResult] = await Promise.all([
      post("/api/settings", settingsPayload()),
      post("/api/settings/rag", ragSettingsPayload()),
    ]);
    renderSettings(result);
    renderRagSettings(ragResult);
    renderRagIndexStatus(await api("/api/rag/index"));
    await refreshState();
    setSettingsFeedback(result.demo_mode ? "已保存，当前为演示模式。" : "已保存，模型配置待测试。", "success");
    setStatus(result.demo_mode ? "设置已保存 · 演示模式" : "设置已保存 · 模型配置已更新");
  } catch (error) {
    setSettingsFeedback(error.message, "error");
  } finally {
    button.disabled = false;
    button.textContent = "保存设置";
  }
}

async function rebuildRagIndex() {
  if (ragRebuildJobId) return;
  setSettingsFeedback("正在按当前保存的 Embedding 设置重建本书索引…");
  try {
    const result = await post("/api/rag/index/rebuild", { idempotency_key: `rag-rebuild-${Date.now()}` });
    if (result.job?.id) {
      persistRagRebuildRetryJobId(null);
      persistRagRebuildJobId(result.job.id);
      renderRagIndexStatus(await api("/api/rag/index"));
      setSettingsFeedback("索引重建任务已排队，正在等待本地引擎完成…");
      await watchRagRebuild(result.job.id);
    } else {
      renderRagIndexStatus(result);
      setSettingsFeedback("本书向量索引已重建。", "success");
    }
  } catch (error) {
    setSettingsFeedback(`索引重建任务未完成：${error.message} 刷新设置页可继续恢复。`, "warning");
  } finally {
    renderRagRebuildControls();
  }
}

async function retryRagIndexRebuild() {
  if (ragRebuildJobId || !ragRebuildRetryJobId) return;
  const previousJobId = ragRebuildRetryJobId;
  const button = $("#btn-retry-rag-index");
  button.disabled = true;
  setSettingsFeedback("正在重新排队索引重建…");
  try {
    const result = await post(`/api/narrative/jobs/${encodeURIComponent(previousJobId)}/retry`, { idempotency_key: `rag-retry-${Date.now()}` });
    const retryJob = result.job || result;
    if (!retryJob?.id) throw new Error("重试未返回任务标识");
    persistRagRebuildRetryJobId(null);
    persistRagRebuildJobId(retryJob.id);
    renderRagIndexStatus(await api("/api/rag/index"));
    setSettingsFeedback("索引重建已重新排队，正在等待本地引擎完成…");
    await watchRagRebuild(retryJob.id);
  } catch (error) {
    setSettingsFeedback(`索引重试未完成：${error.message}`, "error");
  } finally {
    renderRagRebuildControls();
  }
}

async function cancelRagIndexRebuild() {
  if (!ragRebuildJobId) return;
  const jobId = ragRebuildJobId;
  const button = $("#btn-cancel-rag-index");
  button.disabled = true;
  setSettingsFeedback("正在请求取消索引重建…");
  try {
    await post(`/api/narrative/jobs/${encodeURIComponent(jobId)}/cancel`, {});
    await watchRagRebuild(jobId);
  } catch (error) {
    setSettingsFeedback(`取消请求未完成：${error.message}`, "error");
  } finally {
    renderRagRebuildControls();
  }
}

async function testRagSettings() {
  const button = $("#btn-test-rag-settings");
  button.disabled = true;
  button.textContent = "测试中";
  setSettingsFeedback("正在测试向量连接…");
  try {
    const result = await post("/api/settings/rag/test", ragSettingsPayload());
    currentRagSettings = { ...currentRagSettings, rag_status: "available" };
    renderRagSettingsMode();
    setSettingsFeedback(`${result.message} · ${result.model} · ${result.dimensions} 维`, "success");
  } catch (error) {
    currentRagSettings = { ...currentRagSettings, rag_status: "failed" };
    renderRagSettingsMode();
    setSettingsFeedback(`向量连接失败：${error.message}`, "error");
  } finally {
    button.disabled = false;
    button.textContent = "测试向量连接";
  }
}

async function testRagReranker() {
  const button = $("#btn-test-rag-reranker");
  button.disabled = true;
  button.textContent = "测试中";
  setSettingsFeedback("正在测试 Reranker 连接…");
  try {
    const result = await post("/api/settings/rag/reranker/test", ragSettingsPayload());
    setSettingsFeedback(`${result.message} · ${result.model || "未返回模型名"}`, "success");
  } catch (error) {
    setSettingsFeedback(`Reranker 连接失败：${error.message}`, "error");
  } finally {
    button.disabled = false;
    button.textContent = "测试 Reranker";
  }
}

async function testSettings() {
  const button = $("#btn-test-settings");
  button.disabled = true;
  button.textContent = "测试中";
  setSettingsFeedback("正在请求模型…");
  try {
    const result = await post("/api/settings/test", settingsPayload());
    if (!currentSettings?.demo_mode) {
      currentSettings = { ...currentSettings, model_status: "available" };
      renderSettingsMode();
    }
    setSettingsFeedback(`${result.message} · ${result.model}`, "success");
  } catch (error) {
    if (!currentSettings?.demo_mode) {
      currentSettings = { ...currentSettings, model_status: "failed" };
      renderSettingsMode();
    }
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

function clearSavedRagKey() {
  if (!confirm("清除已保存的 Embedding API Key？保存设置后，云端向量连接将需要重新配置。")) return;
  ragSettingsClearKey = true;
  $("#settings-rag-api-key").value = "";
  $("#settings-rag-key-status").textContent = "保存后将清除已保存 Key。";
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
  loading.textContent = "正在检查引擎、章节记录和当前修订…";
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

const ENTITY_TYPES = { character: "人物", faction: "势力", organization: "组织", location: "地点", item: "道具", event: "事件", thread: "伏笔", world_rule: "世界规则", term: "术语" };

async function newEntity() {
  await openStorySettings("overview");
  $("#story-settings-entity-name")?.focus();
}

async function newRelation() {
  await openStorySettings("relations");
  $("#story-settings-from-picker input")?.focus();
}

const STORY_ENTITY_LABELS = {
  character: "人物", faction: "势力", organization: "组织", location: "地点", item: "物件",
  event: "事件", thread: "伏笔", world_rule: "世界规则", term: "术语",
};

function storySettingsTypeLabel(type) {
  return storySettingsState.entityTypes.find((item) => item.id === type)?.label || STORY_ENTITY_LABELS[type] || type || "未分类";
}

function setStorySettingsFeedback(message, tone = "") {
  const box = $("#story-settings-feedback");
  if (!box) return;
  box.textContent = message;
  box.className = `story-settings-feedback${tone ? ` ${tone}` : ""}`;
}

async function loadStorySettings() {
  const [catalog, entities, relations, analyses, state] = await Promise.all([
    api("/api/entity-types"),
    api("/api/entities?status=all&limit=100"),
    api("/api/relations"),
    api("/api/story-settings/analyses"),
    api("/api/state"),
  ]);
  storySettingsState = {
    entityTypes: catalog.entity_types || [],
    relationTypes: catalog.relation_types || [],
    entities: entities.entities || [],
    relations: relations.relations || [],
    analyses: analyses.analyses || [],
    workspaceRevision: state.project?.workspace_revision ?? null,
  };
  renderStorySettings();
}

function renderStorySettings() {
  const state = storySettingsState;
  $("#story-settings-entity-count").textContent = String(state.entities.filter((item) => item.status !== "archived").length);
  $("#story-settings-relation-count").textContent = String(state.relations.length);
  $("#story-settings-attention-count").textContent = String(state.entities.filter((item) => item.status === "archived").length + state.relations.filter((item) => ["rumored", "disputed"].includes(item.status)).length);
  $("#story-settings-revision").textContent = state.workspaceRevision == null ? "" : `工作区修订 ${state.workspaceRevision}`;
  const latestAnalysis = state.analyses[0];
  $("#story-settings-analysis-status").textContent = latestAnalysis
    ? latestAnalysis.status === "stale" ? "最近检查：结果已过期，需要重新运行" : latestAnalysis.status === "failed" || latestAnalysis.status === "outcome_unknown" ? `最近审阅：${latestAnalysis.error?.code || latestAnalysis.status}，请检查任务并重试` : latestAnalysis.status === "queued" || latestAnalysis.status === "running" ? `最近审阅：${latestAnalysis.status === "queued" ? "等待执行" : "执行中"}` : `最近检查：已完成，${latestAnalysis.finding_count ?? latestAnalysis.findings?.length ?? 0} 条待处理发现`
    : "尚未运行设定检查。保存关系后可以手动检查端点、词表、时间和证据。";
  const findingsBox = $("#story-settings-analysis-findings");
  const findings = latestAnalysis?.findings || [];
  findingsBox.innerHTML = findings.slice(0, 8).map((finding) => `<div class="story-settings-finding story-settings-finding-${escapeHTML(finding.severity || "warning")}"><b>${escapeHTML(finding.code || "finding")}</b><span>${escapeHTML(finding.message || "未提供说明")}</span>${finding.source?.chapter_id ? `<small>章节 ${escapeHTML(finding.source.chapter_id)}</small>` : ""}</div>`).join("");

  const entityType = $("#story-settings-entity-type");
  if (entityType && !entityType.options.length) {
    entityType.innerHTML = state.entityTypes.map((item) => `<option value="${escapeHTML(item.id)}">${escapeHTML(item.label)}</option>`).join("");
  }
  const relationType = $("#story-settings-relation-type");
  if (relationType && !relationType.options.length) {
    relationType.innerHTML = state.relationTypes.map((item) => `<option value="${escapeHTML(item.id)}">${escapeHTML(item.label)}${item.legacy ? " · 兼容" : ""}</option>`).join("");
  }

  const recent = $("#story-settings-recent-entities");
  recent.innerHTML = "";
  const recentEntities = [...state.entities].reverse().slice(0, 8);
  if (!recentEntities.length) {
    recent.innerHTML = '<li class="story-settings-empty">还没有设定对象。先保存一个人物或世界规则。</li>';
  } else {
    recentEntities.forEach((entity) => {
      const item = document.createElement("li");
      item.innerHTML = `<span class="story-settings-type">${escapeHTML(storySettingsTypeLabel(entity.type))}</span><div class="entity-list-copy"><b>${escapeHTML(entity.name)}</b><small>${escapeHTML(entity.definition || "尚未填写定义")} · ${escapeHTML(entity.id)}</small></div>`;
      recent.appendChild(item);
    });
  }

  const worldTypes = new Set(["faction", "organization", "location", "item", "event", "thread", "world_rule", "term"]);
  renderStoryEntityTable($("#story-settings-world-list"), state.entities.filter((item) => worldTypes.has(item.type)), "暂时没有世界设定对象。");
  renderStoryEntityTable($("#story-settings-character-list"), state.entities.filter((item) => item.type === "character"), "还没有人物设定。");
  renderStoryRelationTable();
  document.querySelectorAll("[data-story-panel]").forEach((panel) => panel.classList.toggle("hidden", panel.dataset.storyPanel !== storySettingsActiveTab));
  document.querySelectorAll("[data-story-tab]").forEach((tab) => tab.setAttribute("aria-selected", String(tab.dataset.storyTab === storySettingsActiveTab)));
  mountStorySettingsPickers();
  if (storySettingsFocusEntityId) {
    const target = document.querySelector(`[data-entity-id="${CSS.escape(storySettingsFocusEntityId)}"]`);
    target?.classList.add("story-settings-focused");
    target?.scrollIntoView({ block: "center", behavior: "smooth" });
  }
}

function renderStoryEntityTable(target, entities, emptyMessage) {
  if (!target) return;
  if (!entities.length) {
    target.innerHTML = `<div class="story-settings-empty">${escapeHTML(emptyMessage)}</div>`;
    return;
  }
  target.innerHTML = `<table class="story-settings-table"><thead><tr><th>名称</th><th>类型</th><th>别名、定义与卡片</th><th>状态</th><th>稳定 ID</th></tr></thead><tbody>${entities.map((entity) => { const profile = Object.entries(entity.profile || {}).filter(([, value]) => value !== "" && value != null).map(([key, value]) => `${key}: ${typeof value === "object" ? JSON.stringify(value) : value}`).join(" · "); return `<tr data-entity-id="${escapeHTML(entity.id)}"><td><b>${escapeHTML(entity.name)}</b></td><td>${escapeHTML(storySettingsTypeLabel(entity.type))}</td><td>${escapeHTML((entity.aliases || []).join("、") || "无别名")}<br><span class="dim">${escapeHTML(entity.definition || "未填写定义")}</span>${profile ? `<br><span class="dim">${escapeHTML(profile)}</span>` : ""}</td><td>${escapeHTML(entity.status || "active")}</td><td><code>${escapeHTML(entity.id)}</code></td></tr>`; }).join("")}</tbody></table>`;
}

function renderStoryRelationTable() {
  const target = $("#story-settings-relation-list");
  if (!target) return;
  if (!storySettingsState.relations.length) {
    target.innerHTML = '<div class="story-settings-empty">还没有关系断言。选择两个对象后保存第一条关系。</div>';
    return;
  }
  const endpoint = (value, fallback) => typeof value === "object" ? (value.name || value.id) : (value || fallback);
  target.innerHTML = `<table class="story-settings-table"><thead><tr><th>主体</th><th>关系</th><th>客体</th><th>状态 / 时间</th><th>证据</th></tr></thead><tbody>${storySettingsState.relations.map((relation) => `<tr><td>${escapeHTML(endpoint(relation.from, relation.from_entity_id))}</td><td><b>${escapeHTML(storySettingsState.relationTypes.find((item) => item.id === relation.type)?.label || relation.type)}</b><br><span class="dim">${escapeHTML(relation.direction || "directed")}</span></td><td>${escapeHTML(endpoint(relation.to, relation.to_entity_id))}</td><td>${escapeHTML(relation.status || "active")} · ${escapeHTML(relation.valid_from ?? "")}${relation.valid_to == null ? " →" : ` → ${escapeHTML(relation.valid_to)}`}</td><td>${escapeHTML(relation.source?.ref || relation.source_ref || "证据不足")}</td></tr>`).join("")}</tbody></table>`;
}

function mountStorySettingsPickers() {
  if (storySettingsActiveTab !== "relations") return;
  const fetchOptions = async (query, types) => {
    const params = new URLSearchParams({ query, status: "active", limit: "50" });
    if (types?.length) params.set("types", types.join(","));
    return api(`/api/entities?${params}`);
  };
  storySettingsFromPicker = new EntityPicker($("#story-settings-from-picker"), { fetchOptions, placeholder: "搜索主体名称、别名或定义" });
  storySettingsToPicker = new EntityPicker($("#story-settings-to-picker"), { fetchOptions, placeholder: "搜索客体名称、别名或定义" });
}

async function openStorySettings(tab = "overview", { ref = null } = {}) {
  storySettingsActiveTab = tab;
  const settingsRef = ref || ensureWorkspaceDocumentRef({ id: "settings", kind: "settings", label: "故事设定" });
  activateWorkspaceDocument(settingsRef);
  showStorySettingsSurface();
  setStorySettingsFeedback("正在读取当前项目的设定对象…");
  try {
    await loadStorySettings();
    setStorySettingsFeedback("");
  } catch (error) {
    setStorySettingsFeedback(`读取失败：${error.message}`, "error");
    throw error;
  }
}

function closeStorySettings({ fallback = "chapter" } = {}) {
  if (storySettingsFromPicker) storySettingsFromPicker.close();
  if (storySettingsToPicker) storySettingsToPicker.close();
  setDocumentView(fallback);
  setStatus("已返回编辑器");
}

async function saveStoryEntity(event) {
  event.preventDefault();
  const name = $("#story-settings-entity-name").value.trim();
  if (!name) return setStorySettingsFeedback("请填写设定对象名称。", "warning");
  let profile = {};
  const profileText = $("#story-settings-entity-profile").value.trim();
  if (profileText) {
    try {
      profile = JSON.parse(profileText);
      if (!profile || Array.isArray(profile) || typeof profile !== "object") throw new Error("必须是 JSON 对象");
    } catch (error) {
      return setStorySettingsFeedback(`结构化卡片不是有效 JSON：${error.message}`, "warning");
    }
  }
  try {
    await post("/api/canon/entity", {
      name,
      type: $("#story-settings-entity-type").value,
      definition: $("#story-settings-entity-definition").value.trim(),
      aliases: $("#story-settings-entity-aliases").value.split(/[，,]/).map((item) => item.trim()).filter(Boolean),
      profile,
    });
    $("#story-settings-entity-form").reset();
    setStorySettingsFeedback(`已保存“${name}”，现在可以用稳定 ID 选择它。`, "success");
    await loadStorySettings();
    refreshState().catch(() => {});
    refreshGraph().catch(() => {});
  } catch (error) {
    setStorySettingsFeedback(`保存失败：${error.message}`, "error");
  }
}

async function saveStoryRelation(event) {
  event.preventDefault();
  const fromId = storySettingsFromPicker?.value();
  const toId = storySettingsToPicker?.value();
  if (!fromId || !toId) return setStorySettingsFeedback("请选择主体和客体，关系不会接受手写名称。", "warning");
  const relationType = $("#story-settings-relation-type").value;
  const selectedType = storySettingsState.relationTypes.find((item) => item.id === relationType);
  const validFrom = $("#story-settings-valid-from").value;
  const validTo = $("#story-settings-valid-to").value;
  if (validFrom && validTo && Number(validFrom) > Number(validTo)) return setStorySettingsFeedback("结束章节不能早于生效章节。", "warning");
  try {
    await post("/api/canon/relation", {
      from_entity_id: fromId,
      to_entity_id: toId,
      type: relationType,
      direction: selectedType?.direction || "directed",
      status: $("#story-settings-relation-status").value,
      visibility: $("#story-settings-visibility").value,
      valid_from: validFrom ? Number(validFrom) : null,
      valid_to: validTo ? Number(validTo) : null,
      source_ref: $("#story-settings-source-ref").value.trim(),
      source_type: "author",
      confidence: "confirmed",
    });
    $("#story-settings-relation-form").reset();
    setStorySettingsFeedback("关系已保存，正文和图谱可以继续引用这两个稳定对象。", "success");
    await loadStorySettings();
    refreshState().catch(() => {});
    refreshGraph().catch(() => {});
  } catch (error) {
    setStorySettingsFeedback(`关系保存失败：${error.message}`, "error");
  }
}

async function runStoryAnalysis() {
  const button = $("#btn-run-story-analysis");
  button.disabled = true;
  button.textContent = "检查中";
  setStorySettingsFeedback("正在检查当前项目的关系端点、类型、时间和证据…");
  try {
    const result = await post("/api/story-settings/validate", {});
    const findingCount = result.findings?.length || 0;
    setStorySettingsFeedback(findingCount ? `检查完成：发现 ${findingCount} 项需要处理。` : "检查完成：当前关系没有确定性错误。", findingCount ? "warning" : "success");
    await loadStorySettings();
  } catch (error) {
    setStorySettingsFeedback(`检查失败：${error.message}`, "error");
  } finally {
    button.disabled = false;
    button.textContent = "运行设定检查";
  }
}

async function runStoryAiAnalysis() {
  const button = $("#btn-run-story-ai-analysis");
  button.disabled = true;
  button.textContent = "提交中";
  setStorySettingsFeedback("正在提交设定审阅任务；模型不可用时会保留明确的失败状态。", "");
  try {
    const result = await post("/api/story-settings/analyses", { idempotency_key: `story-settings-ai-${Date.now()}` });
    setStorySettingsFeedback(`AI 审阅已入队：${result.job?.status || "queued"}。结果会保留在分析记录中，不会直接改正典。`, "success");
    await loadStorySettings();
  } catch (error) {
    setStorySettingsFeedback(`AI 审阅提交失败：${error.message}`, "error");
  } finally {
    button.disabled = false;
    button.textContent = "提交 AI 审阅";
  }
}

// ---------- 图谱 (SVG, 稳定环形布局 + 规则洞察) ----------

const TYPE_COLORS = {
  character: "#8aa8ff", location: "#8ecf8a", item: "#e3b062",
  event: "#c2a4f5", thread: "#ef7f8d", faction: "#78c8c0", organization: "#7fb6d9",
  world_rule: "#d39bce", term: "#b8c184",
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
    circle.setAttribute("data-node-name", n.name);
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
  const workspaceSvg = $("#workspace-graph");
  if (workspaceSvg) {
    workspaceSvg.innerHTML = svg.innerHTML;
    workspaceSvg.setAttribute("aria-label", svg.getAttribute("aria-label"));
    workspaceSvg.querySelectorAll(".node").forEach((circle) => {
      const node = g.nodes.find((candidate) => candidate.name === circle.dataset.nodeName);
      if (!node) return;
      circle.onclick = () => showNodeInfo(node, g);
      circle.onkeydown = (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          showNodeInfo(node, g);
        }
      };
    });
  }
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
  const values = [
    ["实体", stats?.node_count ?? 0],
    ["关系", stats?.edge_count ?? 0],
    ["本章触达", stats?.mentioned_count ?? 0],
    ["待补来源", stats?.unreferenced_edge_count ?? 0],
    ["有来源", stats?.supported_edge_count ?? 0],
    ["多来源", stats?.strong_edge_count ?? 0],
  ];
  [$("#graph-summary"), $("#workspace-graph-summary")].filter(Boolean).forEach((summary) => {
    summary.textContent = "";
    values.forEach(([label, value]) => {
      const item = document.createElement("span");
      item.className = "summary-item";
      item.textContent = `${label} ${value}`;
      summary.appendChild(item);
    });
  });
  $("#workspace-graph-summary-label") && ($("#workspace-graph-summary-label").textContent = `${values[0][1]} 个实体 · ${values[1][1]} 条关系`);
  $("#workspace-graph-chapter-label") && ($("#workspace-graph-chapter-label").textContent = currentChapterId || "当前章节");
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
$("#btn-toggle-chapter-context").onclick = () => {
  const expanded = $("#chapter-surface")?.classList.contains("chapter-context-expanded");
  setChapterContextExpanded(!expanded);
};
$("#btn-settings").onclick = () => openSettings().catch((e) => setStatus("设置加载失败: " + e.message));
$("#btn-close-story-settings").onclick = closeStorySettings;
$("#document-tabs").addEventListener("click", (event) => {
  const close = event.target.closest("[data-close-document]");
  if (close) {
    event.stopPropagation();
    closeDocumentTab(close.dataset.closeDocument);
    return;
  }
  const tab = event.target.closest("[data-document-id]");
  if (!tab || !$("#document-tabs").contains(tab)) return;
  const ref = documentRefForId(tab.dataset.documentId);
  if (!ref) return;
  if (ref.kind === "chapter") openChapter(ref.chapterId).catch((error) => setStatus(`打开章节失败: ${error.message}`));
  else if (ref.kind === "settings" || ref.kind === "entity") {
    if (ref.kind === "entity") storySettingsFocusEntityId = ref.entityId;
    openStorySettings(ref.kind === "entity" ? "characters" : "overview", { ref }).catch((error) => setStatus(`故事设定加载失败: ${error.message}`));
  } else activateWorkspaceDocument(ref);
});
$("#workspace-project-node").onclick = () => {
  setWorkspacePane("overview");
  setDocumentView("home");
};
$("#workspace-new-document").onclick = () => createWorkspaceDocument().catch((error) => setStatus(`新建失败: ${error.message}`));
$("#tab-new-document").onclick = () => createWorkspaceDocument().catch((error) => setStatus(`新建失败: ${error.message}`));
$("#workspace-rail-new-document").onclick = () => createWorkspaceDocument().catch((error) => setStatus(`新建失败: ${error.message}`));
$("#workspace-rail-toggle").onclick = () => $("#btn-toggle-left")?.click();
$("#workspace-pane-close").onclick = () => {
  closeWorkspacePane();
  setStatus("资源面板已收起，可从左侧图标重新打开");
};
document.querySelectorAll("[data-workspace-action]").forEach((action) => {
  action.onclick = () => {
    const intent = action.dataset.workspaceAction;
    if (intent === "chapter") {
      setWorkspacePane("chapters");
      return openWorkspaceChapter().catch((error) => setStatus(`章节加载失败: ${error.message}`));
    }
    if (intent === "settings") {
      setWorkspacePane("tools");
      return setDocumentView("settings");
    }
    if (intent === "graph") {
      setWorkspacePane("graph");
      return openWorkspaceGraph().catch((error) => setStatus(`图谱加载失败: ${error.message}`));
    }
  };
});
$("#workspace-home-new-chapter").onclick = () => createWorkspaceDocument().catch((error) => setStatus(`新建失败: ${error.message}`));
document.querySelectorAll("[data-entity-filter]").forEach((button) => {
  button.onclick = () => {
    workspaceEntityFilter = button.dataset.entityFilter === workspaceEntityFilter ? "all" : button.dataset.entityFilter;
    renderWorkspaceEntities();
    document.querySelectorAll("[data-entity-filter]").forEach((item) => item.classList.toggle("active", item.dataset.entityFilter === workspaceEntityFilter));
    setStatus(workspaceEntityFilter === "all" ? "已显示全部设定对象" : `已筛选${workspaceEntityFilter === "character" ? "人物" : "世界对象"}`);
  };
});
document.querySelectorAll("[data-workspace-panel]").forEach((tab) => {
  tab.onclick = () => {
    $("#workspace-dock")?.classList.remove("collapsed");
    setWorkspaceDockPanel(tab.dataset.workspacePanel);
  };
});
$("#workspace-dock-close").onclick = () => $("#workspace-dock").classList.toggle("collapsed");
$("#workspace-dock-open-problems").onclick = () => document.querySelector("[data-workspace-nav='diagnostics']")?.click();
$("#workspace-dock-open-tasks").onclick = () => $("#btn-open-director").click();
$("#workspace-dock-open-output").onclick = () => openWorkspaceGraph().catch((error) => setStatus(`图谱加载失败: ${error.message}`));
$("#workspace-dock-commit").onclick = () => $("#btn-commit").click();
$("#workspace-dock-backup").onclick = () => $("#btn-backup").click();
$("#workspace-graph-refresh").onclick = () => refreshGraph().catch((error) => setStatus(`图谱失败: ${error.message}`));
$("#workspace-graph-open-inspector").onclick = () => {
  workspaceUiState = normalizeWorkspaceUiState({ ...workspaceUiState, rightOpen: true, focusMode: false }, { narrow: isNarrowWorkspace() });
  applyWorkspaceUiState();
  $("#inspector-graph").open = true;
};
$("#workspace-run-audit").onclick = () => $("#btn-audit").click();
$("#workspace-diagnostics-open-inspector").onclick = () => {
  setDocumentView("chapter");
  document.querySelector("[data-workspace-nav='diagnostics']")?.click();
};
$("#workspace-control-commit").onclick = () => $("#btn-commit").click();
$("#workspace-control-backup").onclick = () => $("#btn-backup").click();
$("#workspace-control-open-dock").onclick = () => {
  $("#workspace-dock").classList.remove("collapsed");
  setWorkspaceDockPanel("control");
};
$("#workspace-research-add")?.addEventListener("click", () => {
  setStatus("研究资料导入暂未配置，当前项目仍保持可继续写作");
});
$("#workspace-nav-system-settings").onclick = () => openSettings().catch((error) => setStatus(`设置加载失败: ${error.message}`));
document.querySelectorAll("[data-workspace-nav]").forEach((item) => {
  item.onclick = () => {
    const intent = item.dataset.workspaceNav;
    const pane = item.dataset.workspacePane || WORKSPACE_PANE_BY_NAVIGATION[intent];
    if (pane) setWorkspacePane(pane);
    if (intent === "home") return setDocumentView("home");
    if (intent === "chapters") return openWorkspaceChapter().catch((error) => setStatus(`章节加载失败: ${error.message}`));
    if (intent === "entities") return setDocumentView("settings");
    if (intent === "settings") return setDocumentView("settings");
    if (intent === "graph") return openWorkspaceGraph().catch((error) => setStatus(`图谱加载失败: ${error.message}`));
    if (intent === "director") return openDirectorDocument(item);
    if (["control", "threads", "timeline", "research"].includes(intent)) return openWorkspaceTreeResource(intent);
    if (intent === "diagnostics") return openWorkspaceDiagnostics().catch((error) => setStatus(`问题面板加载失败: ${error.message}`));
  };
});
bindWorkspaceTreeGroups();
$("#workspace-quick-switcher-close").onclick = () => $("#workspace-quick-switcher")?.close();
$("#workspace-quick-switcher-input").addEventListener("input", (event) => {
  workspaceQuickSwitcherIndex = 0;
  renderWorkspaceQuickSwitcher(event.target.value);
});
$("#workspace-quick-switcher-input").addEventListener("keydown", (event) => {
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    const step = event.key === "ArrowDown" ? 1 : -1;
    workspaceQuickSwitcherIndex = workspaceQuickSwitcherItems.length
      ? (workspaceQuickSwitcherIndex + step + workspaceQuickSwitcherItems.length) % workspaceQuickSwitcherItems.length
      : 0;
    renderWorkspaceQuickSwitcher(event.currentTarget.value);
  } else if (event.key === "Enter") {
    event.preventDefault();
    activateWorkspaceQuickSwitcherItem();
  } else if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    $("#workspace-quick-switcher")?.close();
  }
});
document.querySelectorAll("[data-story-tab]").forEach((tab) => {
  tab.onclick = () => {
    storySettingsActiveTab = tab.dataset.storyTab;
    renderStorySettings();
  };
});
$("#story-settings-entity-form").addEventListener("submit", (event) => saveStoryEntity(event));
$("#story-settings-relation-form").addEventListener("submit", (event) => saveStoryRelation(event));
$("#btn-run-story-analysis").onclick = () => runStoryAnalysis().catch((error) => setStorySettingsFeedback(error.message, "error"));
$("#btn-run-story-ai-analysis").onclick = () => runStoryAiAnalysis().catch((error) => setStorySettingsFeedback(error.message, "error"));
document.querySelectorAll("[data-story-create]").forEach((button) => {
  button.onclick = () => {
    storySettingsActiveTab = "overview";
    renderStorySettings();
    $("#story-settings-entity-type").value = button.dataset.storyCreate;
    $("#story-settings-entity-name").focus();
  };
});
$("#btn-open-setup").onclick = () => openSetup().catch((e) => setStatus("故事骨架加载失败: " + e.message));
$("#btn-setup-next").onclick = () => handleSetupNext().catch((e) => setSetupFeedback(e.message, "error"));
$("#btn-setup-back").onclick = () => handleSetupBack().catch((e) => setSetupFeedback(e.message, "error"));
$("#btn-setup-skip").onclick = () => skipSetup().catch((e) => setSetupFeedback(e.message, "error"));
$("#btn-close-settings").onclick = closeSettings;
$("#settings-form").addEventListener("submit", (event) => saveSettings(event));
$("#btn-test-settings").onclick = () => testSettings().catch((e) => setSettingsFeedback(e.message, "error"));
$("#btn-clear-key").onclick = clearSavedKey;
$("#btn-test-rag-settings").onclick = () => testRagSettings().catch((e) => setSettingsFeedback(e.message, "error"));
$("#btn-test-rag-reranker").onclick = () => testRagReranker().catch((e) => setSettingsFeedback(e.message, "error"));
$("#btn-clear-rag-key").onclick = clearSavedRagKey;
$("#btn-rebuild-rag-index").onclick = () => rebuildRagIndex().catch((e) => setSettingsFeedback(e.message, "error"));
$("#btn-cancel-rag-index").onclick = () => cancelRagIndexRebuild().catch((e) => setSettingsFeedback(e.message, "error"));
$("#btn-retry-rag-index").onclick = () => retryRagIndexRebuild().catch((e) => setSettingsFeedback(e.message, "error"));
$("#btn-health").onclick = () => checkHealth().catch(() => {});
$("#settings-api-key").addEventListener("input", () => {
  if (!$("#settings-api-key").value) return;
  settingsClearKey = false;
  $("#settings-key-status").textContent = "将使用新 Key 覆盖当前 Key。";
});
$("#settings-rag-api-key").addEventListener("input", () => {
  if (!$("#settings-rag-api-key").value) return;
  ragSettingsClearKey = false;
  $("#settings-rag-key-status").textContent = "将使用新 Key 覆盖当前 Key。";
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
editorAdapter = createTextEditorAdapter($("#editor"), {
  onChange: ({ viewState }) => {
    markChapterDirty({ viewState });
    updateWordCount();
    if (!editorCompositionActive) scheduleSemanticAnalysis();
  },
  onViewState: (viewState) => rememberEditorViewState(viewState),
  onComposition: (active) => {
    editorCompositionActive = active === true;
    if (currentChapterId && editorDocumentStore.has(documentRefIdForChapter(currentChapterId))) {
      const refId = documentRefIdForChapter(currentChapterId);
      const documentState = editorDocumentStore.get(refId);
      editorDocumentStore.set(refId, { ...documentState, compositionActive: editorCompositionActive });
    }
  },
});
$("#btn-editor-semantic").onclick = () => {
  analyzeCurrentChapterSemantics();
  setStatus(semanticDocumentState?.diagnostics?.length ? "显式 StoryLink 需要复核" : "显式 StoryLink 已检查");
};
$("#f-title").addEventListener("input", markChapterDirty);
$("#f-pov").addEventListener("input", markChapterDirty);
$("#f-status").addEventListener("change", markChapterDirty);
$("#c-objective").addEventListener("input", markChapterDirty);
$("#c-forbidden").addEventListener("input", markChapterDirty);
$("#graph-hops").onchange = () => refreshGraph().catch((e) => setStatus("图谱失败: " + e.message));
document.querySelectorAll("#graph-types input").forEach((input) => {
  input.onchange = () => refreshGraph().catch((e) => setStatus("图谱失败: " + e.message));
});
document.addEventListener("keydown", (e) => {
  if (e.target.closest?.("#narrative-stepper")) moveNarrativeStepper(e);
  const directorOpen = $("#director-workspace")?.hasAttribute("open");
  if (!directorOpen && (e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    if ($("#workspace-quick-switcher")?.open) $("#workspace-quick-switcher")?.close();
    else openWorkspaceQuickSwitcher();
    return;
  }
  if (!directorOpen && (e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "w" && WORKSPACE_CLOSABLE_DOCUMENTS.has(currentDocumentView)) {
    e.preventDefault();
    closeDocumentTab(activeDocumentId);
    return;
  }
  if (!directorOpen && (e.ctrlKey || e.metaKey) && e.key === "Tab") {
    e.preventDefault();
    cycleWorkspaceDocument(e.shiftKey ? -1 : 1);
    return;
  }
  if (!directorOpen && isNarrowWorkspace() && (workspaceUiState.leftOpen || workspaceUiState.rightOpen) && e.key === "Tab") {
    const focusables = workspaceDrawerFocusables();
    if (focusables.length) {
      const index = focusables.indexOf(document.activeElement);
      const nextIndex = e.shiftKey
        ? (index <= 0 ? focusables.length - 1 : index - 1)
        : (index + 1) % focusables.length;
      e.preventDefault();
      focusables[nextIndex].focus();
    }
  }
  if (!directorOpen && e.key === "Escape" && isNarrowWorkspace() && (workspaceUiState.leftOpen || workspaceUiState.rightOpen)) {
    workspaceReturnFocus = workspaceUiState.leftOpen ? $("#btn-toggle-left") : $("#btn-toggle-right");
    updateWorkspaceUiState({ ...workspaceUiState, leftOpen: false, rightOpen: false, narrowSurface: null, focusMode: false });
    setStatus("已关闭侧栏");
    return;
  }
  if (e.key === "Escape" && workspaceUiState.focusMode) {
    updateWorkspaceUiState(setWorkspaceFocusMode(workspaceUiState, false));
    setStatus("已退出专注模式");
  }
  if ((e.metaKey || e.ctrlKey) && e.shiftKey && e.key.toLowerCase() === "f") {
    e.preventDefault();
    updateWorkspaceUiState(setWorkspaceFocusMode(workspaceUiState, !workspaceUiState.focusMode));
    setStatus(workspaceUiState.focusMode ? "已进入专注模式" : "已退出专注模式");
  }
  if ((e.metaKey || e.ctrlKey) && e.key === "s") {
    e.preventDefault();
    saveChapter().catch((err) => setStatus("保存失败: " + err.message));
  }
});
window.addEventListener("beforeunload", (event) => {
  if (!editorIsDirty()) return;
  event.preventDefault();
  event.returnValue = "";
});

// ---------- 字数统计 ----------

function updateWordCount() {
  const text = editorAdapter?.getText?.() ?? $("#editor").value ?? "";
  const n = text.replace(/\s/g, "").length;
  $("#wordcount").textContent = currentChapterId ? `字数 ${n}` : "";
}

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
        editorAdapter?.appendText(out.draft);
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

// ---------- 叙事导演 (V1.1) ----------

const NARRATIVE_TASK_LABELS = {
  directions: "剧情方向", outline: "章节大纲", draft: "正文草稿", audit: "连续性审计",
};

function narrativeStepAvailable(stepId) {
  return stepId === "cards" ||
    (stepId === "directions" && Boolean(narrativeState.cardSet)) ||
    (stepId === "outline" && Boolean(narrativeState.decision)) ||
    (stepId === "draft" && Boolean(narrativeState.outline)) ||
    (stepId === "audit" && Boolean(narrativeState.draft));
}

function activeNarrativeJob() {
  return Object.entries(narrativeState.jobs).find(([, job]) => job && !isNarrativeJobTerminal(job.status));
}

function narrativeActionDisabled() {
  return Boolean(narrativeState.busyTask || activeNarrativeJob());
}

function showApplyMessage(message) {
  narrativeApplyMessage = message || "";
  const target = $("#narrative-apply-message");
  if (!target) return;
  target.textContent = narrativeApplyMessage;
  target.classList.toggle("hidden", !narrativeApplyMessage);
}

function setNarrativeApplyBusy(busy) {
  narrativeApplyBusy = Boolean(busy);
  ["#editor", "#f-title", "#f-pov", "#f-status", "#c-objective", "#c-forbidden", "#btn-save", "#btn-new-chapter"].forEach((selector) => {
    const control = $(selector);
    if (control) control.disabled = narrativeApplyBusy;
  });
  document.querySelectorAll("#chapter-list li").forEach((item) => {
    item.setAttribute("aria-disabled", String(narrativeApplyBusy));
  });
  $("#narrative-director")?.setAttribute("aria-busy", String(narrativeApplyBusy));
}

function renderNarrativeJobBanner() {
  const active = activeNarrativeJob();
  const job = active?.[1];
  const terminal = Object.entries(narrativeState.jobs).find(([, item]) =>
    item?.status === "failed" || item?.status === "outcome_unknown" || item?.status === "canceled");
  const visible = job ? [active[0], job] : terminal || null;
  if (!visible) return "";
  const [key, current] = visible;
  const message = current.error?.message || (current.status === "outcome_unknown"
    ? "Provider 已接收请求，但结果无法确认；请先检查状态，再决定是否重新生成。"
    : `任务 ${current.id}`);
  const recovery = current.status === "outcome_unknown"
    ? "结果未知不会自动重试，也不会写入正文。"
    : narrativeState.recoveryNotice || "";
  return `<div class="director-job director-job-${escapeHTML(current.status)}"><div><b>${escapeHTML(NARRATIVE_TASK_LABELS[key] || key)}</b><span>${escapeHTML(narrativeStatusLabel(current.error?.code || current.status))}</span></div><small>${escapeHTML(message)}</small>${recovery ? `<small class="director-job-recovery">${escapeHTML(recovery)}</small>` : ""}<div class="director-job-actions">${current.status === "queued" || current.status === "running" ? `<button class="ghost" data-director-cancel="${escapeHTML(key)}">取消</button>` : ""}${current.status === "failed" ? `<button class="ghost" data-director-retry="${escapeHTML(key)}">重试</button>` : ""}${current.status === "outcome_unknown" ? `<button class="ghost" data-director-refresh="${escapeHTML(key)}">重新检查</button>` : ""}</div></div>`;
}

function renderNarrativeDirector() {
  const stepper = $("#narrative-stepper");
  const content = $("#narrative-content");
  if (!stepper || !content) return;
  const derivedStep = deriveNarrativeStep(narrativeState);
  const activeStep = narrativeStepAvailable(narrativeState.activeStep) ? narrativeState.activeStep : derivedStep;
  narrativeState.activeStep = activeStep;
  $("#narrative-status").textContent = narrativeStatusLabel(narrativeState.error?.code || narrativeState.status);
  $("#narrative-status").className = `director-status${narrativeState.error ? " director-status-error" : ""}`;
  stepper.innerHTML = NARRATIVE_STEPS.map((step, index) => {
    const available = narrativeStepAvailable(step.id);
    const complete = index < NARRATIVE_STEPS.findIndex((item) => item.id === derivedStep);
    return `<button type="button" class="narrative-step${activeStep === step.id ? " active" : ""}${complete ? " complete" : ""}" data-director-step="${step.id}"${available ? "" : " disabled"} aria-current="${activeStep === step.id ? "step" : "false"}"><span>${complete ? "✓" : index + 1}</span><b>${escapeHTML(step.title)}</b></button>`;
  }).join("");

  let panel = "";
  if (activeStep === "cards") panel = renderNarrativeCardsStep();
  if (activeStep === "directions") panel = renderNarrativeDirectionsStep();
  if (activeStep === "outline") panel = renderNarrativeOutlineStep();
  if (activeStep === "draft") panel = renderNarrativeDraftStep();
  if (activeStep === "audit") panel = renderNarrativeAuditStep();
  content.innerHTML = renderNarrativeJobBanner() + (narrativeState.error ? `<div class="director-error">${escapeHTML(narrativeErrorMessage(narrativeState.error))}</div>` : "") + panel;
  bindNarrativeDirectorControls();
  renderWorkspaceDock();
  if (isNarrowWorkspace()) requestAnimationFrame(() => { $("#layout").scrollLeft = 0; });
}

function renderNarrativeCardsStep() {
  if (!narrativeState.cardSet) {
    return `<div class="director-empty"><span class="director-mark">01</span><h3>先给本章一组限制</h3><p>五类卡牌只负责制造入口，不会替你写正文。抽完后，方向会绑定当前章节版本。</p><button id="btn-director-draw" type="button">抽卡</button></div>`;
  }
  const cards = narrativeState.cardSet.cards || [];
  return `<div class="director-step-intro"><div><span class="director-eyebrow">卡牌已绑定</span><h3>本章的五个压力点</h3></div><span class="director-muted">已绑定当前章节</span></div><div class="director-cards">${cards.map((card) => `<article class="director-card${card.locked ? " locked" : ""}"><div class="director-card-top"><span class="director-card-type">${escapeHTML(NARRATIVE_CARD_LABELS[card.type] || card.type)}</span><button type="button" class="director-icon-button" data-director-lock-card="${escapeHTML(card.id)}" aria-label="${card.locked ? "解锁" : "锁定"} ${escapeHTML(card.title)}">${card.locked ? "已锁" : "锁定"}</button></div><h4>${escapeHTML(card.title)}</h4><p>${escapeHTML(card.instruction)}</p></article>`).join("")}</div><div class="director-step-actions"><button id="btn-director-generate-directions" type="button"${narrativeActionDisabled() ? " disabled" : ""}>生成剧情方向</button></div>`;
}

function renderNarrativeDirectionsStep() {
  if (!narrativeState.directions.length) {
    return `<div class="director-empty"><span class="director-mark">02</span><h3>让模型提出三条路</h3><p>每条方向都会标出推进、人物影响、风险和下一章钩子。你只选择，不接受默认答案。</p><button id="btn-director-generate-directions" type="button">生成剧情方向</button></div>`;
  }
  return `<div class="director-step-intro"><div><span class="director-eyebrow">三路比较</span><h3>哪一种代价更值得写？</h3></div><span class="director-muted">${narrativeState.decision ? "已选择一条" : "尚未选择"}</span></div><div class="director-options">${narrativeState.directions.map((direction, index) => {
    const selected = narrativeState.selectedDirectionId === direction.id;
    const beats = Array.isArray(direction.beats) ? direction.beats : [];
    return `<article class="director-option${selected ? " selected" : ""}"><div class="director-option-index">方向 ${index + 1}</div><div class="director-option-head"><h3>${escapeHTML(direction.title)}</h3><span>${selected ? "已采用" : ""}</span></div><p class="director-logline">${escapeHTML(direction.logline)}</p><div class="director-beats"><span>关键节拍</span>${beats.map((beat) => { const text = typeof beat === "object" ? beat.title || beat.text || "" : beat; const beatKey = `${direction.id}::${text}`; const locked = narrativeState.lockedBeats.some((item) => item.key === beatKey); return `<button type="button" class="director-beat${locked ? " locked" : ""}" data-director-lock-beat="${escapeHTML(beatKey)}" aria-pressed="${locked ? "true" : "false"}">${locked ? "◆" : "◇"} ${escapeHTML(text)}</button>`; }).join("")}</div><div class="director-option-meta"><div><span>人物影响</span>${escapeHTML((direction.character_impacts || []).join("；") || "暂未标注")}</div><div><span>风险</span>${escapeHTML((direction.risks || []).join("；") || "暂未标注")}</div><div><span>下一钩子</span>${escapeHTML(direction.next_hook || "暂未标注")}</div></div><button type="button" class="director-select-button" data-director-select="${escapeHTML(direction.id)}">${selected ? "已采用此方向" : "采用此方向"}</button></article>`;
  }).join("")}</div>${narrativeState.decision ? `<div class="director-step-actions"><button id="btn-director-generate-outline" type="button">生成章节大纲</button></div>` : ""}`;
}

function renderNarrativeOutlineStep() {
  if (!narrativeState.outline) {
    const selected = narrativeState.directions.find((item) => item.id === narrativeState.selectedDirectionId);
    return `<div class="director-empty"><span class="director-mark">03</span><h3>把方向压成一章</h3><p>${escapeHTML(selected?.title || "方向已选择")}：先确认场景顺序和结尾状态，再生成正文。</p><button id="btn-director-generate-outline" type="button">生成章节大纲</button></div>`;
  }
  const payload = narrativeState.outline.result || narrativeState.outline;
  const beats = payload.beats || payload.scenes || [];
  return `<div class="director-step-intro"><div><span class="director-eyebrow">大纲草稿 · 待确认</span><h3>这一章要改变什么？</h3></div><span class="director-muted">不会写入正文</span></div><ol class="director-outline">${beats.map((beat, index) => `<li><span>${String(index + 1).padStart(2, "0")}</span><div><b>${escapeHTML(typeof beat === "object" ? beat.title || beat.name || "未命名节拍" : beat)}</b>${typeof beat === "object" && (beat.purpose || beat.goal) ? `<small>${escapeHTML(beat.purpose || beat.goal)}</small>` : ""}</div></li>`).join("")}</ol><div class="director-exit-state"><span>结尾状态</span><p>${escapeHTML(payload.exit_state || payload.ending_state || "未标注")}</p></div><div class="director-step-actions"><button id="btn-director-generate-draft" type="button">生成正文草稿</button></div>`;
}

function renderNarrativeDraftStep() {
  if (!narrativeState.draft) {
    return `<div class="director-empty"><span class="director-mark">04</span><h3>先看一版正文</h3><p>正文会先以只读预览出现。你可以对照当前正文审阅，接受前不会改动编辑器或正典。</p><button id="btn-director-generate-draft" type="button">生成正文草稿</button></div>`;
  }
  const body = draftPreviewBody(narrativeState.draft.result || narrativeState.draft);
  const currentBody = editorAdapter?.getText?.() || $("#editor")?.value || "";
  return `<div class="director-step-intro"><div><span class="director-eyebrow">正文草稿 · ${narrativeState.draft.status === "applied" ? "已接受" : "待审"}</span><h3>先读，再决定是否接受</h3></div><span class="director-muted">只读对照</span></div><div class="director-draft-compare" aria-label="当前正文与 AI 草稿对照"><section><h4>当前正文</h4><pre class="director-draft-preview director-current-preview" data-director-current-body>${escapeHTML(currentBody || "（当前正文为空）")}</pre></section><section><h4>AI 草稿</h4><pre class="director-draft-preview" data-director-draft-body>${escapeHTML(body)}</pre></section></div><div class="director-draft-note">这里是只读对照。接受后会替换本章正文并创建新的工作 revision；不会自动提交正典。</div><div class="director-step-actions"><button id="btn-director-generate-audit" class="ghost" type="button">运行连续性审计</button></div>`;
}

function narrativeProposalSummary(proposal) {
  const payload = proposal?.payload || {};
  return payload.title || payload.name || payload.reason || payload.message || "需要人工确认的提案";
}

function renderNarrativeAuditStep() {
  if (!narrativeState.audit) {
    return `<div class="director-empty"><span class="director-mark">05</span><h3>在接受前检查连续性</h3><p>审计只会生成发现和 pending 提案，不会自动改正典。确认后再把草稿应用到章节。</p><button id="btn-director-generate-audit" type="button">运行连续性审计</button></div>`;
  }
  const report = narrativeState.audit.report || narrativeState.audit;
  const findings = report.findings || [];
  const proposals = report.proposals || [];
  return `<div class="director-step-intro"><div><span class="director-eyebrow">审计完成</span><h3>${findings.length ? `发现 ${findings.length} 项需要留意` : "没有发现明显问题"}</h3></div><span class="director-muted">提案 ${proposals.length} 条</span></div><div class="director-audit-list">${findings.map((finding) => `<article class="director-finding director-finding-${escapeHTML(finding.severity || "warning")}"><div><span>${escapeHTML(finding.severity || "warning")}</span><b>${escapeHTML(finding.rule_id || "连续性检查")}</b></div><p>${escapeHTML(finding.message || "未提供说明")}</p>${finding.source_refs?.length ? `<small>来源：${escapeHTML(finding.source_refs.join("、"))}</small>` : ""}</article>`).join("") || `<div class="director-note">当前没有需要处理的发现。</div>`}</div>${proposals.length ? `<div class="director-pending"><b>待确认提案</b><span>保留为 pending，提交正典前仍需你逐条决定。</span>${proposals.map((proposal) => `<div><span>${escapeHTML(proposal.proposal_type || "提案")}</span>${escapeHTML(narrativeProposalSummary(proposal))}</div>`).join("")}</div>` : ""}<div class="director-step-actions"><button id="btn-director-apply-draft" type="button"${narrativeState.draft?.status === "applied" || narrativeApplyBusy ? " disabled" : ""}>${narrativeState.draft?.status === "applied" ? "已接受到章节" : "接受草稿到章节"}</button><div id="narrative-apply-message" class="director-apply-message${narrativeApplyMessage ? "" : " hidden"}" role="status" aria-live="polite">${escapeHTML(narrativeApplyMessage)}</div><small>这会替换本章正文并创建新的工作 revision；正典仍需底部“提交正典”。</small></div>`;
}

function bindNarrativeDirectorControls() {
  const busy = narrativeActionDisabled();
  document.querySelectorAll("[data-director-step]").forEach((button) => {
    button.onclick = () => { narrativeState.activeStep = button.dataset.directorStep; renderNarrativeDirector(); };
  });
  $("#btn-director-draw")?.addEventListener("click", () => drawNarrativeCards().catch(setNarrativeError));
  $("#btn-director-generate-directions")?.addEventListener("click", () => generateNarrativeDirections().catch(setNarrativeError));
  $("#btn-director-generate-outline")?.addEventListener("click", () => generateNarrativeOutline().catch(setNarrativeError));
  $("#btn-director-generate-draft")?.addEventListener("click", () => generateNarrativeDraft().catch(setNarrativeError));
  $("#btn-director-generate-audit")?.addEventListener("click", () => generateNarrativeAudit().catch(setNarrativeError));
  $("#btn-director-apply-draft")?.addEventListener("click", () => applyNarrativeDraft().catch(setNarrativeError));
  document.querySelectorAll("[data-director-lock-card]").forEach((button) => {
    button.onclick = () => toggleNarrativeCard(button.dataset.directorLockCard).catch(setNarrativeError);
  });
  document.querySelectorAll("[data-director-lock-beat]").forEach((button) => {
    button.onclick = () => toggleNarrativeBeat(button.dataset.directorLockBeat);
  });
  document.querySelectorAll("[data-director-select]").forEach((button) => {
    button.onclick = () => selectNarrativeDirection(button.dataset.directorSelect).catch(setNarrativeError);
  });
  document.querySelectorAll("[data-director-cancel]").forEach((button) => {
    button.onclick = () => cancelNarrativeTask(button.dataset.directorCancel).catch(setNarrativeError);
  });
  document.querySelectorAll("[data-director-retry]").forEach((button) => {
    button.onclick = () => retryNarrativeTask(button.dataset.directorRetry).catch(setNarrativeError);
  });
  document.querySelectorAll("[data-director-refresh]").forEach((button) => {
    button.onclick = () => refreshNarrativeTask(button.dataset.directorRefresh).catch(setNarrativeError);
  });
  document.querySelectorAll("#narrative-content button").forEach((button) => {
    const recoveryAction = button.dataset.directorCancel || button.dataset.directorRetry || button.dataset.directorRefresh;
    if (busy && !recoveryAction) button.disabled = true;
  });
}

function moveNarrativeStepper(event) {
  if (!["ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp", "Home", "End"].includes(event.key)) return;
  const buttons = [...document.querySelectorAll("#narrative-stepper [data-director-step]:not(:disabled)")];
  if (!buttons.length) return;
  const current = document.activeElement;
  const index = buttons.indexOf(current);
  let nextIndex = index < 0 ? 0 : index;
  if (event.key === "Home") nextIndex = 0;
  else if (event.key === "End") nextIndex = buttons.length - 1;
  else if (event.key === "ArrowRight" || event.key === "ArrowDown") nextIndex = (index + 1) % buttons.length;
  else nextIndex = (index - 1 + buttons.length) % buttons.length;
  event.preventDefault();
  buttons[nextIndex].click();
  document.querySelector(`#narrative-stepper [data-director-step="${buttons[nextIndex].dataset.directorStep}"]`)?.focus();
}

function setNarrativeError(error) {
  narrativeState.error = error?.code ? error : Object.assign(error || new Error("叙事任务失败"), { code: "failed" });
  narrativeState.status = narrativeState.error.code;
  renderNarrativeDirector();
  setStatus(`叙事导演：${narrativeErrorMessage(narrativeState.error)}`);
}

function resetNarrativeDirector(chapterId, revisionId) {
  narrativeContextVersion += 1;
  narrativeState = createNarrativeState(chapterId);
  narrativeState.chapterRevisionId = revisionId;
  renderNarrativeDirector();
}

function captureNarrativeContext() {
  return {
    version: narrativeContextVersion,
    epoch: narrativeContextEpoch,
    chapterId: narrativeState.chapterId,
    sessionId: narrativeState.session?.id || null,
  };
}

function narrativeOperationIsCurrent(context, { requireSession = false } = {}) {
  if (!context || context.version !== narrativeContextVersion) return false;
  if (context.chapterId !== narrativeState.chapterId || context.chapterId !== currentChapterId) return false;
  return !requireSession || context.sessionId === (narrativeState.session?.id || null);
}

function narrativeJobOperationIsCurrent(context) {
  return narrativeOperationIsCurrent(context, { requireSession: true });
}

async function restoreNarrativeDirector(chapter) {
  resetNarrativeDirector(chapter.id, chapter.current_revision_id || chapter.revision);
  const context = captureNarrativeContext();
  let sessionId = null;
  try { sessionId = globalThis.sessionStorage?.getItem(narrativeStorageKey(chapter.id)); } catch (_) { /* ignore */ }
  if (!sessionId) return;
  try {
    const session = await host.getNarrativeSession(sessionId);
    if (!narrativeOperationIsCurrent(context)) return;
    if (!session || session.chapter_id !== chapter.id || session.chapter_revision_id !== (chapter.current_revision_id || chapter.revision)) {
      forgetNarrativeSession(chapter.id);
      return;
    }
    const cardSet = await host.getCardSet(session.card_set_id);
    if (!narrativeOperationIsCurrent(context)) return;
    if (!cardSet) {
      narrativeState.error = Object.assign(new Error("卡牌上下文暂时无法恢复"), { code: "recovery_unavailable" });
      narrativeState.status = "recovery_unavailable";
      narrativeState.recoveryNotice = "卡牌上下文暂时无法恢复，已保留本地任务记录。";
      renderNarrativeDirector();
      return;
    }
    const outline = [...(session.drafts || [])].reverse().find((item) => item.kind === "outline");
    const draft = [...(session.drafts || [])].reverse().find((item) => item.kind === "draft");
    narrativeState = { ...createNarrativeState(chapter.id), chapterRevisionId: session.chapter_revision_id, cardSet, session, directions: session.directions || [], selectedDirectionId: session.decision?.selected_ids?.[0] || null, lockedBeats: session.decision?.locked_beats || [], decision: session.decision || null, outline: outline || null, draft: draft || null, status: session.status || "ready", activeStep: deriveNarrativeStep({ cardSet, decision: session.decision, outline, draft }) };
    const restoredJobs = await restoreNarrativeJobs(chapter.id, session.id);
    if (!narrativeOperationIsCurrent(context)) return;
    narrativeState.jobs = restoredJobs;
    renderNarrativeDirector();
    const active = activeNarrativeJob();
    if (active) {
      narrativeState.recoveryNotice = "正在恢复任务状态…";
      renderNarrativeDirector();
      resumeNarrativeJob(active[0], active[1], captureNarrativeContext()).catch(setNarrativeError);
    }
  } catch (error) {
    if (!narrativeOperationIsCurrent(context)) return;
    if (error?.code === "not_found") {
      forgetNarrativeSession(chapter.id);
      return;
    }
    narrativeState.error = Object.assign(error || new Error("恢复叙事会话失败"), { code: "recovery_unavailable" });
    narrativeState.status = "recovery_unavailable";
    narrativeState.recoveryNotice = "暂时无法连接到本地服务，已保留会话和任务记录；稍后重新打开章节即可恢复。";
    renderNarrativeDirector();
    setStatus("叙事会话暂时无法恢复，记录已保留");
  }
}

async function drawNarrativeCards() {
  if (!currentChapterId) { setStatus("请先打开一个章节"); return; }
  if (narrativeActionDisabled()) { setStatus("已有叙事任务在运行，请先等待或取消"); return false; }
  const requestedChapterId = currentChapterId;
  let operationVersion = narrativeContextVersion;
  narrativeState.busyTask = "cards";
  renderNarrativeDirector();
  try {
    if (editorIsDirty()) await saveChapter();
    if (currentChapterId !== requestedChapterId || narrativeContextVersion !== operationVersion) return false;
    const chapter = await api(`/api/chapter?id=${encodeURIComponent(requestedChapterId)}`);
    if (currentChapterId !== requestedChapterId || narrativeContextVersion !== operationVersion) return false;
    resetNarrativeDirector(chapter.id, chapter.current_revision_id || chapter.revision);
    operationVersion = narrativeContextVersion;
    narrativeState.busyTask = "cards";
    const context = captureNarrativeContext();
    setStatus("正在为本章抽卡…");
    const cardSet = await host.createCardSet({ chapter_id: chapter.id, expected_revision_id: chapter.current_revision_id || chapter.revision, count: 5, ...(DEMO ? { seed: 7 } : {}) });
    if (!narrativeOperationIsCurrent(context)) return false;
    const session = await host.createNarrativeSession({ chapter_id: chapter.id, card_set_id: cardSet.id });
    if (!narrativeOperationIsCurrent(context)) return false;
    narrativeState.cardSet = cardSet;
    narrativeState.session = session;
    narrativeState.chapterRevisionId = session.chapter_revision_id || chapter.current_revision_id || chapter.revision;
    narrativeState.status = "ready";
    rememberNarrativeSession(session);
    renderNarrativeDirector();
    setStatus("抽卡完成：可以生成三条剧情方向");
    return true;
  } catch (error) {
    if (currentChapterId === requestedChapterId && narrativeContextVersion === operationVersion) throw error;
    return false;
  } finally {
    if (narrativeContextVersion === operationVersion && narrativeState.busyTask === "cards") {
      narrativeState.busyTask = null;
      renderNarrativeDirector();
    }
  }
}

function narrativeJobsStorageKey(chapterId) {
  return `storyos:narrative-jobs:${chapterId}`;
}

function serializeNarrativeJob(job, sessionId = null, contextVersion = null, contextEpoch = null) {
  return {
    id: job.id,
    status: job.status,
    task: job.task,
    attempt: job.attempt,
    error: job.error || null,
    session_id: sessionId,
    context_version: contextVersion,
    context_epoch: contextEpoch,
  };
}

function storedNarrativeJobRecords(value) {
  if (Array.isArray(value)) return value.filter((item) => item && typeof item === "object");
  return value && typeof value === "object" ? [value] : [];
}

function readStoredNarrativeJobs(chapterId) {
  try {
    const saved = JSON.parse(globalThis.sessionStorage?.getItem(narrativeJobsStorageKey(chapterId)) || "null");
    return saved && typeof saved === "object" ? saved : {};
  } catch (_) {
    return {};
  }
}

function writeStoredNarrativeJob(snapshot, taskKey, job, sessionId, contextVersion = null, contextEpoch = null) {
  const next = serializeNarrativeJob(job, sessionId, contextVersion, contextEpoch);
  const records = storedNarrativeJobRecords(snapshot[taskKey]);
  const normalizedSessionId = sessionId || null;
  const existingIndex = records.findIndex((item) => (item.session_id || null) === normalizedSessionId || item.id === job.id);
  const existing = existingIndex >= 0 ? records[existingIndex] : null;
  if (existing && normalizedSessionId && existing.session_id === normalizedSessionId
      && existing.context_epoch === contextEpoch
      && Number.isFinite(existing.context_version) && Number.isFinite(contextVersion)
      && existing.context_version > contextVersion) return;
  if (existingIndex >= 0) records[existingIndex] = next;
  else records.push(next);
  snapshot[taskKey] = records.length === 1 ? records[0] : records;
}

function persistDetachedNarrativeJob(context, taskKey, job) {
  if (!context?.chapterId || !job?.id) return;
  try {
    const snapshot = readStoredNarrativeJobs(context.chapterId);
    writeStoredNarrativeJob(snapshot, taskKey, job, context.sessionId, context.version, context.epoch);
    globalThis.sessionStorage?.setItem(narrativeJobsStorageKey(context.chapterId), JSON.stringify(snapshot));
  } catch (_) {
    // Job recovery is an enhancement; private browsing may disable storage.
  }
}

function persistNarrativeJobs() {
  if (!narrativeState.chapterId) return;
  try {
    const snapshot = readStoredNarrativeJobs(narrativeState.chapterId);
    const sessionId = narrativeState.session?.id || null;
    Object.entries(narrativeState.jobs).forEach(([key, job]) => {
      if (job?.id) writeStoredNarrativeJob(snapshot, key, job, sessionId, narrativeContextVersion, narrativeContextEpoch);
    });
    globalThis.sessionStorage?.setItem(narrativeJobsStorageKey(narrativeState.chapterId), JSON.stringify(snapshot));
  } catch (_) {
    // Job recovery is an enhancement; private browsing may disable storage.
  }
}

async function restoreNarrativeJobs(chapterId, sessionId = null) {
  if (!sessionId) return {};
  const saved = readStoredNarrativeJobs(chapterId);
  const entries = await Promise.all(Object.entries(saved).map(async ([key, item]) => {
    const candidates = storedNarrativeJobRecords(item).filter((candidate) => candidate.id && (!candidate.session_id || candidate.session_id === sessionId));
    if (!candidates.length) return null;
    const bound = candidates.filter((candidate) => candidate.session_id === sessionId).reverse();
    const legacy = candidates.filter((candidate) => !candidate.session_id).reverse();
    for (const candidate of [...bound, ...legacy]) {
      try {
        const job = await host.getNarrativeJob(candidate.id);
        if (narrativeJobMatchesSession(job, sessionId)) return [key, job];
      } catch (_) {
        // Try the next candidate; an explicitly bound fallback may still be recoverable below.
      }
    }
    const fallback = bound[0];
    if (!fallback) return null;
    const recovered = { ...fallback };
    if (!recovered.error && (recovered.status === "queued" || recovered.status === "running")) {
      recovered.error = { code: "recovery_unavailable", message: "暂时无法读取任务状态。" };
    }
    return [key, recovered];
  }));
  return Object.fromEntries(entries.filter(Boolean));
}

function narrativeJobSessionId(job) {
  return job?.input?.generation_id || job?.generation_id || null;
}

function narrativeJobMatchesSession(job, sessionId) {
  return Boolean(job && sessionId && narrativeJobSessionId(job) === sessionId);
}

function narrativeJobRecoveryError() {
  return Object.assign(new Error("任务不属于当前叙事会话，已拒绝结果应用。"), { code: "recovery_unavailable" });
}

function applyNarrativeJobResult(taskKey, completed) {
  if (taskKey === "directions") {
    narrativeState.directions = narrativeArtifact(completed, "directions") || [];
    narrativeState.activeStep = "directions";
  } else if (taskKey === "outline") {
    narrativeState.outline = narrativeArtifact(completed, "draft");
    narrativeState.activeStep = "outline";
  } else if (taskKey === "draft") {
    narrativeState.draft = narrativeArtifact(completed, "draft");
    narrativeState.activeStep = "draft";
  } else if (taskKey === "audit") {
    narrativeState.audit = narrativeArtifact(completed, "audit");
    narrativeState.activeStep = "audit";
  }
}

async function runNarrativeJob(taskKey, job, context = captureNarrativeContext()) {
  if (!narrativeJobOperationIsCurrent(context)) return false;
  if (!narrativeJobMatchesSession(job, context.sessionId)) {
    if (narrativeJobOperationIsCurrent(context)) setNarrativeError(narrativeJobRecoveryError());
    return false;
  }
  narrativeState.jobs[taskKey] = job;
  narrativeState.status = job.status;
  narrativeState.error = null;
  persistNarrativeJobs();
  renderNarrativeDirector();
  let current = job;
  try {
    for (let attempt = 0; !isNarrativeJobTerminal(current?.status) && attempt < 90; attempt += 1) {
      await new Promise((resolve) => setTimeout(resolve, DEMO ? 0 : 350));
      if (!narrativeJobOperationIsCurrent(context)) return false;
      current = await host.getNarrativeJob(current.id);
      if (!current) throw Object.assign(new Error("任务记录不存在"), { code: "not_found" });
      if (!narrativeJobMatchesSession(current, context.sessionId)) throw narrativeJobRecoveryError();
      if (!narrativeJobOperationIsCurrent(context)) return false;
      narrativeState.jobs[taskKey] = current;
      narrativeState.status = current.status;
      persistNarrativeJobs();
      renderNarrativeDirector();
    }
    if (!isNarrativeJobTerminal(current?.status)) throw Object.assign(new Error("任务等待超时"), { code: "provider_timeout" });
    if (current.status !== "succeeded") {
      if (!narrativeJobOperationIsCurrent(context)) return false;
      const error = Object.assign(new Error(current.error?.message || narrativeStatusLabel(current.error?.code || current.status)), { code: current.error?.code || current.status });
      setNarrativeError(error);
      return false;
    }
    if (!narrativeJobOperationIsCurrent(context)) return false;
    applyNarrativeJobResult(taskKey, current);
    narrativeState.status = "ready";
    narrativeState.error = null;
    narrativeState.recoveryNotice = null;
    persistNarrativeJobs();
    renderNarrativeDirector();
    return true;
  } catch (error) {
    if (!narrativeJobOperationIsCurrent(context)) return false;
    setNarrativeError(error);
    return false;
  }
}

async function startNarrativeJob(taskKey, createJob) {
  if (!canStartNarrativeTask(narrativeState)) {
    setStatus("已有叙事任务在运行，请先等待或取消");
    return false;
  }
  narrativeState.busyTask = taskKey;
  narrativeState.recoveryNotice = null;
  const context = captureNarrativeContext();
  renderNarrativeDirector();
  try {
    const job = await createJob();
    if (!narrativeJobOperationIsCurrent(context)) {
      persistDetachedNarrativeJob(context, taskKey, job);
      return false;
    }
    return await runNarrativeJob(taskKey, job, context);
  } catch (error) {
    if (!narrativeJobOperationIsCurrent(context)) return false;
    setNarrativeError(error);
    return false;
  } finally {
    if (narrativeJobOperationIsCurrent(context)) {
      if (narrativeState.busyTask === taskKey) narrativeState.busyTask = null;
      renderNarrativeDirector();
    }
  }
}

async function resumeNarrativeJob(taskKey, job, context = captureNarrativeContext()) {
  if (narrativeState.busyTask) return false;
  if (!narrativeJobOperationIsCurrent(context)) return false;
  narrativeState.busyTask = taskKey;
  narrativeState.recoveryNotice = "刷新后已恢复追踪，任务仍由后台运行。";
  renderNarrativeDirector();
  try {
    return await runNarrativeJob(taskKey, job, context);
  } finally {
    if (narrativeJobOperationIsCurrent(context) && narrativeState.busyTask === taskKey) {
      narrativeState.busyTask = null;
      renderNarrativeDirector();
    }
  }
}

async function generateNarrativeDirections() {
  if (!narrativeState.session) return drawNarrativeCards();
  narrativeState.activeStep = "directions";
  return startNarrativeJob("directions", () => host.generateDirections(narrativeState.session.id, { input_fingerprint: narrativeState.session.input_fingerprint, option_count: 3 }));
}

async function selectNarrativeDirection(directionId) {
  if (!narrativeState.session) return;
  if (!canStartNarrativeTask(narrativeState)) {
    setStatus("叙事任务运行中，请先等待或取消");
    return;
  }
  const context = captureNarrativeContext();
  const sessionId = narrativeState.session.id;
  narrativeState.busyTask = "direction-choice";
  renderNarrativeDirector();
  try {
    const decision = await host.chooseDirection(narrativeState.session.id, { selected_ids: [directionId], locked_beats: narrativeState.lockedBeats, merged_payload: null });
    if (!narrativeOperationIsCurrent(context) || narrativeState.session?.id !== sessionId) return false;
    narrativeState = invalidateNarrativeDownstream(narrativeState, "directions");
    narrativeState.selectedDirectionId = directionId;
    narrativeState.decision = decision;
    narrativeState.activeStep = "outline";
    narrativeState.status = "ready";
    persistNarrativeJobs();
    renderNarrativeDirector();
    setStatus("方向已采用，仍可锁定节拍后生成大纲");
    return true;
  } catch (error) {
    if (narrativeJobOperationIsCurrent(context)) setNarrativeError(error);
    return false;
  } finally {
    if (narrativeJobOperationIsCurrent(context) && narrativeState.busyTask === "direction-choice") {
      narrativeState.busyTask = null;
      renderNarrativeDirector();
    }
  }
}

function toggleNarrativeBeat(key) {
  if (!canStartNarrativeTask(narrativeState)) {
    setStatus("叙事任务运行中，请先等待或取消");
    return;
  }
  const index = narrativeState.lockedBeats.findIndex((item) => item.key === key);
  if (index >= 0) narrativeState.lockedBeats.splice(index, 1);
  else narrativeState.lockedBeats.push({ key, direction_id: key.split("::")[0], beat: key.split("::").slice(1).join("::") });
  narrativeState = invalidateNarrativeDownstream(narrativeState, "directions");
  narrativeState.activeStep = "directions";
  persistNarrativeJobs();
  renderNarrativeDirector();
}

async function toggleNarrativeCard(cardId) {
  if (!narrativeState.cardSet) return;
  if (!canStartNarrativeTask(narrativeState)) {
    setStatus("叙事任务运行中，请先等待或取消");
    return;
  }
  const context = captureNarrativeContext();
  narrativeState.busyTask = "cards";
  renderNarrativeDirector();
  const card = narrativeState.cardSet.cards.find((item) => item.id === cardId);
  let cardSet;
  try {
    cardSet = await host.setCardLock(narrativeState.cardSet.id, cardId, !card?.locked);
  } catch (error) {
    if (narrativeJobOperationIsCurrent(context)) {
      setNarrativeError(error);
      if (narrativeState.busyTask === "cards") narrativeState.busyTask = null;
      renderNarrativeDirector();
    }
    return false;
  }
  if (!narrativeJobOperationIsCurrent(context) || narrativeState.cardSet?.id !== cardSet.id) return false;
  narrativeState.cardSet = cardSet;
  narrativeState = invalidateNarrativeDownstream(narrativeState, "cards");
  persistNarrativeJobs();
  renderNarrativeDirector();
  if (narrativeJobOperationIsCurrent(context) && narrativeState.busyTask === "cards") {
    narrativeState.busyTask = null;
    renderNarrativeDirector();
  }
}

async function generateNarrativeOutline() {
  if (!narrativeState.session || !narrativeState.decision) return;
  narrativeState.activeStep = "outline";
  return startNarrativeJob("outline", () => host.generateOutline(narrativeState.session.id, { decision_id: narrativeState.decision.id, input_fingerprint: narrativeState.session.input_fingerprint }));
}

async function generateNarrativeDraft() {
  if (!narrativeState.session || !narrativeState.outline) return;
  narrativeState.activeStep = "draft";
  return startNarrativeJob("draft", () => host.generateDraft(narrativeState.session.id, { draft_run_id: narrativeState.outline.id, input_fingerprint: narrativeState.session.input_fingerprint }));
}

async function generateNarrativeAudit() {
  if (!narrativeState.session || !narrativeState.draft) return;
  narrativeState.activeStep = "audit";
  return startNarrativeJob("audit", () => host.generateAudit(narrativeState.session.id, { draft_run_id: narrativeState.draft.id, input_fingerprint: narrativeState.session.input_fingerprint }));
}

async function applyNarrativeDraft() {
  if (!narrativeState.draft || !narrativeState.session) return;
  const editorState = editorSession.getState();
  if (editorState.dirty || editorState.saving) {
    showApplyMessage("正文仍有未保存修改，请先保存；保存后可能需要重新生成草稿。");
    return false;
  }
  if (narrativeState.session.chapter_revision_id && currentChapterRevisionId
      && narrativeState.session.chapter_revision_id !== currentChapterRevisionId) {
    showApplyMessage("正文已改变，请基于当前正文重新生成草稿。");
    return false;
  }
  if (narrativeState.draft.status === "applied") {
    showApplyMessage("这份草稿已经接受到章节，不能重复接受。");
    return false;
  }
  if (!canStartNarrativeTask(narrativeState)) {
    setStatus("叙事任务运行中，请先等待或取消");
    return false;
  }
  const context = captureNarrativeContext();
  showApplyMessage("");
  setNarrativeApplyBusy(true);
  narrativeState.busyTask = "apply";
  renderNarrativeDirector();
  try {
    const result = await host.applyNarrativeDraft(narrativeState.draft.id, { expected_revision_id: narrativeState.session.chapter_revision_id, idempotency_key: `lite-narrative-apply-${narrativeState.draft.id}` });
    if (!narrativeJobOperationIsCurrent(context)) return false;
    narrativeState.draft.status = "applied";
    narrativeState.chapterRevisionId = result.revision.id;
    currentChapterRevisionId = result.revision.id;
    narrativeState.session.status = "stale";
    const appliedSnapshot = { ...chapterSnapshot(), body: result.revision.body };
    const appliedRefId = documentRefIdForChapter(currentChapterId);
    if (editorDocumentStore.has(appliedRefId)) {
      const previousState = editorDocumentStore.get(appliedRefId);
      editorDocumentStore.replace(appliedRefId, appliedSnapshot, {
        sourceRevision: result.revision.id,
        viewState: previousState.viewState,
      });
    } else {
      editorDocumentStore.open({
        documentRefId: appliedRefId,
        chapterId: currentChapterId,
        snapshot: appliedSnapshot,
        sourceRevision: result.revision.id,
      });
    }
    editorAdapter?.setDocument(appliedSnapshot, editorDocumentStore.get(appliedRefId).viewState);
    editorSession.replaceContext(currentChapterId, appliedSnapshot);
    syncWorkspaceDocumentState(appliedRefId);
    forgetNarrativeSession(narrativeState.chapterId);
    narrativeState.activeStep = "audit";
    narrativeState.status = "ready";
    showApplyMessage("草稿已接受到章节；正文仍需你继续编辑，正典尚未提交。");
    renderNarrativeDirector();
    await refreshState();
    setStatus("草稿已写入新的工作 revision；请在底部提交正典");
    return true;
  } catch (error) {
    if (narrativeJobOperationIsCurrent(context)) setNarrativeError(error);
    return false;
  } finally {
    setNarrativeApplyBusy(false);
    if (narrativeJobOperationIsCurrent(context) && narrativeState.busyTask === "apply") {
      narrativeState.busyTask = null;
      renderNarrativeDirector();
    }
  }
}

async function cancelNarrativeTask(taskKey) {
  const job = narrativeState.jobs[taskKey];
  if (!job || narrativeState.busyTask) return false;
  const context = captureNarrativeContext();
  narrativeState.busyTask = taskKey;
  renderNarrativeDirector();
  try {
    const canceled = await host.cancelNarrativeJob(job.id);
    if (!narrativeJobOperationIsCurrent(context)) return false;
    narrativeState.jobs[taskKey] = canceled;
    narrativeState.status = canceled.status;
    narrativeState.recoveryNotice = null;
    narrativeState.error = null;
    persistNarrativeJobs();
    setStatus("叙事任务已取消，可以重新生成");
    return true;
  } catch (error) {
    if (narrativeJobOperationIsCurrent(context)) setNarrativeError(error);
    return false;
  } finally {
    if (narrativeJobOperationIsCurrent(context) && narrativeState.busyTask === taskKey) {
      narrativeState.busyTask = null;
      renderNarrativeDirector();
    }
  }
}

async function refreshNarrativeTask(taskKey) {
  const job = narrativeState.jobs[taskKey];
  if (!job || narrativeState.busyTask) return false;
  const context = captureNarrativeContext();
  narrativeState.busyTask = taskKey;
  renderNarrativeDirector();
  try {
    const current = await host.getNarrativeJob(job.id);
    if (!current) throw Object.assign(new Error("任务记录不存在"), { code: "not_found" });
    if (!narrativeJobOperationIsCurrent(context)) return false;
    narrativeState.jobs[taskKey] = current;
    narrativeState.status = current.status;
    narrativeState.error = null;
    if (current.status === "succeeded") {
      applyNarrativeJobResult(taskKey, current);
      narrativeState.status = "ready";
      narrativeState.recoveryNotice = null;
      setStatus("任务已完成，结果已恢复");
    } else {
      narrativeState.recoveryNotice = current.status === "outcome_unknown"
        ? "结果仍无法确认，请检查 Provider 后再决定下一步。"
        : "状态已刷新。";
      setStatus(`叙事任务状态：${narrativeStatusLabel(current.error?.code || current.status)}`);
    }
    persistNarrativeJobs();
    return true;
  } catch (error) {
    if (narrativeJobOperationIsCurrent(context)) setNarrativeError(error);
    return false;
  } finally {
    if (narrativeJobOperationIsCurrent(context) && narrativeState.busyTask === taskKey) {
      narrativeState.busyTask = null;
      renderNarrativeDirector();
    }
  }
}

async function retryNarrativeTask(taskKey) {
  const job = narrativeState.jobs[taskKey];
  if (!job || !canStartNarrativeTask(narrativeState)) return;
  const context = captureNarrativeContext();
  narrativeState.busyTask = taskKey;
  narrativeState.recoveryNotice = null;
  renderNarrativeDirector();
  try {
    const retried = await host.retryNarrativeJob(job.id, `lite-narrative-retry-${job.id}-${Date.now()}`);
    let hydrated = retried;
    if (!narrativeJobMatchesSession(hydrated, context.sessionId)) {
      try {
        hydrated = await host.getNarrativeJob(retried?.id);
      } catch (error) {
        if (!narrativeJobOperationIsCurrent(context)) {
          persistDetachedNarrativeJob(context, taskKey, retried);
          return false;
        }
        throw Object.assign(error || narrativeJobRecoveryError(), { code: "recovery_unavailable" });
      }
    }
    if (!narrativeJobOperationIsCurrent(context)) {
      persistDetachedNarrativeJob(context, taskKey, hydrated || retried);
      return false;
    }
    if (!narrativeJobMatchesSession(hydrated, context.sessionId)) throw narrativeJobRecoveryError();
    return await runNarrativeJob(taskKey, hydrated, context);
  } catch (error) {
    if (narrativeJobOperationIsCurrent(context)) setNarrativeError(error);
    return false;
  } finally {
    if (narrativeJobOperationIsCurrent(context) && narrativeState.busyTask === taskKey) {
      narrativeState.busyTask = null;
      renderNarrativeDirector();
    }
  }
}

// ---------- 审查 (Slice 4) ----------

const DISMISS_LABELS = { once: "本次忽略", chapter: "本章忽略", intent: "作者有意", whitelist: "加入白名单" };

async function runAudit() {
  if (!currentChapterId) return;
  setStatus("Running version-bound review...");
  const chapter = await api(`/api/chapter?id=${encodeURIComponent(currentChapterId)}`);
  const proposalResult = await api("/api/proposals");
  const revisionId = chapter.current_revision_id || chapter.revision;
  const pending = (proposalResult.proposals || []).filter((proposal) => proposal.status === "pending" && (!proposal.input_revision || proposal.input_revision === revisionId));
  const hadChoices = document.querySelectorAll("#audit-proposals input[data-proposal-id]").length > 0;
  renderAuditProposals(pending);
  if (pending.length && !hadChoices) {
    setStatus("已加载待确认提案，请先选择要审阅的项目，再次运行审查。");
    return;
  }
  const selectedProposalIds = [...document.querySelectorAll("#audit-proposals input[data-proposal-id]:checked")].map((input) => input.dataset.proposalId);
  const report = await post("/api/audit", {
    chapter_id: currentChapterId,
    chapter_revision_id: revisionId,
    selected_proposal_ids: selectedProposalIds,
    run_rules: true,
  });
  currentAudit = { ...report, revisionId, selectedProposalIds };
  renderFindings(report);
  if (report.pending) {
    setStatus("服务器规则尚未完成，当前报告不能提交正典。");
    return;
  }
  setStatus(`Review complete: ${report.findings.length} findings; ${selectedProposalIds.length} proposals selected` +
    (report.suppressed ? `, ${report.suppressed} waived` : "") +
    (report.demo ? " (demo mode)" : ""));
}

const NARRATIVE_CARD_LABELS = {
  event: "事件", conflict: "冲突", revelation: "揭示", cost: "代价", image: "意象",
};

function narrativeStorageKey(chapterId) {
  return `storyos:narrative-session:${chapterId}`;
}

function rememberNarrativeSession(session) {
  try {
    if (session?.chapter_id && session?.id) globalThis.sessionStorage?.setItem(narrativeStorageKey(session.chapter_id), session.id);
  } catch (_) {
    // Session recovery is an enhancement; private browsing may disable storage.
  }
}

function forgetNarrativeSession(chapterId) {
  try {
    globalThis.sessionStorage?.removeItem(narrativeStorageKey(chapterId));
    globalThis.sessionStorage?.removeItem(narrativeJobsStorageKey(chapterId));
  } catch (_) { /* ignore */ }
}

function narrativeArtifact(job, key) {
  return job?.result?.artifact?.[key] ?? job?.result?.[key] ?? null;
}

function narrativeErrorMessage(error) {
  const messages = {
    provider_unavailable: "模型尚未配置。可以在设置里配置，也可以继续查看已有草稿。",
    provider_timeout: "模型响应超时。可以重试，或先回到正文继续写。",
    invalid_model_output: "模型返回的结果无法通过结构校验，正文没有被改动。",
    provider_error: "模型服务返回错误，正文没有被改动。",
    generation_stale: "章节已经发生变化，这个叙事会话需要重新开始。",
    revision_conflict: "章节版本已经变化，草稿没有被应用。请刷新正文后重新开始叙事流程。",
    not_found: "任务记录不存在，无法恢复这次生成。",
    canceled: "叙事任务已取消，正文没有被改动。",
    recovery_unavailable: "暂时无法恢复叙事会话，已保留本地任务记录。",
    outcome_unknown: "模型调用结果未知，请人工确认后再决定是否重试。",
  };
  return messages[error?.code] || error?.message || "叙事任务没有完成。";
}
function renderFindings(report) {
  const ul = $("#findings");
  ul.innerHTML = "";
  for (const f of (report.findings || [])) {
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
        const reason = prompt("填写本次豁免理由", "作者确认并接受该问题");
        if (!reason?.trim()) return;
        if (f.id) await post("/api/audit/dismiss", { finding_id: f.id, scope: scope === "project" ? "project" : "chapter", reason });
        else await post("/api/audit/dismiss", { rule_key: f.rule_key, scope, chapter_id: currentChapterId, reason });
        li.remove();
        setStatus(`已豁免: ${label}`);
      };
      actions.appendChild(btn);
    }
    ul.appendChild(li);
  }
  if (!(report.findings || []).length) {
    const empty = document.createElement("li");
    empty.className = "dim";
    empty.textContent = report.pending ? "尚未完成服务器规则审查，不能判定为无问题" : "规则已执行，未发现阻断问题";
    ul.appendChild(empty);
  }
  renderWorkspaceDock();
}

function renderAuditProposals(proposals) {
  const box = $("#audit-proposals");
  const previousSelection = new Set([...box.querySelectorAll("input[data-proposal-id]:checked")].map((input) => input.dataset.proposalId));
  box.textContent = "";
  if (!proposals.length) {
    const empty = document.createElement("span");
    empty.className = "dim";
    empty.textContent = "当前章节没有可供审阅的 pending 提案。";
    box.appendChild(empty);
    return;
  }
  for (const proposal of proposals) {
    const label = document.createElement("label");
    label.className = "audit-proposal-option";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.dataset.proposalId = proposal.id;
    input.checked = currentAudit?.selectedProposalIds?.includes(proposal.id) || previousSelection.has(proposal.id);
    input.onchange = () => {
      currentAudit = null;
      setStatus("提案选择已变化，请重新运行服务器审查。");
    };
    const payload = proposal.payload || {};
    const title = proposal.proposal_type === "relation"
      ? `${payload.from || payload.from_entity_id || "?"} → ${payload.to || payload.to_entity_id || "?"} · ${payload.type || "关系"}`
      : `${payload.subject || "?"} · ${payload.predicate || "?"} = ${payload.object || "?"}`;
    label.append(input, document.createTextNode(title));
    box.appendChild(label);
  }
}

async function loadAuditProposals(revisionId) {
  const result = await api("/api/proposals");
  const pending = (result.proposals || []).filter((proposal) => proposal.status === "pending" && (!proposal.input_revision || proposal.input_revision === revisionId));
  renderAuditProposals(pending);
}

// ---------- 提交 / 回滚 / 导出 (Slice 5) ----------

async function commitCanon() {
  if (!currentChapterId) return;
  await saveChapter();
  const chapter = await api(`/api/chapter?id=${encodeURIComponent(currentChapterId)}`);
  const state = await api("/api/state");
  const revisionId = chapter.current_revision_id || chapter.revision;
  if (!currentAudit || currentAudit.revisionId !== revisionId || currentAudit.pending) {
    throw jsonError("audit_required", "请先运行完成服务器规则审查，再提交正典。");
  }
  const m = await post("/api/commit", {
    chapter_id: currentChapterId,
    chapter_revision_id: revisionId,
    audit_id: currentAudit.id,
    selected_proposal_ids: currentAudit.selectedProposalIds || [],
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
  const preview = await api(`/api/snapshot-diff?id=${encodeURIComponent(snapshotId)}`);
  const previewText = [
    `恢复范围：${preview.restore_scope === "full" ? "完整故事状态" : "仅章节正文（旧版本）"}`,
    `章节变化：${(preview.chapters || []).length}`,
    `正典/提案变化：${(preview.state_changes || []).map((item) => `${item.kind} ${item.current_count}→${item.target_count}`).join("、") || "无"}`,
  ].join("\n");
  if (!confirm(`${previewText}\n\n确认创建新的恢复节点？`)) return;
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
  if (out.artifact_id && typeof host.downloadArtifact === "function") {
    const destination = await host.downloadArtifact(out.artifact_id);
    setStatus(`${TAURI ? "已保存" : "已下载"} ${out.files} 个文件 → ${destination}`);
    return;
  }
  setStatus(out.path?.startsWith("演示模式") ? out.path : `已生成 ${out.files} 个导出文件`);
}

async function backupProject() {
  const out = await post("/api/backup", {});
  if (out.artifact_id && typeof host.downloadArtifact === "function") {
    const destination = await host.downloadArtifact(out.artifact_id);
    setStatus(`${TAURI ? "已保存" : "已下载"} 备份 → ${destination}`);
    return;
  }
  setStatus("已生成备份");
}

async function restoreBackupProject() {
  const out = await post("/api/backup", {});
  if (!out.artifact_id) throw jsonError("backup_missing", "备份没有返回文件标识。");
  const targetName = prompt("输入恢复副本目录名（仅允许单层目录名）", `restored-${Date.now()}`);
  if (!targetName) return;
  const restored = await post("/api/backup/restore", { artifact_id: out.artifact_id, target_name: targetName.trim() });
  setStatus(`已恢复副本 ${restored.target_name}，${restored.recovery_jobs || 0} 个任务等待人工确认`);
}

mountWorkspaceDocuments();
setWorkspacePane(workspacePane);
restoreWorkspaceUiState();
workspaceUiState = normalizeWorkspaceUiState(workspaceUiState, { narrow: isNarrowWorkspace() });
applyWorkspaceUiState();
restoreInspectorSectionState();
applyInspectorSectionState();
bindInspectorSectionControls();
$("#workspace-scrim").onclick = () => {
  workspaceReturnFocus = workspaceUiState.leftOpen ? $("#btn-toggle-left") : $("#btn-toggle-right");
  updateWorkspaceUiState({ ...workspaceUiState, leftOpen: false, rightOpen: false, narrowSurface: null, focusMode: false });
  setStatus("已关闭侧栏");
};
$("#btn-toggle-left").onclick = () => {
  if (isNarrowWorkspace() && !workspaceUiState.leftOpen) workspaceReturnFocus = $("#btn-toggle-left");
  updateWorkspaceUiState(toggleWorkspaceSurface(workspaceUiState, "left", { narrow: isNarrowWorkspace() }));
  setStatus(workspaceUiState.leftOpen ? "已显示故事导航" : "已隐藏故事导航");
};
$("#btn-toggle-right").onclick = () => {
  if (isNarrowWorkspace() && !workspaceUiState.rightOpen) workspaceReturnFocus = $("#btn-toggle-right");
  updateWorkspaceUiState(toggleWorkspaceSurface(workspaceUiState, "right", { narrow: isNarrowWorkspace() }));
  setStatus(workspaceUiState.rightOpen ? "已显示上下文检查器" : "已隐藏上下文检查器");
};
$("#btn-focus-mode").onclick = () => {
  updateWorkspaceUiState(setWorkspaceFocusMode(workspaceUiState, !workspaceUiState.focusMode));
  setStatus(workspaceUiState.focusMode ? "已进入专注模式" : "已退出专注模式");
};
$("#btn-editor-focus").onclick = () => {
  updateWorkspaceUiState(setWorkspaceFocusMode(workspaceUiState, !workspaceUiState.focusMode));
  setStatus(workspaceUiState.focusMode ? "已进入专注模式" : "已退出专注模式");
};
window.addEventListener("resize", () => {
  workspaceUiState = normalizeWorkspaceUiState(workspaceUiState, { narrow: isNarrowWorkspace() });
  applyWorkspaceUiState();
  persistWorkspaceUiState();
});
const workspaceMedia = globalThis.matchMedia?.("(max-width: 820px)");
workspaceMedia?.addEventListener?.("change", () => {
  workspaceUiState = normalizeWorkspaceUiState(workspaceUiState, { narrow: isNarrowWorkspace() });
  applyWorkspaceUiState();
  persistWorkspaceUiState();
});

bindDirectorWorkspace();
window.addEventListener("storyos:director-close", () => {
  if (currentDocumentView === "director") setDocumentView("chapter");
});
$("#btn-open-director").onclick = () => openDirectorDocument($("#btn-open-director"));
$("#btn-cards").textContent = "抽卡";
$("#btn-cards").onclick = () => drawNarrativeCards().catch(setNarrativeError);
$("#btn-audit").onclick = () => runAudit().catch((e) => setStatus("审查失败: " + e.message));
$("#btn-commit").onclick = () => commitCanon().catch((e) => setStatus("提交失败: " + e.message));
$("#btn-rollback").onclick = () => rollbackCanon().catch((e) => setStatus("回滚失败: " + e.message));
$("#btn-backup").onclick = () => backupProject().catch((e) => setStatus("备份失败: " + e.message));
$("#btn-restore-backup").onclick = () => restoreBackupProject().catch((e) => setStatus("恢复失败: " + e.message));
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
