import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { useAgentStore } from '../../../state/agent';
import { AnswerFooter } from './AnswerCard';

it('只带本轮选中的原句，讨论到正式请求须由作者再发送', () => {
  const text = '女儿把包挂起来。别的方向。';
  const onOpenAppLink = vi.fn();
  const agent = useAgentStore.getState();
  agent.setDraft('s', '我还在写');
  render(<li data-turn="t"><p data-testid="answer-body">{text}</p>
    <AnswerFooter projectId="p" sessionId="s" turnId="t" text={text} prompt="聊聊想法" attemptId={null}
      initialFeedback={null} sources={[]} canFollowUp canRegenerate={false} onRegenerate={vi.fn()} onOpenAppLink={onOpenAppLink} /></li>);
  const range = document.createRange();
  const node = screen.getByTestId('answer-body').firstChild!;
  range.setStart(node, 0);
  range.setEnd(node, 8);
  window.getSelection()!.removeAllRanges();
  window.getSelection()!.addRange(range);
  fireEvent.click(screen.getByRole('button', { name: '带到蓝图' }));
  expect(useAgentStore.getState().composerRequest).toBeNull();
  expect((screen.getByLabelText('带入的原句') as HTMLTextAreaElement).value).toBe('女儿把包挂起来。');
  fireEvent.click(screen.getByRole('button', { name: '拟定全书大纲' }));
  const request = useAgentStore.getState().composerRequest!;
  expect(request.text).toContain('只拟定全书大纲');
  expect(request.text).toContain('女儿把包挂起来。');
  expect(request.text).not.toContain('别的方向');
  expect(request.preserveDraft).toBe(true);
  expect(useAgentStore.getState().drafts.s).toBe('我还在写');
  expect(onOpenAppLink).not.toHaveBeenCalled();
});
