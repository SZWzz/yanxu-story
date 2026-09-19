import { useEffect, useState } from "react";
import type { WorkspaceSnapshot } from "./workspace-types";
import { invokeWorkspace } from "./workspace-bridge";
import { STORYIDE_EVENTS } from "../state/events";

type WorkspaceNavProps = {
  initialSnapshot: WorkspaceSnapshot;
};

function Icon({ children }: { children: React.ReactNode }) {
  return (
    <svg width="20" height="20" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      {children}
    </svg>
  );
}

type NavButtonProps = {
  id: string;
  title: string;
  active?: boolean;
  role?: string;
  badge?: number;
  onClick: () => void;
  children: React.ReactNode;
};

function NavButton({ id, title, active, role, badge, onClick, children }: NavButtonProps) {
  return (
    <button
      type="button"
      data-nav-icon={id}
      data-icon-role={role}
      className={`icon-rail-btn${active ? " active" : ""}`}
      onClick={onClick}
      title={title}
      aria-label={title}
      aria-current={active ? "page" : undefined}
    >
      {children}
      {badge ? <span className="absolute -top-1 -right-1 w-4 h-4 text-[9px] font-bold rounded-full flex items-center justify-center" style={{ backgroundColor: "var(--accent-primary)", color: "white" }}>{badge > 9 ? "9+" : badge}</span> : null}
    </button>
  );
}

export default function WorkspaceNav({ initialSnapshot }: WorkspaceNavProps) {
  const [snapshot, setSnapshot] = useState(initialSnapshot);

  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<WorkspaceSnapshot>).detail;
      if (detail) setSnapshot(detail);
    };
    window.addEventListener(STORYIDE_EVENTS.workspaceState, listener);
    return () => window.removeEventListener(STORYIDE_EVENTS.workspaceState, listener);
  }, []);

  const openPanel = (panel: string) => void invokeWorkspace("openSidebarPanel", panel);
  const openStoryPanel = (panel: string) => void invokeWorkspace("openStorySidebarPanel", panel);

  return (
    <nav className="icon-rail" data-surface="workspace-navigation" data-react-workspace-nav role="navigation" aria-label="工作区导航">
      <img src="/static/logo.svg" alt="StoryIDE" className="icon-rail-logo" onClick={() => void invokeWorkspace("goHome")} title="回到首页" />
      <div className="icon-rail-group" data-nav-group="files" data-surface="resource-navigation" role="group" aria-label="文件导航">
        <NavButton id="files" role="file-folder" title="文件" active={snapshot.activePanel === "files"} onClick={() => openPanel("files")}><Icon><path d="M3 7v10a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-6l-2-2H5a2 2 0 0 0-2 2z" /></Icon></NavButton>
        <NavButton id="search" role="search-lens" title="搜索" active={snapshot.activePanel === "search"} badge={snapshot.searchResultCount} onClick={() => openPanel("search")}><Icon><path d="m21 21-6-6m2-5a7 7 0 1 1-14 0 7 7 0 0 1 14 0Z" /></Icon></NavButton>
        <NavButton id="tags" role="taxonomy-tag" title="标签" active={snapshot.activePanel === "tags"} badge={snapshot.selectedTagCount} onClick={() => openPanel("tags")}><Icon><path d="M3 5a2 2 0 0 1 2-2h5l11 11-7 7L3 10V5Z" /><circle cx="7.5" cy="7.5" r="1" /></Icon></NavButton>
        <NavButton id="outline" role="ordered-outline" title="大纲" active={snapshot.activePanel === "outline"} badge={snapshot.outlineCount} onClick={() => openPanel("outline")}><Icon><circle cx="5" cy="6" r="1" fill="currentColor" stroke="none" /><circle cx="5" cy="12" r="1" fill="currentColor" stroke="none" /><circle cx="5" cy="18" r="1" fill="currentColor" stroke="none" /><path d="M9 6h10M9 12h7M9 18h10" /></Icon></NavButton>
        <NavButton id="shared" role="share-export" title="共享" active={snapshot.activePanel === "shared"} badge={snapshot.sharedCount} onClick={() => openPanel("shared")}><Icon><path d="M14 5h5v5M19 5l-8 8M18 13v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h4" /></Icon></NavButton>
      </div>
      <div className="icon-rail-divider" role="separator" aria-hidden="true" />
      <div className="icon-rail-group" data-nav-group="story" data-surface="story-navigation" role="group" aria-label="故事导航">
        <NavButton id="story-overview" role="project-dashboard" title="项目概览" active={snapshot.storyWorkspaceOpen} onClick={() => void invokeWorkspace("openStoryWorkspace")}><Icon><rect x="4" y="4" width="6" height="6" rx="1" /><rect x="14" y="4" width="6" height="6" rx="1" /><rect x="4" y="14" width="6" height="6" rx="1" /><rect x="14" y="14" width="6" height="6" rx="1" /></Icon></NavButton>
        <NavButton id="story-world" role="world-globe" title="世界设定" active={snapshot.activePanel === "story-world"} onClick={() => openStoryPanel("world")}><Icon><circle cx="12" cy="12" r="8.5" /><path d="M3.8 12h16.4M12 3.5c2 2.2 3 5 3 8.5s-1 6.3-3 8.5c-2.2-2.2-3-5-3-8.5s1-6.3 3-8.5Z" /></Icon></NavButton>
        <NavButton id="story-entities" role="character-pair" title="人物" active={snapshot.activePanel === "story-entities"} onClick={() => openStoryPanel("entities")}><Icon><circle cx="9" cy="8.5" r="2.6" /><circle cx="16.5" cy="9.5" r="2.1" /><path d="M3.8 19.5c.6-3.1 2.4-4.8 5.2-4.8s4.7 1.7 5.2 4.8M13.2 16c.9-.8 2-1.2 3.3-1.2 2.2 0 3.5 1.5 3.9 4.7" /></Icon></NavButton>
        <NavButton id="story-relations" role="relation-map" title="关系与事实" active={snapshot.activePanel === "story-relations"} onClick={() => openStoryPanel("relations")}><Icon><circle cx="6" cy="12" r="2" /><circle cx="18" cy="7" r="2" /><circle cx="18" cy="17" r="2" /><path d="m7.8 11.3 8.3-3.5M7.8 12.7l8.3 3.5" /></Icon></NavButton>
        <NavButton id="story-threads" role="plot-curve" title="故事线" active={snapshot.activePanel === "story-threads"} onClick={() => openStoryPanel("threads")}><Icon><path d="M5 5.5c4 0 3 5.5 7 5.5s3 5.5 7 5.5" /><circle cx="5" cy="5.5" r="1.5" fill="currentColor" stroke="none" /><circle cx="12" cy="11" r="1.5" fill="currentColor" stroke="none" /><circle cx="19" cy="16.5" r="1.5" fill="currentColor" stroke="none" /></Icon></NavButton>
      </div>
      <div className="icon-rail-group" data-nav-group="story-tools" data-surface="story-tools" role="group" aria-label="故事工具">
        <NavButton id="story-rag" role="retrieval-stack" title="检索与上下文" active={snapshot.activePanel === "story-rag"} onClick={() => openStoryPanel("rag")}><Icon><path d="m4.5 7 7.5-3 7.5 3-7.5 3zM4.5 12l7.5 3 7.5-3M4.5 17l7.5 3 7.5-3" /></Icon></NavButton>
        <NavButton id="story-graph" role="knowledge-graph" title="统一图谱" active={snapshot.activePanel === "story-graph" || snapshot.showGraph} badge={snapshot.backlinkCount} onClick={() => void invokeWorkspace("openStoryGraph", "unified")}><Icon><circle cx="12" cy="5" r="2" /><circle cx="6" cy="17" r="2" /><circle cx="18" cy="17" r="2" /><circle cx="12" cy="13" r="1.5" /><path d="m11.2 6.8.4 4.7M7.8 16l2.8-2M16.2 16l-2.8-2" /></Icon></NavButton>
      </div>
      <div className="icon-rail-spacer" />
      <NavButton id="panel-toggle" role="workspace-toggle" title={snapshot.sidebarPanelCollapsed ? "展开侧栏" : "收起侧栏"} onClick={() => void invokeWorkspace("toggleSidebarPanel")}><Icon><rect x="3" y="4" width="18" height="16" rx="2" /><path d="M9 4v16M13 9l3 3-3 3" /></Icon></NavButton>
      <NavButton id="settings" role="settings-gear" title="设置" active={snapshot.activePanel === "settings"} onClick={() => openPanel("settings")}><Icon><path d="M10.3 4.3c.4-1.8 3-1.8 3.4 0a1.7 1.7 0 0 0 2.6 1.1c1.5-.9 3.3.8 2.4 2.4a1.7 1.7 0 0 0 1.1 2.6c1.8.4 1.8 3 0 3.4a1.7 1.7 0 0 0-1.1 2.6c.9 1.5-.9 3.3-2.4 2.4a1.7 1.7 0 0 0-2.6 1.1c-.4 1.8-3 1.8-3.4 0a1.7 1.7 0 0 0-2.6-1.1c-1.5.9-3.3-.9-2.4-2.4a1.7 1.7 0 0 0-1.1-2.6c-1.8-.4-1.8-3 0-3.4A1.7 1.7 0 0 0 5.3 7.8c-.9-1.5.9-3.3 2.4-2.4a1.7 1.7 0 0 0 2.6-1.1Z" /><circle cx="12" cy="12" r="3" /></Icon></NavButton>
    </nav>
  );
}
