/**
 * 提交消息的人类化（2026-12-13 前端评审 P1）。
 *
 * 服务器把"哪次 Agent 调用产生了这次写入"作为可追溯信息追加在消息末尾：
 *
 *   第5条收尾：坑口不再掏出玉佩，改为隔着衣襟按实 [agent-operation:agent_session_…:agent_turn_…:call_…]
 *
 * 这条尾巴对排查有用，对作者是噪声：版本页的标题会被撑破，读起来像给工程师看的
 * 日志。原始消息不丢 —— 显示层剥掉机器后缀，完整值留在 `title` 里，复制即可。
 */

const MACHINE_SUFFIX = /\s*\[(?:agent|document|story)-operation:[^\]]*\]\s*$/u;

/** 转换系统自带的标题和机器后缀。原记录仍用于核对操作，保留作者填写的说明。 */
export function humanCommitMessage(message: string): string {
  const trimmed = String(message ?? '').trim();
  if (!trimmed) return '未记录的改动';
  const withoutMachineSuffix = trimmed.replace(MACHINE_SUFFIX, '').trim();
  switch (withoutMachineSuffix) {
    case 'Agent 已确认的故事变更': return '助手已确认的设定修改';
    case '作者确认采用故事变更集': return '已采用一组故事资料修改';
    case '作者确认的故事变更': return '已确认故事资料修改';
    case '作者采用资料候选': return '已采用资料建议';
  }
  if (/^作者采用资料候选（(?:proposal|candidate)_[a-zA-Z0-9_-]+）$/u.test(withoutMachineSuffix)) {
    return '已采用资料建议';
  }
  return withoutMachineSuffix || trimmed;
}
