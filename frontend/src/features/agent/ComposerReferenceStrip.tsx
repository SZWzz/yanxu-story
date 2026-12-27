import { cn } from '../../lib/utils';

export function ComposerReferenceStrip({
  visible,
  status,
  selectedCount,
  notice,
  onOpenDetails,
}: {
  visible: boolean;
  status: 'idle' | 'preparing' | 'ready' | 'failed' | 'canceled' | 'unauthorized' | 'refused';
  selectedCount: number;
  notice: string | null;
  onOpenDetails: () => void;
}) {
  if (!visible && !notice && status !== 'preparing') return null;
  const label = status === 'preparing'
    ? '正在整理本轮参考资料…'
    : status === 'ready' && selectedCount > 0
      ? `本轮已准备 ${selectedCount} 项参考资料`
      : status === 'failed' || status === 'refused'
        ? '参考资料准备未完成'
        : '已启用参考范围';
  return (
    <div
      data-testid="composer-reference-strip"
      className="mb-2 flex flex-wrap items-center gap-2 px-1 text-meta text-ink-3"
    >
      <button
        type="button"
        onClick={onOpenDetails}
        className={cn(
          'inline-flex items-center gap-2 rounded-full border border-line bg-inset px-2.5 py-1 text-meta text-ink-2 transition-colors hover:border-line-strong hover:bg-hover hover:text-ink',
          notice && 'border-orange/50 text-orange',
        )}
      >
        <span>{notice ?? label}</span>
        <span className="text-ink-3">· 查看</span>
      </button>
    </div>
  );
}
