/**
 * 生成跨重试稳定的幂等操作 ID；优先使用 Web Crypto `randomUUID`，受限环境回退为时间戳加随机串。
 */
export function newOperationId(): string {
  return globalThis.crypto?.randomUUID?.() ?? `op_${Date.now()}_${Math.random().toString(16).slice(2)}`;
}
