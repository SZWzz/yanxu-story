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
