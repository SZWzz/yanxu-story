import { useCallback, useEffect, useState } from 'react';
import { BookStack, Page } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { newOperationId } from '../../lib/operationId';
import { localDateTime } from '../../lib/time';
import {
  fetchBlueprintChapters,
  fetchBlueprintCurrent,
  fetchBlueprintHistory,
  fetchBlueprintRevision,
  restoreBlueprintRevision,
} from '../blueprint/services';
import type {
  BlueprintChapterSummary,
  BlueprintContent,
  BlueprintRevisionDetail,
  BlueprintRevisionSummary,
} from '../blueprint/types';
import { SPLIT_LAYOUT, SPLIT_LIST, blueprintWriteErrorText } from './versionShared';

export function BlueprintTab({ projectId }: { projectId: string }) {
  const [scopes, setScopes] = useState<BlueprintChapterSummary[]>([]);
  const [selectedScope, setSelectedScope] = useState<string>('book');
  const [revisions, setRevisions] = useState<BlueprintRevisionSummary[]>([]);
  const [selectedRevision, setSelectedRevision] = useState<string | null>(null);
  const [preview, setPreview] = useState<BlueprintRevisionDetail | null>(null);
  const [detail, setDetail] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [restoring, setRestoring] = useState(false);

  useEffect(() => {
    let live = true;
    // 服务端把 limit 卡在 1..50；传 100 会被 422 拒掉，面板只会显示一句"读取失败"。
    void fetchBlueprintChapters(projectId, { limit: 50 }).then((result) => {
      if (!live) return;
      if (result.kind !== 'ok') {
        setDetail(
          result.kind === 'refused'
            ? result.message
            : result.kind === 'failed'
              ? result.detail
              : '蓝图范围读取失败',
        );
        return;
      }
      setScopes(result.value.items);
    });
    return () => {
      live = false;
    };
  }, [projectId]);

  const loadHistory = useCallback(async () => {
    const result = await fetchBlueprintHistory(projectId, selectedScope, { limit: 50 });
    if (result.kind !== 'ok') {
      setDetail(
        result.kind === 'refused'
          ? result.message
          : result.kind === 'failed'
            ? result.detail
            : '蓝图版本读取失败',
      );
      return;
    }
    setRevisions(result.value.items);
    if (result.value.items.length > 0) setSelectedRevision(result.value.items[0].id);
  }, [projectId, selectedScope]);

  useEffect(() => {
    let live = true;
    setRevisions([]);
    setSelectedRevision(null);
    setPreview(null);
    void fetchBlueprintHistory(projectId, selectedScope, { limit: 50 }).then((result) => {
      if (!live) return;
      if (result.kind !== 'ok') {
        setDetail(
          result.kind === 'refused'
            ? result.message
            : result.kind === 'failed'
              ? result.detail
              : '蓝图版本读取失败',
        );
        return;
      }
      setRevisions(result.value.items);
      if (result.value.items.length > 0) setSelectedRevision(result.value.items[0].id);
    });
    return () => {
      live = false;
    };
  }, [projectId, selectedScope]);

  useEffect(() => {
    if (!selectedRevision) return;
    let live = true;
    void fetchBlueprintRevision(projectId, selectedRevision).then((result) => {
      if (!live) return;
      if (result.kind !== 'ok') {
        setDetail(result.kind === 'failed' ? result.detail : '这一版读不出来');
        return;
      }
      setPreview(result.value);
    });
    return () => {
      live = false;
    };
  }, [projectId, selectedRevision]);

  const restore = useCallback(async () => {
    if (!preview) return;
    setRestoring(true);
    setNotice(null);
    const current = await fetchBlueprintCurrent(projectId, selectedScope);
    if (current.kind !== 'ok') {
      setRestoring(false);
      setNotice(current.kind === 'failed' ? current.detail : '读不到当前蓝图');
      return;
    }
    const result = await restoreBlueprintRevision(projectId, {
      revision_id: preview.id,
      expected_current_hash: current.value.content_hash,
      expected_adopted_revision_id: current.value.adopted_revision_id,
      operation_id: newOperationId(),
    });
    setRestoring(false);
    if (result.kind !== 'ok') {
      setNotice(blueprintWriteErrorText(result, '恢复没有完成'));
      return;
    }
    setNotice('已按这一版新增一个采用版本。');
    await loadHistory();
  }, [preview, projectId, selectedScope, loadHistory]);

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
        {notice ? (
          <p role="status" className="mb-3 text-ui text-ink-2">
            {notice}
          </p>
        ) : null}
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
          <div className="mt-3 max-h-56 overflow-auto rounded-card bg-inset px-3 py-2.5 text-ui leading-relaxed text-ink-2">
            <BlueprintPreview content={preview.content} />
          </div>
        ) : null}
        <div className="flex flex-wrap items-center gap-3 pt-4">
          <Button
            size="sm"
            variant="secondary"
            disabled={restoring || !preview}
            onClick={() => void restore()}
          >
            {restoring ? '正在恢复…' : '恢复这一版'}
          </Button>
          <span className="text-meta text-ink-3">
            按这一版内容新增一个采用版本；当前这一版不会丢。
          </span>
        </div>
      </div>
    </div>
  );
}

function BlueprintPreview({ content }: { content: BlueprintContent }) {
  const entries = Object.entries(content ?? {}).filter(([, value]) => {
    if (value === null || value === undefined || value === '') return false;
    if (Array.isArray(value)) return value.length > 0;
    return true;
  });
  if (entries.length === 0) return <p className="text-ink-3">这一版是空的。</p>;
  return (
    <>
      {entries.slice(0, 12).map(([key, value]) => (
        <p key={key} className="mb-1 last:mb-0">
          <span className="text-ink-3">{key}：</span>
          {typeof value === 'string' ? value : JSON.stringify(value)}
        </p>
      ))}
    </>
  );
}
