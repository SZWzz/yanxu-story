/* StoryOS Lite — Slice 1 章节编辑 + Slice 2 正典/图谱/检索 */
const $ = (sel) => document.querySelector(sel);

let currentChapterId = null;
let entityNames = new Set();

function setStatus(msg) { $("#status").textContent = msg; }

function escapeHTML(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[char]));
}

async function api(path, options) {
  const resp = await fetch(path, options);
  const data = await resp.json();
  if (!resp.ok) throw new Error(data.error || resp.statusText);
  return data;
}

function post(path, body) {
  return api(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

// ---------- 状态与章节 ----------

async function refreshState() {
  const state = await api("/api/state");
  $("#project-title").textContent = state.project.title || "StoryOS Lite";
  if (state.demo_mode) $("#demo-badge").classList.remove("hidden");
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
}

async function openChapter(id) {
  const ch = await api(`/api/chapter?id=${encodeURIComponent(id)}`);
  currentChapterId = ch.id;
  $("#f-title").value = ch.title;
  $("#f-pov").value = ch.pov;
  $("#f-status").value = ch.status;
  $("#editor").value = ch.body;
  $("#editor").disabled = false;
  $("#chapter-meta").classList.remove("hidden");
  $("#contract-bar").classList.remove("hidden");
  const no = parseInt(id.split("-")[1], 10);
  if (!Number.isNaN(no)) $("#graph-chapter").value = no;
  setStatus(`已打开 ${ch.id}`);
  updateWordCount();
  document.querySelectorAll("#chapter-list li").forEach((li) =>
    li.classList.toggle("active", li.dataset.id === id));
  loadCards().catch(() => {});
  refreshGraph().catch(() => {});
}

async function saveChapter() {
  if (!currentChapterId) return;
  await post("/api/chapter/save", {
    id: currentChapterId,
    title: $("#f-title").value,
    pov: $("#f-pov").value,
    status: $("#f-status").value,
    body: $("#editor").value,
  });
  setStatus(`已保存 ${currentChapterId} · ${new Date().toLocaleTimeString()}`);
  refreshState();
}

async function newChapter() {
  const title = prompt("章节标题", "未命名章节");
  if (title === null) return;
  const pov = prompt("POV 角色 (可留空)", "") || "";
  const ch = await post("/api/chapter/new", { title, pov });
  await refreshState();
  openChapter(ch.id);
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
    const g = await api(`/api/graph?${params}`);
    renderGraph(g);
    renderGraphSummary(g.stats);
    renderInsights(g.insights, g);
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
    line.setAttribute("class", `edge${e.source_ref ? "" : " edge-unreferenced"}`);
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
  const refs = g.edges
    .filter((e) => e.from === node.name || e.to === node.name)
    .map((e) => `${e.type}（${e.source_ref || "无来源"}）`);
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
  ];
  for (const [label, value] of values) {
    const item = document.createElement("span");
    item.className = "summary-item";
    item.textContent = `${label} ${value}`;
    summary.appendChild(item);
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
$("#btn-new-chapter").onclick = () => newChapter().catch((e) => setStatus("新建失败: " + e.message));
$("#btn-new-entity").onclick = () => newEntity().catch((e) => setStatus("失败: " + e.message));
$("#btn-new-relation").onclick = () => newRelation().catch((e) => setStatus("失败: " + e.message));
$("#btn-graph").onclick = () => refreshGraph().catch((e) => setStatus("图谱失败: " + e.message));
$("#btn-extract").onclick = () => extractGraphCandidates().catch((e) => setStatus("提取失败: " + e.message));
$("#btn-search").onclick = () => doSearch().catch((e) => setStatus("检索失败: " + e.message));
$("#search-input").addEventListener("keydown", (e) => { if (e.key === "Enter") doSearch(); });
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
  setStatus(result.demo ? "已生成 3 张演示卡 (未配置模型)" : "已生成候选卡");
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
          await post("/api/cards/action", { card_id: c.id, action });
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
        setStatus(out.demo ? "已插入演示草稿" : "已插入草稿, 请审阅后保存");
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
  setStatus("审查中…");
  const report = await post("/api/audit", { chapter_id: currentChapterId });
  renderFindings(report);
  setStatus(`审查完成: ${report.findings.length} 个问题` +
    (report.suppressed ? `, 已豁免 ${report.suppressed}` : "") +
    (report.demo ? " (语义检查未启用: 演示模式)" : ""));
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
  const m = await post("/api/commit", { chapter_id: currentChapterId });
  setStatus(`已提交 ${m.id}: ${m.files ?? Object.keys(m.file_hashes).length} 个文件, ` +
    `提升 ${m.promoted_facts} 条事实为正典`);
}

async function rollbackCanon() {
  const data = await api("/api/snapshots");
  if (!data.snapshots.length) { setStatus("暂无快照"); return; }
  const menu = data.snapshots.map((s) => `${s.id} (章节 ${s.chapter_id})`).join("\n");
  const pick = prompt(`输入要回滚到的快照 id:\n${menu}`, data.snapshots.at(-1).id);
  if (!pick) return;
  const out = await post("/api/rollback", { snapshot_id: pick.trim() });
  setStatus(`已回滚到 ${out.rolled_back_to}, 快照保留 ${out.snapshots_kept} 个`);
  currentChapterId = null;
  refreshState();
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

refreshState().then(() => refreshGraph()).catch((e) => setStatus("加载失败: " + e.message));
