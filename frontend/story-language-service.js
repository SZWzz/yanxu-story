const STORY_TYPE_ALIASES = Object.freeze({
  人物: "character",
  character: "character",
  角色: "character",
  势力: "faction",
  faction: "faction",
  组织: "organization",
  organization: "organization",
  地点: "place",
  location: "place",
  place: "place",
  道具: "item",
  物件: "item",
  item: "item",
  事件: "event",
  event: "event",
  伏笔: "thread",
  故事线: "thread",
  thread: "thread",
  世界规则: "world_rule",
  world_rule: "world_rule",
  术语: "term",
  term: "term",
});

export const STORY_LANGUAGE_SERVICE_VERSION = "0.3.0-alpha.2";
export const SYMBOL_INDEX_VERSION = "story-symbol-index-2";
export const STORY_RULES_VERSION = "story-rules-1";

const TYPE_LABELS = Object.freeze({
  character: "人物",
  faction: "势力",
  organization: "组织",
  place: "地点",
  item: "物件",
  event: "事件",
  thread: "伏笔",
  world_rule: "世界规则",
  term: "术语",
});

function stableHash(value) {
  // This fingerprint is only a local cache key, never an authorization token.
  const input = String(value);
  let hash = 2166136261;
  for (let index = 0; index < input.length; index += 1) {
    hash ^= input.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return (hash >>> 0).toString(16).padStart(8, "0");
}

function normalizeText(value) {
  return String(value ?? "").normalize("NFC").trim();
}

function normalizeType(value) {
  const raw = normalizeText(value).toLocaleLowerCase();
  return STORY_TYPE_ALIASES[value] || STORY_TYPE_ALIASES[raw] || null;
}

function normalizeEntity(entity = {}) {
  return {
    id: normalizeText(entity.id),
    projectId: normalizeText(entity.project_id ?? entity.projectId),
    type: normalizeType(entity.type ?? entity.kind ?? entity.entity_type)
      || normalizeText(entity.type ?? entity.kind ?? entity.entity_type),
    name: normalizeText(entity.name ?? entity.label),
    aliases: Array.isArray(entity.aliases)
      ? entity.aliases.map(normalizeText).filter(Boolean)
      : [],
    status: normalizeText(entity.status) || "active",
  };
}

function parseStoryLink(rawTarget) {
  const content = normalizeText(rawTarget);
  const separator = content.indexOf("|");
  const target = normalizeText(separator === -1 ? content : content.slice(0, separator));
  const label = normalizeText(separator === -1 ? "" : content.slice(separator + 1));
  const slash = target.indexOf("/");
  const prefix = slash === -1 ? "" : normalizeText(target.slice(0, slash));
  const identifier = normalizeText(slash === -1 ? target : target.slice(slash + 1));
  return {
    raw: content,
    target,
    label: label || identifier,
    typeHint: prefix ? normalizeType(prefix) : null,
    typeLabel: prefix || null,
    identifier,
  };
}

function entityMatchesType(entity, typeHint) {
  return !typeHint || entity.type === typeHint;
}

function referenceDiagnostic(reference, code, message, severity = "warning") {
  return {
    id: `${code}:${reference.start}:${reference.end}`,
    code,
    severity,
    message,
    start: reference.start,
    end: reference.end,
    referenceId: reference.id,
  };
}

function resolveStoryLink(parsed, entities, projectId) {
  const visible = entities.filter((entity) => !entity.projectId || entity.projectId === projectId);
  const byId = visible.find((entity) => entity.id === parsed.identifier);

  if (byId) {
    if (!entityMatchesType(byId, parsed.typeHint)) {
      return {
        state: "invalid",
        entity: byId,
        diagnostic: [
          "type_mismatch",
          `链接类型为${parsed.typeLabel || "未指定"}，但对象是${TYPE_LABELS[byId.type] || byId.type}。`,
          "error",
        ],
      };
    }
    if (byId.status === "archived") {
      return {
        state: "stale",
        entity: byId,
        diagnostic: [
          "stale_reference",
          `链接目标“${byId.name}”已归档，当前引用需要复核。`,
          "warning",
        ],
      };
    }
    return { state: "confirmed", entity: byId };
  }

  const candidates = visible.filter((entity) => {
    if (!entityMatchesType(entity, parsed.typeHint)) return false;
    return entity.name === parsed.identifier || entity.aliases.includes(parsed.identifier);
  });
  if (candidates.length > 1) {
    return {
      state: "ambiguous",
      entity: null,
      candidates,
      diagnostic: [
        "ambiguous_reference",
        `“${parsed.identifier}”匹配多个${parsed.typeLabel || "故事对象"}，请选择稳定 ID。`,
        "warning",
      ],
    };
  }
  if (candidates.length === 1) {
    const [entity] = candidates;
    if (entity.status === "archived") {
      return {
        state: "stale",
        entity,
        diagnostic: [
          "stale_reference",
          `链接目标“${entity.name}”已归档，当前引用需要复核。`,
          "warning",
        ],
      };
    }
    return { state: "confirmed", entity };
  }

  return {
    state: "unresolved",
    entity: null,
    diagnostic: [
      "unresolved_reference",
      `找不到当前项目中的对象“${parsed.identifier}”，链接仍保持待确认。`,
      "warning",
    ],
  };
}

function makeReference({ match, parsed, resolution }) {
  const labelOffset = match[0].indexOf(parsed.label);
  const labelStart = match.index + Math.max(2, labelOffset);
  return {
    id: `reference:${match.index}:${match.index + match[0].length}`,
    start: match.index,
    end: match.index + match[0].length,
    labelStart,
    labelEnd: labelStart + parsed.label.length,
    raw: match[0],
    target: parsed.target,
    label: parsed.label,
    typeHint: parsed.typeHint,
    typeLabel: parsed.typeLabel,
    entityId: resolution.entity?.id || null,
    entityType: resolution.entity?.type || parsed.typeHint || null,
    state: resolution.state,
    candidateEntityIds: (resolution.candidates || []).map((entity) => entity.id),
  };
}

function parseHeadings(text) {
  const symbols = [];
  const linePattern = /^(#{1,6})[ \t]+([^\n]+)$/gm;
  for (const match of text.matchAll(linePattern)) {
    const title = normalizeText(match[2]);
    const start = match.index;
    const labelStart = start + match[0].indexOf(match[2]);
    symbols.push({
      id: `heading:${start}`,
      kind: "heading",
      level: match[1].length,
      label: title,
      start,
      end: start + match[0].length,
      labelStart,
      labelEnd: labelStart + match[2].length,
    });
  }
  return symbols;
}

function addProtectedRange(ranges, match) {
  if (!match || !match[0]) return;
  const start = Number(match.index ?? 0);
  ranges.push({ start, end: start + match[0].length });
}

function protectedStoryRanges(text) {
  const ranges = [];
  const frontmatter = text.match(/^---(?:\r?\n|$)[\s\S]*?(?:\r?\n---)(?:\r?\n|$)/);
  addProtectedRange(ranges, frontmatter);
  for (const pattern of [
    /```[\s\S]*?```/g,
    /`[^`\r\n]+`/g,
    /\[\[[^\]\r\n]+\]\]/g,
    /<!--[\s\S]*?-->/g,
  ]) {
    for (const match of text.matchAll(pattern)) addProtectedRange(ranges, match);
  }
  return ranges.sort((left, right) => left.start - right.start || left.end - right.end);
}

function rangesOverlap(start, end, ranges) {
  return ranges.some((range) => start < range.end && end > range.start);
}

function isAsciiWordCharacter(value) {
  return Boolean(value) && /[A-Za-z0-9_]/.test(value);
}

function hasValidMentionBoundary(text, start, end, term) {
  const first = term[0];
  const last = term[term.length - 1];
  if (isAsciiWordCharacter(first) && isAsciiWordCharacter(text[start - 1])) return false;
  if (isAsciiWordCharacter(last) && isAsciiWordCharacter(text[end])) return false;
  return true;
}

function entityMentionStats(mentions) {
  const byType = {};
  const entityIds = new Set();
  for (const mention of mentions) {
    const type = mention.entityType || "ambiguous";
    byType[type] = (byType[type] || 0) + 1;
    if (mention.entityId) entityIds.add(mention.entityId);
  }
  return {
    total: mentions.length,
    confirmed: mentions.filter((mention) => mention.state === "confirmed").length,
    ambiguous: mentions.filter((mention) => mention.state === "ambiguous").length,
    stale: mentions.filter((mention) => mention.state === "stale").length,
    byType,
    entityCount: entityIds.size,
  };
}

/**
 * Find deterministic, display-only mentions in prose.
 *
 * This intentionally does not create StoryLinks. The result is a set of ranges
 * that a renderer may decorate while the author source remains unchanged.
 */
export function collectEntityMentions({ projectId = "", text = "", entities = [] } = {}) {
  const normalizedText = String(text ?? "");
  const normalizedProjectId = normalizeText(projectId);
  const visibleEntities = (Array.isArray(entities) ? entities : [])
    .map(normalizeEntity)
    .filter((entity) => entity.id && entity.name)
    .filter((entity) => !entity.projectId || entity.projectId === normalizedProjectId)
    .filter((entity) => entity.status !== "deleted");
  const termEntries = new Map();

  const registerTerm = (value, entity, source) => {
    const term = normalizeText(value);
    // One-character terms create too many false positives in Chinese prose and
    // are not useful as a default visual signal. Authors can still use an
    // explicit StoryLink for such a setting.
    if (Array.from(term).length < 2) return;
    let entry = termEntries.get(term);
    if (!entry) {
      entry = { term, candidates: [] };
      termEntries.set(term, entry);
    }
    const existing = entry.candidates.find((candidate) => candidate.entity.id === entity.id);
    if (!existing || (source === "canonical_name" && existing.source === "alias")) {
      if (existing) existing.source = source;
      else entry.candidates.push({ entity, source });
    }
  };

  for (const entity of visibleEntities) {
    registerTerm(entity.name, entity, "canonical_name");
    for (const alias of entity.aliases) registerTerm(alias, entity, "alias");
  }

  const occupied = [];
  const protectedRanges = protectedStoryRanges(normalizedText);
  const mentions = [];
  const entries = [...termEntries.values()].sort((left, right) => (
    right.term.length - left.term.length
      || right.candidates.length - left.candidates.length
      || left.term.localeCompare(right.term)
  ));

  for (const entry of entries) {
    let searchFrom = 0;
    while (searchFrom < normalizedText.length) {
      const start = normalizedText.indexOf(entry.term, searchFrom);
      if (start === -1) break;
      const end = start + entry.term.length;
      searchFrom = Math.max(end, start + 1);
      if (rangesOverlap(start, end, protectedRanges) || rangesOverlap(start, end, occupied)) continue;
      if (!hasValidMentionBoundary(normalizedText, start, end, entry.term)) continue;

      const candidates = entry.candidates;
      const ambiguous = candidates.length > 1;
      const candidate = ambiguous ? null : candidates[0];
      const entity = candidate?.entity || null;
      mentions.push({
        id: `mention:${start}:${end}`,
        start,
        end,
        label: normalizedText.slice(start, end),
        term: entry.term,
        entityId: entity?.id || null,
        entityType: entity?.type || null,
        entityName: entity?.name || null,
        state: ambiguous ? "ambiguous" : entity?.status === "archived" ? "stale" : "confirmed",
        source: ambiguous ? "ambiguous" : candidate.source,
        confidence: ambiguous ? 0.25 : candidate.source === "canonical_name" ? 1 : 0.9,
        candidateEntityIds: candidates.map((item) => item.entity.id),
      });
      occupied.push({ start, end });
    }
  }

  mentions.sort((left, right) => left.start - right.start || left.end - right.end);
  return mentions;
}

function semanticFingerprint({ text, projectId, documentId, documentRevision, canonCommitId, entities }) {
  const entityInput = entities
    .map((entity) => [entity.id, entity.projectId, entity.type, entity.name, entity.aliases, entity.status])
    .sort((left, right) => String(left[0]).localeCompare(String(right[0])))
    .map((entry) => JSON.stringify(entry))
    .join("|");
  return stableHash([
    STORY_LANGUAGE_SERVICE_VERSION,
    projectId,
    documentId,
    documentRevision,
    canonCommitId,
    text,
    entityInput,
  ].join("\u001f"));
}

export function createSemanticSnapshot({
  projectId = "",
  documentId = "",
  documentRevision = "",
  canonCommitId = "",
  rulesVersion = STORY_RULES_VERSION,
  symbolIndexVersion = SYMBOL_INDEX_VERSION,
  inputFingerprint,
} = {}) {
  return {
    projectId: normalizeText(projectId),
    documentId: normalizeText(documentId),
    documentRevision: normalizeText(documentRevision),
    canonCommitId: normalizeText(canonCommitId),
    symbolIndexVersion,
    rulesVersion,
    inputFingerprint: normalizeText(inputFingerprint),
  };
}

/**
 * Analyze author-authored `[[...]]` links and Markdown headings, plus a
 * display-only deterministic mention layer. Plain names remain plain text in
 * the source until the author explicitly links them.
 */
export function analyzeSemanticDocument({
  projectId = "",
  documentId = "",
  documentRevision = "",
  canonCommitId = "",
  text = "",
  entities = [],
  rulesVersion = STORY_RULES_VERSION,
  symbolIndexVersion = SYMBOL_INDEX_VERSION,
} = {}) {
  const normalizedText = String(text ?? "");
  const normalizedProjectId = normalizeText(projectId);
  const normalizedEntities = (Array.isArray(entities) ? entities : [])
    .map(normalizeEntity)
    .filter((entity) => entity.id && entity.name);
  const references = [];
  const diagnostics = [];
  const linkPattern = /\[\[([^\]\n]+)\]\]/g;

  for (const match of normalizedText.matchAll(linkPattern)) {
    const parsed = parseStoryLink(match[1]);
    if (!parsed.identifier) continue;
    const resolution = resolveStoryLink(parsed, normalizedEntities, normalizedProjectId);
    const reference = makeReference({ match, parsed, resolution });
    references.push(reference);
    if (resolution.diagnostic) {
      const [code, message, severity] = resolution.diagnostic;
      diagnostics.push(referenceDiagnostic(reference, code, message, severity));
    }
  }

  const mentions = collectEntityMentions({
    projectId: normalizedProjectId,
    text: normalizedText,
    entities: normalizedEntities,
  });
  const tokens = references.map((reference) => ({
    id: `token:${reference.id}`,
    type: reference.entityType || "reference",
    state: reference.state,
    start: reference.labelStart,
    end: reference.labelEnd,
    referenceId: reference.id,
  }));
  const symbols = parseHeadings(normalizedText);
  const inputFingerprint = semanticFingerprint({
    text: normalizedText,
    projectId: normalizedProjectId,
    documentId,
    documentRevision,
    canonCommitId,
    entities: normalizedEntities,
  });

  return {
    serviceVersion: STORY_LANGUAGE_SERVICE_VERSION,
    snapshot: createSemanticSnapshot({
      projectId: normalizedProjectId,
      documentId,
      documentRevision,
      canonCommitId,
      rulesVersion,
      symbolIndexVersion,
      inputFingerprint,
    }),
    symbols,
    references,
    mentions,
    mentionStats: entityMentionStats(mentions),
    tokens,
    diagnostics,
  };
}
