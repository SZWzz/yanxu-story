import { authorErrorDetail } from '../../../lib/authorLabels';

export type TurnFailureKind =
  | 'context_overflow'
  | 'rate_limited'
  | 'timeout'
  | 'provider_config'
  | 'conflict'
  | 'other';

const PROVIDER_CONFIG_CODES = new Set([
  'provider_unavailable',
  'provider_not_configured',
  'provider_auth',
  'provider_config_invalid',
]);

export function classifyTurnFailure(code: string | null | undefined): TurnFailureKind {
  const value = String(code ?? '').trim();
  if (value === 'provider_context_overflow') return 'context_overflow';
  if (value === 'provider_rate_limited') return 'rate_limited';
  if (value === 'provider_timeout') return 'timeout';
  if (value === 'agent_state_conflict' || value === 'agent_preparation_conflict') return 'conflict';
  if (PROVIDER_CONFIG_CODES.has(value)) return 'provider_config';
  return 'other';
}

export function isProviderConfigFailure(code: string | null | undefined): boolean {
  return classifyTurnFailure(code) === 'provider_config';
}

export function formatTurnFailureMessage(code: string | null | undefined, message: string | null | undefined): string {
  const kind = classifyTurnFailure(code);
  const raw = String(message ?? '');
  if (kind === 'context_overflow') return '对话和参考资料超出了模型一次能读的长度，请先整理对话再重试。';
  if (kind === 'rate_limited') return '模型服务繁忙，请稍后重试。';
  if (kind === 'timeout') return '模型服务超时，请稍后重试。';
  if (kind === 'conflict') return '任务记录有变化，无法安全继续。请核对已完成的修改，再发一条新消息。';
  if (code === 'provider_invalid_output') {
    const reason = raw.replace(/（诊断：[^）]*）\s*$/, '').trim();
    return authorErrorDetail(reason || code);
  }
  const hasDiagnostic = raw.includes('provider=') || raw.includes('诊断：');
  if (code === 'agent_failed' && hasDiagnostic) {
    return '助手未能完成任务，暂时没有可确认的回答。';
  }
  if (kind === 'provider_config' && hasDiagnostic) {
    return '模型服务暂不可用，请检查模型连接后重试。';
  }
  return raw ? authorErrorDetail(raw) : '';
}
