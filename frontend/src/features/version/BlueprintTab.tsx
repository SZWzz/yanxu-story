import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useState } from 'react';
import { BookStack, Page } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { localDateTime } from '../../lib/time';
import {
  fetchBlueprintChapters,
  fetchBlueprintCurrent,
  fetchBlueprintHistory,
  fetchBlueprintRevision,
} from '../blueprint/services';
import { useBlueprintStore } from '../blueprint/state';
import type {
  BlueprintChapterSummary,
  BlueprintCurrent,
  BlueprintContent,
  BlueprintRevisionDetail,
  BlueprintRevisionSummary,
} from '../blueprint/types';
import { BlueprintProposalDiff } from './BlueprintProposalDiff';
import { ConfirmRestoreDialog } from './ConfirmRestoreDialog';
import { fieldLabel } from './diffLabels';
import { formatStructuredValue } from './VersionDiffView';
import { SPLIT_LAYOUT, SPLIT_LIST } from './versionShared';

export function BlueprintTab({ projectId, onOpenBlueprint }: {
  projectId: string;
  onOpenBlueprint?: (scopeKey: string) => void;
}) {
  const [scopes, setScopes] = useState<BlueprintChapterSummary[]>([]);
  const [selectedScope, setSelectedScope] = useState(() => {
    const workspace = useBlueprintStore.getState();
    return workspace.projectId === projectId ? workspace.scopeKey : 'book';
  });
  const [revisions, setRevisions] = useState<BlueprintRevisionSummary[]>([]);
  const [selectedRevision, setSelectedRevision] = useState<string | null>(null);
  const [loaded, setPreview] = useState<BlueprintRevisionDetail | null>(null);
  const [current, setCurrent] = useState<BlueprintCurrent | null>(null);
  const currentContent = current?.content;
  const preview = loaded?.id === selectedRevision && loaded.scope_key === selectedScope ? loaded : null;
  const [previewMode, setPreviewMode] = useState<'diff' | 'summary'>('diff');
  const [detail, setDetail] = useState('');
  const [confirmOpen, setConfirmOpen] = useState(false);

  useEffect(() => {
    let live = true;
    // 服务端单页 limit 上限 50；沿游标翻完所有章节以解除 50 章截断。
    const loadAllScopes = async () => {
      const collected: BlueprintChapterSummary[] = [];
      let cursor: string | null = null;
      for (let page = 0; page < 40; page += 1) {
        const result = await fetchBlueprintChapters(projectId, { limit: 50, ...(cursor ? { cursor } : {}) });
        if (!live) return;
        if (result.kind !== 'ok') {
          setDetail(
            result.kind === 'refused'
              ? result.message
              : result.kind === 'failed'
                ? authorErrorDetail(result.detail)
                : '蓝图范围读取失败',
          );
          return;
        }
        collected.push(...result.value.items);
        if (!result.value.has_more || !result.value.next_cursor) break;
        cursor = result.value.next_cursor;
      }
      if (live) setScopes(collected);
    };
    void loadAllScopes();
    return () => {
      live = false;
    };
  }, [projectId]);

  useEffect(() => {
    let live = true;
    setRevisions([]);
    setSelectedRevision(null);
    setPreview(null);
    setCurrent(null);
    setDetail('');
    setConfirmOpen(false);
    void Promise.all([
      fetchBlueprintHistory(projectId, selectedScope, { limit: 50 }),
      fetchBlueprintCurrent(projectId, selectedScope),
    ]).then(([historyResult, currentResult]) => {
      if (!live) return;
      if (currentResult.kind === 'ok' && currentResult.value.project_id === projectId
        && currentResult.value.target_ref?.scope_key === selectedScope && currentResult.value.content_hash) {
        setCurrent(currentResult.value);
      } else {
        setDetail('无法核对当前蓝图。可以阅读历史内容，暂不能复制。');
      }
      if (historyResult.kind !== 'ok') {
        setDetail(
          historyResult.kind === 'refused'
            ? historyResult.message
            : historyResult.kind === 'failed'
              ? authorErrorDetail(historyResult.detail)
              : '蓝图版本读取失败',
        );
        return;
      }
      if (historyResult.value.project_id !== projectId || historyResult.value.scope_key !== selectedScope
        || historyResult.value.items.some(item => item.scope_key !== selectedScope)) {
        setDetail('无法核对蓝图历史，请重新打开。');
        return;
      }
      setRevisions(historyResult.value.items);
      if (historyResult.value.items.length > 0) setSelectedRevision(historyResult.value.items[0].id);
    });
    return () => {
      live = false;
    };
  }, [projectId, selectedScope]);

  useEffect(() => {
    setPreview(null);
    setConfirmOpen(false);
    const selected = revisions.find(item => item.id === selectedRevision && selectedScope === item.scope_key);
    if (!selected || !selectedRevision) return;
    let live = true;
    void fetchBlueprintRevision(projectId, selectedRevision).then((result) => {
      if (!live) return;
      if (result.kind !== 'ok') {
        setDetail(result.kind === 'failed' ? authorErrorDetail(result.detail) : '这一版读不出来');
        return;
      }
      const value = result.value;
      if (value.id !== selectedRevision || value.scope_key !== selectedScope || !value.content_hash
        || value.content_hash !== selected.content_hash || ('project_id' in value && value.project_id !== projectId)
        || value.content?.kind !== (selectedScope === 'book' ? 'book' : 'chapter')) {
        setDetail('这一版与选中的记录不一致，请重新读取。');
        return;
      }
      setPreview(value);
    });
    return () => {
      live = false;
    };
  }, [projectId, selectedRevision, selectedScope, revisions]);

  function copyRevision() {
    setConfirmOpen(false);
    if (!preview || !current || !onOpenBlueprint || current.content.kind !== preview.content.kind
      || current.target_ref.scope_key !== selectedScope) return;
    // Bind the copy to the version displayed here. The editor first checks
    // recovery and will require another comparison if the baseline has moved.
    useBlueprintStore.getState().requestCopyToEdit(projectId, selectedScope, preview.content, {
      baseContentHash: current.content_hash, baseAdoptedRevisionId: current.adopted_revision_id,
      baseBookRevisionId: current.target_ref.book_revision_id, source: 'history',
    });
    onOpenBlueprint(selectedScope);
  }

  const scopeLabel = (scopeKey: string) => {
    if (scopeKey === 'book') return '全书蓝图';
    const chapter = scopes.find((row) => row.scope_key === scopeKey);
    return chapter?.title ?? scopeKey;
  };

  return (
    <div className={SPLIT_LAYOUT} data-testid="version-blueprint">
      <div className={SPLIT_LIST}>
        <div role="listbox" aria-label="蓝图范围" className="min-h-0 flex-1 overflow-auto py-1">
          {detail ? <p className="px-3 py-2 text-ui text-orange">{detail}</p> : null}
          <button
            type="button"
            role="option"
            aria-selected={selectedScope === 'book'}
            onClick={() => setSelectedScope('book')}
            className={
              selectedScope === 'book'
                ? 'flex w-full items-center gap-2 bg-accent-tint px-3 py-1.5 text-left text-ui text-accent-ink'
                : 'flex w-full items-center gap-2 px-3 py-1.5 text-left text-ui text-ink hover:bg-hover'
            }
          >
            <BookStack width={12} height={12} aria-hidden="true" className="shrink-0 text-ink-3" />
            全书蓝图
          </button>
          {scopes.map((row, index) => (
            <button
              key={row.scope_key}
              type="button"
              role="option"
              data-testid="version-blueprint-scope"
              aria-selected={row.scope_key === selectedScope}
              onClick={() => setSelectedScope(row.scope_key)}
              className={
                row.scope_key === selectedScope
                  ? 'flex w-full items-center gap-2 bg-accent-tint px-3 py-1.5 text-left text-ui text-accent-ink'
                  : 'flex w-full items-center gap-2 px-3 py-1.5 text-left text-ui text-ink hover:bg-hover'
              }
            >
              <Page width={12} height={12} aria-hidden="true" className="shrink-0 text-ink-3" />
              <span className="w-5 shrink-0 font-mono text-meta text-ink-3">
                {String(index + 1).padStart(2, '0')}
              </span>
              <span className="truncate">{row.title}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="min-h-0 min-w-0 overflow-auto px-5 py-4">
        <h2 className="text-body font-semibold text-ink">{scopeLabel(selectedScope)}</h2>
        <div role="listbox" aria-label="蓝图历史版本" className="mt-3 flex flex-col gap-1" data-testid="version-blueprint-revisions">
          {revisions.map((row) => {
            const active = row.id === selectedRevision;
            return (
              <button
                key={row.id}
                type="button"
                role="option"
                aria-selected={active}
                onClick={() => setSelectedRevision(row.id)}
                className={
                  active
                    ? 'grid grid-cols-[1fr_auto] items-center gap-2 rounded-control bg-accent-tint px-2.5 py-1.5 text-left'
                    : 'grid grid-cols-[1fr_auto] items-center gap-2 rounded-control px-2.5 py-1.5 text-left hover:bg-hover'
                }
              >
                <span>
                  <span className="block font-mono text-meta text-ink-3">
                    {localDateTime(row.adopted_at || row.created_at)}
                  </span>
                  <span className="block text-meta text-ink-2">
                    {String(row.source?.kind ?? '手工调整')}
                  </span>
                </span>
                <span className="font-mono text-meta text-ink-3">{row.id.slice(-8)}</span>
              </button>
            );
          })}
          {revisions.length === 0 ? <p className="text-ui text-ink-3">这个范围还没有采用版本。</p> : null}
        </div>
        {preview ? (
          <div className="mt-3 space-y-2">
            {currentContent ? (
              <div className="flex items-center gap-1" role="group" aria-label="蓝图预览模式">
                <Button
                  size="xs"
                  variant={previewMode === 'diff' ? 'primary' : 'quiet'}
                  aria-pressed={previewMode === 'diff'}
                  onClick={() => setPreviewMode('diff')}
                >
                  与当前对比
                </Button>
                <Button
                  size="xs"
                  variant={previewMode === 'summary' ? 'primary' : 'quiet'}
                  aria-pressed={previewMode === 'summary'}
                  onClick={() => setPreviewMode('summary')}
                >
                  结构化内容
                </Button>
              </div>
            ) : null}
            <div className="max-h-72 overflow-auto rounded-card bg-inset px-3 py-2.5 text-ui leading-relaxed text-ink-2">
              {currentContent && previewMode === 'diff' ? (
                <BlueprintProposalDiff before={currentContent} after={preview.content} />
              ) : (
                <BlueprintPreview content={preview.content} />
              )}
            </div>
          </div>
        ) : null}
        <div className="flex flex-wrap items-center gap-3 pt-4">
          <Button
            size="sm"
            variant="secondary"
            disabled={!onOpenBlueprint || !preview || !current || current.content.kind !== preview.content.kind}
            onClick={() => setConfirmOpen(true)}
          >
            从这版另起草稿
          </Button>
          <span className="text-meta text-ink-3">
            先把旧版复制到本机手稿。当前蓝图和正文保持不变。
          </span>
        </div>
        <ConfirmRestoreDialog
          open={confirmOpen}
          title="从这版另起草稿？"
          targetLabel={
            preview
              ? `${scopeLabel(selectedScope)} · ${localDateTime(preview.adopted_at || preview.created_at)}（${preview.id.slice(-8)}）`
              : scopeLabel(selectedScope)
          }
          impact="保存并采用前，当前蓝图和正文不会改变。已有未保存的手稿会优先保留。"
          confirmLabel="复制到手稿"
          busy={false}
          onCancel={() => setConfirmOpen(false)}
          onConfirm={copyRevision}
        />
      </div>
    </div>
  );
}

function BlueprintPreview({ content }: { content: BlueprintContent }) {
  const entries = Object.entries(content ?? {}).filter(([key, value]) => {
    if (key === 'kind') return false;
    if (value === null || value === undefined || value === '') return false;
    if (Array.isArray(value)) return value.length > 0;
    return true;
  });
  if (entries.length === 0) return <p className="text-ink-3">这一版是空的。</p>;
  return (
    <>
      {entries.slice(0, 20).map(([key, value]) => (
        <p key={key} className="mb-1 last:mb-0">
          <span className="text-ink-3">{fieldLabel(key)}：</span>
          {formatStructuredValue(value)}
        </p>
      ))}
    </>
  );
}
