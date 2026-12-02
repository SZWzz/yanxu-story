import type { AgentWorkflow } from '../../services/agent';

export interface AgentWorkflowPreset {
  id: Exclude<AgentWorkflow, '' | 'rewrite_selection'>;
  title: string;
  description: string;
  hint: string;
  prompt: string;
}

/** The same guided tasks appear in the slash menu and on the empty home screen. */
export const AGENT_WORKFLOW_PRESETS: readonly AgentWorkflowPreset[] = [
  {
    id: 'continue_chapter',
    title: '按蓝图写章节',
    description: '先读章节蓝图和相关设定，再起草正文',
    hint: '先读蓝图与现有正文；未指定章节时会先确认',
    prompt: '按目标章节蓝图起草正文。先读取这章蓝图、现有正文和相关设定。若没有指定章节，先问我，不要猜。正文为空时起草完整章节；已有正文时从结尾续写，不重写前文。先把章纲卡片串成因果顺序：前一场的选择或结果要推动下一场，整章围绕同一条目标或压力变化展开，不能把互不相关的场景并排拼接。若蓝图本身缺少必要连接，先指出断点，不要用转场词掩盖。完成后对照蓝图检查关键节点与场景承接，把正文作为可审阅成果交给我，不直接写入正典。',
  },
  {
    id: 'continuity_check',
    title: '审校并修订章节',
    description: '先列问题和依据，再按我的选择继续修订',
    hint: '先给出问题和改法；我确认后再逐条修订',
    prompt: '审校当前章节。先读取蓝图、正文和相关设定，按优先级列出问题、原文依据和具体修改建议。这一轮只给审校报告，不改正文也不写入正典；等我选好要处理的部分，再继续修订。若没有指定章节，先问我。',
  },
  {
    id: 'canon_completion',
    title: '补全正典设定',
    description: '查找资料缺口，整理成可审阅的设定提案',
    hint: '根据已有资料提出最多三条补全建议，等我确认',
    prompt: '检查项目现有正典资料，先读取相关的人物、关系、世界规则、地点或资料文档。只根据已有信息找值得补全的缺口，最多整理三条待审提案，并说明依据和提案编号。使用提案机制暂存，不直接写入或采纳；信息不足时先问我。',
  },
];
