import { useEffect, useState } from 'react';

import { Composer } from '../features/agent/Composer';
import { Timeline } from '../features/agent/Timeline';
import { StoryPanel } from '../features/story/StoryPanel';
import { DeliveryPanel } from '../features/delivery/DeliveryPanel';
import { Button } from '../components/ui/Button';
import { useArtifactsStore } from '../state/artifacts';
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
}: {
  config: AppConfig;
  projectId: string;
  sessionId: string | null;
  taskTitle: string | null;
  onOpenDocuments: () => void;
}) {
  const loadArtifacts = useArtifactsStore((state) => state.load);
  const [storyOpen, setStoryOpen] = useState(false);
  const [deliveryOpen, setDeliveryOpen] = useState(false);
  useEffect(() => {
    if (!sessionId) return;
    void loadArtifacts(projectId, sessionId);
  }, [projectId, sessionId, loadArtifacts]);

  return (
    <section
      aria-label="当前任务对话"
      className="flex h-full min-w-[360px] flex-col gap-3 overflow-hidden p-4"
    >
      <header className="flex shrink-0 items-center gap-3">
        <h1 className="truncate text-[17px] font-semibold">{taskTitle ?? config.name}</h1>
        <span data-testid="workspace-status" className="text-[12px] text-ink-3">
          项目 {projectId}
        </span>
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
          故事设定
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

      {storyOpen ? (
        <StoryPanel projectId={projectId} />
      ) : deliveryOpen ? (
        <DeliveryPanel projectId={projectId} />
      ) : (
        <Timeline projectId={projectId} sessionId={sessionId} />
      )}
      <Composer projectId={projectId} sessionId={sessionId} />
    </section>
  );
}
