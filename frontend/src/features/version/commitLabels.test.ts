import { describe, expect, it } from 'vitest';

import { humanCommitMessage } from './commitLabels';

describe('humanCommitMessage', () => {
  it('removes the agent-operation suffix the server appends for traceability', () => {
    const raw =
      '第5条收尾：坑口不再掏出玉佩，改为隔着衣襟按实 '
      + '[agent-operation:agent_session_8396be71694f46cfbb819a6fa6590ec9:agent_turn_6ceb6e365f96447a89e7fe3343dc1b45:call_req_azp104_0:c57fcc9f366c23ab]';
    expect(humanCommitMessage(raw)).toBe('第5条收尾：坑口不再掏出玉佩，改为隔着衣襟按实');
  });

  it('removes document-operation suffixes too', () => {
    expect(
      humanCommitMessage('同步规则文档 [document-operation:doc_1:rev_2]'),
    ).toBe('同步规则文档');
  });

  it('keeps brackets that are part of the author’s sentence', () => {
    expect(humanCommitMessage('补一句说明「某某道」是册上占位（道无名字）')).toBe(
      '补一句说明「某某道」是册上占位（道无名字）',
    );
  });

  it('never renders an empty title', () => {
    expect(humanCommitMessage('')).toBe('未记录的改动');
    expect(humanCommitMessage('   ')).toBe('未记录的改动');
    expect(humanCommitMessage('[agent-operation:only_a_suffix]')).toBe(
      '[agent-operation:only_a_suffix]',
    );
  });
});

it('显示内置的修改说明，保留作者自己的标题', () => {
  expect(humanCommitMessage('Agent 已确认的故事变更 [agent-operation:op]')).toBe('助手已确认的设定修改');
  expect(humanCommitMessage('作者确认采用故事变更集')).toBe('已采用一组故事资料修改');
  expect(humanCommitMessage('作者确认的故事变更')).toBe('已确认故事资料修改');
  expect(humanCommitMessage('作者采用资料候选')).toBe('已采用资料建议');
  expect(humanCommitMessage('作者采用资料候选（candidate_abcdef0123）')).toBe('已采用资料建议');
  expect(humanCommitMessage('作者采用资料候选（改成妹妹先到）')).toBe('作者采用资料候选（改成妹妹先到）');
});
