import { useEffect, useState } from "react";
import type { WorkspaceSnapshot } from "./workspace-types";
import { invokeWorkspace } from "./workspace-bridge";
import { STORYIDE_EVENTS } from "../state/events";

type StoryWorkspaceChromeProps = {
  initialSnapshot: WorkspaceSnapshot;
};

export default function StoryWorkspaceChrome({ initialSnapshot }: StoryWorkspaceChromeProps) {
  const [snapshot, setSnapshot] = useState(initialSnapshot);

  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<WorkspaceSnapshot>).detail;
      if (detail) setSnapshot(detail);
    };
    window.addEventListener(STORYIDE_EVENTS.workspaceState, listener);
    return () => window.removeEventListener(STORYIDE_EVENTS.workspaceState, listener);
  }, []);

  useEffect(() => {
    const removeLegacyHeader = () => {
      document.querySelectorAll<HTMLElement>('#story-workspace-header:not([data-react-story-workspace="true"])').forEach((node) => node.remove());
    };
    removeLegacyHeader();
    // The story shell is Alpine x-show/x-if driven and can be reinserted on
    // reload or after a view switch. Keep the React header as the only visible
    // owner once the workspace is open.
    const observer = new MutationObserver(removeLegacyHeader);
    observer.observe(document.body, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, []);

  if (!snapshot.storyWorkspaceOpen) return null;
  const setup = snapshot.storyWorkspaceView === "project-setup";
  const delivery = snapshot.storyWorkspaceView === "delivery";
  const eyebrow = setup ? (snapshot.storyProjectClaimId ? "认领项目" : "新建项目") : delivery ? "交付" : "故事地图";
  const title = setup ? (snapshot.storyProjectClaimId ? "认领项目" : "创建故事项目") : delivery ? "交付" : snapshot.storyProjectName;

  return (
    <header id="story-workspace-header" className="story-workspace-header flex-shrink-0" data-react-story-workspace="true">
      <div className="min-w-0">
        <div className="story-workspace-header-eyebrow">{eyebrow}</div>
        <h1 className="story-workspace-title">{title}</h1>
      </div>
      <div className="story-workspace-header-actions">
        {snapshot.storyProjectReady && !setup && (
          <button id="story-workspace-delivery" type="button" className="btn btn-secondary story-workspace-action" style={{ color: "var(--text-secondary)", border: "1px solid var(--border-primary)" }} onClick={() => void invokeWorkspace("openStoryDelivery")}>交付</button>
        )}
        {snapshot.storyProjectReady && !setup && (
          <button id="story-workspace-tools" type="button" className="btn btn-outline story-workspace-action" style={{ color: "var(--accent-primary)", border: "1px solid var(--accent-primary)" }} onClick={() => void invokeWorkspace("openStoryTools", "jobs")}>打开工具</button>
        )}
        <button type="button" className="btn btn-secondary story-workspace-action" onClick={() => void invokeWorkspace("closeStoryWorkspace")}>返回文档</button>
      </div>
    </header>
  );
}
