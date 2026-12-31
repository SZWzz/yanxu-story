import { lazy, Suspense } from 'react';

import { Button } from '../components/ui/Button';
import { LazyFeatureLoading, LazyFeatureRegion } from './LazyFeatureRegion';

const InitialMemoryPanel = lazy(() =>
  import('../features/story/MemoryPanel').then(({ MemoryPanel }) => ({
    default: MemoryPanel,
  })),
);

export function AgentInspectorRail({
  projectId,
  visible,
  memoryMounted,
  memoryOpen,
  onCloseMemory,
}: {
  projectId: string;
  visible: boolean;
  memoryMounted: boolean;
  memoryOpen: boolean;
  onCloseMemory: () => void;
}) {
  if (!visible || !memoryMounted || !memoryOpen) return null;

  return (
    <aside
      aria-label="任务检查栏"
      data-testid="agent-inspector-rail"
      className="flex max-h-[45%] min-w-0 shrink-0 flex-col gap-3 overflow-y-auto border-l border-line bg-page p-3 lg:max-h-none lg:w-80"
    >
      <div className="rounded-card border border-line bg-surface p-3">
        <div className="mb-2 flex items-center justify-between border-b border-line-soft pb-2">
          <div className="min-w-0">
            <h2 className="text-ui font-semibold text-ink">项目故事记忆</h2>
            <p className="text-meta text-ink-3">全书通用偏好、约定与设定记忆</p>
          </div>
          <Button size="xs" variant="quiet" onClick={onCloseMemory}>收起</Button>
        </div>
        <LazyFeatureRegion area="记忆" onReturn={onCloseMemory}>
          <Suspense fallback={<LazyFeatureLoading area="记忆" onReturn={onCloseMemory} />}>
            <InitialMemoryPanel projectId={projectId} />
          </Suspense>
        </LazyFeatureRegion>
      </div>
    </aside>
  );
}
