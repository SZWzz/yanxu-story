import type { ModelSummary } from '../../components/ui/PromptBar';
import type { ModelSettings, SettingsStatus } from '../../state/settings';

/**
 * 「读到了但没配」「还没读到」「读失败了」「要登录」是四件不同的事，必须说四句话。
 *
 * 这一格原本是 `models={[]}` 一个字面量 —— 于是无论服务端配没配，界面都写「未配置模型」。
 * 判据按服务端真形状来（空 vault 实测 `status:"offline"`、`model:""`），不靠"有没有数组"。
 *
 * 2026-12-14：显示名去掉 `provider/` 前缀。模型格只有 120–192px，`deepseek/` 把真正
 * 区分模型的那半截挤没了；完整 id 留在 `fullLabel`，由 tooltip 与读屏标签使用。
 */
export function modelSummaryOf(status: SettingsStatus, settings: ModelSettings | null): ModelSummary {
  if (status === 'unauthorized') return { label: '需要登录才能读取模型配置', tone: 'warn', shortLabel: '需登录' };
  if (status === 'failed') return { label: '读取模型配置失败，可在设置里重试', tone: 'error', shortLabel: '读取失败' };
  if (status !== 'ready' || settings === null) return { label: '模型配置读取中…', tone: 'neutral', loading: true };
  if (settings.status === 'offline' || settings.model.trim() === '') return { label: '未配置模型', tone: 'warn', shortLabel: '未配置' };
  const short = settings.model.split('/').filter(Boolean).pop() ?? settings.model;
  return { label: short, fullLabel: settings.model, tone: 'ok' };
}
