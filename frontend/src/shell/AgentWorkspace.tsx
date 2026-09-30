import { useEffect, useState } from 'react';

import { Composer } from '../features/agent/Composer';
import { Timeline } from '../features/agent/Timeline';
import { StoryPanel } from '../features/story/StoryPanel';
import { DeliveryPanel } from '../features/delivery/DeliveryPanel';
import { TaskContextPanel } from '../features/agent/TaskContextPanel';
import { Button } from '../components/ui/Button';
import { useArtifactsStore } from '../state/artifacts';
import { useSettingsStore } from '../state/settings';
import type { AppConfig } from '../services/config';

/**
 * The centre pane. It lays out the transcript and the composer; it never scrolls or
 * focuses in response to arriving events, because a new Agent message must not steal
 * the author's caret or scroll position (main plan §3.2).
 */
export function AgentWorkspace({
  config,
  projectId,
  sessionId,
  taskTitle,
  onOpenDocuments,
  onOpenSettings,
}: {
  config: AppConfig;
  projectId: string;
  sessionId: string | null;
  taskTitle: string | null;
  onOpenDocuments: () => void;
  onOpenSettings: () => void;
}) {
  const loadArtifacts = useArtifactsStore((state) => state.load);
  const [storyOpen, setStoryOpen] = useState(false);
  const [deliveryOpen, setDeliveryOpen] = useState(false);
  const [taskContextOpen, setTaskContextOpen] = useState(false);
  const [taskContextMounted, setTaskContextMounted] = useState(false);
  useEffect(() => {
    if (!sessionId) return;
    void loadArtifacts(projectId, sessionId);
  }, [projectId, sessionId, loadArtifacts]);
  useEffect(() => {
    // 输入区那一格模型摘要要有真话可说：设置面在项目就绪时读一次，
    // 而不是等作者打开设置面板才读（那时输入区已经说了半天的「未配置模型」）。
    void useSettingsStore.getState().load(projectId);
  }, [projectId]);

  return (
    <section
      aria-label="当前任务对话"
      className="flex h-full min-w-0 flex-col gap-3 overflow-hidden p-4"
    >
      <header className="flex shrink-0 items-center gap-3">
        <h1 className="truncate text-[17px] font-semibold">{taskTitle ?? config.name}</h1>
        <span data-testid="workspace-status" className="text-[12px] text-ink-3">
          项目 {projectId}
        </span>
        <Button
          variant="secondary"
          size="sm"
          aria-pressed={taskContextOpen}
          onClick={() => {
            setTaskContextOpen((open) => !open);
            setTaskContextMounted(true);
          }}
        >
          多目标任务
        </Button>
        <Button
          className="ml-auto"
          variant="secondary"
          size="sm"
          aria-pressed={storyOpen}
          onClick={() => {
            setStoryOpen((open) => !open);
            setDeliveryOpen(false);
          }}
        >
          故事资料
        </Button>
        <Button
          variant="secondary"
          size="sm"
          aria-pressed={deliveryOpen}
          onClick={() => {
            setDeliveryOpen((open) => !open);
            setStoryOpen(false);
          }}
        >
          交付
        </Button>
        <Button variant="secondary" size="sm" onClick={onOpenDocuments}>
          打开文稿
        </Button>
      </header>

      {/* 阅读列：正文与输入区共享同一条居中的宽度上限，且**所有界面状态都从这里长出去** ——
          之前没有会话时 Timeline 提前返回一个不生长的 <p>，输入区就跟着浮到页面上四分之一处
          （F01 实测：空态距底 594px，工作态 20px，跳 604px）。 */}
      <div className="mx-auto flex min-h-0 w-full max-w-[var(--reading-max)] flex-1 flex-col gap-3">
        {taskContextMounted ? (
          <div hidden={!taskContextOpen} className="max-h-[42%] shrink-0 overflow-y-auto">
            <TaskContextPanel projectId={projectId} sessionId={sessionId} />
          </div>
        ) : null}
        {storyOpen ? (
          <StoryPanel projectId={projectId} />
        ) : deliveryOpen ? (
          <DeliveryPanel projectId={projectId} />
        ) : (
          <Timeline projectId={projectId} sessionId={sessionId} />
        )}
        <Composer projectId={projectId} sessionId={sessionId} onOpenSettings={onOpenSettings} />
      </div>
    </section>
  );
}
