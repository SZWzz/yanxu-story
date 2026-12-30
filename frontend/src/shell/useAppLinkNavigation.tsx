import { useCallback, useEffect, useRef, useState } from 'react';
import type { Dispatch, MutableRefObject, SetStateAction } from 'react';

import { Button } from '../components/ui/Button';
import type { AppLinkTarget } from '../domain/appLinks';
import type { WorkspaceSection } from '../domain/workspace';
import { useBlueprintStore } from '../features/blueprint/state';
import { useAgentStore } from '../state/agent';
import { useDeliveryStore } from '../state/delivery';
import { useDocumentsStore } from '../state/documents';
import { useLayoutStore } from '../state/layout';
import type { DockSection, DockView } from './DockedSectionPanel';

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
  tasks: readonly { id: string }[];
  workspaceSection: WorkspaceSection;
  openInDock: (section: DockSection) => void;
  setCenterSurface: Dispatch<SetStateAction<CenterSurface>>;
  setWorkspaceSection: Dispatch<SetStateAction<WorkspaceSection>>;
  requireProject: () => boolean;
  withMaterialGuard: (reason: 'switch-workspace', action: () => void) => void;
  selectTask: (taskId: string) => void;
  setVersionTab: Dispatch<SetStateAction<VersionTab>>;
  setVersionProposalsView: Dispatch<SetStateAction<ProposalsView>>;
  setVersionTargetProposalId: Dispatch<SetStateAction<string | null>>;
  setVersionNavToken: Dispatch<SetStateAction<number>>;
}) {
  const [appLinkNotice, setAppLinkNotice] = useState<string | null>(null);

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
        openDockedTarget('blueprint');
      });
      return;
    }
    if (target.kind === 'blueprint-chapter') {
      withMaterialGuard('switch-workspace', () => {
        const scope = `chapter:${target.chapterId}`;
        const store = useBlueprintStore.getState();
        store.requestNavigation(projectId, scope, target.tab);
        void store.loadCurrent(projectId, scope);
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
        || useAgentStore.getState().sessions.some((session) => session.id === target.sessionId);
      if (!exists) {
        setAppLinkNotice('未找到对应对话，可能已被删除或不在当前项目中。');
        return;
      }
      selectTask(target.sessionId);
    }
  }, [
    openDockedTarget,
    projectId,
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
