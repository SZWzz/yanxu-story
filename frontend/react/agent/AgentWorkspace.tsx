import { useEffect, useMemo, useRef, useState } from "react";
import type {
  AgentInteractionItem,
  AgentOperation,
  AgentPreview,
  AgentSnapshot,
  AgentTurn,
} from "./agent-types";
import {
  invokeAgentHost,
  setAgentDraft,
  setAgentPendingAnswer,
} from "./agent-bridge";
import { STORYIDE_EVENTS } from "../state/events";

type AgentWorkspaceProps = {
  initialSnapshot: AgentSnapshot;
  onMounted: () => void;
};

function Icon({ children }: { children: React.ReactNode }) {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {children}
    </svg>
  );
}

function formatValue(value: unknown) {
  if (value === undefined || value === null || value === "") return "";
  if (typeof value === "string") return value.slice(0, 1600);
  try {
    return JSON.stringify(value, null, 2).slice(0, 1600);
  } catch (_) {
    return String(value).slice(0, 1600);
  }
}

function isResolved(item: AgentInteractionItem) {
  return ["resolved", "expired", "stale"].includes(item.interactionStatus);
}

function ApprovalChange({ item, labels }: { item: AgentInteractionItem; labels: Record<string, string> }) {
  const preview = item.preview || {};
  if (!item.approvalHasChanges) return null;
  return (
    <div className="agent-interaction-change" data-agent-approval-change>
      <div className="agent-interaction-change-heading">
        <span>{labels.approvalChanges || "变更内容"}</span>
        {item.changedFields && <code data-agent-approval-fields>{item.changedFields}</code>}
      </div>
      <div className="agent-interaction-change-grid">
        <div className="agent-interaction-change-column" data-agent-approval-before>
          <span className="agent-interaction-change-label">{labels.approvalBefore || "变更前"}</span>
          <pre className="agent-interaction-detail">{formatValue(preview.before)}</pre>
        </div>
        <div className="agent-interaction-change-column" data-agent-approval-after>
          <span className="agent-interaction-change-label">{labels.approvalAfter || "变更后"}</span>
          <pre className="agent-interaction-detail">{formatValue(preview.after)}</pre>
        </div>
      </div>
    </div>
  );
}

function InteractionItem({
  turn,
  item,
  snapshot,
}: {
  turn: AgentTurn;
  item: AgentInteractionItem;
  snapshot: AgentSnapshot;
}) {
  const { labels } = snapshot;
  const approval = item.kind === "approval";
  const answer = snapshot.pendingAnswers[item.key] || "";
  const disabled = snapshot.busy || isResolved(item);
  const preview = item.preview || {};
  const canShowTool = approval && !item.isStoryDirection;

  const submitAnswer = () => {
    if (!answer.trim()) return;
    void invokeAgentHost("resolveAgentInteraction", turn, null, item);
  };

  return (
    <div className="agent-interaction-item">
      <div className="flex items-center justify-between gap-2">
        {canShowTool && <div className="agent-tool-chip">{item.tool_name}</div>}
        {approval && (
          <span className="agent-risk-badge" data-risk={preview.risk}>
            {item.riskLabel}
          </span>
        )}
      </div>

      {!approval && (
        <div className="agent-question-content">
          <div className="agent-question-label">{labels.questionPrompt}</div>
          <div className="agent-question-prompt" data-agent-question id={`agent-question-${item.key}`}>
            {item.question || "请补充必要信息。"}
          </div>
          {item.options.length > 0 && (
            <div className="agent-question-options">
              <div className="agent-question-options-label">{labels.questionOptions}</div>
              <div className="flex flex-wrap gap-2">
                {item.options.map((option) => (
                  <button
                    type="button"
                    className="agent-question-option"
                    data-agent-question-option
                    disabled={disabled}
                    key={option.key}
                    onClick={() => {
                      setAgentPendingAnswer(item.key, option.value);
                      void invokeAgentHost("submitAgentQuestionOption", turn, item, option);
                    }}
                  >
                    {option.label}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {preview.canonical && (
        <div className="agent-canonical-write-callout" role="status">
          <strong>{labels.canonWriteTitle || "正典写入"}</strong>
          <span>{labels.canonWritePrompt || "这项变更会写入故事正典，请确认。"}</span>
        </div>
      )}
      {preview.summary && <div className="agent-interaction-preview">{preview.summary}</div>}
      {preview.target && (
        <div className="agent-interaction-meta">
          <span>{labels.approvalTarget || "目标"}</span>
          <code>{preview.target}</code>
        </div>
      )}
      {preview.cwd && (
        <div className="agent-interaction-meta">
          <span>{labels.approvalCwd || "工作目录"}</span>
          <code>{preview.cwd}</code>
        </div>
      )}
      <ApprovalChange item={item} labels={labels} />
      {preview.diff && <pre className="agent-interaction-detail">{preview.diff}</pre>}
      <details className="agent-interaction-args">
        <summary>{approval ? labels.approvalArgs : labels.questionArgs}</summary>
        <pre className="agent-interaction-detail">{formatValue(item.args)}</pre>
      </details>
      {preview.error && <div className="agent-interaction-preview agent-interaction-preview-error">{preview.error}</div>}
      {item.interactionStatus && <div className="agent-interaction-meta">{item.interactionStatus}</div>}

      {approval ? (
        <div className="agent-interaction-actions">
          <button
            type="button"
            className="btn btn-sm btn-primary"
            disabled={disabled}
            onClick={() => void invokeAgentHost("resolveAgentInteraction", turn, true, item)}
          >
            {labels.approvalApprove}
          </button>
          <button
            type="button"
            className="btn btn-sm btn-secondary"
            disabled={disabled}
            onClick={() => void invokeAgentHost("resolveAgentInteraction", turn, false, item)}
          >
            {labels.approvalReject}
          </button>
        </div>
      ) : (
        <div className="agent-question-answer">
          <input
            value={answer}
            className="min-w-0 flex-1 rounded px-2 py-1.5 text-sm"
            style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }}
            placeholder={labels.answerPlaceholder}
            aria-label={labels.answerLabel}
            aria-describedby={`agent-question-${item.key}`}
            disabled={disabled}
            onChange={(event) => setAgentPendingAnswer(item.key, event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                submitAnswer();
              }
            }}
          />
          <button type="button" className="btn btn-sm btn-primary" disabled={disabled || !answer.trim()} onClick={submitAnswer}>
            {labels.questionSubmit}
          </button>
        </div>
      )}
    </div>
  );
}

function AgentTurnView({ turn, snapshot }: { turn: AgentTurn; snapshot: AgentSnapshot }) {
  const { labels } = snapshot;
  const pending = turn.pending_interaction;
  const showOperations = turn.status === "outcome_unknown" && turn.operations.length > 0;
  return (
    <article className={`agent-turn${turn.collapsed ? " agent-turn-collapsed" : ""}`} data-agent-turn data-turn-id={turn.id}>
      <div className="agent-turn-user" data-agent-role="user" data-agent-status={turn.status}>
        <div className="agent-user-bubble">{turn.prompt}</div>
        <div className="agent-turn-status-row">
          <div className="agent-turn-status">{turn.statusLabel}</div>
          {turn.canCollapse && (
            <button
              type="button"
              className="agent-turn-collapse"
              data-agent-turn-toggle
              aria-expanded={!turn.collapsed}
              aria-controls={`agent-turn-content-${turn.id}`}
              onClick={() => void invokeAgentHost("agentToggleTurn", turn)}
            >
              {turn.collapsed ? labels.expand : labels.collapse}
            </button>
          )}
        </div>
      </div>

      {!turn.collapsed && (
        <div className="agent-turn-content" data-agent-turn-content id={`agent-turn-content-${turn.id}`} aria-hidden="false">
          {turn.assistant_text && (
            <div data-agent-assistant-message className="agent-assistant-message">
              <span className="agent-assistant-mark" aria-hidden="true">
                <Icon><path d="m12 2 2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5L12 2Z" /></Icon>
              </span>
              <div className="agent-assistant-body">
                <span className="agent-assistant-eyebrow" data-agent-assistant-eyebrow>{labels.agent}</span>
                <div data-agent-role="assistant" className="agent-turn-assistant agent-markdown">{turn.assistant_text}</div>
              </div>
            </div>
          )}

          {turn.noAnswer && (
            <div data-agent-no-answer className="agent-turn-no-answer" role="status">
              <span className="agent-turn-no-answer-copy">{labels.noAnswer}</span>
              <button type="button" className="btn btn-sm btn-secondary shrink-0" data-agent-restore-empty-answer onClick={() => void invokeAgentHost("restoreAgentDraft", turn)}>
                {labels.restoreInput}
              </button>
            </div>
          )}

          {turn.activities.length > 0 && (
            <div data-agent-role="activity" data-agent-run-card="beautiful-ui" className="agent-activity">
              <button type="button" className="agent-activity-toggle" aria-expanded={turn.activitiesExpanded} aria-controls={`agent-activity-${turn.id}`} onClick={() => void invokeAgentHost("agentToggleActivity", turn.id)}>
                <span>{labels.work} · {turn.activities.length}</span>
                <Icon><path d="m6 9 6 6 6-6" /></Icon>
              </button>
              {turn.activitiesExpanded && (
                <div className="agent-activity-list" id={`agent-activity-${turn.id}`}>
                  {turn.activities.map((activity) => (
                    <div className="agent-activity-row" data-agent-role={String(activity.type || "").startsWith("tool_") ? "tool" : "activity"} data-event-type={activity.type} key={`${turn.id}-${activity.sequence}`}>
                      <span className="agent-activity-marker" aria-hidden="true" />
                      <div className="min-w-0 flex-1">
                        <strong>{activity.label}</strong>
                        {activity.detail && <span className="agent-activity-summary">{activity.detail}</span>}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {pending && (
            <div className="agent-interaction" data-agent-role={turn.interactionRole}>
              <div className="agent-interaction-header">
                <span className="agent-interaction-mark" aria-hidden="true"><Icon><path d="M12 3 5 6v5c0 4.5 2.8 8.1 7 10 4.2-1.9 7-5.5 7-10V6l-7-3Z" /><path d="m9.5 12 1.7 1.7 3.6-3.7" /></Icon></span>
                <div className="min-w-0">
                  <div className="agent-interaction-title">{turn.interactionTitle}</div>
                  <div className="agent-interaction-copy">{turn.interactionCopy}</div>
                </div>
              </div>
              <div className="mt-3 space-y-2">
                {pending.items.map((item) => <InteractionItem key={`${turn.id}-${item.key}`} turn={turn} item={item} snapshot={snapshot} />)}
              </div>
            </div>
          )}

          {turn.error_message && (
            <div data-agent-turn-error role="alert" className="agent-turn-error">
              <div className="min-w-0 flex-1">
                <div>{turn.error_message}</div>
                {turn.error_code && <div data-agent-turn-error-code className="agent-turn-error-code">{labels.errorCode}: {turn.error_code}</div>}
              </div>
              {showOperations && (
                <div className="agent-turn-error-actions">
                  {turn.operations.filter((operation) => operation.status === "outcome_unknown" && ["write_file", "write_chapter", "apply_patch"].includes(String(operation.tool_name))).map((operation: AgentOperation) => (
                    <div className="flex flex-wrap items-center gap-2" key={operation.operation_id}>
                      <span className="text-xs">{operation.preview?.target || operation.tool_name}</span>
                      <button type="button" className="btn btn-sm btn-secondary" disabled={snapshot.busy} onClick={() => void invokeAgentHost("reconcileAgentOperation", turn, operation, "applied")}>{labels.reconcileApplied}</button>
                      <button type="button" className="btn btn-sm btn-secondary" disabled={snapshot.busy} onClick={() => void invokeAgentHost("reconcileAgentOperation", turn, operation, "not_applied")}>{labels.reconcileNotApplied}</button>
                    </div>
                  ))}
                </div>
              )}
              {['failed', 'canceled', 'expired', 'outcome_unknown'].includes(String(turn.status)) && (
                <div className="agent-turn-error-actions">
                  <button type="button" className="btn btn-sm btn-secondary" disabled={snapshot.busy} onClick={() => void invokeAgentHost("retryAgentTurn", turn)}>{labels.retry}</button>
                  <button type="button" className="btn btn-sm btn-secondary" disabled={snapshot.busy} onClick={() => void invokeAgentHost("restoreAgentDraft", turn)}>{labels.restoreInput}</button>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </article>
  );
}

function SelectIcon({ kind }: { kind: "session" | "authorization" }) {
  return kind === "session" ? (
    <Icon><path d="M6 4.5h12a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2h-5l-3.5 3v-3H6a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2Z" /><path d="M8 8.5h8M8 12h5" /></Icon>
  ) : (
    <Icon><path d="M12 3 5 6v5c0 4.5 2.8 8.1 7 10 4.2-1.9 7-5.5 7-10V6l-7-3Z" /><path d="m9.5 12 1.7 1.7 3.6-3.7" /></Icon>
  );
}

export default function AgentWorkspace({ initialSnapshot, onMounted }: AgentWorkspaceProps) {
  const [snapshot, setSnapshot] = useState(initialSnapshot);
  const [draft, setDraft] = useState(initialSnapshot.draft);
  const messagesRef = useRef<HTMLDivElement>(null);
  const draftEditedRef = useRef(false);

  useEffect(() => {
    onMounted();
  }, [onMounted]);

  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<AgentSnapshot>).detail;
      if (detail) {
        setSnapshot(detail);
        setDraft((current) => (draftEditedRef.current && detail.draft !== current ? current : detail.draft));
      }
    };
    window.addEventListener(STORYIDE_EVENTS.agentState, listener);
    return () => window.removeEventListener(STORYIDE_EVENTS.agentState, listener);
  }, []);

  useEffect(() => {
    snapshot.turns
      .filter((turn) => turn.status === "outcome_unknown" && turn.operations.length === 0)
      .forEach((turn) => void invokeAgentHost("loadAgentOperations", turn));
  }, [snapshot.turns.map((turn) => `${turn.id}:${turn.status}`).join("|")]);

  const hasActiveTurn = useMemo(() => snapshot.turns.some((turn) => ["submitting", "queued", "running", "waiting_user"].includes(String(turn.status))), [snapshot.turns]);
  const pendingTurn = useMemo(() => snapshot.turns.find((turn) => turn.status === "waiting_user" && turn.pending_interaction), [snapshot.turns]);
  const disabledInput = snapshot.sessionBusy || Boolean(pendingTurn) || hasActiveTurn;
  const labels = snapshot.labels;

  const submit = () => {
    setAgentDraft(draft);
    draftEditedRef.current = false;
    void invokeAgentHost("sendAgentMessage");
  };

  const jumpToLatest = () => {
    void invokeAgentHost("agentJumpToLatest");
    const scrollToEnd = () => {
      const element = messagesRef.current;
      if (!element) return;
      element.scrollTop = element.scrollHeight;
    };
    scrollToEnd();
    window.requestAnimationFrame(scrollToEnd);
  };

  return (
    <div className="agent-react-conversation" data-react-agent-conversation>
      <div id="agent-react-memory" className="agent-memory-status" data-agent-memory aria-live="polite">{snapshot.memoryStatus}</div>
      {snapshot.streamStatus !== "idle" && (
        <div className="agent-stream-status" data-agent-stream-status aria-live="polite">
          <span className="agent-stream-status-dot" data-status={snapshot.streamStatus} aria-hidden="true" />
          <span>{snapshot.streamStatus}</span>
          {snapshot.streamStatus === "reconnecting" && snapshot.streamRetryCount > 0 && <span className="ml-auto">· {snapshot.streamRetryCount}</span>}
        </div>
      )}

      <div ref={messagesRef} id="agent-messages" className="agent-messages custom-scrollbar" aria-live="polite" aria-relevant="additions text" onScroll={() => void invokeAgentHost("agentUpdateMessageScrollPosition")}>
        {snapshot.turns.length > 0 && (
          <div data-agent-history-toolbar className="agent-history-toolbar">
            <span>{snapshot.turns.length} 轮历史</span>
            <div className="agent-history-toolbar-actions">
              <button type="button" className="agent-history-toolbar-action" data-agent-latest aria-label={labels.latest} onClick={jumpToLatest}>{labels.latest}</button>
              <button type="button" className="agent-history-toolbar-action" data-agent-collapse-completed aria-label={labels.collapse} onClick={() => void invokeAgentHost("agentCollapseCompletedTurns")}>{labels.collapse}</button>
            </div>
          </div>
        )}
        {snapshot.turns.length === 0 && (
          <div data-agent-empty className="agent-empty-state">
            <div className="agent-empty-state-title">{labels.empty}</div>
            <div className="agent-empty-state-hint">{labels.emptyHint}</div>
          </div>
        )}
        {snapshot.turns.map((turn) => <AgentTurnView key={turn.id} turn={turn} snapshot={snapshot} />)}
        {snapshot.error && <div data-agent-error role="alert" className="rounded px-3 py-2 text-xs" style={{ border: "1px solid var(--error, #b91c1c)", color: "var(--error, #b91c1c)" }}>{snapshot.error}</div>}
      </div>

      <form className="agent-composer" data-agent-react-composer onSubmit={(event) => { event.preventDefault(); submit(); }}>
        <div className="agent-composer-shell">
          <div className="agent-composer-toolbar">
            <div className="agent-composer-context-row">
              <button
                type="button"
                className="agent-composer-context agent-composer-icon-button"
                onClick={() => void invokeAgentHost("toggleStoryEditorContext")}
                aria-expanded={snapshot.contextExpanded}
                aria-controls="editor-story-context-drawer"
                aria-label={`${snapshot.contextLabel} · 上下文`}
                title={`${snapshot.contextLabel} · 上下文`}
              >
                <span className="agent-composer-control-icon"><Icon><path d="M6 3.5h8l4 4v13H6z" /><path d="M14 3.5v4h4M8.5 12h7M8.5 15.5h5" /></Icon></span>
                <span className="sr-only">{snapshot.contextLabel}</span>
              </button>

              <div className="agent-compact-select agent-composer-compact-select agent-composer-icon-select" data-kind="session" data-disabled={(snapshot.sessionBusy || snapshot.busy || hasActiveTurn || snapshot.sessionSwitchBusy).toString()} title={labels.sessionLabel}>
                <span className="agent-composer-control-icon" aria-hidden="true"><SelectIcon kind="session" /></span>
                <label htmlFor="agent-session-select" className="sr-only">{labels.sessionLabel}</label>
                <select id="agent-session-select" className="agent-compact-select-control" value={snapshot.sessionChoice} disabled={snapshot.sessionBusy || snapshot.busy || hasActiveTurn || snapshot.sessionSwitchBusy} onChange={(event) => void invokeAgentHost("switchAgentSession", event.target.value)} aria-label={labels.sessionLabel}>
                  {snapshot.sessions.map((session) => <option value={session.id} key={session.id}>{String(session.title || session.id)}</option>)}
                </select>
              </div>

              <div className="agent-compact-select agent-composer-compact-select agent-composer-icon-select" data-kind="authorization" data-disabled={(snapshot.sessionBusy || snapshot.busy || hasActiveTurn || !snapshot.sessionChoice).toString()} title={`${labels.authorizationLabel} · ${labels.authorizationScope}`}>
                <span className="agent-composer-control-icon" aria-hidden="true"><SelectIcon kind="authorization" /></span>
                <label htmlFor="agent-authorization-mode" className="sr-only">{labels.authorizationLabel}</label>
                <select id="agent-authorization-mode" className="agent-compact-select-control" value={snapshot.authorizationMode} disabled={snapshot.sessionBusy || snapshot.busy || hasActiveTurn || !snapshot.sessionChoice} onChange={(event) => void invokeAgentHost("changeAgentAuthorizationMode", event.target.value)} aria-label={labels.authorizationLabel}>
                  <option value="ask">{labels.authorizationAsk}</option>
                  <option value="auto">{labels.authorizationAuto}</option>
                  <option value="full">{labels.authorizationFull}</option>
                </select>
              </div>
            </div>
            <span className="agent-composer-hint">{pendingTurn ? labels.waitingHint : labels.composerHint}</span>
            <details className="agent-authorization-disclosure" data-agent-authorization>
              <summary className="agent-authorization-disclosure-summary">
                <span className="agent-authorization-disclosure-title"><span>{labels.authorizationLabel}</span><span className="agent-authorization-scope">{labels.authorizationScope}</span></span>
                <Icon><path d="m6 9 6 6 6-6" /></Icon>
              </summary>
              <div className="agent-authorization-disclosure-body">
                <div className="agent-authorization-hint" aria-live="polite">{snapshot.authorizationHint}</div>
                <div className="agent-authorization-boundary" data-agent-authorization-effective><span aria-hidden="true">·</span><span>授权仅对后续任务生效。</span></div>
                <div className="agent-authorization-boundary" data-agent-authorization-boundary><span aria-hidden="true">·</span><span>项目路径、敏感资源策略和命令 allowlist 始终有效。</span></div>
              </div>
            </details>
          </div>
          <textarea
            id="agent-input"
            value={draft}
            onChange={(event) => { draftEditedRef.current = true; setDraft(event.target.value); setAgentDraft(event.target.value); }}
            onKeyDown={(event) => {
              if (event.nativeEvent.isComposing) return;
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                submit();
              }
            }}
            disabled={disabledInput}
            placeholder={labels.inputPlaceholder}
            aria-label={labels.inputLabel}
          />
          <div className="agent-composer-actions">
            <span className="agent-composer-state">{hasActiveTurn ? snapshot.status : ""}</span>
            <div className="flex items-center gap-2">
              {hasActiveTurn && <button id="agent-stop" type="button" className="btn btn-sm btn-secondary" onClick={() => void invokeAgentHost("cancelAgentTurn")}>{labels.stop}</button>}
              <button id="agent-send" type="submit" className="agent-send-button" disabled={snapshot.sessionBusy || snapshot.busy || hasActiveTurn || Boolean(pendingTurn) || !draft.trim()} aria-label={labels.send} title={labels.send}>
                <Icon><path d="m5 12 14-7-4 14-3-6-7-1Z" /></Icon>
              </button>
            </div>
          </div>
        </div>
      </form>
    </div>
  );
}
