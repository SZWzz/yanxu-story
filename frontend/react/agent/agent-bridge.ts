import type {
  AgentChromeAction,
  AgentChromeSnapshot,
  AgentHost,
  AgentInteractionItem,
  AgentOption,
  AgentOperation,
  AgentPendingInteraction,
  AgentPreview,
  AgentSession,
  AgentSnapshot,
  AgentTurn,
} from "./agent-types";
import { STORYIDE_EVENTS } from "../state/events";

function textOf(root: ParentNode, selector: string, fallback = "") {
  return root.querySelector<HTMLElement>(selector)?.textContent?.trim() || fallback;
}

function labelOf(root: ParentNode, selector: string, fallback: string) {
  return root.querySelector<HTMLElement>(selector)?.getAttribute("aria-label") || fallback;
}

function getAgentHost(): AgentHost | null {
  return (window as Window & { $root?: AgentHost }).$root || null;
}

function clone<T>(value: T, fallback: T): T {
  if (value === undefined || value === null) return fallback;
  try {
    return JSON.parse(JSON.stringify(value)) as T;
  } catch (_) {
    return fallback;
  }
}

function hostCall<T>(host: AgentHost | null, name: string, ...args: unknown[]): T | undefined {
  const handler = host?.[name];
  if (typeof handler !== "function") return undefined;
  try {
    return handler.apply(host, args) as T;
  } catch (_) {
    return undefined;
  }
}

function hostLabel(host: AgentHost | null, key: string, fallback: string, vars?: Record<string, unknown>) {
  const value = hostCall<unknown>(host, "storyLabel", key, vars);
  return typeof value === "string" && value.trim() ? value : fallback;
}

const LABEL_FALLBACKS: Record<string, string> = {
  agent: "Agent",
  empty: "还没有对话",
  emptyHint: "告诉 Agent 你希望完成什么。",
  latest: "跳到最新",
  collapse: "收起本轮",
  expand: "展开本轮",
  work: "工作过程",
  noAnswer: "本轮没有返回可显示的回答。",
  restoreInput: "恢复到输入框",
  questionPrompt: "需要你的回答",
  questionOptions: "可选项",
  questionArgs: "问题参数",
  approvalArgs: "授权参数",
  approvalApprove: "批准",
  approvalReject: "拒绝",
  answerPlaceholder: "输入回答…",
  answerLabel: "回答 Agent",
  questionSubmit: "提交回答",
  retry: "重试",
  reconcileApplied: "已执行",
  reconcileNotApplied: "未执行",
  errorCode: "错误代码",
  inputPlaceholder: "告诉 Agent 你要完成什么…",
  inputLabel: "发送给 Agent",
  send: "发送",
  stop: "停止",
  sessionLabel: "会话",
  authorizationLabel: "授权方式",
  authorizationScope: "当前会话",
  authorizationAsk: "请求批准",
  authorizationAuto: "自动执行",
  authorizationFull: "完全访问",
  waitingHint: "等待作者确认…",
  composerHint: "Enter 发送，Shift+Enter 换行",
  noChapter: "未选择章节",
};

function readAgentLabels(host: AgentHost | null): Record<string, string> {
  const keys: Record<string, [string, string]> = {
    agent: ["agent", LABEL_FALLBACKS.agent],
    empty: ["agent_empty", LABEL_FALLBACKS.empty],
    emptyHint: ["agent_empty_hint", LABEL_FALLBACKS.emptyHint],
    latest: ["agent_jump_latest", LABEL_FALLBACKS.latest],
    collapse: ["agent_collapse_completed", LABEL_FALLBACKS.collapse],
    expand: ["agent_expand_turn", LABEL_FALLBACKS.expand],
    work: ["agent_work", LABEL_FALLBACKS.work],
    noAnswer: ["agent_no_answer", LABEL_FALLBACKS.noAnswer],
    restoreInput: ["agent_restore_input", LABEL_FALLBACKS.restoreInput],
    questionPrompt: ["agent_question_prompt", LABEL_FALLBACKS.questionPrompt],
    questionOptions: ["agent_question_options", LABEL_FALLBACKS.questionOptions],
    questionArgs: ["agent_question_args", LABEL_FALLBACKS.questionArgs],
    approvalArgs: ["agent_approval_args", LABEL_FALLBACKS.approvalArgs],
    approvalApprove: ["agent_approval_approve", LABEL_FALLBACKS.approvalApprove],
    approvalReject: ["agent_approval_reject", LABEL_FALLBACKS.approvalReject],
    answerPlaceholder: ["agent_answer_placeholder", LABEL_FALLBACKS.answerPlaceholder],
    answerLabel: ["agent_answer_label", LABEL_FALLBACKS.answerLabel],
    questionSubmit: ["agent_question_submit", LABEL_FALLBACKS.questionSubmit],
    retry: ["agent_retry", LABEL_FALLBACKS.retry],
    reconcileApplied: ["agent_reconcile_applied", LABEL_FALLBACKS.reconcileApplied],
    reconcileNotApplied: ["agent_reconcile_not_applied", LABEL_FALLBACKS.reconcileNotApplied],
    errorCode: ["agent_error_code", LABEL_FALLBACKS.errorCode],
    inputPlaceholder: ["agent_input_placeholder", LABEL_FALLBACKS.inputPlaceholder],
    inputLabel: ["agent_input_label", LABEL_FALLBACKS.inputLabel],
    send: ["agent_send", LABEL_FALLBACKS.send],
    stop: ["agent_stop", LABEL_FALLBACKS.stop],
    sessionLabel: ["agent_session_label", LABEL_FALLBACKS.sessionLabel],
    authorizationLabel: ["agent_authorization_label", LABEL_FALLBACKS.authorizationLabel],
    authorizationScope: ["agent_authorization_scope", LABEL_FALLBACKS.authorizationScope],
    authorizationAsk: ["agent_authorization_ask", LABEL_FALLBACKS.authorizationAsk],
    authorizationAuto: ["agent_authorization_auto", LABEL_FALLBACKS.authorizationAuto],
    authorizationFull: ["agent_authorization_full", LABEL_FALLBACKS.authorizationFull],
    waitingHint: ["agent_waiting_hint", LABEL_FALLBACKS.waitingHint],
    composerHint: ["agent_composer_hint", LABEL_FALLBACKS.composerHint],
    noChapter: ["agent_no_chapter", LABEL_FALLBACKS.noChapter],
  };
  return Object.fromEntries(
    Object.entries(keys).map(([name, [key, fallback]]) => [name, hostLabel(host, key, fallback)]),
  );
}

export function readAgentChromeSnapshot(panel: HTMLElement): AgentChromeSnapshot {
  const status = panel.querySelector<HTMLElement>("[data-agent-legacy-panel-status]");
  const contextTrigger = panel.querySelector<HTMLElement>("#agent-legacy-context-trigger");
  return {
    title: textOf(panel, ".agent-panel-title", "Agent"),
    subtitle: textOf(panel, ".agent-panel-subtitle"),
    status: status?.textContent?.trim().replace(/\s+/g, " ") || "就绪",
    statusKind: status?.dataset.state || "ready",
    contextLabel: textOf(panel, ".agent-panel-context-label"),
    contextExpanded: contextTrigger?.getAttribute("aria-expanded") === "true",
    modelLabel: textOf(panel, "[data-agent-legacy-model]"),
    newSessionLabel: labelOf(panel, "#agent-legacy-new-session", "新建对话"),
    closeLabel: labelOf(panel, "#agent-legacy-close", "关闭 Agent"),
  };
}

export function readAgentSnapshot(panel: HTMLElement): AgentSnapshot {
  const host = getAgentHost();
  const chrome = readAgentChromeSnapshot(panel);
  const labels = readAgentLabels(host);
  const workspaceState = hostCall<{ status?: string }>(host, "agentWorkspaceState") || { status: "idle" };
  const rawTurns = hostCall<unknown[]>(host, "agentTurnsForRender")
    || (Array.isArray(host?.agentTimeline?.turns) ? host.agentTimeline.turns : []);
  const rawEvents = Array.isArray(host?.agentTimeline?.events) ? host.agentTimeline.events : [];
  const rawSessions = hostCall<unknown[]>(host, "agentSessionOptions") || host?.agentSessions || [];
  const pendingAnswers = clone<Record<string, string>>(host?.agentPendingAnswers || {}, {});

  const turns: AgentTurn[] = (Array.isArray(rawTurns) ? rawTurns : []).map((rawTurn) => {
    const turn = rawTurn as AgentHost;
    const events = rawEvents.filter((event: AgentHost) => event?.turn_id === turn?.id);
    const activities = events
      .filter((event: AgentHost) => !["assistant_message_delta", "assistant_message_completed"].includes(String(event?.type || "")))
      .map((event: AgentHost) => ({
        ...clone(event, {}),
        label: String(hostCall<unknown>(host, "agentEventLabel", event) || event?.type || ""),
        detail: String(hostCall<unknown>(host, "agentEventDetail", event) || ""),
      }));
    const rawItems = hostCall<unknown[]>(host, "agentInteractionItems", turn)
      || (Array.isArray(turn?.pending_interaction?.items) ? turn.pending_interaction.items : []);
    const pending = turn?.pending_interaction
      ? {
          ...clone(turn.pending_interaction, {}),
          items: (Array.isArray(rawItems) ? rawItems : []).map((rawItem) => {
            const item = rawItem as AgentHost;
            const key = String(hostCall<unknown>(host, "agentInteractionKey", item) || item?.interaction_id || item?.tool_call_id || "");
            const kind = String(hostCall<unknown>(host, "agentInteractionKind", turn, item) || item?.kind || turn?.pending_interaction?.kind || "question");
            const preview = clone<AgentPreview>(hostCall<AgentPreview>(host, "agentApprovalPreview", item) || item?.preview, {});
            const options = clone<AgentOption[]>(hostCall<AgentOption[]>(host, "agentQuestionOptions", item) || [], []);
            return {
              ...clone(item, {}),
              key,
              kind,
              preview,
              question: String(hostCall<unknown>(host, "agentQuestionFor", item) || ""),
              options,
              interactionStatus: String(hostCall<unknown>(host, "agentInteractionStatus", item) || item?.status || ""),
              isStoryDirection: Boolean(hostCall<unknown>(host, "agentInteractionIsStoryDirection", turn, item)),
              approvalHasChanges: Boolean(hostCall<unknown>(host, "agentApprovalPreviewHasChanges", item)),
              changedFields: String(hostCall<unknown>(host, "agentApprovalChangedFields", item) || ""),
              riskLabel: String(hostCall<unknown>(host, "agentRiskLabel", preview?.risk) || ""),
            } satisfies AgentInteractionItem;
          }),
        } satisfies AgentPendingInteraction
      : null;
    const canCollapse = Boolean(hostCall<unknown>(host, "agentTurnCanCollapse", turn));
    const collapsed = Boolean(hostCall<unknown>(host, "agentTurnIsCollapsed", turn));
    return {
      ...clone(turn, { id: String(turn?.id || "") }),
      id: String(turn?.id || ""),
      statusLabel: String(hostCall<unknown>(host, "agentTurnStatusLabel", turn) || turn?.status || ""),
      collapsed,
      canCollapse,
      noAnswer: Boolean(hostCall<unknown>(host, "agentTurnNeedsAnswerNotice", turn)),
      activities,
      activitiesExpanded: Boolean(hostCall<unknown>(host, "agentActivityExpanded", turn?.id)),
      interactionRole: String(hostCall<unknown>(host, "agentInteractionRole", turn) || "interaction"),
      interactionTitle: String(hostCall<unknown>(host, "agentInteractionLabel", turn) || "需要作者处理"),
      interactionCopy: String(hostCall<unknown>(host, "agentInteractionCopy", turn) || "请逐项处理下面的作者确认。"),
      operations: clone<AgentOperation[]>(hostCall<AgentOperation[]>(host, "agentTurnOperations", turn) || [], []),
      pending_interaction: pending,
    };
  });

  const contextExpanded = Boolean(host?.storyEditorContextOpen || host?.storyContextOpen);
  const stateLabel = String(hostCall<unknown>(host, "agentPanelStatusLabel", workspaceState) || "就绪");
  const contextLabel = String(host?.currentNoteName || labels.noChapter);
  const modelLabel = String(hostCall<unknown>(host, "agentModelLabel") || labels.noChapter);
  const statusKind = String(workspaceState.status || "idle");
  return {
    ...chrome,
    status: stateLabel,
    statusKind,
    contextLabel,
    contextExpanded,
    modelLabel,
    turns,
    sessions: clone<AgentSession[]>(rawSessions as AgentSession[], []),
    sessionChoice: String(host?.agentSessionChoice || host?.agentSession?.id || ""),
    authorizationMode: String(host?.agentAuthorizationMode || "ask"),
    draft: String(host?.agentDraft || ""),
    busy: Boolean(host?.agentBusy),
    sessionBusy: Boolean(host?.agentSessionBusy),
    sessionSwitchBusy: Boolean(host?.agentSessionSwitchBusy),
    streamStatus: String(host?.agentStreamStatus || "idle"),
    streamRetryCount: Number(host?.agentStreamRetryCount || 0),
    memoryStatus: String(hostCall<unknown>(host, "agentMemoryStatusLabel") || ""),
    authorizationHint: String(hostCall<unknown>(host, "agentAuthorizationModeHint") || ""),
    error: String(host?.agentError || ""),
    pendingAnswers,
    activeStatus: statusKind,
    labels,
  };
}

export function invokeAgentHost(method: string, ...args: unknown[]) {
  const host = getAgentHost();
  return hostCall<unknown>(host, method, ...args);
}

export function setAgentDraft(value: string) {
  const host = getAgentHost();
  if (host) host.agentDraft = value;
}

export function setAgentPendingAnswer(key: string, value: string) {
  const host = getAgentHost();
  if (!host) return;
  host.agentPendingAnswers = { ...(host.agentPendingAnswers || {}), [key]: value };
}

export function activateLegacyAgentDom(panel: HTMLElement) {
  // Once the React projection is committed, remove the old conversation
  // subtree instead of leaving duplicate ids and duplicate aria/live regions
  // in the document. The header/status/context remain as a minimal fallback
  // reference for snapshot reads, while all conversation selectors are owned
  // by React. If the bundle fails, this function is never called and Alpine
  // retains the complete legacy surface.
  [
    panel.querySelector<HTMLElement>(":scope > #agent-messages"),
    panel.querySelector<HTMLElement>(":scope > form.agent-composer"),
    panel.querySelector<HTMLElement>(":scope > .agent-memory-status[data-agent-memory]"),
    panel.querySelector<HTMLElement>(":scope > .agent-stream-status[data-agent-stream-status]"),
  ].forEach((node) => node?.remove());
}

export function observeLegacyAgentDom(panel: HTMLElement) {
  const removeLegacy = () => activateLegacyAgentDom(panel);
  removeLegacy();
  const observer = new MutationObserver(removeLegacy);
  // Alpine can recreate its x-if subtree when the panel opens. Observe only
  // direct panel children so React's conversation tree is never treated as a
  // legacy node and no feedback loop is created by React's own renders.
  observer.observe(panel, { childList: true });
  return () => observer.disconnect();
}

export function observeAgentState(panel: HTMLElement, onChange: (snapshot: AgentSnapshot) => void) {
  let disposed = false;
  const emit = () => {
    if (!disposed) onChange(readAgentSnapshot(panel));
  };
  emit();
  const timer = window.setInterval(emit, 120);
  return () => {
    disposed = true;
    window.clearInterval(timer);
  };
}

export function dispatchAgentChromeAction(action: AgentChromeAction) {
  const eventName = {
    "new-session": STORYIDE_EVENTS.agentNewSession,
    close: STORYIDE_EVENTS.agentClose,
    "open-context": STORYIDE_EVENTS.agentOpenContext,
  }[action];
  const event = new CustomEvent(eventName, {
    bubbles: true,
    composed: true,
  });
  document.dispatchEvent(event);
}

export function bridgeAgentChromeAction(action: AgentChromeAction) {
  const method = {
    "new-session": "newAgentSession",
    close: "closeAgentPanel",
    "open-context": "toggleStoryEditorContext",
  }[action] as "newAgentSession" | "closeAgentPanel" | "toggleStoryEditorContext";
  const root = (window as Window & { $root?: Record<string, unknown> }).$root;
  const handler = root?.[method];
  if (typeof handler === "function") {
    handler.call(root);
  }
}

export function observeAgentChrome(panel: HTMLElement, onChange: (snapshot: AgentChromeSnapshot) => void) {
  let frame = 0;
  const emit = () => {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => onChange(readAgentChromeSnapshot(panel)));
  };
  const observer = new MutationObserver(emit);
  // Observe only Alpine-owned chrome. Observing the whole panel would also
  // observe React's own render tree, which can turn a snapshot update into a
  // render/observer feedback loop.
  const observedNodes = [
    panel.querySelector<HTMLElement>("#agent-legacy-header"),
    panel.querySelector<HTMLElement>(".agent-panel-status-bar"),
    panel.querySelector<HTMLElement>(".agent-panel-context"),
  ].filter((node): node is HTMLElement => Boolean(node));
  const options: MutationObserverInit = {
    subtree: true,
    childList: true,
    characterData: true,
    attributes: true,
    attributeFilter: ["aria-label", "aria-expanded", "data-state", "data-disabled"],
  };
  observedNodes.forEach((node) => observer.observe(node, options));
  emit();
  return () => {
    cancelAnimationFrame(frame);
    observer.disconnect();
  };
}
