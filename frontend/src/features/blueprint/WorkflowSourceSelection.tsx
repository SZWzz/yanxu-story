import { useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { fetchChapterWorkflow } from './workflowService';
import type { AuthorWorkflowSource, ChapterWorkflowItem } from './types';

function sourceKey(source: AuthorWorkflowSource): string {
  if (source.kind === 'candidate_review') return `candidate_review:${source.candidate_id}`;
  if (source.kind === 'outline_draft') return `outline_draft:${source.run_id}`;
  return `blueprint_draft:${source.blueprint_revision_id}`;
}

/**
 * 作者选来源（B10）。
 *
 * 三条规则：
 *
 * 1. **引用由服务端给出**。列表里的 `selection_source` 是投影算好的对象，前端原样交给上下文，
 *    不自己拼 hash、不自己判断「这份成果能不能用」—— fresh/stale 也是服务端比出来的。
 * 2. **只预填，不发送**。选中之后往输入区写一段自然语言请求，发送仍由作者完成。
 * 3. **没有采用版本就没有「按采用蓝图起草」**。工作副本不算采用版本（那会让作者以为
 *    「按蓝图起草」用的是他刚写的那一版）。
 */

function requestFor(kind: string): string {
  if (kind === 'candidate_review') return '请审阅我选定的这份修稿候选，并按候选内容给我结论；不要改动正文章体。';
  if (kind === 'blueprint_draft') return '请按我采用的本章蓝图起草这一章，采用版本作为本章约束；全书蓝图只作为计划参考。';
  return '请按我选定的这份提纲继续起草，使用这一份提纲的内容，不要改用其他提纲。';
}

export function WorkflowSourceSelection({
  projectId,
  chapterId,
  adoptedRevisionId,
  blueprintPreview,
  blueprintHash,
  bookRevisionId,
  bookHash,
  baseRevisionId,
  currentDraft,
  selectedKey,
  refreshToken,
  onSelect,
  onPrefill,
}: {
  projectId: string;
  chapterId: string;
  adoptedRevisionId: string | null;
  blueprintPreview?: string;
  blueprintHash: string | null;
  bookRevisionId: string | null;
  bookHash: string | null;
  baseRevisionId: string | null;
  currentDraft: string;
  /** 当前已选来源的稳定键（没有就是 null）。 */
  selectedKey: string | null;
  refreshToken?: number;
  onSelect: (source: Record<string, unknown> | null, key: string | null) => void;
  onPrefill: (text: string) => void;
}) {
  const [items, setItems] = useState<ChapterWorkflowItem[] | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void fetchChapterWorkflow(projectId, chapterId, { limit: 50 }).then((result) => {
      if (!active) return;
      if (result.kind !== 'ok') {
        setItems([]);
        setMessage(result.kind === 'unauthorized'
          ? '需要登录才能读取可选来源。'
          : result.kind === 'not-found'
            ? '本章不存在或不可见。'
            : '暂时读不到可选资料。你仍可以发送，助手不会替你选择。');
        return;
      }
      setItems(result.page.items.filter((item) => item.selection_source !== null));
      setMessage(null);
    }).catch(() => {
      if (!active) return;
      setItems([]);
      setMessage('暂时读不到可选资料。请稍后重新打开本章。');
    });
    return () => { active = false; };
  }, [projectId, chapterId, refreshToken]);

  const choose = (source: Record<string, unknown>, key: string) => {
    onSelect(source, key);
    const kind = String(source.kind ?? '');
    const text = requestFor(kind);
    const existing = (currentDraft ?? '').trimEnd();
    onPrefill(existing ? `${existing}\n\n${text}` : text);
    setMessage('已选定来源并填入输入区；发送由你决定。');
  };

  const blueprintSource: Record<string, unknown> | null = adoptedRevisionId && blueprintHash
    ? {
      kind: 'blueprint_draft',
      chapter_id: chapterId,
      blueprint_revision_id: adoptedRevisionId,
      blueprint_hash: blueprintHash,
      base_revision_id: baseRevisionId ?? '',
      book_revision_id: bookRevisionId,
      book_hash: bookHash,
    }
    : null;

  /**
   * 选定的来源还在这份「仍基于当前正文」的列表里吗（B10）？不在就明确说一声，
   * 让作者重新选或清掉 —— 而不是让他带着一份可能已经过期的来源按发送再吃 409。
   * 作者写的要求不在这里经手：那一份草稿归 Composer。
   */
  const labels = new Map<string, string>();
  for (const item of items ?? []) {
    const source = item.selection_source;
    if (!source) continue;
    labels.set(sourceKey(source), item.title);
  }
  if (blueprintSource) labels.set(`blueprint_draft:${adoptedRevisionId}`, '本章已采用的蓝图');
  const selectedIsFresh =
    selectedKey === null || labels.has(selectedKey) || items === null;

  return (
    <section aria-label="起草来源" className="mt-2 rounded-control border border-line p-2" data-testid="workflow-source-selection">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-ui font-semibold text-ink">这次想用哪一版？</h3>
        <span className="text-ui text-ink-3">
          {selectedKey
            ? labels.has(selectedKey) ? `已选定：${labels.get(selectedKey)}` : items ? '请重新选择' : '正在核对选择…'
            : '未指定时，助手不会替你选择'}
        </span>
        {selectedKey ? (
          <Button
            className="ml-auto"
            size="sm"
            variant="quiet"
            onClick={() => { onSelect(null, null); setMessage('已清除来源选择。'); }}
          >
            不指定来源
          </Button>
        ) : null}
      </div>

      {blueprintSource ? (
        <div className="mt-1 flex flex-wrap items-center gap-2 text-ui">
          <span className="text-ink-3">已采用的蓝图</span>
          <span className="min-w-36 flex-1 line-clamp-2 whitespace-pre-line break-words text-ink">{blueprintPreview}</span>
          <Button
            size="xs"
            variant="quiet"
            onClick={() => choose(blueprintSource, `blueprint_draft:${adoptedRevisionId}`)}
          >
            按采用蓝图起草
          </Button>
        </div>
      ) : (
        <p className="mt-1 text-ui text-ink-3">本章还没有采用的蓝图。请先采用一版蓝图，再按它起草正文。</p>
      )}

      {!selectedIsFresh ? (
        <p data-testid="workflow-source-stale" role="alert" className="mt-1 text-ui text-orange">
          已选定的来源已经不在「仍基于当前正文」的列表里：请重新选一份，或按「不指定来源」清掉。
          你写的要求不会被清空。
        </p>
      ) : null}
      {items === null ? <p role="status" className="mt-1 text-ui text-ink-3">正在读取可选来源…</p> : null}
      {items?.length === 0 ? (
        <p className="mt-1 text-ui text-ink-3">没有仍基于当前正文的提纲或待审候选。</p>
      ) : null}
      {items?.length ? (
        <ul className="mt-1">
          {items.map((item) => {
            const source = item.selection_source;
            if (!source) return null;
            const key = sourceKey(source);
            const label = String(source.kind) === 'candidate_review' ? '审阅这个候选' : '按这份提纲起草';
            return (
              <li
                key={item.key}
                className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line py-1.5 text-ui first:border-t-0"
              >
                <span className="shrink-0 text-ink-3">{item.kind === 'revision' ? '候选' : '提纲'}</span>
                <span className="min-w-0 flex-1 truncate text-ink">{item.title}</span>
                <span className="text-ink-3">{item.updated_at}</span>
                <Button
                  size="xs"
                  variant="quiet"
                  onClick={() => choose(source, key)}
                  aria-label={`${label}：${item.title}`}
                >
                  {label}
                </Button>
              </li>
            );
          })}
        </ul>
      ) : null}
      {message ? <p role="status" className="mt-1 text-ui text-ink-2">{message}</p> : null}
      <p className="mt-1 text-meta text-ink-3">
        本次起草以发送时选定的版本为准，之后的修改不影响这次起草。
      </p>
    </section>
  );
}
