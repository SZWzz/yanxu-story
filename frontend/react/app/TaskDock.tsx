import { useEffect, useLayoutEffect, useState } from "react";
import type { WorkspaceSnapshot } from "./workspace-types";
import { invokeWorkspace, setWorkspaceBottomDetailMode } from "./workspace-bridge";
import { STORYIDE_EVENTS } from "../state/events";

type TaskDockProps = {
  initialSnapshot: WorkspaceSnapshot;
};

function Icon({ children }: { children: React.ReactNode }) {
  return (
    <svg width="16" height="16" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      {children}
    </svg>
  );
}

function countCopy(label: string, count: number, empty: string) {
  return count ? `${count} ${label}` : empty;
}

export default function TaskDock({ initialSnapshot }: TaskDockProps) {
  const [snapshot, setSnapshot] = useState(initialSnapshot);

  useLayoutEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<WorkspaceSnapshot>).detail;
      if (detail) setSnapshot(detail);
    };
    window.addEventListener(STORYIDE_EVENTS.workspaceState, listener);
    return () => window.removeEventListener(STORYIDE_EVENTS.workspaceState, listener);
  }, []);

  const visible = snapshot.storyProjectReady;
  const expanded = snapshot.taskDockOpen || snapshot.statsExpanded;
  const statsVisible = expanded && snapshot.bottomDetailMode === "stats" && snapshot.statsPluginEnabled && Boolean(snapshot.currentNote && snapshot.noteStats);
  const summaryVisible = expanded && snapshot.bottomDetailMode === "tasks";
  const compactStatsVisible = !expanded && snapshot.statsPluginEnabled && Boolean(snapshot.currentNote && snapshot.noteStats);
  const noteStats = snapshot.noteStats || {};
  const openOverview = () => void invokeWorkspace("openStoryWorkspace");
  const refreshDiagnostics = () => void invokeWorkspace("refreshStoryDiagnostics");
  const openJobs = () => void invokeWorkspace("openStoryTools", "jobs");

  useLayoutEffect(() => {
    if (!visible) return;
    // React owns this visible projection. Keep Alpine as a bundle-failure
    // fallback until the React tree has committed.
    const removeLegacy = () => {
      document.querySelectorAll<HTMLElement>('#story-task-dock:not([data-react-task-dock="true"])').forEach((node) => node.remove());
    };
    removeLegacy();
    const observer = new MutationObserver(removeLegacy);
    observer.observe(document.body, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, [visible]);

  if (!visible) return null;

  return (
    <section id="story-task-dock" className="story-task-dock story-task-dock-merged zen-hide" data-react-task-dock="true" aria-label="任务坞">
      <div id="story-task-dock-header" className="story-task-dock-header story-task-dock-header-compact">
        <div id="story-task-dock-summary" className="story-task-dock-summary story-task-dock-summary-compact">
          {compactStatsVisible && (
            <span className="story-task-dock-stats">
              <Icon><path d="M5 19V9m7 10V5m7 14v-7" /></Icon>
              <span>{Number(noteStats.words || 0).toLocaleString()} 字数</span>
              <span aria-hidden="true">·</span>
              <span>~{noteStats.reading_time_minutes || 0}分钟阅读</span>
            </span>
          )}
          {compactStatsVisible && <span className="story-task-dock-separator" aria-hidden="true">·</span>}
          {!expanded && <span className="story-task-dock-label story-task-dock-label-compact">任务坞</span>}
          {!expanded && <span className="story-task-dock-separator" aria-hidden="true">·</span>}
          <div className="story-task-dock-headline story-task-dock-headline-compact">
            <span className="story-task-dock-state">{snapshot.taskHeadline}</span>
          </div>
        </div>
        <div id="story-task-dock-controls" className="story-task-dock-controls story-task-dock-controls-compact">
          <button
            type="button"
            className="story-task-dock-control story-task-dock-control-compact story-task-dock-control-merged"
            onClick={() => void invokeWorkspace("toggleStoryBottomStatus")}
            aria-expanded={expanded}
            aria-label={expanded ? "隐藏详情" : "显示详情"}
            title={expanded ? "隐藏详情" : "显示详情"}
            aria-controls="story-task-dock-content story-task-dock-stats"
          >
            <Icon><path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01" /></Icon>
            <svg className={`task-dock-chevron${expanded ? " rotate-180" : ""}`} fill="none" stroke="currentColor" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" d="M6 9l6 6 6-6" /></svg>
            <span className="sr-only">{expanded ? "隐藏详情" : "显示详情"}</span>
          </button>
        </div>
      </div>
      <div id="story-task-dock-content" className="story-task-dock-content story-task-dock-content-unified" hidden={!expanded}>
        <div id="story-bottom-detail-tabs" className="story-bottom-detail-tabs" role="tablist" aria-label="任务坞 / 文档统计">
          <button id="story-bottom-detail-tab-tasks" type="button" role="tab" className={`story-bottom-detail-tab${snapshot.bottomDetailMode === "tasks" ? " story-bottom-detail-tab-active" : ""}`} aria-selected={snapshot.bottomDetailMode === "tasks"} aria-controls="story-task-dock-summary-content" onClick={() => setWorkspaceBottomDetailMode("tasks")}>任务坞</button>
          <button id="story-bottom-detail-tab-stats" type="button" role="tab" className={`story-bottom-detail-tab${snapshot.bottomDetailMode === "stats" ? " story-bottom-detail-tab-active" : ""}`} aria-selected={snapshot.bottomDetailMode === "stats"} aria-controls="story-task-dock-stats" disabled={!snapshot.statsPluginEnabled || !snapshot.currentNote || !snapshot.noteStats} onClick={() => setWorkspaceBottomDetailMode("stats")}>文档统计</button>
        </div>
        <div id="story-task-dock-stats" className="story-task-dock-stats-panel" hidden={!statsVisible}>
          <div className="story-task-dock-stats-grid" role="list">
            {snapshot.taskStats.map((item) => (
              <div className="story-task-dock-stat" role="listitem" key={String(item.key)}>
                <div className="story-task-dock-stat-label">{String(item.label || "")}</div>
                <div className="story-task-dock-stat-value">{String(item.value || "")}</div>
              </div>
            ))}
          </div>
        </div>
        <div id="story-task-dock-summary-content" className="story-task-dock-summary-content" hidden={!summaryVisible}>
          <div className="story-task-dock-grid">
            <button type="button" className="btn btn-secondary story-task-dock-toggle" onClick={openOverview}>
              <span className="block font-semibold" style={{ color: "var(--text-primary)" }}>正典变更</span>
              <span style={{ color: "var(--text-secondary)" }}>{countCopy("个待处理变更", snapshot.proposalCount, "暂无待处理变更")}</span>
            </button>
            <button type="button" className="btn btn-secondary story-task-dock-toggle" onClick={refreshDiagnostics}>
              <span className="block font-semibold" style={{ color: "var(--text-primary)" }}>确定性检查</span>
              <span style={{ color: "var(--text-secondary)" }}>{countCopy("项检查发现", snapshot.diagnosticCount, "运行检查")}</span>
            </button>
            <button type="button" className="btn btn-secondary story-task-dock-toggle" onClick={openOverview}>
              <span className="block font-semibold" style={{ color: "var(--text-primary)" }}>正典历史</span>
              <span style={{ color: "var(--text-secondary)" }}>{countCopy("个 Story Commit", snapshot.commitCount, "创建检查点")}</span>
            </button>
            <button type="button" className="btn btn-secondary story-task-dock-toggle" onClick={openJobs}>
              <span className="block font-semibold" style={{ color: "var(--text-primary)" }}>任务队列</span>
              <span style={{ color: "var(--text-secondary)" }}>{countCopy("项任务", snapshot.jobCount, "打开工具")}</span>
            </button>
          </div>
          <div className="flex flex-wrap items-center gap-3 text-xs" style={{ color: "var(--text-secondary)" }}><span>{snapshot.proposalCount} 个正典变更</span><span>{snapshot.diagnosticCount} 项检查</span><span>{snapshot.commitCount} 个检查点</span></div>
          {(snapshot.proposalCount || snapshot.diagnosticCount) > 0 && <div className="text-xs" style={{ color: "var(--text-tertiary)" }}>处理结果会保留在故事上下文和 Story Commit 中。</div>}
        </div>
      </div>
    </section>
  );
}
