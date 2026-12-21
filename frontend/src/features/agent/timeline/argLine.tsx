/**
 * 审批参数的一行（2026-11-23 审计 P3-1）。
 *
 * 从 `Timeline.tsx` 搬出来：`ArgLine` 与它依赖的折叠阈值、动作文案。
 * 审批卡与工具详情都用它。
 */

import { useId, useState } from 'react';

export function relativeFromNow(iso: string, now = Date.now()): string {
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return '过期时间无法解析';
  const seconds = Math.round((then - now) / 1000);
  if (seconds <= 0) return '已经过期';
  if (seconds < 60) return `${seconds} 秒后过期`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} 分钟后过期`;
  return `${Math.round(minutes / 60)} 小时后过期`;
}

/** 超过这个长度的字符串参数收着，给展开出口；短的就直接排。 */
export const ARG_FOLD = 120;
export const isLongString = (value: unknown): value is string => typeof value === 'string' && value.length > ARG_FOLD;

const ARG_FIELD_LABELS: Record<string, string> = {
  content: '正文内容',
  instruction: '指令说明',
  summary: '内容摘要',
  reason: '修改原因',
  description: '详细说明',
  prompt: '提示词',
  objective: '目标内容',
  diff: '变更差异',
};

export function ArgLine({ label, value }: { label: string; value: string }) {
  const [open, setOpen] = useState(false);
  const bodyId = `approval-arg-body-${useId().replace(/:/g, '')}`;
  const displayLabel = ARG_FIELD_LABELS[label] ?? label;
  return (
    <span className="flex flex-col gap-1">
      <span className="text-ink-2">
        {displayLabel}（{value.length} 字）
      </span>
      <button
        type="button"
        onClick={() => setOpen((opened) => !opened)}
        aria-expanded={open}
        aria-controls={bodyId}
        className="self-start text-meta text-ink-2 underline"
      >
        {open ? '收起完整正文' : '展开完整正文'}
      </button>
      {open ? (
        <span id={bodyId} data-testid={`approval-arg-${label}`} className="whitespace-pre-wrap text-ink-2">
          {value}
        </span>
      ) : null}
    </span>
  );
}

export const APPROVAL_ACTION_LABELS: Record<string, string> = {
  apply_patch: '修改文件',
  create_story_audit: '执行连续性检查',
  create_story_delivery: '生成交付稿',
  create_story_narrative_run: '启动故事创作任务',
  create_story_setting_run: '启动设定生成任务',
  forget_agent_memory: '删除 Agent 记忆',
  install_attached_skill_archive: '安装 Agent 技能',
  manage_skill: '修改 Agent 技能',
  run_bash: '运行命令',
  stage_blueprint_proposal: '暂存蓝图修改',
  write_chapter: '写入章节',
  write_document: '写入文稿',
  write_file: '写入文件',
  write_material_change: '修改故事资料',
  propose_agent_memory: '暂存记忆候选',
};
