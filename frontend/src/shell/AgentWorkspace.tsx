import type { GuideBlueprintTarget } from '../features/creation-guidance/service';
import type { AppLinkTarget } from '../domain/appLinks';
import { lazy, Suspense, useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';

import { Composer } from '../features/agent/Composer';
import { IdeaStarter } from '../features/creation-guidance/IdeaStarter';
import { STARTER_ICON_TONE, WorkflowStarterIcon } from './WorkflowStarterIcon';
import { PlotReviewCard } from '../features/agent/PlotReviewCard';
import { ChapterActivityHeatmap } from '../features/agent/ChapterActivityHeatmap';
import { ResumeWriting } from '../features/agent/ResumeWriting';
import { Timeline } from '../features/agent/Timeline';
import { PlanPanel } from '../features/agent/plan/PlanPanel';
import { GoalPanel } from '../features/agent/GoalPanel';
import { GoalBar } from '../features/agent/GoalBar';
import {
  TeamCollaborationButton,
  TeamCollaborationPanel,
  type TeamCollaborationHeaderState,
} from '../features/agent/TeamCollaborationPanel';
import { CapabilityGate } from '../components/licensing/CapabilityNotice';
import { cn } from '../lib/utils';
import { Button } from '../components/ui/Button';
import { WorkspaceTabBar, type WorkspaceTab } from '../components/ui/WorkspaceTabBar';
import { Group, MoreHoriz, SidebarExpand } from 'iconoir-react';
import { childRunIsActive } from '../features/agent/ChildRuns';
import { useAgentStore } from '../state/agent';
import type { AgentContextSelection } from '../state/agent';
import { AGENT_WORKFLOW_PRESETS } from '../features/agent/workflowPresets';
import type { AgentWorkflowPreset } from '../features/agent/workflowPresets';
import { useArtifactsStore } from '../state/artifacts';
import { useDocumentsStore } from '../state/documents';
import { useSettingsStore } from '../state/settings';
import type { AppConfig } from '../services/config';
import type { SimulationRoom, SimulationStageEvent } from '../services/simulations';
import { fetchStoryChapter } from '../services/story';
import { previewAgentContext } from '../services/agent';
import { isPluginSection, type WorkspaceSection } from '../domain/workspace';
import { PluginPageHost } from '../features/plugins/PluginPageHost';
import { AgentInspectorRail } from './AgentInspectorRail';
import { LazyFeatureLoading, LazyFeatureRegion } from './LazyFeatureRegion';

type DeferredStoryNavigationStore = {
  requestEntityOpen: (entityId: string) => void;
};

/**
 * 「从这里开始」卡片点下去要真的跑起来，而不是把提示词塞进输入区等作者再按发送。
 *
 * 这里有一条不能绕过的规矩：**选工作流的回合要先有上下文预览**。服务端对
 * `requires_context` 的回合要求带上 `context_preparation_id`，不然会以
 * `waiting_user` 结束——界面于是显示"准备未完成；可检查错误后显式重试"，看起来像
 * 失败（2026-12-12 作者就是这么撞上的）。所以这里照 Composer 的顺序走：
 * 预览上下文 → 拿到 preparation_id → 再提交。
 */
export interface WorkflowStarterAgent {
  setWorkflow: (workflow: AgentWorkflowPreset['id']) => void;
  submit: (
    projectId: string,
    sessionId: string,
    selection?: null,
    contextSelection?: AgentContextSelection,
    skillArchives?: undefined,
    options?: { submittedContent?: string },
  ) => Promise<string>;
}

export interface StarterContext {
  context_version: 2;
  scene: 'chapter_generation' | 'continuity_review';
  knowledge_mode: 'inherit' | 'author';
  work_scope: 'project';
  workflow: AgentWorkflowPreset['id'];
  query: string;
  source_ids: string[];
  excluded_source_ids: string[];
}

/** 两张卡各自的场景；和 Composer 里 `contextScene` 的映射保持一致。 */
export function starterContext(preset: AgentWorkflowPreset): StarterContext {
  const continuity = preset.id === 'continuity_check';
  return {
    context_version: 2,
    scene: continuity ? 'continuity_review' : 'chapter_generation',
    knowledge_mode: continuity ? 'author' : 'inherit',
    work_scope: 'project',
    workflow: preset.id,
    query: preset.prompt,
    source_ids: [],
    excluded_source_ids: [],
  };
}

export type PreviewOutcome =
  | { kind: 'ok'; preparationId: string; fingerprint: string }
  | { kind: 'failed'; reason: string };

export type WorkflowStarterOutcome =
  | { kind: 'started' }
  | { kind: 'cancelled' }
  | { kind: 'prepare-failed'; reason: string }
  | { kind: 'submit-failed'; reason: string };

export async function submitWorkflowStarter(
  agent: WorkflowStarterAgent,
  projectId: string,
  sessionId: string,
  preset: AgentWorkflowPreset,
  preview: (context: StarterContext) => Promise<PreviewOutcome>,
  canSubmit: () => boolean = () => true,
): Promise<WorkflowStarterOutcome> {
  const context = starterContext(preset);
  let prepared: PreviewOutcome;
  try {
    prepared = await preview(context);
  } catch {
    prepared = { kind: 'failed', reason: 'failed' };
  }
  if (!canSubmit()) return { kind: 'cancelled' };
  if (prepared.kind !== 'ok') return { kind: 'prepare-failed', reason: prepared.reason };
  agent.setWorkflow(preset.id);
  const outcome = await agent.submit(
    projectId,
    sessionId,
    null,
    {
      scene: context.scene,
      knowledgeMode: context.knowledge_mode,
      workScope: context.work_scope,
      sourceIds: [],
      excludedSourceIds: [],
      contextPreparationId: prepared.preparationId,
      contextFingerprint: prepared.fingerprint,
    },
    undefined,
    { submittedContent: preset.prompt },
  ).catch(() => 'outcome-unknown');
  if (outcome === 'accepted' || outcome === 'preparing') return { kind: 'started' };
  return { kind: 'submit-failed', reason: outcome };
}

type StarterRequest = { projectId: string; sessionId: string; preset: AgentWorkflowPreset };
type StarterProblem = StarterRequest & { message: string; retry: boolean };

function starterFailureMessage(outcome: Extract<WorkflowStarterOutcome, { reason: string }>) {
  if (outcome.reason === 'unauthorized') return '登录状态已失效，请重新登录。';
  if (outcome.kind === 'prepare-failed') {
    return outcome.reason === 'timeout'
      ? '暂时无法准备写作资料，请求超时。'
      : '暂时无法准备写作资料，本轮尚未发送。';
  }
  if (outcome.reason === 'outcome-unknown') return '发送结果未知，请先核对本轮状态，避免重复发送。';
  return '本轮未能开始，请检查对话中的提示。';
}

function StarterFeedback({ problem, retry, dismiss }: {
  problem: StarterProblem;
  retry: () => void;
  dismiss: () => void;
}) {
  const id = problem.sessionId;
  const busy = useAgentStore(state => Boolean(state.drafts[id] || state.pending[id]
    || state.submitting[id] || state.streams[id]?.projection.order.length));
  if (busy && problem.retry) return null;
  return (
    <div role="alert" className="mb-2 flex flex-wrap items-center gap-2 rounded-control bg-orange-tint px-3 py-2 text-ui text-ink">
      <span className="min-w-0 flex-1">{problem.message}</span>
      {problem.retry && <Button size="sm" onClick={retry}>重新准备</Button>}
      <Button size="sm" variant="quiet" onClick={dismiss}>关闭</Button>
    </div>
  );
}

function createLazyStoryGraphWorkspace() {
  return lazy(() => import('../features/graph/StoryGraphWorkspace').then(({ StoryGraphWorkspace }) => ({
    default: StoryGraphWorkspace,
  })));
}

const InitialStoryGraphWorkspace = createLazyStoryGraphWorkspace();

const InitialStoryPanel = lazy(() => import('../features/story/StoryPanel').then(m => ({ default: m.StoryPanel })));
const PlotModule = lazy(() => import('../features/plot/PlotModule').then(m => ({ default: m.PlotModule })));
const InitialBlueprintWorkspace = lazy(() => import('../features/blueprint/BlueprintWorkspace').then(m => ({ default: m.BlueprintWorkspace })));
const InitialDeliveryPanel = lazy(() => import('../features/delivery/DeliveryPanel').then(m => ({ default: m.DeliveryPanel })));

const InitialSimulationStageWorkspace = lazy(() =>
  import('../features/simulation/SimulationStageWorkspace').then(({ SimulationStageWorkspace }) => ({
    default: SimulationStageWorkspace,
  })),
);

const InitialGroupChatView = lazy(() =>
  import('../features/simulation/GroupChatView').then(({ GroupChatView }) => ({
    default: GroupChatView,
  })),
);

const InitialGroupChatCreateDialog = lazy(() =>
  import('../features/simulation/GroupChatDialogs').then(({ GroupChatCreateDialog }) => ({
    default: GroupChatCreateDialog,
  })),
);

const InitialAgentsWorkspace = lazy(() =>
  import('../features/agents/AgentsWorkspace').then(({ AgentsWorkspace }) => ({
    default: AgentsWorkspace,
  })),
);


/**
 * The centre pane. It lays out the transcript and the composer; it never scrolls or
 * focuses in response to arriving events, because a new Agent message must not steal
 * the author's caret or scroll position (main plan §3.2).
 */
export function AgentWorkspace({
  config,
  projectId,
  projectName,
  authorName = '',
  sessionId,
  activeTabId = sessionId,
  taskTitle,
  workspaceSection,
  groupChatRoom = null,
  groupChatEvents = [],
  groupChatReadState = 'ready',
  groupChatCreateRequest = false,
  onRefreshGroupChat,
  onGroupChatRoomChange,
  onGroupChatDeleted,
  onDismissGroupChatCreate,
  onGroupChatCreated,
  onOpenDocuments,
  onOpenWritingDocuments,
  documentsOpen = false,
  onCloseDocuments,
  onSelectTask,
  onOpenSettings,
  onOpenVersion,
  onOpenNarrativeTarget,
  onOpenAppLink,
  onWorkspaceSelect,
  onOpenBlueprint,
  onOpenBlueprintBook,
  onOpenGuideBlueprint,
  onNewTask,
  onChatWithAgent,
  tabs,
  onCloseTab,
  onShowHome,
  browsedChapterId = null,
  selectedStageGroupId = null,
  onOpenStageGroup: _onOpenStageGroup,
  onRequireProject,
}: {
  /** A room tab is rendered inside this same Agent conversation workspace. */
  groupChatRoom?: SimulationRoom | null;
  groupChatEvents?: SimulationStageEvent[];
  groupChatReadState?: 'loading' | 'ready' | 'failed';
  onRefreshGroupChat?: () => void;
  onGroupChatRoomChange?: (room: SimulationRoom) => void;
  onGroupChatDeleted?: (roomId: string) => void;
  onDismissGroupChatCreate?: () => void;
  onGroupChatCreated?: (roomId: string) => void;
  config: AppConfig;
  projectId: string;
  /** 首页问候里的作者名；空串时保持原文案。 */
  authorName?: string;
  projectName?: string;
  sessionId: string | null;
  /** Tab identity can be a room-prefixed id while sessionId stays null. */
  activeTabId?: string | null;
  taskTitle: string | null;
  workspaceSection: WorkspaceSection;
  onOpenDocuments: () => void;
  onOpenWritingDocuments?: () => void;
  /** Whether the real document dock currently owns the right workspace. */
  documentsOpen?: boolean;
  onCloseDocuments?: () => void;
  onSelectTask: (taskId: string) => void;
  onOpenSettings: () => void;
  /** 版本管理是整页工作面；故事资料面里的「历史」只留一个入口。 */
  onOpenVersion?: (tab?: 'proposals' | 'canon' | 'prose' | 'blueprint', proposalsView?: 'proposals' | 'workflows') => void;
  onOpenNarrativeTarget?: (target: 'threads' | 'book-blueprint') => void;
  onOpenAppLink?: (target: AppLinkTarget) => void;
  onWorkspaceSelect: (section: WorkspaceSection) => void;
  /** 从任务面板深链到某一章的蓝图（B13）。 */
  onOpenBlueprint?: (chapterId: string) => void;
  /** 交付预检说"还没有章节"时，把作者送到全书蓝图（那里才有新建章节）。 */
  onOpenBlueprintBook?: () => void;
  onOpenGuideBlueprint?: (target: GuideBlueprintTarget) => void;
  /** 保留宿主创建入口的兼容参数；空态现在可直接在未绑定输入框里开始。 */
  onNewTask?: () => void;
  /** 从「智能体」详情页点击「与智能体聊天」，直接以该智能体新建对话并跳回对话面。 */
  onChatWithAgent?: (agent: { agentId: string; name: string; roleKind?: 'director' | 'character' | 'analyst' | 'critic' } | null) => void;
  /** 多对话标签栏；缺省时退化为当前单会话标签。 */
  tabs?: readonly WorkspaceTab[];
  onCloseTab?: (tabId: string) => void;
  onShowHome?: () => void;
  /** 蓝图面此刻浏览的那一章（B10）：与任务绑定的章不同时，Composer 会先让作者选。 */
  browsedChapterId?: string | null;
  /** 从对话侧栏进入的指定房间 id。 */
  selectedStageGroupId?: string | null;
  /** 后台（包括已解散）的指定房间 id，仅由外部路由保留兼容。 */
  onOpenStageGroup?: (groupId: string) => void;
  /** 从现有对话侧栏「+ 新建群聊」打开建群弹窗，不启动模型。 */
  groupChatCreateRequest?: boolean;
  onRequireProject?: () => boolean;
}) {
  const loadArtifacts = useArtifactsStore((state) => state.load);
  const [goalOpen, setGoalOpen] = useState(false);
  const [teamCollabOpen, setTeamCollabOpen] = useState(false);
  const [teamCollabState, setTeamCollabState] = useState<TeamCollaborationHeaderState | null>(null);
  const [memoryOpen, setMemoryOpen] = useState(false);
  const [memoryMounted, setMemoryMounted] = useState(false);
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false);
  const prevDocumentsOpenRef = useRef(documentsOpen);
  const closeInspectors = useCallback(() => {
    setMemoryOpen(false);
    setDiagnosticsOpen(false);
  }, []);
  const openInspectorFromMore = (which: 'memory' | 'diagnostics') => {
    // The document dock and an inspector cannot own the right column at once.
    // More-menu entries still replace an open dock by the normal dock action.
    if (documentsOpen) onCloseDocuments?.();
    if (which === 'memory') {
      const next = !memoryOpen;
      closeInspectors();
      setMemoryMounted(true);
      setMemoryOpen(next);
    } else {
      const next = !diagnosticsOpen;
      closeInspectors();
      setDiagnosticsOpen(next);
    }
  };
  const openDocumentPanel = () => {
    closeInspectors();
    onOpenDocuments();
  };
  const toggleDocumentPanel = () => {
    if (documentsOpen) {
      closeInspectors();
      onCloseDocuments?.();
    } else {
      openDocumentPanel();
    }
  };
  useEffect(() => {
    if (documentsOpen && !prevDocumentsOpenRef.current) {
      // Keep inspectors mutually exclusive with the document dock.
      closeInspectors();
    }
    prevDocumentsOpenRef.current = documentsOpen;
  }, [documentsOpen, closeInspectors]);
  const [moreOpen, setMoreOpen] = useState(false);
  /** 正在"点一下就跑"的起步卡片；同一时刻只允许一张，避免连点建出两条对话。 */
  const [startingWorkflow, setStartingWorkflow] = useState<string | null>(null);
  const [creationFailure, setCreationFailure] = useState<string | null>(null);
  const [starterProblem, setStarterProblem] = useState<StarterProblem | null>(null);
  /**
   * 待提交的起步卡片：**必须等 `sessionId` 真的切到这条会话之后再提交**。
   * 在还停在家页（sessionId 为 null）时就 submit，会对未绑定的输入区发一轮更新，
   * 实测会撞上 React 的 "Maximum update depth exceeded"。
   */
  const [starterPending, setStarterPending] = useState<StarterRequest | null>(null);

  const deferStoryNavigation = useCallback((
    expectedSection: WorkspaceSection,
    prepare: (store: DeferredStoryNavigationStore) => void,
  ) => {
    const generation = storyNavigationContext.current.generation + 1;
    storyNavigationContext.current = { ...storyNavigationContext.current, generation };
    const isCurrent = () => {
      const current = storyNavigationContext.current;
      return current.generation === generation
        && current.projectId === projectId
        && current.workspaceSection === expectedSection
        && current.sessionId === sessionId;
    };
    void import('../state/story').then(
      ({ useStoryStore }) => {
        if (!isCurrent()) return;
        prepare(useStoryStore.getState());
        onWorkspaceSelect('story');
      },
      () => {
        if (isCurrent()) onWorkspaceSelect('story');
      },
    );
  }, [onWorkspaceSelect, projectId, sessionId]);
  const runWorkflowStarter = useCallback(async (preset: AgentWorkflowPreset) => {
    if (onRequireProject?.() === false) return;
    // 「资料全量盘点」收口在版本管理 → 提案与盘点。
    if (preset.id === 'canon_completion') {
      onOpenVersion?.('proposals', 'workflows');
      return;
    }
    if (startingWorkflow !== null) return;
    setStartingWorkflow(preset.id);
    setCreationFailure(null);
    setStarterProblem(null);
    const generation = storyNavigationContext.current.generation;
    const created = await useAgentStore.getState().createAndOpen(projectId, preset.title).catch(() => null);
    setStartingWorkflow(null);
    if (storyNavigationContext.current.generation !== generation) return;
    if (!created) {
      setCreationFailure(projectId);
      return;
    }
    setStarterPending({ projectId, sessionId: created, preset });
    onSelectTask(created);
  }, [onOpenVersion, onRequireProject, onSelectTask, projectId, startingWorkflow]);

  /**
   * 起步卡片的第一轮：等会话真的成为当前会话再发。
   *
   * `submit` 读的是当前工作流与会话；在家页（sessionId 为 null）调用它，会让未绑定的
   * 输入区在"有会话"和"没会话"两种状态之间来回触发更新（实测 React #185）。
   */
  useEffect(() => {
    if (!starterPending || sessionId !== starterPending.sessionId || projectId !== starterPending.projectId) return;
    const { sessionId: target, preset } = starterPending;
    const generation = storyNavigationContext.current.generation;
    const stillHere = () => storyNavigationContext.current.generation === generation
      && useAgentStore.getState().projectId === projectId
      && useAgentStore.getState().activeSessionId === target;
    setStarterPending(null);
    void submitWorkflowStarter(
      useAgentStore.getState(),
      projectId,
      target,
      preset,
      async (context) => {
        const preview = await previewAgentContext(projectId, target, { ...context });
        if (preview.kind === 'ok') {
          return {
            kind: 'ok',
            preparationId: preview.preview.preparation_id,
            fingerprint: preview.preview.fingerprint,
          };
        }
        return { kind: 'failed', reason: preview.kind };
      },
      () => {
        const state = useAgentStore.getState();
        return stillHere() && !state.drafts[target] && !state.pending[target] && !state.submitting[target]
          && !state.streams[target]?.projection.order.length;
      },
    ).then((outcome) => {
      if (!stillHere() || outcome.kind === 'started' || outcome.kind === 'cancelled') return;
      setStarterProblem({
        ...starterPending,
        message: starterFailureMessage(outcome),
        retry: outcome.kind === 'prepare-failed' && outcome.reason !== 'unauthorized',
      });
    });
  }, [projectId, sessionId, starterPending]);

  const teamCollabPanelId = useId();
  const teamCollabTriggerRef = useRef<HTMLButtonElement>(null);
  const teamCollabContainerRef = useRef<HTMLDivElement>(null);
  const closeTeamCollab = useCallback((returnFocus = false) => {
    setTeamCollabOpen(false);
    if (returnFocus) teamCollabTriggerRef.current?.focus();
  }, []);
  useEffect(() => {
    if (!sessionId || groupChatRoom) setTeamCollabOpen(false);
  }, [groupChatRoom, sessionId]);
  useEffect(() => {
    if (!teamCollabOpen) return;
    const outside = (e: PointerEvent) => {
      if (e.target instanceof Node && !teamCollabContainerRef.current?.contains(e.target)) setTeamCollabOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeTeamCollab(true); }
    };
    document.addEventListener('pointerdown', outside);
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('pointerdown', outside); document.removeEventListener('keydown', onKey); };
  }, [closeTeamCollab, teamCollabOpen]);

  const moreMenuId = useId();
  const moreMenuRef = useRef<HTMLDivElement>(null);
  const moreTriggerRef = useRef<HTMLButtonElement>(null);
  const moreContainerRef = useRef<HTMLDivElement>(null);
  const moreOpenAtEnd = useRef(false);
  const closeMore = () => {
    setMoreOpen(false);
    moreTriggerRef.current?.focus();
  };
  useEffect(() => {
    if (!moreOpen) return;
    const items = moreMenuRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]');
    (moreOpenAtEnd.current ? items?.[items.length - 1] : items?.[0])?.focus();
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !moreContainerRef.current?.contains(event.target)) setMoreOpen(false);
    };
    document.addEventListener('pointerdown', outside);
    return () => document.removeEventListener('pointerdown', outside);
  }, [moreOpen]);
  const storyNavigationContext = useRef({ generation: 0, projectId, workspaceSection, sessionId });
  if (
    storyNavigationContext.current.projectId !== projectId
    || storyNavigationContext.current.workspaceSection !== workspaceSection
    || storyNavigationContext.current.sessionId !== sessionId
  ) {
    storyNavigationContext.current = {
      generation: storyNavigationContext.current.generation + 1,
      projectId,
      workspaceSection,
      sessionId,
    };
  }
  useEffect(() => () => {
    storyNavigationContext.current.generation += 1;
  }, []);
  const composerMotionRef = useRef<HTMLDivElement>(null);
  const previousComposerPosition = useRef<{ left: number; top: number } | null>(null);
  const previousSessionId = useRef(sessionId);
  const composerMotionAnimation = useRef<Animation | null>(null);

  useLayoutEffect(() => {
    const composer = composerMotionRef.current;
    if (previousSessionId.current === null && sessionId !== null && composer) {
      const from = previousComposerPosition.current;
      const to = composer.getBoundingClientRect();
      const reduceMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
      if (from && !reduceMotion) {
        const x = from.left - to.left;
        const y = from.top - to.top;
        if ((Math.abs(x) > 1 || Math.abs(y) > 1) && typeof composer.animate === 'function') {
          const animation = composer.animate(
            [
              { transform: `translate3d(${x}px, ${y}px, 0)` },
              { transform: 'translate3d(0, 0, 0)' },
            ],
            { duration: 480, easing: 'cubic-bezier(0.22, 1, 0.36, 1)' },
          );
          composerMotionAnimation.current = animation;
          animation.onfinish = () => {
            if (composerMotionAnimation.current === animation) composerMotionAnimation.current = null;
          };
        }
      }
    }
    const composerElement = composerMotionRef.current;
    previousSessionId.current = sessionId;
    return () => {
      composerMotionAnimation.current?.cancel();
      composerMotionAnimation.current = null;
      if (previousSessionId.current === null && composerElement) {
        const rect = composerElement.getBoundingClientRect();
        previousComposerPosition.current = { left: rect.left, top: rect.top };
      }
    };
  }, [sessionId]);
  const openChapterDocument = useCallback((path: string) => {
    useDocumentsStore.getState().requestOpenPath(path);
    closeInspectors();
    // 打开一份具体文稿时进入文稿工作区；右侧顶部按钮的「开始」页只负责入口。
    if (onOpenWritingDocuments) onOpenWritingDocuments();
    else onOpenDocuments();
  }, [closeInspectors, onOpenDocuments, onOpenWritingDocuments]);
  useEffect(() => {
    if (!sessionId) return;
    void loadArtifacts(projectId, sessionId);
  }, [projectId, sessionId, loadArtifacts]);
  useEffect(() => {
    // 输入区那一格模型摘要要有真话可说：设置面在项目就绪时读一次，
    // 而不是等作者打开设置面板才读（那时输入区已经说了半天的「未配置模型」）。
    void useSettingsStore.getState().load(projectId);
  }, [projectId]);

  // Plugin pages are host-rendered declarative surfaces; they own no chat composer.
  if (isPluginSection(workspaceSection)) {
    return (
      <section aria-label="当前工作区" className="flex h-full min-w-0 flex-col overflow-hidden">
        <PluginPageHost section={workspaceSection} projectId={projectId} />
      </section>
    );
  }

  // 智能体管理页（Hermes 风格列表 + 详情自定义页）。
  if (workspaceSection === 'agents') {
    return (
      <section aria-label="当前工作区" className="flex h-full min-w-0 flex-col overflow-hidden">
        <LazyFeatureRegion area="智能体" onReturn={() => onWorkspaceSelect('task')}>
          <Suspense fallback={<LazyFeatureLoading area="智能体" onReturn={() => onWorkspaceSelect('task')} />}>
            <InitialAgentsWorkspace
              projectId={projectId}
              projectName={projectName ?? config.name}
              onChatWithAgent={(target) => {
                if (onChatWithAgent) onChatWithAgent(target);
                else onWorkspaceSelect('task');
              }}
              onOpenSettings={onOpenSettings}
            />
          </Suspense>
        </LazyFeatureRegion>
      </section>
    );
  }

  // 推演剧场是独立一等工作面（yanxu-harness 0.8.0a1 多 Agent 沙盒）。
  if (workspaceSection === 'stage') {
    return (
      <section aria-label="当前工作区" className="flex h-full min-w-0 flex-col overflow-hidden">
        <LazyFeatureRegion area="推演剧场" onReturn={() => onWorkspaceSelect('task')}>
          <Suspense fallback={<LazyFeatureLoading area="推演剧场" onReturn={() => onWorkspaceSelect('task')} />}>
            <InitialSimulationStageWorkspace
              onOpenAppLink={onOpenAppLink}
              projectId={projectId}
              initialGroupId={selectedStageGroupId}
              onSendToWriter={(prompt) => {
                useAgentStore.getState().prefillComposer(prompt);
                onWorkspaceSelect('task');
              }}
            />
          </Suspense>
        </LazyFeatureRegion>
      </section>
    );
  }

  // 图谱是整块工作面，不是“对话列里多一点内容”：它自己带页头、工具条和图布，
  // 并且不开输入区 —— 在图谱上写小说是没有意义的一件事。
  if (workspaceSection === 'graph') {
    return (
      <section aria-label="当前工作区" className="flex h-full min-w-0 flex-col overflow-hidden">
        <LazyFeatureRegion area="图谱" onReturn={() => onWorkspaceSelect('task')}>
          <Suspense fallback={<LazyFeatureLoading area="图谱" onReturn={() => onWorkspaceSelect('task')} />}>
            <InitialStoryGraphWorkspace
              projectId={projectId}
              projectName={projectName ?? config.name}
              onOpenMaterials={() => onWorkspaceSelect('story')}
              onOpenEntity={(entityId) => {
                // 打开动作的所有者仍是故事资料面：这里只挂上请求，然后把工作面切过去。
              deferStoryNavigation('graph', (store) => store.requestEntityOpen(entityId));
              }}
              onOpenChapter={(chapterId) => {
                // 章节节点直接跳正文：图谱上看到一章，不该再回文稿区自己找。
                void fetchStoryChapter(projectId, chapterId).then((result) => {
                  if (result.kind === 'ok') openChapterDocument(result.chapter.note_path);
                });
              }}
            />
          </Suspense>
        </LazyFeatureRegion>
      </section>
    );
  }

  return (
    <section
      aria-label="当前任务对话"
      className={cn(
        'flex h-full min-w-0 flex-col overflow-hidden bg-surface',
        workspaceSection === 'task' || groupChatRoom ? 'gap-0 p-0' : 'gap-0 bg-transparent p-0',
      )}
    >
      {/* 门禁用的"外壳就绪"标记：画面上看不到它，也不占页头那一行的高度。
          它跟着**工作区**走，不是跟着页头走 —— 工作面（故事资料/交付）没有页头，
          但量具照样得知道外壳已就绪。 */}
      <span data-testid="workspace-status" className="sr-only">
        项目 {projectId}
      </span>
      {/* 页头（Figma 101/102）：只有任务名（有任务时）与动作 —— 团队协作 / 文稿 / 更多。
          应用名、项目 id 都从这一行拿掉：它们属于轨道那一格的读数。
          Figma 204/205 的中栏里没有这一行（那两帧只有左栏＋中栏，中栏自带页头），
          所以工作面不画它：文稿入口在轨道那一格，交付/故事资料不需要它。 */}
      {(workspaceSection === 'task' || groupChatRoom) ? (
        <WorkspaceTabBar
          tabs={tabs ?? (sessionId ? [{ id: sessionId, title: taskTitle ?? '未命名任务' }] : [])}
          activeTabId={activeTabId}
          onSelectTab={onSelectTask}
          onCloseTab={onCloseTab ?? (() => onShowHome?.())}
          onShowHome={onShowHome}
          onNewTab={onNewTask}
          actions={
            <>
              {sessionId && !groupChatRoom ? (
                <div className="relative" ref={teamCollabContainerRef}>
                  <TeamCollaborationButton
                    sessionId={sessionId} open={teamCollabOpen} controlsId={teamCollabPanelId}
                    triggerRef={teamCollabTriggerRef} override={teamCollabState}
                    onToggle={() => { setMoreOpen(false); setTeamCollabOpen((open) => !open); }}
                  />
                  {teamCollabOpen ? (
                    <TeamCollaborationPanel
                      key={sessionId} id={teamCollabPanelId} projectId={projectId} sessionId={sessionId}
                      onClose={() => closeTeamCollab(true)}
                      onSnapshot={(snap) => setTeamCollabState((prev) => {
                        const next = {
                          sessionId: snap.session_id,
                          enabled: snap.enabled,
                          source: snap.source,
                          activeIds: snap.child_runs.filter(child => childRunIsActive(child.status)).map(child => child.child_run_id),
                        };
                        return prev?.sessionId === next.sessionId
                          && prev.enabled === next.enabled
                          && prev.source === next.source
                          && prev.activeIds.length === next.activeIds.length
                          && prev.activeIds.every((id, index) => id === next.activeIds[index])
                          ? prev
                          : next;
                      })}
                    />
                  ) : null}
                </div>
              ) : null}
              <Button
                variant="quiet"
                size="xs"
                className={cn(
                  'size-7 shrink-0 justify-center gap-0 rounded-control p-0 shadow-none transition-colors',
                  documentsOpen ? 'bg-hover text-ink hover:bg-hover-2' : 'bg-transparent text-ink-2 hover:bg-hover hover:text-ink',
                )}
                aria-label={documentsOpen ? '收起文稿' : '打开文稿'}
                title={documentsOpen ? '收起文稿，保留草稿' : '打开文稿'}
                aria-expanded={documentsOpen}
                aria-controls={documentsOpen ? 'document-panel' : undefined}
                onClick={toggleDocumentPanel}
              >
                <SidebarExpand className="size-4" aria-hidden />
              </Button>
              <div className="relative" ref={moreContainerRef}>
                <Button
                  variant="quiet"
                  size="xs"
                  aria-label="更多"
                  ref={moreTriggerRef}
                  aria-expanded={moreOpen}
                  aria-haspopup="menu"
                  aria-controls={moreOpen ? moreMenuId : undefined}
                  onClick={() => { setTeamCollabOpen(false); moreOpenAtEnd.current = false; setMoreOpen((open) => !open); }}
                  onKeyDown={(event) => {
                    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
                    event.preventDefault();
                    setTeamCollabOpen(false);
                    moreOpenAtEnd.current = event.key === 'ArrowUp';
                    setMoreOpen(true);
                  }}
                >
                  <MoreHoriz className="size-4" aria-hidden />
                </Button>
                {moreOpen ? (
                  <div
                    role="menu"
                    ref={moreMenuRef}
                    id={moreMenuId}
                    aria-label="更多"
                    onKeyDown={(event) => {
                      if (event.key === 'Escape') {
                        event.preventDefault();
                        event.stopPropagation();
                        closeMore();
                      } else if (event.key === 'Tab') {
                        closeMore();
                      } else if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
                        event.preventDefault();
                        const items = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')];
                        const current = items.indexOf(document.activeElement as HTMLButtonElement);
                        const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
                          : (current + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
                        items[next]?.focus();
                      }
                    }}
                    className="absolute top-8 right-0 z-30 w-56 rounded-control border border-line bg-surface p-1 shadow-overlay"
                  >
                    {sessionId ? (
                      <>
                        <button
                          type="button"
                          role="menuitem"
                          aria-label={diagnosticsOpen ? '收起技术诊断' : '技术诊断'}
                          aria-pressed={diagnosticsOpen}
                          onClick={() => { openInspectorFromMore('diagnostics'); closeMore(); }}
                          className="flex w-full flex-col rounded-control px-2 py-1 text-left text-ui text-ink-2 hover:bg-hover hover:text-ink"
                        >
                          <span>{diagnosticsOpen ? '收起技术诊断' : '技术诊断'}</span>
                          <span className="text-meta text-ink-3">查看当前会话运行状态与错误</span>
                        </button>
                        <div role="separator" className="my-1 border-t border-line-soft" />
                      </>
                    ) : null}
                    <button
                      type="button"
                      role="menuitem"
                      aria-label={memoryOpen ? '收起项目故事记忆' : '项目故事记忆'}
                      aria-pressed={memoryOpen}
                      onClick={() => { openInspectorFromMore('memory'); closeMore(); }}
                      className="flex w-full flex-col rounded-control px-2 py-1 text-left text-ui text-ink-2 hover:bg-hover hover:text-ink"
                    >
                      <span>{memoryOpen ? '收起项目故事记忆' : '项目故事记忆'}</span>
                      <span className="text-meta text-ink-3">全书通用偏好、约定与设定记忆</span>
                    </button>
                  </div>
                ) : null}
              </div>
            </>
          }
        />
      ) : null}

      {/* P0-3：后端源码在进程启动之后改过时，作者看到的是旧行为。
          这件事以前只有运维知道（`/health`），作者只能对着一个行为不对的界面猜。
          一条窄条，不挡操作，重启后自己消失。 */}
      {config.codeStale ? (
        <p
          role="status"
          data-testid="code-stale-notice"
          className="shrink-0 rounded-control bg-orange-tint px-3 py-1.5 text-meta text-orange"
        >
          有更新尚未生效。请先保存文稿，再重启写作服务。
        </p>
      ) : null}

      <div className="flex min-h-0 flex-1 flex-col gap-3 lg:flex-row">
      {/* 阅读列：正文与输入区共享同一条居中的宽度上限，且**所有界面状态都从这里长出去** ——
          之前没有会话时 Timeline 提前返回一个不生长的 <p>，输入区就跟着浮到页面上四分之一处
          （F01 实测：空态距底 594px，工作态 20px，跳 604px）。 */}
      <div
        className={cn(
          'mx-auto flex min-h-0 min-w-0 w-full flex-1 flex-col',
          // 故事资料/交付/蓝图不走阅读列：Figma 204 是铺满工作区的两栏，205 是一张宽卡；
          // 蓝图是项目级规划面，同样铺满。
          workspaceSection === 'story' || workspaceSection === 'delivery' || workspaceSection === 'blueprint' || workspaceSection === 'plot'
            ? 'max-w-none gap-0'
            : groupChatRoom
              ? 'max-w-none gap-0'
              : 'max-w-[var(--reading-max)] gap-2 px-4 pb-3',
        )}
      >
        {groupChatRoom ? (
          <Suspense fallback={<LazyFeatureLoading area="群聊" onReturn={() => onWorkspaceSelect('task')} />}>
            <InitialGroupChatView
              onOpenAppLink={onOpenAppLink}
              key={`${projectId}:${groupChatRoom.group_id}`}
              projectId={projectId}
              room={groupChatRoom}
              events={groupChatEvents}
              onOpenDocument={openChapterDocument}
              readState={groupChatReadState}
              onRefresh={onRefreshGroupChat}
              onRoomChange={onGroupChatRoomChange}
              onDeleted={onGroupChatDeleted}
              onOpenVersion={onOpenVersion}
            />
          </Suspense>
        ) : workspaceSection === 'story' ? (
          <LazyFeatureRegion area="故事资料" onReturn={() => onWorkspaceSelect('task')}>
            <Suspense fallback={<LazyFeatureLoading area="故事资料" onReturn={() => onWorkspaceSelect('task')} />}>
              <InitialStoryPanel
                projectId={projectId}
                onOpenVersion={onOpenVersion}
                onContinueWorkflow={(prompt) => {
                  useAgentStore.getState().prefillComposer(prompt);
                  onWorkspaceSelect('task');
                }}
              />
            </Suspense>
          </LazyFeatureRegion>
        ) : workspaceSection === 'plot' ? (
          <LazyFeatureRegion area="剧情图" onReturn={() => onWorkspaceSelect('task')}>
            <Suspense fallback={<LazyFeatureLoading area="剧情图" onReturn={() => onWorkspaceSelect('task')} />}>
              <PlotModule projectId={projectId} sessionId={sessionId} onOpenChat={() => onWorkspaceSelect('task')}
                onOpenDocuments={onOpenWritingDocuments ?? onOpenDocuments} />
            </Suspense>
          </LazyFeatureRegion>
        ) : workspaceSection === 'blueprint' ? (
          <LazyFeatureRegion area="蓝图" onReturn={() => onWorkspaceSelect('task')}>
            <Suspense fallback={<LazyFeatureLoading area="蓝图" onReturn={() => onWorkspaceSelect('task')} />}>
              <InitialBlueprintWorkspace
                projectId={projectId}
                sessionId={sessionId}
                onOpenDocument={openChapterDocument}
                onOpenStory={onWorkspaceSelect}
                onOpenVersion={onOpenVersion}
              />
            </Suspense>
          </LazyFeatureRegion>
        ) : workspaceSection === 'delivery' ? (
          <LazyFeatureRegion area="交付" onReturn={() => onWorkspaceSelect('task')}>
            <Suspense fallback={<LazyFeatureLoading area="交付" onReturn={() => onWorkspaceSelect('task')} />}>
              <InitialDeliveryPanel
                projectId={projectId}
                projectName={projectName}
                onOpenDocument={openChapterDocument}
                onOpenBlueprint={onOpenBlueprint}
                onOpenBlueprintBook={onOpenBlueprintBook}
                onOpenTask={() => onWorkspaceSelect('task')}
              />
            </Suspense>
          </LazyFeatureRegion>
        ) : (
          <div className={sessionId === null
            ? 'grid min-h-0 min-w-0 flex-1 grid-cols-1 grid-rows-[minmax(0,1fr)_auto_auto_auto_auto_minmax(0,1fr)] gap-4 overflow-y-auto px-2 py-3 sm:gap-5 sm:px-4'
            : 'flex min-h-0 flex-1 flex-col'}>
            {sessionId === null ? (
              <header className="row-start-2 mx-auto w-full min-w-0 max-w-[var(--reading-max)] self-end text-center">
                {/* 两张 logo 都 `loading="lazy"`：CSS 的 `dark:hidden` 不阻止下载，
                    不加这一条两张都会下（2026-11-22 审计 P1-2）。实测 Chromium 对
                    `display:none` 的 lazy 图不发请求，切主题时才拉。 */}
                <img
                  src="/static/logo.svg"
                  alt=""
                  aria-hidden="true"
                  width="480"
                  height="558"
                  loading="lazy"
                  decoding="async"
                  className="yanxu-home-logo mx-auto mb-3 h-auto w-[clamp(84px,11vh,120px)] dark:hidden"
                />
                <img
                  src="/static/logo-dark.svg"
                  alt=""
                  aria-hidden="true"
                  width="480"
                  height="558"
                  loading="lazy"
                  decoding="async"
                  className="yanxu-home-logo mx-auto mb-3 hidden h-auto w-[clamp(84px,11vh,120px)] dark:block"
                />
                <div className="yanxu-home-copy">
                  <h1 className="text-display font-semibold tracking-tight text-balance text-ink">
                    {authorName ? `${authorName}，` : ''}今天，想把故事推进到哪一步？
                  </h1>
                </div>
              </header>
            ) : (
              <>
                {/* HUP-09：计划卡属于当前会话；普通问答与离线手写不经过它。 */}
                {goalOpen ? (
                  <GoalPanel projectId={projectId} sessionId={sessionId} onClose={() => setGoalOpen(false)} />
                ) : null}
                <CapabilityGate feature="agent.plans">
                  <PlanPanel projectId={projectId} sessionId={sessionId} />
                </CapabilityGate>
                <Timeline
                  projectId={projectId}
                  sessionId={sessionId}
                  diagnosticsOpen={diagnosticsOpen}
                  onDiagnosticsOpenChange={setDiagnosticsOpen}
                  hideDiagnosticsTrigger
                  onOpenSettings={onOpenSettings}
                  onOpenVersion={onOpenVersion}
                  onOpenNarrativeTarget={onOpenNarrativeTarget}
                  onOpenDocument={openChapterDocument}
                  onOpenAppLink={onOpenAppLink}
                />
              </>
            )}
            <div
              ref={composerMotionRef}
              className={sessionId === null
                ? 'row-start-3 mx-auto w-full max-w-[var(--reading-max)]'
                : 'mx-auto w-full max-w-[var(--reading-max)] shrink-0'}
            >
              {starterProblem && starterProblem.projectId === projectId && starterProblem.sessionId === sessionId && (
                <StarterFeedback
                  problem={starterProblem}
                  retry={() => { setStarterProblem(null); setStarterPending(starterProblem); }}
                  dismiss={() => setStarterProblem(null)}
                />
              )}
              <Composer
                projectId={projectId}
                sessionId={sessionId}
                sessionHints={sessionId && <>
                  <GoalBar projectId={projectId} sessionId={sessionId} onOpenDetails={() => setGoalOpen(true)} />
                  <PlotReviewCard projectId={projectId} sessionId={sessionId} onOpen={onOpenAppLink} />
                </>}
                onOpenSettings={onOpenSettings}
                onOpenDocument={openChapterDocument}
                onOpenBlueprint={onOpenBlueprint}
                onOpenGuideBlueprint={onOpenGuideBlueprint}
                onOpenGuideMaterials={() => onWorkspaceSelect('story')}
                onSessionCreated={onSelectTask}
                onOpenGoal={() => setGoalOpen(true)}
                browsedChapterId={browsedChapterId}
                onSelectTask={onSelectTask}
                onBeforeSubmit={onRequireProject}
              />
            </div>
            {sessionId === null ? (
              <section aria-label="创作起步提示" className="row-start-4 mx-auto w-full max-w-[var(--reading-max)] space-y-3 self-start">
                <h2 className="sr-only">可以从这里开始</h2>
                {creationFailure === projectId ? (
                  <p role="alert" className="text-center text-ui text-orange">没能新建对话，稍后再试。</p>
                ) : null}
                <div className="flex flex-wrap items-center justify-center gap-2">
                  <IdeaStarter key={projectId} projectId={projectId} disabled={startingWorkflow !== null} />
                  {AGENT_WORKFLOW_PRESETS.map((starter) => (
                    <button
                      key={starter.id}
                      type="button"
                      aria-label={`开始写作任务：${starter.id === 'canon_completion' ? '核对全书资料' : starter.title}`}
                      aria-busy={startingWorkflow === starter.id || undefined}
                      disabled={startingWorkflow !== null}
                      onClick={() => { void runWorkflowStarter(starter); }}
                      className="inline-flex h-8 items-center gap-2 rounded-full border border-line bg-inset px-3 text-meta font-medium text-ink-2 transition-colors hover:border-line-strong hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50"
                    >
                      <span className={`inline-flex size-4 items-center justify-center rounded-full ${STARTER_ICON_TONE[starter.id]}`}>
                        <WorkflowStarterIcon workflow={starter.id} />
                      </span>
                      <span>
                        {startingWorkflow === starter.id
                          ? '正在开始…'
                          : starter.id === 'canon_completion' ? '核对全书资料' : starter.title}
                      </span>
                    </button>
                  ))}
                  <button
                    type="button"
                    onClick={() => onWorkspaceSelect('stage')}
                    className="inline-flex h-8 items-center gap-2 rounded-full border border-line bg-inset px-3 text-meta font-medium text-ink-2 transition-colors hover:border-line-strong hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    <Group className="size-3.5 shrink-0 text-accent-ink" aria-hidden />
                    <span>发起多角色推演</span>
                  </button>
                </div>
                <ResumeWriting key={projectId} projectId={projectId} onOpenDocument={(path) => openChapterDocument(path)} onOpenBlueprint={() => onWorkspaceSelect('blueprint')} onSelectTask={onSelectTask} />
              </section>
            ) : null}
            {sessionId === null ? <ChapterActivityHeatmap projectId={projectId} /> : null}
          </div>
        )}
      </div>
      {groupChatCreateRequest && onDismissGroupChatCreate ? (
        <Suspense fallback={null}>
          <InitialGroupChatCreateDialog
            projectId={projectId}
            onClose={onDismissGroupChatCreate}
            onCreated={(roomId) => {
              if (onGroupChatCreated) onGroupChatCreated(roomId);
              else onDismissGroupChatCreate();
            }}
          />
        </Suspense>
      ) : null}
      <AgentInspectorRail
        projectId={projectId}
        visible={workspaceSection === 'task' && !groupChatRoom}
        memoryMounted={memoryMounted}
        memoryOpen={memoryOpen}
        onCloseMemory={() => setMemoryOpen(false)}
      />
      </div>
    </section>
  );
}
