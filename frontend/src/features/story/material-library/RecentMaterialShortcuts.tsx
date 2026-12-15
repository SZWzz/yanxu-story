import { Button } from '../../../components/ui/Button';
import { storyEntityKindLabel } from '../storyLabels';
import type { RecentMaterial } from './materialRecents';

/**
 * 资料空态里的"最近查看"三条（2026-12-14）。
 *
 * 右侧详情区在没选中资料时是一大片空白；列出最近动过的三条，让作者一步回去，
 * 但**不自动选中**（自动打开会读详情、写"最近查看"历史，副作用比空白更大）。
 * 单独成文件也是为了不让 `StoryPanel` 继续长过模块行数上限。
 */
export function RecentMaterialShortcuts({
  recent,
  onOpen,
}: {
  recent: readonly RecentMaterial[];
  onOpen: (entityId: string) => void;
}) {
  if (recent.length === 0) return null;
  return (
    <div aria-label="最近查看的三条资料" className="mt-1 flex flex-col gap-1">
      {recent.slice(0, 3).map((row) => (
        <Button
          key={row.id}
          size="xs"
          variant="quiet"
          className="justify-between gap-3"
          aria-label={`从最近查看打开 ${row.name}`}
          onClick={() => onOpen(row.id)}
        >
          <span className="min-w-0 truncate">{row.name}</span>
          <span className="shrink-0 text-meta text-ink-3">{storyEntityKindLabel(row.kind)}</span>
        </Button>
      ))}
    </div>
  );
}
