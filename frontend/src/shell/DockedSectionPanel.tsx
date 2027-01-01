import type { AppLinkTarget } from '../domain/appLinks';
import { lazy, Suspense, useCallback, useLayoutEffect, useRef } from 'react';
import { Xmark, Expand } from 'iconoir-react';
import { ChildRunInspector } from '../features/agent/ChildRunInspector';
import { DraftReviewPanel } from '../features/agent/DraftReviewPanel';
import { PluginPageHost } from '../features/plugins/PluginPageHost';
import { WORKSPACE_SECTION_LABELS, isPluginSection, type WorkspaceSection } from '../domain/workspace';
import { useAgentStore } from '../state/agent';
import { useDocumentsStore } from '../state/documents';
import { fetchStoryChapter } from '../services/story';
import { cn } from '../lib/utils';
import { LazyFeatureLoading, LazyFeatureRegion } from './LazyFeatureRegion';

/** 右侧坞里能停靠的页面：除了对话（它永远在中栏）之外的所有工作面。 */
export type ConversationPanel = 'child' | 'draft';
export type DockSection = Exclude<WorkspaceSection, 'task'> | 'version' | 'context' | ConversationPanel;

export type DockView = 'documents' | DockSection;

export function isConversationPanel(view: DockView): view is ConversationPanel {
  return view === 'child' || view === 'draft';
}

export function isDockable(section: WorkspaceSection): section is Exclude<WorkspaceSection, 'task'> {
  return section !== 'task';
}

export function dockSectionLabel(section: DockSection, pluginTitles: readonly { section: WorkspaceSection; title: string }[] = []): string {
  if (section === 'context') return '本章';
  if (section === 'child') return '协作助手';
  if (section === 'draft') return '正文对照';
  if (section === 'version') return '版本管理';
  if (isPluginSection(section)) return pluginTitles.find((page) => page.section === section)?.title ?? '插件页面';
  return WORKSPACE_SECTION_LABELS[section] ?? section;
}

const ChapterContextPanel = lazy(() => import('./ChapterContextPanel').then(({ ChapterContextPanel: Panel }) => ({ default: Panel })));
const StoryPanel = lazy(() => import('../features/story/StoryPanel').then(({ StoryPanel: Panel }) => ({ default: Panel })));
const PlotModule = lazy(() => import('../features/plot/PlotModule').then(({ PlotModule: Panel }) => ({ default: Panel })));
const BlueprintWorkspace = lazy(() => import('../features/blueprint/BlueprintWorkspace').then(({ BlueprintWorkspace: Panel }) => ({ default: Panel })));
const DeliveryPanel = lazy(() => import('../features/delivery/DeliveryPanel').then(({ DeliveryPanel: Panel }) => ({ default: Panel })));
const StoryGraphWorkspace = lazy(() => import('../features/graph/StoryGraphWorkspace').then(({ StoryGraphWorkspace: Panel }) => ({ default: Panel })));
const AgentsWorkspace = lazy(() => import('../features/agents/AgentsWorkspace').then(({ AgentsWorkspace: Panel }) => ({ default: Panel })));
const SimulationStageWorkspace = lazy(() => import('../features/simulation/SimulationStageWorkspace').then(({ SimulationStageWorkspace: Panel }) => ({ default: Panel })));
const VersionWorkspace = lazy(() => import('../features/version/VersionWorkspace').then(({ VersionWorkspace: Panel }) => ({ default: Panel })));

type ChatAgentTarget = { agentId: string; name: string; roleKind?: 'director' | 'character' | 'analyst' | 'critic' } | null;

export interface DockedSectionPanelProps {
  section: DockSection;
  visible?: boolean;
  projectId: string;
  projectName: string;
  sessionId: string | null;
  stageGroupId?: string | null;
  groupChatActive?: boolean;
  /** 在坞里切到另一页（图谱 → 故事资料等）。 */
  onSelectSection: (section: DockSection) => void;
  /** 回到中栏的对话。 */
  onOpenChat: () => void;
  onOpenDocument: (path: string) => void;
  onOpenDocuments?: () => void;
  onOpenSettings: () => void;
  onOpenVersion?: (tab?: 'proposals' | 'canon' | 'prose' | 'blueprint', proposalsView?: 'proposals' | 'workflows') => void;
  onOpenAppLink?: (target: AppLinkTarget) => void;
  onOpenBlueprint?: (chapterId: string) => void;
  onOpenBlueprintBook?: () => void;
  onChatWithAgent?: (agent: ChatAgentTarget) => void;
  versionInitialTab?: 'canon' | 'prose' | 'blueprint' | 'proposals';
  versionInitialProposalsView?: 'proposals' | 'workflows';
  versionTargetProposalId?: string | null;
  versionNavToken?: number;
  onOpenBlueprintScope?: (scopeKey: string) => void;
  onSelectTask?: (sessionId: string) => void;
  onContinueWorkflow?: (prompt: string) => void;
}

/** 一个停靠在右侧坞里的工作面。内容与中栏版本同一套组件，只是宿主换成坞。 */
export function DockedSectionPanel({
  section,
  visible = true,
  projectId,
  projectName,
  sessionId,
  stageGroupId = null,
  groupChatActive,
  onSelectSection,
  onOpenChat,
  onOpenDocument,
  onOpenDocuments,
  onOpenSettings,
  onOpenVersion,
  onOpenAppLink,
  onOpenBlueprint,
  onOpenBlueprintBook,
  onChatWithAgent,
  versionInitialTab,
  versionInitialProposalsView,
  versionTargetProposalId,
  versionNavToken,
  onOpenBlueprintScope,
  onSelectTask,
  onContinueWorkflow,
}: DockedSectionPanelProps) {
  const area = dockSectionLabel(section);
  const back = onOpenChat;
  const activePath = useDocumentsStore(state => section === 'context'
    ? state.openDocuments.find(doc => doc.documentId === state.activeDocumentId && doc.projectId === projectId)?.path ?? null
    : null);
  const owner = useRef<string | null>(null);
  useLayoutEffect(() => {
    owner.current = visible ? projectId : null;
    return () => { owner.current = null; };
  }, [projectId, visible]);
  const sendToWriter = useCallback((prompt: string) => {
    useAgentStore.getState().prefillComposer(prompt);
    onOpenChat();
  }, [onOpenChat]);
  const openEntity = useCallback((entityId: string) => {
    void import('../state/story').then(({ useStoryStore }) => {
      if (owner.current !== projectId) return;
      useStoryStore.getState().requestEntityOpen(entityId);
      onSelectSection('story');
    }, () => { if (owner.current === projectId) onSelectSection('story'); });
  }, [onSelectSection, projectId]);

  let body: React.ReactNode;
  if (isConversationPanel(section)) {
    const Panel = section === 'child' ? ChildRunInspector : DraftReviewPanel;
    body = sessionId ? <Panel projectId={projectId} sessionId={sessionId} /> : null;
  } else if (section === 'context') {
    body = (
      <ChapterContextPanel
        projectId={projectId}
        activePath={activePath}
        visible={visible}
        sessionId={sessionId}
        groupChatActive={groupChatActive}
        onOpenDocument={path => { useDocumentsStore.getState().requestOpenPath(path, undefined, projectId); onOpenDocument(path); }}
        onOpenAppLink={target => onOpenAppLink?.(target)}
        onOpenEntity={openEntity}
        onOpenChat={onOpenChat}
      />
    );
  } else if (section === 'version') {
    body = (
      <VersionWorkspace
        projectId={projectId}
        docked
        onClose={onOpenChat}
        onOpenBlueprint={onOpenBlueprintScope}
        onSelectTask={onSelectTask}
        onContinueWorkflow={onContinueWorkflow}
        initialTab={versionInitialTab}
        initialProposalsView={versionInitialProposalsView}
        initialProposalId={versionTargetProposalId}
        navigationToken={versionNavToken}
      />
    );
  } else if (isPluginSection(section)) {
    body = <PluginPageHost section={section} projectId={projectId} />;
  } else if (section === 'agents') {
    body = (
      <AgentsWorkspace
        projectId={projectId}
        projectName={projectName}
        docked
        onChatWithAgent={(target) => {
          if (onChatWithAgent) onChatWithAgent(target);
          else onOpenChat();
        }}
        onOpenSettings={onOpenSettings}
      />
    );
  } else if (section === 'stage') {
    body = <SimulationStageWorkspace projectId={projectId} initialGroupId={stageGroupId} onSendToWriter={sendToWriter} onOpenAppLink={onOpenAppLink} docked />;
  } else if (section === 'graph') {
    body = (
      <StoryGraphWorkspace
        projectId={projectId}
        projectName={projectName}
        docked
        onOpenMaterials={() => onSelectSection('story')}
        onOpenEntity={openEntity}
        onOpenChapter={(chapterId) => {
          void fetchStoryChapter(projectId, chapterId).then((result) => {
            if (owner.current === projectId && result.kind === 'ok' && result.chapter.project_id === projectId) {
              useDocumentsStore.getState().requestOpenPath(result.chapter.note_path, undefined, projectId);
              onOpenDocument(result.chapter.note_path);
            }
          });
        }}
      />
    );
  } else if (section === 'story') {
    body = <StoryPanel projectId={projectId} onOpenVersion={onOpenVersion} onContinueWorkflow={sendToWriter} docked />;
  } else if (section === 'plot') {
    body = <PlotModule projectId={projectId} sessionId={sessionId} onOpenDocuments={onOpenDocuments} />;
  } else if (section === 'blueprint') {
    body = (
      <BlueprintWorkspace
        visible={visible}
        groupChatActive={groupChatActive}
        projectId={projectId}
        sessionId={sessionId}
        docked
        onOpenDocument={(path: string) => { useDocumentsStore.getState().requestOpenPath(path, undefined, projectId); onOpenDocument(path); }}
        onOpenStory={(next: WorkspaceSection) => { if (isDockable(next)) onSelectSection(next); else onOpenChat(); }}
        onOpenVersion={onOpenVersion}
      />
    );
  } else if (section === 'delivery') {
    body = (
      <DeliveryPanel
        projectId={projectId}
        projectName={projectName}
        docked
        onOpenDocument={(path: string) => { useDocumentsStore.getState().requestOpenPath(path, undefined, projectId); onOpenDocument(path); }}
        onOpenBlueprint={onOpenBlueprint}
        onOpenBlueprintBook={onOpenBlueprintBook}
        onOpenTask={onOpenChat}
      />
    );
  } else {
    body = null;
  }

  return (
    <section aria-label={`${area}（右侧停靠）`} data-testid={`docked-${section}`} className="@container flex h-full min-h-0 min-w-0 flex-col overflow-hidden border-l border-line bg-surface text-ink motion-safe:animate-[fade-in_120ms_ease-out]">
      <LazyFeatureRegion area={area} onReturn={back}>
        <Suspense fallback={<LazyFeatureLoading area={area} onReturn={back} />}>{body}</Suspense>
      </LazyFeatureRegion>
    </section>
  );
}

/** 坞顶标签栏：文稿 + 已停靠的页面；当前页可以“放大到中栏”或关闭。 */
export function DockPanelTabs({
  panels,
  active,
  labelOf,
  onSelect,
  onClose,
  onPopOut,
}: {
  panels: readonly DockSection[];
  active: DockView;
  labelOf: (section: DockSection) => string;
  onSelect: (view: DockView) => void;
  onClose: (section: DockSection) => void;
  onPopOut: (section: DockSection) => void;
}) {
  const tabClass = (on: boolean) => cn(
    'h-7 shrink-0 rounded-control px-2.5 text-ui transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
    on ? 'bg-accent-tint font-semibold text-accent-ink' : 'text-ink-2 hover:bg-hover hover:text-ink',
  );
  return (
    <div role="tablist" aria-label="右侧坞页面" className="flex h-9 shrink-0 items-center gap-1 overflow-x-auto border-b border-line border-l bg-canvas px-2">
      <button type="button" role="tab" aria-selected={active === 'documents'} className={tabClass(active === 'documents')} onClick={() => onSelect('documents')}>
        文稿
      </button>
      {panels.map((panel) => (
        <span key={panel} className="flex shrink-0 items-center">
          <button type="button" role="tab" aria-selected={active === panel} className={cn(tabClass(active === panel), 'rounded-r-none')} onClick={() => onSelect(panel)}>
            {labelOf(panel)}
          </button>
          <button
            type="button"
            aria-label={`关闭${labelOf(panel)}`}
            title="关闭"
            className={cn('grid h-7 w-6 place-items-center rounded-r-control text-ink-3 hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent', active === panel && 'bg-accent-tint')}
            onClick={() => onClose(panel)}
          >
            <Xmark className="size-3.5" aria-hidden />
          </button>
        </span>
      ))}
      <span className="min-w-2 flex-1" />
      {active !== 'documents' && !isConversationPanel(active) ? (
        <button
          type="button"
          aria-label={`在中栏全屏打开${labelOf(active)}`}
          title="在中栏全屏打开"
          className="grid size-7 shrink-0 place-items-center rounded-control text-ink-2 hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          onClick={() => onPopOut(active)}
        >
          <Expand className="size-4" aria-hidden />
        </button>
      ) : null}
    </div>
  );
}
