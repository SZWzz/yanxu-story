import { Xmark } from 'iconoir-react';

import { Button } from '../../../components/ui/Button';
import type { MaterialLibraryItem } from '../../../services/storyMaterials';

/** 卡片上最多露几个标签；多出来的用 `+N` 收口，不占第二行。 */
export const MATERIAL_HIGHLIGHT_TAG_LIMIT = 3;

/**
 * 重点资料卡片（AM06）。
 *
 * 没有重点就**什么都不画**（不摆一个空壳区域）；每张卡只有作者要认的几样：
 * 名字、一行简介、最多三个标签；没有头像位，所以也不会出现“空头像占一行”。
 */
export function MaterialHighlights({
  items,
  hasMore,
  loading,
  error,
  onOpen,
  onLoadMore,
  onUnset,
}: {
  items: readonly MaterialLibraryItem[];
  hasMore: boolean;
  loading: boolean;
  error: string | null;
  onOpen: (entityId: string) => void;
  onLoadMore: () => void;
  onUnset?: (entityId: string) => void;
}) {
  if (error) {
    return (
      <section aria-label="重点资料" data-testid="material-highlights" className="shrink-0 border-b border-line px-1 pb-2">
        <p role="alert" className="py-1 text-ui text-red">重点读不到：{error}</p>
      </section>
    );
  }
  if (items.length === 0) {
    // 0 张重点：整块不渲染。加载中也不摆骨架，避免“先有后无”的跳动。
    return null;
  }

  return (
    <section aria-label="重点资料" data-testid="material-highlights" className="shrink-0 border-b border-line px-1 pb-2">
      <div className="flex items-center justify-between gap-2 py-1">
        <h3 className="text-ui font-medium text-ink-2">重点资料</h3>
        {hasMore && !loading ? (
          <Button size="xs" variant="quiet" onClick={onLoadMore}>更多重点</Button>
        ) : null}
      </div>
      <ul className="grid max-h-56 grid-cols-1 gap-2 overflow-auto @min-[32rem]/library:grid-cols-2">
        {items.map((item) => {
          const shown = item.tags.slice(0, MATERIAL_HIGHLIGHT_TAG_LIMIT);
          const hidden = item.tags.length - shown.length;
          return (
            <li
              key={item.id}
              data-testid="material-highlight-card"
              data-material-id={item.id}
              className="min-w-0 rounded-control border border-line bg-surface px-2 py-1.5"
            >
              <div className="flex items-start gap-1">
                <button
                  type="button"
                  aria-label={`打开${item.name}`}
                  className="min-w-0 flex-1 rounded-control text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  onClick={() => onOpen(item.id)}
                >
                  <span className="block truncate text-ui font-medium text-ink">{item.name}</span>
                  <span className="mt-1 flex items-center gap-1 text-meta text-ink-3">
                    <span className="shrink-0 rounded-chip bg-accent-tint px-1.5 text-meta text-accent-ink">重点</span>
                    <span className="truncate">{item.type_label}</span>
                  </span>
                  {item.summary ? (
                    <span className="mt-1 block truncate text-meta text-ink-2" data-testid="material-highlight-summary">
                      {item.summary}
                    </span>
                  ) : null}
                  {shown.length ? (
                    <span className="mt-1 flex flex-wrap items-center gap-1" data-testid="material-highlight-tags">
                      {shown.map((tag) => (
                        <span key={tag} className="rounded-chip bg-inset px-1.5 text-meta text-ink-2">{tag}</span>
                      ))}
                      {hidden > 0 ? <span className="text-meta text-ink-3">{`+${hidden}`}</span> : null}
                    </span>
                  ) : null}
                </button>
                {onUnset ? (
                  // 图标按钮：这一行的话，取消动作的可见文字会把卡片本体挤成 0 宽。
                  <button
                    type="button"
                    aria-label={`取消${item.name}的重点`}
                    onClick={() => onUnset(item.id)}
                    className="mt-1 grid size-6 shrink-0 place-items-center rounded-control text-ink-3 hover:bg-hover-2 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    <Xmark className="size-3.5" aria-hidden />
                  </button>
                ) : null}
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
