import { useEffect, useState } from "react";
import type { AgentChromeAction, AgentChromeSnapshot } from "./agent-types";
import { STORYIDE_EVENTS } from "../state/events";

type AgentChromeProps = {
  initialSnapshot: AgentChromeSnapshot;
  onAction: (action: AgentChromeAction) => void;
  onMounted: () => void;
};

function SparkMark() {
  return (
    <span className="agent-react-mark" aria-hidden="true">
      <svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor">
        <path d="m12 2 2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5L12 2Z" />
      </svg>
    </span>
  );
}

function Icon({ children }: { children: React.ReactNode }) {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {children}
    </svg>
  );
}

export default function AgentChrome({ initialSnapshot, onAction, onMounted }: AgentChromeProps) {
  const [snapshot, setSnapshot] = useState(initialSnapshot);

  useEffect(() => {
    onMounted();
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<AgentChromeSnapshot>).detail;
      if (detail) setSnapshot(detail);
    };
    window.addEventListener(STORYIDE_EVENTS.agentChromeSnapshot, listener);
    return () => window.removeEventListener(STORYIDE_EVENTS.agentChromeSnapshot, listener);
  }, [onMounted]);

  return (
    <header className="agent-react-header" data-react-agent-header>
      <div className="agent-react-heading">
        <SparkMark />
        <div className="agent-react-title-group">
          <strong className="agent-react-title">{snapshot.title}</strong>
          <span className="agent-react-subtitle">{snapshot.subtitle || "StoryIDE"}</span>
        </div>
      </div>
      <div className="agent-react-actions">
        <button
          type="button"
          id="agent-new-session"
          className="agent-react-icon-button agent-panel-icon-button"
          data-react-agent-action="new-session"
          aria-label={snapshot.newSessionLabel}
          title={snapshot.newSessionLabel}
          onClick={() => onAction("new-session")}
        >
          <Icon><path d="M12 5v14M5 12h14" /></Icon>
        </button>
        <button
          type="button"
          id="agent-close"
          className="agent-react-icon-button agent-panel-icon-button"
          data-react-agent-action="close"
          aria-label={snapshot.closeLabel}
          title={snapshot.closeLabel}
          onClick={() => onAction("close")}
        >
          <Icon><path d="M6 18 18 6M6 6l12 12" /></Icon>
        </button>
      </div>
      <div className="agent-react-meta" data-agent-context data-agent-panel-status aria-live="polite">
        <span className={`agent-react-status-dot agent-react-status-${snapshot.statusKind}`} aria-hidden="true" />
        <span className="agent-react-status">{snapshot.status || "就绪"}</span>
        <button
          type="button"
          id="agent-context-trigger"
          className="agent-react-context agent-context-trigger"
          data-react-agent-action="open-context"
          onClick={() => onAction("open-context")}
          aria-controls="editor-story-context-drawer"
          aria-expanded={snapshot.contextExpanded}
          aria-label={`${snapshot.contextLabel || "当前章节"} · 打开上下文`}
        >
          <span className="agent-react-context-dot" aria-hidden="true" />
          <span>{snapshot.contextLabel || "未选择章节"}</span>
          <Icon><path d="m9 18 6-6-6-6" /></Icon>
        </button>
        {snapshot.modelLabel && <span className="agent-react-model" data-agent-model>{snapshot.modelLabel}</span>}
      </div>
    </header>
  );
}
