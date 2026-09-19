import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import ReactApp from "./app/ReactApp";
import { observeWorkspace, readWorkspaceSnapshot } from "./app/workspace-bridge";
import { emitStoryIDEEvent, STORYIDE_EVENTS } from "./state/events";

let workspaceObserverCleanup = () => {};
let workspaceObserverStarted = false;

function ensureWorkspaceObserver() {
  if (workspaceObserverStarted) return;
  workspaceObserverStarted = true;
  workspaceObserverCleanup = observeWorkspace((snapshot) => {
    emitStoryIDEEvent(STORYIDE_EVENTS.workspaceState, snapshot);
  });
}

function mountReactApp() {
  const mount = document.getElementById("react-app-root");
  if (!(mount instanceof HTMLElement) || mount.dataset.mounted === "true") return;

  try {
    const root = createRoot(mount);
    root.render(
      <StrictMode>
        <ReactApp initialSnapshot={readWorkspaceSnapshot()} />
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
    console.warn("StoryIDE React application failed to mount; keeping legacy fallback.", error);
  }
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", mountReactApp, { once: true });
} else {
  mountReactApp();
}
