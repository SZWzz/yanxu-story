import { lineDiff } from '../../domain/diff';

export function formatStructuredValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  if (Array.isArray(value)) {
    if (value.length === 0) return '（空）';
    return value
      .map((item) => {
        if (typeof item === 'string' || typeof item === 'number') return String(item);
        if (item && typeof item === 'object') {
          const rec = item as Record<string, unknown>;
          const primary =
            rec.text ?? rec.title ?? rec.note ?? rec.summary ?? rec.name ?? rec.id;
          if (typeof primary === 'string' && primary.trim()) return primary.trim();
          const entries = Object.entries(rec)
            .filter(([, v]) => v !== null && v !== undefined && v !== '')
            .map(([k, v]) => `${k}: ${formatStructuredValue(v)}`);
          return entries.join('，');
        }
        return String(item);
      })
      .join('；');
  }
  if (typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>)
      .filter(([, v]) => v !== null && v !== undefined && v !== '')
      .map(([k, v]) => `${k}：${formatStructuredValue(v)}`);
    return entries.length > 0 ? entries.join('；') : '（空）';
  }
  return String(value);
}

export function VersionDiffView({
  before,
  after,
  beforeLabel = '当前版',
  afterLabel = '所选版本',
}: {
  before: string;
  after: string;
  beforeLabel?: string;
  afterLabel?: string;
}) {
  const diff = lineDiff(before, after);

  if (diff.coarse) {
    return (
      <div
        data-testid="version-diff-view"
        className="rounded-card border border-line-soft bg-inset px-3 py-2 text-ui text-ink-2"
      >
        两版差异过大，暂不逐行展开；请切换到「仅看所选版本」查看全文。
      </div>
    );
  }

  if (diff.stats.added === 0 && diff.stats.removed === 0) {
    return (
      <div
        data-testid="version-diff-view"
        className="rounded-card border border-line-soft bg-inset px-3 py-2 text-ui text-ink-3"
      >
        与{beforeLabel}内容完全一致。
      </div>
    );
  }

  return (
    <div
      data-testid="version-diff-view"
      className="overflow-hidden rounded-card border border-line-soft bg-inset text-ui"
    >
      <div className="flex flex-wrap items-center gap-2 border-b border-line-soft bg-surface px-3 py-2 text-meta text-ink-2">
        <span>对比：{beforeLabel} → {afterLabel}</span>
        <span className="ml-auto flex items-center gap-2 numeric">
          <span className="text-green">+{diff.stats.added}</span>
          <span className="text-red">-{diff.stats.removed}</span>
        </span>
      </div>
      <div className="max-h-72 overflow-auto font-mono text-meta leading-relaxed">
        {diff.rows.map((row, index) => {
          if (row.kind === 'same') {
            if (row.count && row.count > 2) {
              return (
                <div key={`same-${index}`} className="border-b border-line-soft/50 px-3 py-1 text-ink-3">
                  … 相同 {row.count} 行 …
                </div>
              );
            }
            return (
              <div key={`same-${index}`} className="whitespace-pre-wrap break-words px-3 py-1 text-ink-3">
                {`  ${row.text}`}
              </div>
            );
          }
          if (row.kind === 'add') {
            return (
              <div
                key={`add-${index}`}
                className="whitespace-pre-wrap break-words bg-green-tint px-3 py-1 text-green"
              >
                {`+ ${row.text}`}
              </div>
            );
          }
          return (
            <div
              key={`del-${index}`}
              className="whitespace-pre-wrap break-words bg-red-tint px-3 py-1 text-red"
            >
              {`- ${row.text}`}
            </div>
          );
        })}
      </div>
    </div>
  );
}
