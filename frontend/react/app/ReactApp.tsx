import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import AgentChrome from "../agent/AgentChrome";
import AgentWorkspace from "../agent/AgentWorkspace";
import {
  activateLegacyAgentDom,
  bridgeAgentChromeAction,
  dispatchAgentChromeAction,
  observeAgentState,
  observeLegacyAgentDom,
  readAgentSnapshot,
} from "../agent/agent-bridge";
import type { AgentChromeAction } from "../agent/agent-types";
import EditorSurface from "./EditorSurface";
import DocumentEditor from "./DocumentEditor";
import GlobalDialogs from "./GlobalDialogs";
import GlobalInteractions from "./GlobalInteractions";
import SettingsChrome from "./SettingsChrome";
import StoryProjectSetup from "./StoryProjectSetup";
import StorySidebarPanels from "./StorySidebarPanels";
import StoryWorkspaceChrome from "./StoryWorkspaceChrome";
import StoryWorkspaceContent from "./StoryWorkspaceContent";
import TaskDock from "./TaskDock";
import WorkspaceFilePanel from "./WorkspaceFilePanel";
import WorkspaceNav from "./WorkspaceNav";
import type { WorkspaceSnapshot } from "./workspace-types";
import { emitStoryIDEEvent, STORYIDE_EVENTS } from "../state/events";

type ReactAppProps = {
  initialSnapshot: WorkspaceSnapshot;
};

type AgentPart = "header" | "body";

function portal(children: ReactNode, id: string) {
  const target = document.getElementById(id);
  return target ? createPortal(children, target) : null;
}

function markMount(id: string) {
  const mount = document.getElementById(id);
  if (!(mount instanceof HTMLElement)) return;
  mount.dataset.mounted = "true";
  mount.dataset.reactError = "false";
}

export default function ReactApp({ initialSnapshot }: ReactAppProps) {
  const [snapshot, setSnapshot] = useState(initialSnapshot);
  const agentPanel = useMemo(() => document.getElementById("agent-panel"), []);
  const initialAgentSnapshot = useMemo(
    () => agentPanel instanceof HTMLElement ? readAgentSnapshot(agentPanel) : null,
    [agentPanel],
  );
  const [agentMounted, setAgentMounted] = useState<Record<AgentPart, boolean>>({ header: false, body: false });

  const onAgentPartMounted = useCallback((part: AgentPart) => {
    setAgentMounted((current) => current[part] ? current : { ...current, [part]: true });
  }, []);

  const onAgentAction = useCallback((action: AgentChromeAction) => {
    dispatchAgentChromeAction(action);
    bridgeAgentChromeAction(action);
  }, []);

  useEffect(() => {
    if (!(agentPanel instanceof HTMLElement)) return undefined;
    return observeAgentState(agentPanel, (snapshot) => {
      emitStoryIDEEvent(STORYIDE_EVENTS.agentChromeSnapshot, snapshot);
      emitStoryIDEEvent(STORYIDE_EVENTS.agentState, snapshot);
    });
  }, [agentPanel]);

  useEffect(() => {
    if (!(agentPanel instanceof HTMLElement) || !agentMounted.header || !agentMounted.body) return undefined;
    activateLegacyAgentDom(agentPanel);
    const cleanupLegacyDom = observeLegacyAgentDom(agentPanel);
    agentPanel.dataset.agentReactReady = "true";
    return () => {
      cleanupLegacyDom();
      agentPanel.dataset.agentReactReady = "false";
    };
  }, [agentMounted, agentPanel]);

  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<WorkspaceSnapshot>).detail;
      if (detail) setSnapshot(detail);
    };
    window.addEventListener(STORYIDE_EVENTS.workspaceState, listener);
    return () => window.removeEventListener(STORYIDE_EVENTS.workspaceState, listener);
  }, []);

  useEffect(() => {
    [
      "react-workspace-nav-root",
      "react-settings-root",
      "react-editor-surface-root",
      "react-task-dock-root",
      "react-story-workspace-header-root",
      "react-story-project-setup-root",
      "react-story-sidebar-root",
      "react-dialogs-root",
    ].forEach(markMount);
    const appMain = document.getElementById("app-main");
    appMain?.querySelectorAll<HTMLElement>("nav.icon-rail:not([data-react-workspace-nav])").forEach((node) => node.remove());
    (window as Window & { __storyideReactSettingsReady?: boolean }).__storyideReactSettingsReady = true;
  }, []);

  const onFilePanelMounted = useCallback(() => {
    markMount("react-file-panel-root");
    const appMain = document.getElementById("app-main");
    if (!(appMain instanceof HTMLElement)) return;
    appMain.dataset.reactFilePanelReady = "true";
    appMain.querySelectorAll<HTMLElement>("#sidebar-file-panel:not([data-react-file-panel='true'])").forEach((node) => {
      node.hidden = true;
      node.dataset.reactLegacyFallback = "true";
    });
  }, []);

  const onDocumentEditorMounted = useCallback(() => {
    markMount("react-document-editor-root");
    const appMain = document.getElementById("main-content-area");
    if (!(appMain instanceof HTMLElement)) return;
    appMain.dataset.reactDocumentReady = "true";
    appMain.querySelector<HTMLElement>("textarea.legacy-editor-textarea")?.setAttribute("data-react-legacy-fallback", "true");
  }, []);

  const onStoryContentMounted = useCallback(() => {
    markMount("react-story-content-root");
    document.getElementById("app-main")?.setAttribute("data-react-story-content-ready", "true");
  }, []);

  return (
    <>
      {initialAgentSnapshot && portal(
        <AgentChrome
          initialSnapshot={initialAgentSnapshot}
          onAction={onAgentAction}
          onMounted={() => onAgentPartMounted("header")}
        />,
        "agent-react-header",
      )}
      {initialAgentSnapshot && portal(
        <AgentWorkspace
          initialSnapshot={initialAgentSnapshot}
          onMounted={() => onAgentPartMounted("body")}
        />,
        "agent-react-body",
      )}
      {portal(<WorkspaceNav initialSnapshot={snapshot} />, "react-workspace-nav-root")}
      {portal(<WorkspaceFilePanel initialSnapshot={snapshot} onMounted={onFilePanelMounted} />, "react-file-panel-root")}
      {portal(<SettingsChrome initialSnapshot={snapshot} />, "react-settings-root")}
      {portal(<EditorSurface initialSnapshot={snapshot} />, "react-editor-surface-root")}
      {portal(<DocumentEditor initialSnapshot={snapshot} onMounted={onDocumentEditorMounted} />, "react-document-editor-root")}
      {portal(<TaskDock initialSnapshot={snapshot} />, "react-task-dock-root")}
      {portal(<StoryWorkspaceChrome initialSnapshot={snapshot} />, "react-story-workspace-header-root")}
      {portal(<StoryProjectSetup initialSnapshot={snapshot} />, "react-story-project-setup-root")}
      {portal(<StorySidebarPanels initialSnapshot={snapshot} />, "react-story-sidebar-root")}
      {portal(<StoryWorkspaceContent initialSnapshot={snapshot} onMounted={onStoryContentMounted} />, "react-story-content-root")}
      {portal(<GlobalDialogs initialSnapshot={snapshot} />, "react-dialogs-root")}
      {portal(<GlobalInteractions initialSnapshot={snapshot} />, "react-global-interactions-root")}
    </>
  );
}
