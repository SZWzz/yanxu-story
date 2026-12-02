export interface GuideControl {
  version: number;
  status: 'idle' | 'active' | 'paused' | 'dismissed';
  skipped: string[];
  source_book_revision_id: string | null;
  target_chapter_id: string | null;
}
export interface CreationGuide {
  project_id: string; instance: string; eligible: boolean; fingerprint: string;
  phase: 'exploring' | 'existing_work' | 'blueprint_review' | 'materials_discussion' | 'chapter_planning' | 'ready_to_write';
  control: GuideControl | null;
  facts: { manuscript: 'absent' | 'present' | 'unknown'; materials: boolean; book_alignment: string };
  blueprint: { scope_key: 'book'; draft_id: string | null; draft_revision: number | null; adopted_revision_id: string | null; content_hash: string; source_changed: boolean };
  chapter: { id: string; adopted_revision_id: string | null; alignment: string; draft_id?: string | null } | null;
}
export type GuideAction = 'start' | 'pause' | 'resume' | 'dismiss' | 'skip_materials' | 'skip_blueprint' | 'use_current_blueprint' | 'select_chapter';
export interface GuideActionRequest {
  session_id: string; action: GuideAction; expected_version: number; operation_id: string;
  book_revision_id?: string; chapter_id?: string;
}
export type GuideReadResult = { kind: 'ok'; value: CreationGuide } | { kind: 'unsupported' | 'failed' };
export type GuideWriteResult = { kind: 'ok' | 'conflict' | 'unknown' | 'failed' };
const base = (project: string) => '/api/story/projects/' + encodeURIComponent(project) + '/creation-guide';

const nullableText = (value: unknown) => value === null || (typeof value === 'string' && value.length > 0);
function validControl(value: GuideControl | null | undefined): value is GuideControl {
  return !!value && ['idle', 'active', 'paused', 'dismissed'].includes(value.status)
    && Number.isSafeInteger(value.version) && value.version >= 0 && Array.isArray(value.skipped)
    && value.skipped.every(item => item === 'blueprint' || item === 'materials')
    && nullableText(value.source_book_revision_id) && nullableText(value.target_chapter_id);
}

export async function readCreationGuide(project: string, session: string, signal?: AbortSignal): Promise<GuideReadResult> {
  try {
    const response = await fetch(base(project) + '?' + new URLSearchParams({ session_id: session }), { credentials: 'same-origin', signal });
    if (response.status === 404) return { kind: 'unsupported' };
    if (!response.ok) return { kind: 'failed' };
    const value = await response.json() as CreationGuide;
    if (value.project_id !== project || typeof value.instance !== 'string' || !value.instance
      || typeof value.eligible !== 'boolean' || !value.facts || !value.blueprint
      || !['exploring', 'existing_work', 'blueprint_review', 'materials_discussion', 'chapter_planning', 'ready_to_write'].includes(value.phase)
      || !validControl(value.control) || typeof value.fingerprint !== 'string'
      || !['absent', 'present', 'unknown'].includes(value.facts.manuscript) || typeof value.facts.materials !== 'boolean'
      || typeof value.facts.book_alignment !== 'string' || value.blueprint.scope_key !== 'book'
      || !nullableText(value.blueprint.draft_id) || !nullableText(value.blueprint.adopted_revision_id)
      || !(value.blueprint.draft_revision === null || (Number.isSafeInteger(value.blueprint.draft_revision) && value.blueprint.draft_revision! > 0))
      || typeof value.blueprint.content_hash !== 'string' || typeof value.blueprint.source_changed !== 'boolean'
      || !(value.chapter === null || (value.chapter && typeof value.chapter.id === 'string' && !!value.chapter.id
        && nullableText(value.chapter.adopted_revision_id) && typeof value.chapter.alignment === 'string'
        && (value.chapter.draft_id === undefined || nullableText(value.chapter.draft_id))))) return { kind: 'failed' };
    return { kind: 'ok', value };
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    return { kind: 'failed' };
  }
}
export async function updateCreationGuide(project: string, body: GuideActionRequest): Promise<GuideWriteResult> {
  try {
    const response = await fetch(base(project) + '/actions', {
      method: 'POST', credentials: 'same-origin', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body),
    });
    if (response.status === 409) return { kind: 'conflict' };
    if (response.status >= 500 || response.status === 408) return { kind: 'unknown' };
    if (!response.ok) return { kind: 'failed' };
    const value = await response.json();
    return value.project_id === project && value.operation_id === body.operation_id && typeof value.instance === 'string' && !!value.instance && validControl(value.control) && value.control.version === body.expected_version + 1
      ? { kind: 'ok' } : { kind: 'unknown' };
  } catch { return { kind: 'unknown' }; }
}
export async function readGuideOperation(project: string, session: string, operation: string): Promise<{ kind: 'ok'; applied: boolean } | { kind: 'failed' }> {
  try {
    const response = await fetch(base(project) + '/operations/' + encodeURIComponent(operation) + '?' + new URLSearchParams({ session_id: session }), { credentials: 'same-origin' });
    if (!response.ok) return { kind: 'failed' };
    const value = await response.json();
    if (value.status === 'applied' && value.receipt?.project_id === project && value.receipt?.operation_id === operation && typeof value.receipt.instance === 'string' && !!value.receipt.instance && validControl(value.receipt.control)) return { kind: 'ok', applied: true };
    return value.status === 'absent' ? { kind: 'ok', applied: false } : { kind: 'failed' };
  } catch { return { kind: 'failed' }; }
}
export const CREATION_START_PROMPT = '我现在只有一个故事想法，请带我逐步梳理全书蓝图。先了解关键方向，再形成蓝图草案供我审阅；暂不创建人物资料或写正文。';
export const CREATION_TRIAL_PROMPT = '我想先试写一小段，暂时不做全书大纲，也不保存正文或创建资料。先和我确认这段的主角与场景。';
export interface GuideBlueprintTarget { scopeKey: string; draftId?: string }
