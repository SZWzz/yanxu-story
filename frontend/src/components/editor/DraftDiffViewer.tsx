import { useMemo } from 'react';

import { applyUnavailable, lineDiff } from '../../domain/diff';
import { cn } from '../../lib/utils';

export interface DraftDiffViewerProps {
  beforeLabel?: string;
  afterLabel?: string;
  before: string;
  after: string;
  className?: string;
}

/**
 * 可复用的行级差异视图（基于 `domain/diff.ts`）。
 * 用于冲突处理（「比较两版」）和崩溃恢复草稿对比。
 */
export function DraftDiffViewer({
  beforeLabel = '你的草稿',
  afterLabel = '已保存版本',
  before,
  after,
  className,
}: DraftDiffViewerProps) {
  const diff = useMemo(() => lineDiff(before, after), [before, after]);
  const coarseNotice = applyUnavailable(diff);

  return (
    <div
      data-testid="draft-diff-viewer"
      className={cn('min-w-0 overflow-hidden rounded-control border border-line bg-inset text-meta', className)}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line-soft px-3 py-1.5 text-ink-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1 rounded-chip bg-red/10 px-1.5 py-0.5 text-red">
            <span>-</span>
            <span>{beforeLabel}</span>
          </span>
          <span className="inline-flex items-center gap-1 rounded-chip bg-green/10 px-1.5 py-0.5 text-green">
            <span>+</span>
            <span>{afterLabel}</span>
          </span>
        </div>
        {!diff.coarse ? (
          <span className="font-mono text-ink-3 numeric">
            -{diff.stats.removed} / +{diff.stats.added}
          </span>
        ) : null}
      </div>

      {diff.coarse ? (
        <div className="flex flex-col gap-2 p-2">
          <p className="text-ink-2">{coarseNotice ?? '两版差异过大，暂无法逐行展示。'}</p>
          <div className="grid min-w-0 grid-cols-1 gap-2 md:grid-cols-2">
            <pre className="max-h-40 overflow-auto rounded-control bg-surface p-2 font-mono whitespace-pre-wrap text-ink-2">{before}</pre>
            <pre className="max-h-40 overflow-auto rounded-control bg-surface p-2 font-mono whitespace-pre-wrap text-ink-2">{after}</pre>
          </div>
        </div>
      ) : diff.stats.added === 0 && diff.stats.removed === 0 ? (
        <p className="px-3 py-2 text-ink-3">两版正文完全一致。</p>
      ) : (
        <ul className="max-h-56 overflow-auto py-1 font-mono leading-relaxed">
          {diff.rows.map((row, index) => {
            if (row.kind === 'same') {
              const count = row.count ?? 1;
              return (
                <li key={index} className="whitespace-pre-wrap break-words px-3 py-0.5 text-ink-3">
                  {count > 1 ? `… 未改动 ${count} 行 …` : `  ${row.text}`}
                </li>
              );
            }
            const isAdd = row.kind === 'add';
            return (
              <li
                key={index}
                className={cn(
                  'whitespace-pre-wrap break-words px-3 py-0.5',
                  isAdd ? 'bg-green/10 text-green' : 'bg-red/10 text-red',
                )}
              >
                {isAdd ? `+ ${row.text}` : `- ${row.text}`}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
