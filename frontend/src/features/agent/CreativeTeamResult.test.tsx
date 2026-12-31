import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { applyEvent, emptyProjection } from '../../domain/agentStream';
import { useChildInspectorStore } from '../../state/childInspector';
import { useCreativeHandoff } from '../../state/creativeHandoff';
import { CreativeTeamResult } from './CreativeTeamResult';

it('opens the exact comparison and only follows up on a real contribution', () => {
  const open = vi.fn();
  const report = {
    status: 'partial', note: '1 份意见 · 1 位未完成', sandbox_id: 'sbx_7', chapter_id: 'c',
    members: [
      { role: '人物顾问', status: 'succeeded', child_run_id: 'a', reason: '作者点名', model: 'book-test' },
      { role: '线索顾问', status: 'cancelled', child_run_id: 'b', error: '已取消' },
    ],
  };
  const state = applyEvent(emptyProjection(), { sequence: 1, type: 'creative_team_settled', turn_id: 't',
    payload: { creative_team_result: report } });
  const turn = state.turns.t;
  expect(turn.context?.creative_team_result).toEqual(report);
  render(<CreativeTeamResult projectId="p" sessionId="s" turn={turn} onOpenAppLink={open} />);
  expect(screen.queryByRole('button', { name: /查看协作结果/ })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '对比走向' }));
  expect(useCreativeHandoff.getState().pending).toEqual({ kind: 'comparison', projectId: 'p', chapterId: 'c', sandboxId: 'sbx_7' });
  expect(open).toHaveBeenCalledTimes(1);
  expect(screen.getByText(/已取消/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: /调用.*线索顾问/ })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: /调用.*人物顾问/ }));
  expect(useChildInspectorStore.getState().selected).toEqual({ projectId: 'p', sessionId: 's', turnId: 't', childRunId: 'a' });
});
