export const NARRATIVE_STEPS = [
  { id: "cards", title: "抽卡", description: "给本章一个意外入口" },
  { id: "directions", title: "方向", description: "比较三条可行路径" },
  { id: "outline", title: "大纲", description: "锁定场景与结尾状态" },
  { id: "draft", title: "草稿", description: "把想法放进正文前预览" },
  { id: "audit", title: "审计", description: "检查连续性，再决定" },
];

export const NARRATIVE_TERMINAL_STATUSES = new Set([
  "succeeded",
  "failed",
  "outcome_unknown",
  "canceled",
]);

export function createNarrativeState(chapterId = null) {
  return {
    chapterId,
    chapterRevisionId: null,
    activeStep: "cards",
    cardSet: null,
    session: null,
    directions: [],
    selectedDirectionId: null,
    lockedBeats: [],
    decision: null,
    outline: null,
    draft: null,
    audit: null,
    jobs: {},
    busyTask: null,
    recoveryNotice: null,
    status: "idle",
    error: null,
  };
}

export function deriveNarrativeStep(state) {
  if (!state.cardSet) return "cards";
  if (!state.decision) return "directions";
  if (!state.outline) return "outline";
  if (!state.draft) return "draft";
  return "audit";
}

export function narrativeStatusLabel(status) {
  return {
    idle: "未开始",
    ready: "待操作",
    queued: "等待运行",
    running: "生成中",
    succeeded: "已完成",
    failed: "生成失败",
    canceled: "已取消",
    provider_unavailable: "模型未配置",
    provider_timeout: "模型超时",
    invalid_model_output: "结果无法校验",
    provider_error: "模型服务错误",
    generation_stale: "会话已过期",
    outcome_unknown: "需要人工确认",
  }[status] || status || "未知状态";
}

export function isNarrativeJobTerminal(status) {
  return NARRATIVE_TERMINAL_STATUSES.has(status);
}

export function canStartNarrativeTask(state) {
  if (state?.busyTask) return false;
  return !Object.values(state?.jobs || {}).some((job) => job && !isNarrativeJobTerminal(job.status));
}

export function invalidateNarrativeDownstream(state, fromStep) {
  const next = {
    ...state,
    jobs: { ...(state.jobs || {}) },
    error: null,
    recoveryNotice: null,
    status: "ready",
  };
  if (fromStep === "cards") {
    next.directions = [];
    next.selectedDirectionId = null;
  }
  if (fromStep === "cards" || fromStep === "directions") {
    next.decision = null;
    next.outline = null;
    next.draft = null;
    next.audit = null;
    delete next.jobs.outline;
    delete next.jobs.draft;
    delete next.jobs.audit;
  } else if (fromStep === "outline") {
    next.outline = null;
    next.draft = null;
    next.audit = null;
    delete next.jobs.outline;
    delete next.jobs.draft;
    delete next.jobs.audit;
  } else if (fromStep === "draft") {
    next.draft = null;
    next.audit = null;
    delete next.jobs.draft;
    delete next.jobs.audit;
  }
  return next;
}

export function draftPreviewBody(draft) {
  if (typeof draft === "string") return draft;
  if (draft && typeof draft === "object") {
    return draft.body || draft.text || draft.content || "";
  }
  return "";
}
