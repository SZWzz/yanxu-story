import { useEffect, useState, type ReactNode } from 'react';

import { Button } from '../../components/ui/Button';
import type { EditorDraftBuffer } from './editorDrafts';
import { fetchBlueprintDraft, fetchBlueprintDrafts } from './services';
import type { BlueprintContent, BlueprintCurrent, BlueprintDraftDetail, BlueprintDraftSummary } from './types';

/** The list is newest first. Fetch only the selected text, never a page of full manuscripts. */
function authorDraft(item: BlueprintDraftSummary, scope: string) {
  return item.origin === 'manual' && item.status === 'editing' && item.scope_key === scope;
}

function passages(content: BlueprintContent) {
  if (content.kind === 'book') return [content.premise, content.synopsis, content.structure,
    content.themes, content.author_notes, content.style_requirements];
  return [
    content.direction, ...content.outline.map(beat => beat.text),
    ...(content.scene_beats ?? []).map(scene =>
      [scene.title, scene.action, scene.outcome, scene.subtext].filter(Boolean).join(' ')),
    content.purpose, ...content.goals.map(goal => goal.text), content.author_notes, content.summary, content.title,
  ];
}

export function draftExcerpt(content: BlueprintContent, current: BlueprintContent, outline = false): string {
  const existing = new Set(passages(current));
  const lines = passages(content).filter(line => line?.trim());
  const focus = outline && content.kind === 'book' ? content.structure.trim() : '';
  const text = focus || (lines.find(line => !existing.has(line)) ?? lines[0] ?? '').trim();
  return text.length > 140 ? text.slice(0, 140) + '…' : text;
}

export function needsDraftReview(draft: BlueprintDraftDetail, current: BlueprintCurrent) {
  return draft.freshness?.state !== 'fresh'
    || draft.base_content_hash !== current.content_hash
    || draft.base_adopted_revision_id !== current.adopted_revision_id
    || (current.scope.kind === 'chapter' && draft.base_book_revision_id !== current.target_ref.book_revision_id);
}

interface DraftSelection {
  items: BlueprintDraftSummary[];
  cursor: string | null;
  index: number;
  draft: BlueprintDraftDetail | null;
}

const initial: DraftSelection = { items: [], cursor: null, index: 0, draft: null };

export function BlueprintDraftShelf({ current, scope, outline, activeDraft, onChoose, fallback, showOther, editing }: {
  current: BlueprintCurrent;
  scope: string;
  outline: boolean;
  showOther?: boolean;
  editing?: boolean;
  activeDraft: Pick<EditorDraftBuffer, 'serverDraftId' | 'serverRevision' | 'serverContentHash'> | null;
  onChoose: (draft: BlueprintDraftDetail) => void;
  fallback?: ReactNode;
}) {
  const projectId = current.project_id;
  const [selection, setSelection] = useState(initial);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [request, setRequest] = useState(initial);

  useEffect(() => {
    const abort = new AbortController();
    const { signal } = abort;
    async function load() {
      let { cursor, items } = request;
      const { index } = request;
      // A whole page can consist of already adopted drafts or AI proposals.
      // Limit background work on long histories and let the author page further.
      for (let pages = 0; index >= items.length && pages < 3; pages++) {
        const result = await fetchBlueprintDrafts(projectId, scope, { limit: 20, cursor }, signal);
        if (signal.aborted) return;
        if (result.kind !== 'ok' || result.value.project_id !== projectId || result.value.scope_key !== scope) {
          setError(result.kind === 'unauthorized' ? '请登录后查看草稿。' : '暂时无法读取草稿列表。');
          return;
        }
        items = [...items, ...result.value.items.filter(item => authorDraft(item, scope))];
        cursor = result.value.next_cursor;
        if (!cursor) break;
      }
      const item = items[index];
      if (!item) {
        setSelection({ items, index: Math.max(0, items.length - 1), cursor, draft: request.draft });
        return;
      }
      const result = await fetchBlueprintDraft(projectId, item.id, signal);
      if (signal.aborted) return;
      if (result.kind !== 'ok' || !authorDraft(result.value, scope)
        || ('project_id' in result.value && result.value.project_id !== projectId)
        || result.value.id !== item.id || result.value.revision !== item.revision
        || result.value.content_hash !== item.content_hash || result.value.content.kind !== current.scope.kind) {
        setError('无法读取这份草稿，可能已在别处改动。');
        return;
      }
      setSelection({ items, index, cursor, draft: result.value });
    }
    void load().catch(() => {
      if (!signal.aborted) setError('暂时无法读取蓝图草稿。');
    }).finally(() => {
      if (!signal.aborted) setLoading(false);
    });
    return () => abort.abort();
  }, [projectId, scope, current.scope.kind, request]);

  function navigate(next: DraftSelection) {
    setError('');
    setLoading(true);
    setRequest(next);
  }

  const { draft, index, items, cursor } = selection;
  if (!draft && !error && !cursor && !loading) return showOther
    ? <p className="text-meta text-ink-2">没有其他草稿。</p> : fallback ?? null;
  const active = editing && draft && activeDraft
    && draft.id === activeDraft.serverDraftId && draft.revision === activeDraft.serverRevision
    && draft.content_hash === activeDraft.serverContentHash;
  if (active && !showOther && !error) return null;
  const savedAt = draft && new Date(draft.updated_at);
  return (
    <section aria-label="蓝图草稿" aria-busy={loading} className="min-w-0 space-y-2 border-b border-line-soft pb-3">
      <div className="flex flex-wrap items-center gap-2 text-meta text-ink-2">
        {loading ? <span role="status">正在读取草稿…</span> : error ? (
          <>
            <span role="alert">{error}</span>
            <Button size="xs" variant="quiet" onClick={() => navigate({ ...initial })}>重新读取草稿</Button>
          </>
        ) : draft ? (
          <>
            <h4 className="text-ui font-medium text-ink">{active ? '正在写的草稿' : '上次写到这里'}</h4>
            {savedAt && Number.isFinite(savedAt.getTime()) ? (
              <time dateTime={draft.updated_at}>{savedAt.toLocaleString('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })}</time>
            ) : null}
            {needsDraftReview(draft, current) ? <span className="text-orange">蓝图有更新，请对照阅读</span> : null}
            {!active ? <Button size="sm" variant="secondary" className="ml-auto" onClick={() => onChoose(draft)}>继续写</Button> : null}
          </>
        ) : <span>最近保存的版本里没有手稿。</span>}
      </div>
      {!loading && !error && draft && !active ? (
        <p className="line-clamp-3 whitespace-pre-wrap break-words text-body text-ink [overflow-wrap:anywhere]">
          {draftExcerpt(draft.content, current.content, outline) || '这份草稿只记录了设定。'}
        </p>
      ) : null}
      {!loading && !error && showOther && (index > 0 || index + 1 < items.length || cursor) ? (
        <div className="flex flex-wrap gap-2">
          {index > 0 ? <Button size="xs" variant="quiet" onClick={() => navigate({ ...selection, index: index - 1 })}>更新的草稿</Button> : null}
          {index + 1 < items.length || cursor ? (
            <Button size="xs" variant="quiet" onClick={() => navigate({ ...selection, index: draft ? index + 1 : 0 })}>更早的草稿</Button>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
