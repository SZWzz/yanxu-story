import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { Dispatch, MutableRefObject, SetStateAction } from 'react';

import { Button } from '../components/ui/Button';
import { isAppLinkId, type AppLinkTarget } from '../domain/appLinks';
import type { WorkspaceSection } from '../domain/workspace';
import { isReviewableDraft } from '../features/agent/draftTarget';
import { useBlueprintStore } from '../features/blueprint/state';
import { usePlotNavigation } from '../features/plotNavigation';
import { useAgentStore } from '../state/agent';
import { useArtifactsStore } from '../state/artifacts';
import { useDeliveryStore } from '../state/delivery';
import { useDocumentsStore } from '../state/documents';
import { useDraftReviewStore, type DraftTarget } from '../state/draftReview';
import { useLayoutStore } from '../state/layout';
import { isConversationPanel, type DockSection, type DockView } from './DockedSectionPanel';

type VersionTab = 'canon' | 'prose' | 'blueprint' | 'proposals';
type ProposalsView = 'proposals' | 'workflows';
type CenterSurface = 'task' | 'settings' | 'version';

export function useVersionNavigation({
  versionOpen,
  navigationEpoch,
  dockView,
  dockDocumentsOpen,
  dockStartPage,
  setDockPanels,
  setDockView,
  setDockStartOpen,
  setDockStartPage,
  setCenterSurface,
  onAuthorNavigate,
  closeDock,
  showTaskPane,
  toggleDockMaximized,
  collapseSidebarForFullscreen,
  restoreSidebarAfterFullscreen,
  activateWorkspace,
}: {
  versionOpen: boolean;
  navigationEpoch: MutableRefObject<number>;
  dockView: DockView;
  dockDocumentsOpen: boolean | null;
  dockStartPage: boolean;
  setDockPanels: Dispatch<SetStateAction<DockSection[]>>;
  setDockView: Dispatch<SetStateAction<DockView>>;
  setDockStartOpen: Dispatch<SetStateAction<boolean>>;
  setDockStartPage: Dispatch<SetStateAction<boolean>>;
  setCenterSurface: Dispatch<SetStateAction<CenterSurface>>;
  onAuthorNavigate?: () => void;
  closeDock: () => void;
  showTaskPane: () => void;
  toggleDockMaximized: () => void;
  collapseSidebarForFullscreen: () => void;
  restoreSidebarAfterFullscreen: () => void;
  activateWorkspace: (section: WorkspaceSection) => void;
}) {
  const [versionTab, setVersionTab] = useState<VersionTab>('canon');
  const [versionProposalsView, setVersionProposalsView] = useState<ProposalsView>('proposals');
  const [versionTargetProposalId, setVersionTargetProposalId] = useState<string | null>(null);
  const [versionNavToken, setVersionNavToken] = useState(0);
  const versionOpener = useRef<HTMLElement | null>(null);
  const restoreVersionFocusPending = useRef(false);

  const openVersion = useCallback((
    tab: VersionTab = 'canon',
    proposalsView: ProposalsView = 'proposals',
    proposalId: string | null = null,
  ) => {
    onAuthorNavigate?.();
    navigationEpoch.current += 1;
    versionOpener.current = document.activeElement instanceof HTMLElement
      ? document.activeElement
      : null;
    const layout = useLayoutStore.getState();
    if (layout.mode === 'maximized') toggleDockMaximized();
    // 版本管理是一整块工作面：文稿栏留在旁边只会把 340px 列表 + 详情压到不可用
    // （1280 实测详情列 68px）。草稿与撤销历史都在，重新点「文稿」即可回来。
    setDockPanels((current) => current.filter((item) => item !== 'version'));
    setDockView((current) => (current === 'version' ? 'documents' : current));
    if (
      dockView === 'version'
      && dockDocumentsOpen === false
      && !dockStartPage
      && !useDocumentsStore.getState().activeDocumentId
    ) {
      setDockStartOpen(true);
      setDockStartPage(true);
    }
    if (useLayoutStore.getState().dockOpen) closeDock();
    if (useLayoutStore.getState().mode === 'single-pane') showTaskPane();
    setVersionTab(tab);
    setVersionProposalsView(proposalsView);
    setVersionTargetProposalId(proposalId);
    setVersionNavToken((value) => value + 1);
    setCenterSurface('version');
    collapseSidebarForFullscreen();
  }, [
    closeDock,
    collapseSidebarForFullscreen,
    dockDocumentsOpen,
    dockStartPage,
    dockView,
    navigationEpoch,
    onAuthorNavigate,
    setCenterSurface,
    setDockPanels,
    setDockStartOpen,
    setDockStartPage,
    setDockView,
    showTaskPane,
    toggleDockMaximized,
  ]);

  const closeVersion = useCallback(() => {
    setCenterSurface((current) => (current === 'version' ? 'task' : current));
    restoreSidebarAfterFullscreen();
    restoreVersionFocusPending.current = true;
  }, [restoreSidebarAfterFullscreen, setCenterSurface]);

  useEffect(() => {
    if (versionOpen || !restoreVersionFocusPending.current) return;
    restoreVersionFocusPending.current = false;
    const opener = versionOpener.current;
    versionOpener.current = null;
    if (opener?.isConnected) opener.focus();
  }, [versionOpen]);

  const popOutDockPanel = useCallback((section: DockSection) => {
    if (isConversationPanel(section) || section === 'context') return;
    if (section === 'version') {
      openVersion(versionTab, versionProposalsView, versionTargetProposalId);
      return;
    }
    activateWorkspace(section);
  }, [activateWorkspace, openVersion, versionProposalsView, versionTab, versionTargetProposalId]);

  return {
    versionTab,
    versionProposalsView,
    versionTargetProposalId,
    versionNavToken,
    setVersionTab,
    setVersionProposalsView,
    setVersionTargetProposalId,
    setVersionNavToken,
    openVersion,
    closeVersion,
    popOutDockPanel,
  };
}

export function useAppLinkNavigation({
  projectId,
  sessionId,
  navigationEpoch: sharedEpoch,
  tasks,
  workspaceSection,
  openInDock,
  setCenterSurface,
  setWorkspaceSection,
  requireProject,
  withMaterialGuard,
  selectTask,
  setVersionTab,
  setVersionProposalsView,
  setVersionTargetProposalId,
  setVersionNavToken,
}: {
  projectId: string;
  sessionId: string | null;
  navigationEpoch?: MutableRefObject<number>;
  tasks: readonly { id: string }[];
  workspaceSection: WorkspaceSection;
  openInDock: (section: DockSection) => void;
  setCenterSurface: Dispatch<SetStateAction<CenterSurface>>;
  setWorkspaceSection: Dispatch<SetStateAction<WorkspaceSection>>;
  requireProject: () => boolean;
  withMaterialGuard: (reason: 'switch-workspace', action: () => void) => void;
  selectTask: (taskId: string, onSelected?: () => void) => void;
  setVersionTab: Dispatch<SetStateAction<VersionTab>>;
  setVersionProposalsView: Dispatch<SetStateAction<ProposalsView>>;
  setVersionTargetProposalId: Dispatch<SetStateAction<string | null>>;
  setVersionNavToken: Dispatch<SetStateAction<number>>;
}) {
  const localEpoch = useRef(0);
  const navigationEpoch = sharedEpoch ?? localEpoch;
  const scope = useRef(0);
  useLayoutEffect(() => () => { scope.current += 1; }, [projectId, sessionId]);
  const [appLinkNotice, setAppLinkNotice] = useState<string | null>(null);
  const [origin, setOrigin] = useState<(DraftTarget & { draftEpoch?: number }) | null>(null);
  useEffect(() => {
    if (!origin) return;
    if (origin.projectId !== projectId) { setOrigin(null); return; }
    const { draftEpoch, ...target } = origin;
    const priorDraft = useDraftReviewStore.getState().selected;
    const current = () => draftEpoch === undefined ||
      (draftEpoch === navigationEpoch.current && priorDraft === useDraftReviewStore.getState().selected);
    const missingDraft = () => {
      setOrigin(null);
      if (current()) setAppLinkNotice('未找到这份待审草稿，可能已处理或无法读取。请刷新后重试。');
    };
    const timeout = window.setTimeout(() => {
      if (draftEpoch !== undefined) return missingDraft();
      setOrigin(null);
      if (origin.sessionId === sessionId) setAppLinkNotice('原对话已打开，暂未找到该回合的成果卡。请从本章成果查看原件。');
    }, 6000);
    if (origin.sessionId !== sessionId) return () => window.clearTimeout(timeout);
    const locate = () => {
      const card = Array.from(document.querySelectorAll<HTMLElement>('[data-artifact]')).find(element =>
        element.dataset.artifact === origin.artifactId && element.closest<HTMLElement>('[data-turn]')?.dataset.turn === origin.turnId);
      if (!card) return;
      if (draftEpoch === undefined) card.focus({ preventScroll: true });
      card.scrollIntoView?.({ block: 'center' });
      setOrigin(null);
    };
    if (draftEpoch !== undefined) {
      // The start page lists up to 40 project artifacts; the conversation loads 20 at a time.
      // Read at most one more page. A DOM match alone must never authorize a review.
      let requestedMore = false;
      let finished = false;
      const checkDraft = () => {
        if (finished) return;
        if (!current()) { setOrigin(null); return; }
        const state = useArtifactsStore.getState();
        if (state.projectId !== projectId || state.sessionId !== sessionId || state.status === 'loading' || state.status === 'idle') return;
        if (state.status !== 'ready') return missingDraft();
        const row = state.rows.find(item => item.artifact_id === target.artifactId);
        if (!row && state.loadingMore) return;
        if (!row && !requestedMore && state.hasMore && state.nextCursor) {
          requestedMore = true;
          void state.loadMore();
          return;
        }
        finished = true;
        const review = state.reviews[target.artifactId];
        if (!row || row.project_id !== projectId || row.session_id !== sessionId || row.turn_id !== target.turnId ||
          !isReviewableDraft(row) || (review?.version === row.artifact_version && review?.appliedCandidate)) return missingDraft();
        locate();
        setOrigin(null);
        useDraftReviewStore.getState().openDraft(target);
      };
      const unsubscribe = useArtifactsStore.subscribe(checkDraft);
      checkDraft();
      return () => { unsubscribe(); window.clearTimeout(timeout); };
    }
    const observer = new MutationObserver(locate);
    observer.observe(document.body, { childList: true, subtree: true });
    locate();
    return () => { observer.disconnect(); window.clearTimeout(timeout); };
  }, [origin, projectId, sessionId, navigationEpoch]);

  const openDockedTarget = useCallback((section: DockSection) => {
    setCenterSurface('task');
    if (section !== 'version' && workspaceSection === section) {
      setWorkspaceSection('task');
    }
    openInDock(section);
  }, [openInDock, setCenterSurface, setWorkspaceSection, workspaceSection]);

  const openVersionDocked = useCallback((
    tab: VersionTab = 'proposals',
    proposalsView: ProposalsView = 'proposals',
    proposalId: string | null = null,
  ) => {
    setVersionTab(tab);
    setVersionProposalsView(proposalsView);
    setVersionTargetProposalId(proposalId);
    setVersionNavToken((value) => value + 1);
    openDockedTarget('version');
  }, [openDockedTarget, setVersionNavToken, setVersionProposalsView, setVersionTab, setVersionTargetProposalId]);

  const openBlueprintDockedScope = useCallback((scopeKey: string) => {
    const store = useBlueprintStore.getState();
    store.requestNavigation(projectId, scopeKey, 'plan');
    void store.loadCurrent(projectId, scopeKey);
    openDockedTarget('blueprint');
  }, [openDockedTarget, projectId]);

  const handleOpenAppLink = useCallback((target: AppLinkTarget) => {
    if (!requireProject()) return;
    setAppLinkNotice(null);
    setOrigin(null);
    if (target.kind === 'story-entity') {
      if (!isAppLinkId(target.entityId)) return;
      const generation = scope.current;
      withMaterialGuard('switch-workspace', () => {
        if (scope.current !== generation) return;
        const epoch = ++navigationEpoch.current;
        const current = () => scope.current === generation && navigationEpoch.current === epoch;
        void import('../state/story').then(({ useStoryStore }) => {
          if (!current()) return;
          const story = useStoryStore.getState();
          story.setFace('entities');
          story.requestEntityOpen(target.entityId);
          openDockedTarget('story');
        }, () => {
          if (current()) setAppLinkNotice('资料界面暂时无法加载，请重试。');
        });
      });
      return;
    }
    if (target.kind === 'version-proposals') {
      withMaterialGuard('switch-workspace', () => {
        setVersionTab('proposals');
        setVersionProposalsView('proposals');
        setVersionTargetProposalId(target.proposalId ?? null);
        setVersionNavToken((value) => value + 1);
        openDockedTarget('version');
      });
      return;
    }
    if (target.kind === 'blueprint-book') {
      withMaterialGuard('switch-workspace', () => {
        const store = useBlueprintStore.getState();
        store.requestNavigation(projectId, 'book', 'plan');
        void store.loadCurrent(projectId, 'book');
        if (target.reviewId) store.requestReview(projectId, 'book', target.reviewId);
        openDockedTarget('blueprint');
      });
      return;
    }
    if (target.kind === 'plot') {
      withMaterialGuard('switch-workspace', () => {
        usePlotNavigation.getState().focus({
          projectId, sessionId, chapterId: target.chapterId, graphId: target.graphId ?? '', nodeId: target.nodeId, ...(target.batch && { batch: true }),
        });
        openDockedTarget('plot');
      });
      return;
    }
    if (target.kind === 'blueprint-chapter') {
      withMaterialGuard('switch-workspace', () => {
        const scope = `chapter:${target.chapterId}`;
        const store = useBlueprintStore.getState();
        if (target.stage) store.requestNavigation(projectId, scope, target.tab, target.stage);
        else store.requestNavigation(projectId, scope, target.tab);
        void store.loadCurrent(projectId, scope);
        if (target.reviewId) store.requestReview(projectId, scope, target.reviewId);
        openDockedTarget('blueprint');
      });
      return;
    }
    if (target.kind === 'delivery') {
      withMaterialGuard('switch-workspace', () => {
        if (target.chapterId || target.issue) {
          useDeliveryStore.getState().setFocusTarget(projectId, {
            chapterId: target.chapterId,
            issue: target.issue,
          });
        }
        openDockedTarget('delivery');
      });
      return;
    }
    if (target.kind === 'conversation') {
      const exists = tasks.some((task) => task.id === target.sessionId)
        || useAgentStore.getState().sessions.some((session) => session.project_id === projectId && session.id === target.sessionId);
      if (!exists) {
        setAppLinkNotice('未找到对应对话，可能已被删除或不在当前项目中。');
        return;
      }
      if (target.openDraft) {
        const { sessionId, artifactId, turnId } = target;
        // These are opaque identifiers from the project summary, never URL parameters.
        if (!sessionId.trim() || !artifactId?.trim() || !turnId?.trim()) {
          setAppLinkNotice('草稿来源不完整，请从原会话查看。');
          return;
        }
        selectTask(sessionId, () => {
          setOrigin({ projectId, sessionId, artifactId, turnId, draftEpoch: navigationEpoch.current });
        });
        return;
      }
      if (target.artifactId && target.turnId) {
        setOrigin({ projectId, sessionId: target.sessionId, artifactId: target.artifactId, turnId: target.turnId });
      }
      selectTask(target.sessionId);
    }
  }, [
    navigationEpoch,
    openDockedTarget,
    projectId,
    sessionId,
    requireProject,
    selectTask,
    setVersionNavToken,
    setVersionProposalsView,
    setVersionTab,
    setVersionTargetProposalId,
    tasks,
    withMaterialGuard,
  ]);

  return {
    openVersionDocked,
    openBlueprintDockedScope,
    handleOpenAppLink,
    appLinkNotice,
    dismissAppLinkNotice: () => setAppLinkNotice(null),
  };
}

export function AppLinkNotice({ notice, onClose }: { notice: string | null; onClose: () => void }) {
  if (!notice) return null;
  return (
    <div
      role="status"
      data-testid="app-link-notice"
      className="fixed left-1/2 top-3 z-50 flex max-w-[min(32rem,calc(100vw-2rem))] -translate-x-1/2 items-center gap-3 rounded-card border border-line bg-surface px-3 py-2 text-ui text-ink shadow-overlay"
    >
      <span className="min-w-0 flex-1">{notice}</span>
      <Button size="xs" variant="quiet" onClick={onClose}>
        关闭
      </Button>
    </div>
  );
}
