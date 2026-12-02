import { Button } from '../../components/ui/Button';

export const STORY_RESULT_CARD_LIMIT = 50;

export function StoryResultPagination({
  label,
  start,
  count,
  pageSize = STORY_RESULT_CARD_LIMIT,
  hasMore,
  loading = false,
  onPageStartChange,
  onLoadMore,
}: {
  label: string;
  start: number;
  count: number;
  pageSize?: number;
  hasMore: boolean;
  loading?: boolean;
  onPageStartChange: (start: number) => void;
  onLoadMore: () => Promise<number | null>;
}) {
  const hasLoadedNextPage = start + pageSize < count;
  /**
   * 2026-11-23 第三轮审计 P2-3：首次加载时 `count === 0 && !hasMore`，整个分页条
   * 不渲染 —— 于是「读取中」既没有 `role="status"` 也没有任何 live region，
   * 读屏用户听不到正在读。加载中必须给一个可播报的状态。
   */
  if (loading && count === 0) {
    return (
      <nav aria-label={`${label}分页`} className="flex flex-wrap items-center gap-2 pt-2">
        <span role="status" aria-live="polite" className="text-meta text-ink-3">读取中…</span>
      </nav>
    );
  }
  if (count === 0 && !hasMore) return null;

  const advance = async () => {
    if (hasLoadedNextPage) {
      onPageStartChange(start + pageSize);
      return;
    }
    const nextStart = await onLoadMore();
    if (nextStart !== null) onPageStartChange(Math.floor(nextStart / pageSize) * pageSize);
  };

  return (
    <nav aria-label={`${label}分页`} className="flex flex-wrap items-center gap-2 pt-2">
      {start > 0 ? (
        <Button size="sm" variant="ghost" disabled={loading} onClick={() => onPageStartChange(Math.max(0, start - pageSize))}>
          上一页{label}
        </Button>
      ) : null}
      <span className="text-meta text-ink-3" aria-live="polite">
        {count > 0 ? `显示 ${start + 1}–${Math.min(start + pageSize, count)} 条` : '当前页暂无结果'}
        {hasMore ? '，还有后续' : ''}
      </span>
      {hasLoadedNextPage || hasMore ? (
        <Button size="sm" variant="ghost" disabled={loading} onClick={() => void advance()}>
          {loading ? '正在读取…' : hasLoadedNextPage ? `下一页${label}` : `加载更多${label}`}
        </Button>
      ) : null}
    </nav>
  );
}
