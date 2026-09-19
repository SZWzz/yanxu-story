export type AgentChromeSnapshot = {
  title: string;
  subtitle: string;
  status: string;
  statusKind: string;
  contextLabel: string;
  contextExpanded: boolean;
  modelLabel: string;
  newSessionLabel: string;
  closeLabel: string;
};

export type AgentChromeAction = "new-session" | "close" | "open-context";

export type AgentOption = {
  key: string;
  label: string;
  value: string;
};

export type AgentPreview = {
  canonical?: boolean;
  risk?: string;
  summary?: string;
  target?: string;
  cwd?: string;
  diff?: string;
  error?: string;
  before?: unknown;
  after?: unknown;
  changed_fields?: string[];
};

export type AgentInteractionItem = {
  interaction_id?: string;
  tool_call_id?: string;
  version?: number;
  kind?: string;
  tool_name?: string;
  status?: string;
  args?: unknown;
  metadata?: Record<string, unknown>;
  preview?: AgentPreview;
  key: string;
  question: string;
  options: AgentOption[];
  interactionStatus: string;
  isStoryDirection: boolean;
  approvalHasChanges: boolean;
  changedFields: string;
  riskLabel: string;
};

export type AgentPendingInteraction = {
  kind?: string;
  version?: number;
  items: AgentInteractionItem[];
};

export type AgentActivity = {
  sequence?: number;
  type?: string;
  status?: string;
  payload?: Record<string, unknown>;
  label: string;
  detail: string;
};

export type AgentOperation = {
  operation_id?: string;
  tool_name?: string;
  status?: string;
  preview?: AgentPreview;
};

export type AgentTurn = {
  id: string;
  request_id?: string;
  prompt?: string;
  status?: string;
  assistant_text?: string;
  error_code?: string;
  error_message?: string;
  created_at?: string;
  pending_interaction?: AgentPendingInteraction | null;
  statusLabel: string;
  collapsed: boolean;
  canCollapse: boolean;
  noAnswer: boolean;
  activities: AgentActivity[];
  activitiesExpanded: boolean;
  interactionRole: string;
  interactionTitle: string;
  interactionCopy: string;
  operations: AgentOperation[];
};

export type AgentSession = {
  id: string;
  title?: string;
  chapter_id?: string | null;
  project_id?: string;
  authorization_mode?: string;
  [key: string]: unknown;
};

export type AgentSnapshot = AgentChromeSnapshot & {
  turns: AgentTurn[];
  sessions: AgentSession[];
  sessionChoice: string;
  authorizationMode: string;
  draft: string;
  busy: boolean;
  sessionBusy: boolean;
  sessionSwitchBusy: boolean;
  streamStatus: string;
  streamRetryCount: number;
  memoryStatus: string;
  authorizationHint: string;
  error: string;
  pendingAnswers: Record<string, string>;
  activeStatus: string;
  labels: Record<string, string>;
};

export type AgentHost = Record<string, any>;
