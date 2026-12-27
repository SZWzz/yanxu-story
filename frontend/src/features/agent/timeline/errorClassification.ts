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
  if (kind === 'context_overflow') return '本轮对话上下文已超出模型上限，请压缩上下文后重试。';
  if (kind === 'rate_limited') return '模型服务繁忙，请稍后重试。';
  if (kind === 'timeout') return '模型服务超时，请稍后重试。';
  if (kind === 'provider_config' && (raw.includes('provider=') || raw.includes('诊断：'))) {
    return '模型服务暂不可用，请检查模型连接后重试。';
  }
  return raw;
}
