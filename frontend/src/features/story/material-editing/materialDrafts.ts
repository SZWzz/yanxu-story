/**
 * 项目限定的资料草稿（AM03）。
 *
 * 草稿只服务“作者还没保存的输入”，因此：
 * - 键里带 `projectId`，跨项目读不到（`draftKey('alpha',…) !== draftKey('beta',…)`）；
 * - 每项 ≤256KiB、每项目 ≤50 项、7 日过期，超限**拒绝**而不是悄悄丢掉别的草稿；
 * - 只落在浏览器（localStorage），不可用时降级为本次会话内存并如实报告，
 *   不进数据库/备份/模型/日志；
 * - payload 过一遍密钥白名单，provider key/token 之类根本不落盘。
 */

export const MATERIAL_DRAFT_MAX_BYTES = 256 * 1024;
export const MATERIAL_DRAFT_MAX_ITEMS = 50;
export const MATERIAL_DRAFT_TTL_MS = 7 * 24 * 60 * 60 * 1000;

const KEY_PREFIX = 'storyide.material-draft';
/** 这个名字的东西不该出现在草稿里：草稿只存作者填的资料字段。 */
const SECRET_KEY_PATTERN = /api[_-]?key|secret|token|authorization|password|credential/i;

export interface MaterialDraft {
  baseRevision: string;
  payload: Record<string, unknown>;
  updatedAt: number;
}

export interface MaterialDraftInput {
  baseRevision: string;
  payload: Record<string, unknown>;
}

export type MaterialDraftSaveResult =
  | { kind: 'saved'; key: string }
  | { kind: 'too-large'; limitBytes: number; bytes: number }
  | { kind: 'too-many'; limit: number };

// ---------------------------------------------------------------------------
// 存储适配：localStorage 优先，任何一次操作失败就整段会话降级为内存。
// ---------------------------------------------------------------------------

let memoryOnly: Map<string, string> | null = null;
let fallbackDetail: string | null = null;

function memoryMap(): Map<string, string> {
  if (memoryOnly === null) memoryOnly = new Map();
  return memoryOnly;
}

function activateFallback(error: unknown): void {
  memoryMap();
  if (fallbackDetail === null) {
    fallbackDetail = error instanceof Error ? error.message : 'localStorage 不可用，草稿只保留在本次会话里。';
  }
}

function storedKeys(): string[] {
  if (memoryOnly !== null) return [...memoryOnly.keys()];
  try {
    const storage = globalThis.localStorage;
    const keys: string[] = [];
    for (let index = 0; index < storage.length; index += 1) {
      const key = storage.key(index);
      if (key !== null) keys.push(key);
    }
    return keys;
  } catch (error) {
    activateFallback(error);
    return [...memoryMap().keys()];
  }
}

function readRaw(key: string): string | null {
  if (memoryOnly !== null) return memoryOnly.get(key) ?? null;
  try {
    return globalThis.localStorage.getItem(key);
  } catch (error) {
    activateFallback(error);
    return null;
  }
}

function writeRaw(key: string, value: string): void {
  if (memoryOnly !== null) {
    memoryOnly.set(key, value);
    return;
  }
  try {
    globalThis.localStorage.setItem(key, value);
  } catch (error) {
    // 先尽力把已经存在的那几份抄进内存，再写新的：降级不该顺手把作者的旧草稿弄丢。
    const existing = new Map<string, string>();
    for (const other of storedKeys()) {
      try {
        const raw = globalThis.localStorage.getItem(other);
        if (raw !== null) existing.set(other, raw);
      } catch {
        break;
      }
    }
    activateFallback(error);
    for (const [otherKey, raw] of existing) memoryMap().set(otherKey, raw);
    memoryMap().set(key, value);
  }
}

function removeRaw(key: string): void {
  if (memoryOnly !== null) {
    memoryOnly.delete(key);
    return;
  }
  try {
    globalThis.localStorage.removeItem(key);
  } catch (error) {
    activateFallback(error);
  }
}

export function draftStorageStatus(): { persistent: boolean; detail: string | null } {
  return { persistent: memoryOnly === null, detail: fallbackDetail };
}

/** 只给测试用：把降级状态清回“还没失败过”。 */
export function __resetMaterialDraftStorageForTests(): void {
  memoryOnly = null;
  fallbackDetail = null;
}

// ---------------------------------------------------------------------------
// 键、白名单与读写
// ---------------------------------------------------------------------------

function projectPrefix(projectId: string): string {
  return `${KEY_PREFIX}.${encodeURIComponent(projectId)}.`;
}

export function draftKey(projectId: string, entityId: string, sectionId: string): string {
  return `${projectPrefix(projectId)}${encodeURIComponent(entityId)}.${encodeURIComponent(sectionId)}`;
}

export function sanitizeDraftPayload(payload: Record<string, unknown>): Record<string, unknown> {
  const scrub = (value: unknown): unknown => {
    if (Array.isArray(value)) return value.map(scrub);
    if (value === null || typeof value !== 'object') return value;
    const cleaned: Record<string, unknown> = {};
    for (const [key, nested] of Object.entries(value as Record<string, unknown>)) {
      if (SECRET_KEY_PATTERN.test(key)) continue;
      cleaned[key] = scrub(nested);
    }
    return cleaned;
  };
  return scrub(payload) as Record<string, unknown>;
}

function serialize(draft: MaterialDraft): string {
  return JSON.stringify({ baseRevision: draft.baseRevision, payload: draft.payload, updatedAt: draft.updatedAt });
}

function byteLength(text: string): number {
  return new TextEncoder().encode(text).length;
}

function parse(key: string, raw: string | null): MaterialDraft | null {
  if (raw === null) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    removeRaw(key);
    return null;
  }
  const candidate = parsed as Partial<MaterialDraft> | null;
  if (
    candidate === null
    || typeof candidate !== 'object'
    || typeof candidate.baseRevision !== 'string'
    || typeof candidate.updatedAt !== 'number'
    || candidate.payload === null
    || typeof candidate.payload !== 'object'
    || Array.isArray(candidate.payload)
  ) {
    removeRaw(key);
    return null;
  }
  return {
    baseRevision: candidate.baseRevision,
    payload: candidate.payload as Record<string, unknown>,
    updatedAt: candidate.updatedAt,
  };
}

function isExpired(draft: MaterialDraft, now: number): boolean {
  return draft.updatedAt + MATERIAL_DRAFT_TTL_MS <= now;
}

/** 这个项目里还没过期的草稿键（顺手把过期/坏掉的清掉）。 */
function liveProjectKeys(projectId: string, now = Date.now()): string[] {
  const prefix = projectPrefix(projectId);
  const live: string[] = [];
  for (const key of storedKeys()) {
    if (!key.startsWith(prefix)) continue;
    const draft = parse(key, readRaw(key));
    if (draft === null || isExpired(draft, now)) {
      removeRaw(key);
      continue;
    }
    live.push(key);
  }
  return live;
}

export function saveDraft(
  projectId: string,
  entityId: string,
  sectionId: string,
  input: MaterialDraftInput,
): MaterialDraftSaveResult {
  const key = draftKey(projectId, entityId, sectionId);
  const draft: MaterialDraft = {
    baseRevision: input.baseRevision,
    payload: sanitizeDraftPayload(input.payload),
    updatedAt: Date.now(),
  };
  const serialized = serialize(draft);
  const bytes = byteLength(serialized);
  if (bytes > MATERIAL_DRAFT_MAX_BYTES) {
    return { kind: 'too-large', limitBytes: MATERIAL_DRAFT_MAX_BYTES, bytes };
  }

  const alreadyStored = liveProjectKeys(projectId);
  if (!alreadyStored.includes(key) && alreadyStored.length >= MATERIAL_DRAFT_MAX_ITEMS) {
    return { kind: 'too-many', limit: MATERIAL_DRAFT_MAX_ITEMS };
  }

  writeRaw(key, serialized);
  return { kind: 'saved', key };
}

export function loadDraft(projectId: string, entityId: string, sectionId: string): MaterialDraft | null {
  const key = draftKey(projectId, entityId, sectionId);
  const draft = parse(key, readRaw(key));
  if (draft === null) return null;
  if (isExpired(draft, Date.now())) {
    removeRaw(key);
    return null;
  }
  return draft;
}

export function discardDraft(projectId: string, entityId: string, sectionId: string): void {
  removeRaw(draftKey(projectId, entityId, sectionId));
}

export function clearEntityDrafts(projectId: string, entityId: string): string[] {
  const prefix = `${projectPrefix(projectId)}${encodeURIComponent(entityId)}.`;
  const removed: string[] = [];
  for (const key of storedKeys()) {
    if (!key.startsWith(prefix)) continue;
    removeRaw(key);
    removed.push(key);
  }
  return removed;
}

export function clearProjectDrafts(projectId: string): string[] {
  const prefix = projectPrefix(projectId);
  const removed: string[] = [];
  for (const key of storedKeys()) {
    if (!key.startsWith(prefix)) continue;
    removeRaw(key);
    removed.push(key);
  }
  return removed;
}
