import { useEffect, useState } from "react";
import type { WorkspaceSnapshot } from "./workspace-types";
import { invokeWorkspace } from "./workspace-bridge";
import { STORYIDE_EVENTS } from "../state/events";
import SettingsPage from "./SettingsPage";

type SettingsChromeProps = {
  initialSnapshot: WorkspaceSnapshot;
};

const sections = [
  ["settings-workspace-card", "工作区"],
  ["settings-ai-api", "模型连接"],
  ["settings-agentic-rag", "Agentic RAG"],
  ["settings-rag", "检索"],
  ["settings-device-preferences", "编辑器"],
  ["settings-creation-preferences", "创作偏好"],
  ["settings-backend-status", "系统状态"],
] as const;

export default function SettingsChrome({ initialSnapshot }: SettingsChromeProps) {
  const [snapshot, setSnapshot] = useState(initialSnapshot);
  const [formsDirty, setFormsDirty] = useState(false);

  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<WorkspaceSnapshot>).detail;
      if (detail) setSnapshot(detail);
    };
    window.addEventListener(STORYIDE_EVENTS.workspaceState, listener);
    return () => window.removeEventListener(STORYIDE_EVENTS.workspaceState, listener);
  }, []);

  useEffect(() => {
    // The forms remain the existing controller-backed settings surface. React
    // owns the page chrome and section navigation; remove only the duplicate
    // Alpine header/nav after the React version is committed.
    const removeLegacyChrome = () => {
      document.querySelectorAll<HTMLElement>('#settings-page-header:not([data-react-settings-chrome="true"]), #settings-section-nav:not([data-react-settings-chrome="true"])').forEach((node) => node.remove());
    };
    removeLegacyChrome();
    // The settings body is inserted by Alpine's x-if after the panel becomes
    // active. Observe only additions so the old header/nav cannot reappear
    // after React's first commit; React's own nodes are excluded by the
    // data-react-settings-chrome marker.
    const observer = new MutationObserver(removeLegacyChrome);
    observer.observe(document.body, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, []);

  if (snapshot.activePanel !== "settings") return null;

  return (
    <div className="react-settings-chrome flex h-full min-h-0 flex-col" data-react-settings-chrome>
      <header id="settings-page-header" className="settings-page-header flex-shrink-0" data-react-settings-chrome="true">
        <div className="min-w-0">
          <div className="text-xs font-semibold uppercase tracking-[0.16em]" style={{ color: "var(--accent-primary)" }}>工作区设置</div>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight" style={{ color: "var(--text-primary)" }}>设置</h1>
          <p className="mt-1 max-w-2xl text-sm leading-5" style={{ color: "var(--text-tertiary)" }}>管理当前工作区、模型连接、编辑器与系统状态。</p>
        </div>
        <div id="settings-unsaved-indicator" className={`settings-save-state ${snapshot.settingsDirty || formsDirty ? "is-dirty" : "is-synced"}`} role="status">
          <span className="settings-save-state-dot" aria-hidden="true" />
          <span>{snapshot.settingsDirty || formsDirty ? "有未保存变更" : "设置已同步"}</span>
        </div>
      </header>
      <nav id="settings-section-nav" className="settings-section-nav" data-react-settings-chrome="true" aria-label="设置">
        {sections.map(([id, label]) => (
          <button
            type="button"
            key={id}
            className={`settings-section-nav-item${snapshot.settingsActiveSection === id ? " is-active" : ""}`}
            aria-current={snapshot.settingsActiveSection === id ? "true" : undefined}
            aria-controls={id}
            onClick={() => void invokeWorkspace("scrollSettingsTo", id)}
          >
            {label}
          </button>
        ))}
      </nav>
      <SettingsPage snapshot={snapshot} onDirtyChange={setFormsDirty} />
    </div>
  );
}
