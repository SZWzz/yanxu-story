import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import AgentChrome from "./agent/AgentChrome";
import AgentWorkspace from "./agent/AgentWorkspace";
import WorkspaceNav from "./app/WorkspaceNav";
import SettingsChrome from "./app/SettingsChrome";
import EditorSurface from "./app/EditorSurface";
import TaskDock from "./app/TaskDock";
import StoryWorkspaceChrome from "./app/StoryWorkspaceChrome";
import {
  activateLegacyAgentDom,
  bridgeAgentChromeAction,
  dispatchAgentChromeAction,
  observeAgentState,
  observeLegacyAgentDom,
  readAgentSnapshot,
} from "./agent/agent-bridge";
import { observeWorkspace, readWorkspaceSnapshot } from "./app/workspace-bridge";
import type { AgentChromeAction, AgentSnapshot } from "./agent/agent-types";

let workspaceObserverCleanup = () => {};
let workspaceObserverStarted = false;

function ensureWorkspaceObserver() {
  if (workspaceObserverStarted) return;
  workspaceObserverStarted = true;
  workspaceObserverCleanup = observeWorkspace((snapshot) => {
    window.dispatchEvent(new CustomEvent("storyide:workspace-state", { detail: snapshot }));
  });
}

function mountAgentChrome() {
  const mount = document.getElementById("agent-react-header");
  const bodyMount = document.getElementById("agent-react-body");
  const panel = document.getElementById("agent-panel");
  if (!(mount instanceof HTMLElement) || !(bodyMount instanceof HTMLElement) || !(panel instanceof HTMLElement)) return;
  if (mount.dataset.mounted === "true") return;

  try {
    const initialSnapshot = readAgentSnapshot(panel);
    const headerRoot = createRoot(mount);
    const bodyRoot = createRoot(bodyMount);
    let cleanupStateObserver = () => {};
    let cleanupLegacyDom = () => {};
    let headerMounted = false;
    let bodyMounted = false;
    let ready = false;
    const markReady = () => {
      if (ready || !headerMounted || !bodyMounted) return;
      ready = true;
      activateLegacyAgentDom(panel);
      cleanupLegacyDom = observeLegacyAgentDom(panel);
      mount.dataset.mounted = "true";
      panel.dataset.agentReactReady = "true";
    };
    const onHeaderMounted = () => {
      headerMounted = true;
      markReady();
    };
    const onBodyMounted = () => {
      bodyMounted = true;
      markReady();
    };
    const onAction = (action: AgentChromeAction) => {
      dispatchAgentChromeAction(action);
      bridgeAgentChromeAction(action);
    };
    headerRoot.render(
      <StrictMode>
        <AgentChrome initialSnapshot={initialSnapshot} onAction={onAction} onMounted={onHeaderMounted} />
      </StrictMode>,
    );
    bodyRoot.render(
      <StrictMode>
        <AgentWorkspace initialSnapshot={initialSnapshot} onMounted={onBodyMounted} />
      </StrictMode>,
    );
    cleanupStateObserver = observeAgentState(panel, (snapshot: AgentSnapshot) => {
      window.dispatchEvent(new CustomEvent("storyide:agent:chrome-snapshot", { detail: snapshot }));
      window.dispatchEvent(new CustomEvent("storyide:agent:state", { detail: snapshot }));
    });
    mount.dataset.reactError = "false";
    window.addEventListener("beforeunload", () => {
      cleanupStateObserver();
      cleanupLegacyDom();
      headerRoot.unmount();
      bodyRoot.unmount();
    }, { once: true });
  } catch (error) {
    mount.dataset.reactError = "true";
    panel.dataset.agentReactReady = "false";
    console.warn("StoryIDE React Agent chrome failed to mount; keeping Alpine fallback.", error);
  }
}

function mountWorkspaceNav() {
  const mount = document.getElementById("react-workspace-nav-root");
  const appMain = document.getElementById("app-main");
  if (!(mount instanceof HTMLElement) || !(appMain instanceof HTMLElement)) return;
  if (mount.dataset.mounted === "true") return;

  try {
    const initialSnapshot = readWorkspaceSnapshot();
    const root = createRoot(mount);
    root.render(
      <StrictMode>
        <WorkspaceNav initialSnapshot={initialSnapshot} />
      </StrictMode>,
    );
    ensureWorkspaceObserver();
    // React owns the visible navigation after it has committed. Removing the
    // Alpine nav avoids duplicate data-nav-icon controls and keeps keyboard /
    // screen-reader traversal deterministic. If React fails before this point
    // the legacy nav remains untouched as the fallback.
    appMain.querySelectorAll<HTMLElement>("nav.icon-rail:not([data-react-workspace-nav])").forEach((node) => node.remove());
    mount.dataset.mounted = "true";
    mount.dataset.reactError = "false";
    appMain.dataset.reactWorkspaceReady = "true";
    window.addEventListener("beforeunload", () => {
      workspaceObserverCleanup();
      root.unmount();
    }, { once: true });
  } catch (error) {
    mount.dataset.reactError = "true";
    appMain.dataset.reactWorkspaceReady = "false";
    console.warn("StoryIDE React workspace navigation failed to mount; keeping Alpine fallback.", error);
  }
}

function mountSettingsChrome() {
  const mount = document.getElementById("react-settings-root");
  if (!(mount instanceof HTMLElement) || mount.dataset.mounted === "true") return;
  try {
    const root = createRoot(mount);
    root.render(
      <StrictMode>
        <SettingsChrome initialSnapshot={readWorkspaceSnapshot()} />
      </StrictMode>,
    );
    mount.dataset.mounted = "true";
    mount.dataset.reactError = "false";
    window.addEventListener("beforeunload", () => root.unmount(), { once: true });
  } catch (error) {
    mount.dataset.reactError = "true";
    console.warn("StoryIDE React settings chrome failed to mount; keeping Alpine fallback.", error);
  }
}

function mountEditorSurface() {
  const mount = document.getElementById("react-editor-surface-root");
  if (!(mount instanceof HTMLElement) || mount.dataset.mounted === "true") return;
  try {
    const root = createRoot(mount);
    root.render(
      <StrictMode>
        <EditorSurface initialSnapshot={readWorkspaceSnapshot()} />
      </StrictMode>,
    );
    mount.dataset.mounted = "true";
    mount.dataset.reactError = "false";
    window.addEventListener("beforeunload", () => root.unmount(), { once: true });
  } catch (error) {
    mount.dataset.reactError = "true";
    console.warn("StoryIDE React editor surface failed to mount; keeping Alpine fallback.", error);
  }
}

function mountTaskDock() {
  const mount = document.getElementById("react-task-dock-root");
  if (!(mount instanceof HTMLElement) || mount.dataset.mounted === "true") return;
  try {
    const root = createRoot(mount);
    root.render(
      <StrictMode>
        <TaskDock initialSnapshot={readWorkspaceSnapshot()} />
      </StrictMode>,
    );
    ensureWorkspaceObserver();
    mount.dataset.mounted = "true";
    mount.dataset.reactError = "false";
    window.addEventListener("beforeunload", () => {
      workspaceObserverCleanup();
      root.unmount();
    }, { once: true });
  } catch (error) {
    mount.dataset.reactError = "true";
    console.warn("StoryIDE React task dock failed to mount; keeping Alpine fallback.", error);
  }
}

function mountStoryWorkspaceChrome() {
  const mount = document.getElementById("react-story-workspace-header-root");
  if (!(mount instanceof HTMLElement) || mount.dataset.mounted === "true") return;
  try {
    const root = createRoot(mount);
    root.render(
      <StrictMode>
        <StoryWorkspaceChrome initialSnapshot={readWorkspaceSnapshot()} />
      </StrictMode>,
    );
    ensureWorkspaceObserver();
    mount.dataset.mounted = "true";
    mount.dataset.reactError = "false";
    window.addEventListener("beforeunload", () => {
      workspaceObserverCleanup();
      root.unmount();
    }, { once: true });
  } catch (error) {
    mount.dataset.reactError = "true";
    console.warn("StoryIDE React story workspace chrome failed to mount; keeping Alpine fallback.", error);
  }
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => {
    mountAgentChrome();
    mountWorkspaceNav();
    mountSettingsChrome();
    mountEditorSurface();
    mountTaskDock();
    mountStoryWorkspaceChrome();
  }, { once: true });
} else {
  mountAgentChrome();
  mountWorkspaceNav();
  mountSettingsChrome();
  mountEditorSurface();
  mountTaskDock();
  mountStoryWorkspaceChrome();
}
