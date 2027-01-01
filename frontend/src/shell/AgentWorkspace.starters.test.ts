import { describe, expect, it, vi } from 'vitest';

import { AGENT_WORKFLOW_PRESETS } from '../features/agent/workflowPresets';
import {
  starterContext,
  submitWorkflowStarter,
  type PreviewOutcome,
  type WorkflowStarterAgent,
} from './AgentWorkspace';

/**
 * 2026-12-12：首页「可以从这里开始」的两张写作卡点一下就直接开跑。
 *
 * 有一条不能绕过的规矩：**选工作流的回合要先有上下文预览**。服务端对这类回合要求
 * 带上 `context_preparation_id`，否则会以 `waiting_user` 结束，界面显示"准备未完成"
 * ——看起来像失败。所以顺序必须是 预览 → 拿 preparation_id → 再提交。
 */

function fakeAgent(outcome = 'accepted'): WorkflowStarterAgent & { calls: string[] } {
  const calls: string[] = [];
  return {
    calls,
    setWorkflow: vi.fn((workflow) => { calls.push(`workflow:${workflow}`); }),
    submit: vi.fn(async (_projectId, _sessionId, _selection, contextSelection, _archives, options) => {
      calls.push(`submit:${contextSelection?.contextPreparationId ?? 'no-prep'}:${options?.submittedContent ?? ''}`);
      return outcome;
    }),
  } as WorkflowStarterAgent & { calls: string[] };
}

const previewOk = async (): Promise<PreviewOutcome> => ({
  kind: 'ok',
  preparationId: 'prep-1',
  fingerprint: 'fp-1',
});

describe('首页起步卡片的提交', () => {
  const write = AGENT_WORKFLOW_PRESETS.find((preset) => preset.id === 'continue_chapter')!;
  const review = AGENT_WORKFLOW_PRESETS.find((preset) => preset.id === 'continuity_check')!;

  it('先预览上下文，再带着 preparation_id 提交整段提示词', async () => {
    const agent = fakeAgent();

    const outcome = await submitWorkflowStarter(agent, 'alpha', 'sess-1', write, previewOk);

    expect(outcome).toEqual({ kind: 'started' });
    expect(agent.calls).toEqual([
      'workflow:continue_chapter',
      `submit:prep-1:${write.prompt}`,
    ]);
  });

  it('写章节与审校用各自的场景', () => {
    expect(starterContext(write)).toMatchObject({ scene: 'chapter_generation', knowledge_mode: 'inherit' });
    expect(starterContext(review)).toMatchObject({ scene: 'continuity_review', knowledge_mode: 'author' });
  });

  it('预览失败就不提交——省得服务端以 waiting_user 拒掉', async () => {
    const agent = fakeAgent();

    const outcome = await submitWorkflowStarter(agent, 'alpha', 'sess-1', write, async () => ({
      kind: 'failed',
      reason: 'context_unavailable',
    }));

    expect(outcome).toEqual({ kind: 'prepare-failed', reason: 'context_unavailable' });
    expect(agent.submit).not.toHaveBeenCalled();
  });

  it('提交被拒时把原因带回来，会话本身留着', async () => {
    const agent = fakeAgent('unauthorized');

    const outcome = await submitWorkflowStarter(agent, 'alpha', 'sess-1', write, previewOk);

    expect(outcome).toEqual({ kind: 'submit-failed', reason: 'unauthorized' });
  });

  it('预览期间作者已换会话或开始手写，不设置工作流也不提交', async () => {
    const agent = fakeAgent();
    let current = true;
    const pending = submitWorkflowStarter(agent, 'alpha', 'sess-1', write, previewOk, () => current);
    current = false;
    expect(await pending).toEqual({ kind: 'cancelled' });
    expect(agent.calls).toEqual([]);
  });

  it('预览异常可重试，提交后失联则按结果未知处理', async () => {
    const agent = fakeAgent();
    const failed = await submitWorkflowStarter(agent, 'alpha', 'sess-1', write, async () => {
      throw new Error('offline');
    });
    expect(failed).toEqual({ kind: 'prepare-failed', reason: 'failed' });
    expect(agent.calls).toEqual([]);
    vi.mocked(agent.submit).mockRejectedValueOnce(new Error('offline'));
    expect(await submitWorkflowStarter(agent, 'alpha', 'sess-1', write, previewOk))
      .toEqual({ kind: 'submit-failed', reason: 'outcome-unknown' });
  });
});
