import { lazy, Suspense } from 'react';

import { Button } from '../components/ui/Button';
import { ChildRunInspector } from '../features/agent/ChildRunInspector';
import { cn } from '../lib/utils';
import { useChildInspectorStore } from '../state/childInspector';
import { LazyFeatureLoading, LazyFeatureRegion } from './LazyFeatureRegion';

const InitialMemoryPanel = lazy(() =>
  import('../features/story/MemoryPanel').then(({ MemoryPanel }) => ({
    default: MemoryPanel,
  })),
);

export function AgentInspectorRail({
  projectId,
  sessionId,
  visible,
  memoryMounted,
  memoryOpen,
  onCloseMemory,
}: {
  projectId: string;
  sessionId: string | null;
  visible: boolean;
  memoryMounted: boolean;
  memoryOpen: boolean;
  onCloseMemory: () => void;
}) {
  const selectedChild = useChildInspectorStore((state) => state.selected);
  const childInspectorActive = Boolean(
    visible
    && sessionId
    && selectedChild
    && selectedChild.projectId === projectId
    && selectedChild.sessionId === sessionId,
  );
  const memoryInspectorActive = Boolean(visible && !childInspectorActive && memoryMounted && memoryOpen);

  if (!childInspectorActive && !memoryInspectorActive) return null;

  return (
    <aside
      aria-label={childInspectorActive ? '子代理检查栏' : '任务检查栏'}
      data-testid="agent-inspector-rail"
      className={cn(
        'flex max-h-[45%] shrink-0 flex-col overflow-hidden border-l border-line bg-page lg:max-h-none',
        childInspectorActive ? 'lg:w-[420px]' : 'gap-3 overflow-y-auto p-3 lg:w-80',
      )}
    >
      {childInspectorActive && sessionId ? (
        <ChildRunInspector projectId={projectId} sessionId={sessionId} />
      ) : (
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
      )}
    </aside>
  );
}
