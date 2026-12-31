import type { AgentEventPayload } from '../../../domain/agentStream';
import { resolveToolLabel, STORY_TOOL_LABELS, toolDisplayLabel, type ToolChipIconKind } from './toolLabels';
export { toolDisplayLabel, type ToolChipIconKind };

/**
 * 回合事件 → 可渲染结构的纯函数（2026-11-23 审计 P3-1）。
 *
 * 从 `Timeline.tsx` 搬出来：这些函数不碰 React，只把 `AgentEventPayload[]`
 * 折成工具调用、思考文本、搜索来源与摘要。搬出来之后 `Timeline` 只剩渲染。
 */

export interface ExecutionCall {
  key: string;
  toolName: string;
  status: string;
  sequence: number;
  steps: ExecutionStep[];
  args: Record<string, unknown>;
  result: unknown;
  /** Bounded display strings from an archived child. Never treated as a live tool payload. */
  preview?: { input?: string; output?: string; artifact?: string };
}

export interface ExecutionStep {
  sequence: number;
  label: string;
  createdAt: string | null;
}

const TOOL_EVENT_TYPES = new Set(['tool_requested', 'tool_finished', 'approval_required']);
const CODING_TOOL_NAMES = new Set(['read_file', 'write_file', 'apply_patch', 'run_bash', 'git_status', 'git_diff']);

export function recordValue(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {};
}

export function displayValue(value: unknown, maxLength = 500): string {
  return typeof value === 'string' ? value.trim().slice(0, maxLength) : '';
}

export function stringValue(value: unknown, maxLength = 80_000): string {
  return typeof value === 'string' ? value.slice(0, maxLength) : '';
}

export function executionStep(event: AgentEventPayload): ExecutionStep {
  const payload = event.payload ?? {};
  let label = '操作状态已更新';
  if (event.type === 'tool_requested') label = '已请求使用工具';
  else if (event.type === 'approval_required') label = '等待作者确认';
  else if (event.type === 'tool_finished') {
    const succeeded = event.status === 'succeeded' || payload.outcome === 'success';
    const failed = event.status === 'failed' || payload.outcome === 'failed';
    label = succeeded ? '操作已完成' : failed ? '操作失败' : '操作结束，结果未知';
  }
  return {
    sequence: event.sequence,
    label,
    createdAt: typeof event.created_at === 'string' ? event.created_at : null,
  };
}

export function appendExecutionStep(steps: ExecutionStep[], step: ExecutionStep): ExecutionStep[] {
  if (steps.some((current) => current.sequence === step.sequence)) return steps;
  return [...steps, step].sort((left, right) => left.sequence - right.sequence);
}

export function executionCalls(events: AgentEventPayload[]): ExecutionCall[] {
  const calls = new Map<string, ExecutionCall>();
  for (const event of events) {
    if (!TOOL_EVENT_TYPES.has(event.type)) continue;
    const payload = event.payload ?? {};
    const step = executionStep(event);
    if (event.type === 'approval_required') {
      const approvals = Array.isArray(payload.approvals) ? payload.approvals : [];
      for (const [index, raw] of approvals.entries()) {
        if (!raw || typeof raw !== 'object') continue;
        const approval = raw as Record<string, unknown>;
        const callId = typeof approval.tool_call_id === 'string' ? approval.tool_call_id : '';
        const key = callId || `approval:${event.sequence}:${index}`;
        const existing = calls.get(key);
        calls.set(key, {
          key,
          toolName: typeof approval.tool_name === 'string' ? approval.tool_name : '工具操作',
          status: '等待确认',
          sequence: existing?.sequence ?? event.sequence,
          steps: appendExecutionStep(existing?.steps ?? [], step),
          args: recordValue(approval.args),
          result: existing?.result,
        });
      }
      continue;
    }
    const callId = typeof payload.tool_call_id === 'string' ? payload.tool_call_id : '';
    const key = callId || `${event.type}:${event.sequence}`;
    const existing = calls.get(key);
    const toolName = typeof payload.tool_name === 'string' ? payload.tool_name : existing?.toolName ?? '工具操作';
    const succeeded = event.type === 'tool_finished'
      && (event.status === 'succeeded' || payload.outcome === 'success');
    const failed = event.type === 'tool_finished'
      && (event.status === 'failed' || payload.outcome === 'failed');
    calls.set(key, {
      key,
      toolName,
      status: succeeded ? '已完成' : failed ? '失败' : event.type === 'tool_requested' ? '执行中' : existing?.status ?? '状态未知',
      sequence: existing?.sequence ?? event.sequence,
      steps: appendExecutionStep(existing?.steps ?? [], step),
      args: recordValue(payload.args ?? existing?.args),
      result: event.type === 'tool_finished' ? payload.result : existing?.result,
    });
  }
  return [...calls.values()].sort((left, right) => left.sequence - right.sequence);
}

export type SearchSource = { label: string; detail?: string; href?: string };

export function thinkingText(events: AgentEventPayload[]): string {
  const chunks = events
    .filter((event) => event.type === 'assistant_thinking_delta')
    .sort((left, right) => left.sequence - right.sequence)
    .map((event) => stringValue(event.payload?.thinking_delta, 80_000));
  let remaining = 80_000;
  let text = '';
  for (const chunk of chunks) {
    if (remaining <= 0) break;
    const accepted = chunk.slice(0, remaining);
    text += accepted;
    remaining -= accepted.length;
  }
  // Some provider turns send only a whitespace reasoning delta. Keep genuine
  // text exactly as received, but treat whitespace-only output as no content
  // so the disclosure can keep its waiting indicator instead of an empty rail.
  return text.trim() ? text : '';
}

export function isSearchCall(call: ExecutionCall): boolean {
  return /search/i.test(call.toolName);
}

export function isCodingCall(call: ExecutionCall): boolean {
  return CODING_TOOL_NAMES.has(call.toolName.toLowerCase());
}

export function searchQuery(call: ExecutionCall): string {
  return displayValue(
    call.args.query ?? call.args.q ?? call.args.search_query ?? call.args.keyword ?? call.args.pattern ?? call.args.topic,
    500,
  );
}

export function safeHttpHref(value: unknown): string | undefined {
  const raw = displayValue(value, 2_000);
  if (!raw) return undefined;
  try {
    const parsed = new URL(raw);
    return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? parsed.href : undefined;
  } catch {
    return undefined;
  }
}

export function searchSources(value: unknown): SearchSource[] {
  let result = value;
  if (typeof result === 'string') {
    try {
      result = JSON.parse(result);
    } catch {
      return [];
    }
  }
  const root = recordValue(result);
  const rows = Array.isArray(result)
    ? result
    : ['sources', 'results', 'matches', 'items'].flatMap((key) => Array.isArray(root[key]) ? root[key] as unknown[] : []);
  const seen = new Set<string>();
  return rows.slice(0, 12).flatMap((item): SearchSource[] => {
    const source = recordValue(item);
    const href = safeHttpHref(source.url ?? source.href ?? source.link);
    const path = displayValue(source.path ?? source.note_path, 400);
    const label = displayValue(source.title ?? source.label ?? source.name, 300) || path || displayValue(source.url, 300);
    if (!label || seen.has(label)) return [];
    seen.add(label);
    const line = typeof source.line === 'number' ? `第 ${source.line} 行` : '';
    const detail = displayValue(source.domain ?? line, 180) || line || undefined;
    return [{ label, ...(detail ? { detail } : {}), ...(href ? { href } : {}) }];
  });
}

export function answerSources(events: AgentEventPayload[]): SearchSource[] {
  const seen = new Set<string>();
  return executionCalls(events)
    .filter((call) => isSearchCall(call) && call.status === '已完成')
    .flatMap((call) => searchSources(call.result))
    .filter((source) => {
      const key = source.href ?? source.label;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    })
    .slice(0, 12);
}

export function codingSummary(call: ExecutionCall): { primary: string; secondary: string; mono: boolean } {
  const name = call.toolName.toLowerCase();
  const path = displayValue(call.args.path ?? call.args.file_path ?? call.args.target, 400);
  if (name === 'read_file') return { primary: 'Read', secondary: path, mono: true };
  if (name === 'write_file' || name === 'apply_patch') return { primary: 'Edit', secondary: path, mono: true };
  if (name === 'run_bash') return { primary: 'Run', secondary: displayValue(call.args.command, 400), mono: true };
  if (name === 'git_diff') return { primary: 'Diff', secondary: path, mono: true };
  if (name === 'git_status') return { primary: 'Git', secondary: path, mono: true };
  return { primary: call.toolName, secondary: path, mono: Boolean(path) };
}

export function runningActivityLabel(events: AgentEventPayload[]): string {
  const ordered = [...events].sort((left, right) => left.sequence - right.sequence);
  let latestRunStartSequence: number | null = null;
  for (const event of ordered) {
    if (event.type === 'run_started' || event.type === 'run_retry') {
      latestRunStartSequence = event.sequence;
    }
  }
  const activeEvents = latestRunStartSequence === null
    ? ordered
    : ordered.filter((event) => event.sequence >= latestRunStartSequence!);
  const calls = executionCalls(activeEvents);
  const activeCall = [...calls].reverse().find((call) => call.status === '执行中' || call.status === '等待确认');
  if (activeCall) {
    if (activeCall.status === '等待确认') return '正在运行 · 等待你确认';
    return `正在运行 · ${resolveToolLabel(activeCall.toolName).running}`;
  }
  const hasAnswer = activeEvents.some(
    (event) =>
      event.type === 'assistant_message_delta'
      && typeof event.payload?.text_delta === 'string'
      && event.payload.text_delta.length > 0,
  );
  if (hasAnswer) return '正在运行 · 正在生成回答';
  const hasThinking = activeEvents.some((event) => event.type === 'assistant_thinking_delta');
  if (hasThinking) return '正在运行 · 正在思考';
  return '正在运行';
}

export function toolChipSummary(call: ExecutionCall): { icon: ToolChipIconKind; label: string; detail: string; mono: boolean } {
  const known = STORY_TOOL_LABELS[call.toolName];
  const resolved = resolveToolLabel(call.toolName);
  if (isSearchCall(call)) {
    const query = searchQuery(call);
    return {
      icon: 'search',
      label: resolved.label,
      detail: query || resolved.detail,
      mono: false,
    };
  }
  if (call.toolName === 'delegate_readonly_analysis') {
    return { icon: 'tool', label: '委派', detail: '分析助手', mono: false };
  }
  if (call.toolName === 'delegate_staged_task') {
    return { icon: 'tool', label: '委派', detail: '写作助手（草案/提案）', mono: false };
  }
  if (isCodingCall(call)) {
    const summary = codingSummary(call);
    const labels: Record<string, string> = {
      Read: '读取', Edit: '编辑', Run: '运行', Diff: '差异', Git: '查看',
    };
    const icons: Record<string, ToolChipIconKind> = {
      Read: 'read', Edit: 'write', Run: 'run', Diff: 'read', Git: 'read',
    };
    return {
      icon: icons[summary.primary] ?? 'tool',
      label: labels[summary.primary] ?? resolved.label,
      detail: summary.secondary || resolved.detail,
      mono: Boolean(summary.secondary),
    };
  }
  const argDetail = displayValue(
    call.args.path
      ?? call.args.file_path
      ?? call.args.target
      ?? call.args.title
      ?? call.args.name
      ?? call.args.slug
      ?? call.args.chapter_id
      ?? call.args.entity_id
      ?? call.args.query
      ?? call.args.keyword,
    240,
  );
  if (known || call.toolName) {
    return {
      icon: resolved.icon ?? 'tool',
      label: resolved.label,
      detail: argDetail ? `${resolved.detail} · ${argDetail}` : resolved.detail,
      mono: false,
    };
  }
  return { icon: 'tool', label: '调用', detail: '调用工具', mono: false };
}

export interface MemoryScopeNotice {
  withheld: number;
  unjudged: number;
  reason: string;
}

/**
 * 本轮被挡的记忆。
 *
 * `memory_scope` 事件只在有东西被挡时才有内容；作者看不到它，就分不清
 * "这条记忆没生效"和"这条记忆不存在"。
 */
export function memoryScopeNotice(events: AgentEventPayload[]): MemoryScopeNotice | null {
  const latest = [...events].reverse().find((event) => event.type === 'memory_scope');
  if (!latest) return null;
  const payload = recordValue(latest.payload);
  const withheld = Array.isArray(payload.withheld) ? payload.withheld : [];
  const unjudged = typeof payload.unjudged_prose === 'number' ? payload.unjudged_prose : 0;
  if (withheld.length + unjudged <= 0) return null;
  const first = withheld[0] && typeof withheld[0] === 'object'
    ? withheld[0] as Record<string, unknown>
    : {};
  const reason = typeof first.reason === 'string' && first.reason.trim()
    ? first.reason.trim()
    : unjudged > 0
      ? '缺少可核对的资料来源'
      : '视角范围';
  return { withheld: withheld.length, unjudged, reason };
}
