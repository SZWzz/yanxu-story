import type { DeliveryPublicationMetadata as Metadata } from '../services/delivery';
import { saveStoryProject } from '../services/retrieval';

const PREFIX = 'yanxu.delivery.pubmeta.v1:';
export type PublicationSaveState = 'idle' | 'saving' | 'saved' | 'failed';
type PublicationDraft = { values: Metadata; pending: Metadata };
type Save = PublicationDraft & { timer?: ReturnType<typeof setTimeout>; writing: boolean };
const saves = new Map<string, Save>();

function fields(value: unknown): Metadata {
  if (!value || typeof value !== 'object') return {};
  const source = value as Record<string, unknown>;
  const result: Metadata = {};
  for (const key of ['title', 'author', 'description', 'language', 'coverPath'] as const) {
    if (typeof source[key] === 'string') result[key] = source[key];
  }
  return result;
}

export function readPublication(project: string): PublicationDraft & { status: PublicationSaveState } {
  const active = saves.get(project);
  if (active) return { values: active.values, pending: active.pending, status: 'saving' };
  try {
    const raw = JSON.parse(window.localStorage.getItem(PREFIX + project) ?? '{}');
    const pending = fields(raw?.pending);
    return { values: fields(raw), pending, status: Object.keys(pending).length ? 'failed' : 'idle' };
  } catch {
    return { values: {}, pending: {}, status: 'idle' };
  }
}

export function storePublication(project: string, values: Metadata, pending: Metadata) {
  const active = saves.get(project);
  if (active) active.values = values;
  try {
    window.localStorage.setItem(PREFIX + project, JSON.stringify({ ...values, pending }));
  } catch {
    // Storage may be disabled. The explicit project save still runs.
  }
}

export function hasAnyPublicationMeta(meta: Metadata): boolean {
  return Boolean(meta.title?.trim() || meta.author?.trim() || meta.description?.trim() || meta.coverPath?.trim());
}

// One writer per book. Edits during a PUT are folded into the following PUT,
// never dispatched in parallel. Only the author's changed fields are patched.
export function savePublication(
  project: string, values: Metadata, patch: Metadata,
  notify: (status: PublicationSaveState) => void,
) {
  const save: Save = saves.get(project) ?? { values, pending: readPublication(project).pending, writing: false };
  save.values = values;
  save.pending = { ...save.pending, ...patch };
  saves.set(project, save);
  storePublication(project, values, save.pending);
  if (save.timer) clearTimeout(save.timer);
  if (save.writing) return;

  async function flush() {
    save.writing = true;
    const sent = save.pending;
    const { coverPath, ...publication } = sent;
    let ok = false;
    try {
      const result = await saveStoryProject(project, {
        publication: coverPath === undefined ? publication : { ...publication, cover_path: coverPath },
      });
      ok = result.kind === 'ok' && result.settings.id === project;
    } catch {
      // Retain the pending fields for an explicit retry.
    }
    save.writing = false;
    if (save.pending !== sent) {
      save.timer = setTimeout(flush, 250);
      return;
    }
    saves.delete(project);
    if (ok) storePublication(project, save.values, {});
    notify(ok ? 'saved' : 'failed');
  }

  save.timer = setTimeout(flush, 250);
}
