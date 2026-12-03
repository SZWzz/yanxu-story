import type { ReactNode } from 'react';

import { useCapability, useLicensingStore } from '../../state/licensing';

export const CAPABILITY_LABELS: Record<string, string> = {
  'agent.plans': '执行计划',
  'agent.child_runs': '子代理',
  'agent.long_tasks': '长任务',
  'agent.memory': '长期记忆',
  'retrieval.local_rag': '本地检索',
  'tools.mcp': '外部工具（MCP）',
  'knowledge.cross_project': '跨项目知识库',
};

export function capabilityLabel(feature: string): string {
  return CAPABILITY_LABELS[feature] ?? feature;
}

/**
 * 能力被锁时显示**为什么**，且明确"数据不受影响"。
 * 只有闸门开启且当前 license 不含这项能力才会渲染；闸门关闭时它什么都不做。
 */
export function CapabilityNotice({ feature }: { feature: string }) {
  const status = useLicensingStore((state) => state.status);
  const error = useLicensingStore((state) => state.error);
  const label = capabilityLabel(feature);
  const state = status?.state ?? 'none';
  const reason =
    error
      ? '授权状态读取失败，重新打开设置页可再试一次。'
      : state === 'invalid'
        ? '本机的授权文件无法验证（不是过期：买断没有到期时间）。'
        : '本机还没有安装买断授权。';
  return (
    <section
      role="status"
      data-testid={`capability-locked-${feature}`}
      className="space-y-2 rounded-panel border border-line bg-surface px-4 py-3 text-ui"
    >
      <h3 className="font-semibold text-ink">「{label}」需要买断授权</h3>
      <p className="text-ink-2">{reason}</p>
      <p className="text-ink-2">
        免费档仍可写作、导出、备份与查看已有内容；被锁的只是这项自动化能力。
        在「设置 → 关于 → 授权」里可以查看当前状态与授权文件位置。
      </p>
    </section>
  );
}

/** 包一层：允许时渲染 children，不允许时渲染说明（入口保持可见）。 */
export function CapabilityGate({ feature, children }: { feature: string; children: ReactNode }) {
  const allowed = useCapability(feature);
  if (allowed) return <>{children}</>;
  return <CapabilityNotice feature={feature} />;
}
