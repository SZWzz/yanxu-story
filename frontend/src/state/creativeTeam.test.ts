import { afterEach, expect, it } from 'vitest';
import { useAgentStore } from './agent';
import { hasCreativeTeamIntent, inviteBranchTeam } from './creativeTeam';

afterEach(() => useAgentStore.setState({ composerRequest: null }));

it('ignores quoted invitations, titles and fenced examples without hiding explicit team choices', () => {
  const sample = '请翻译“请@晚风 拟定蓝图”与《两位助手的意见》。\n```\n@小雪 参与\n```';
  expect(hasCreativeTeamIntent(sample, { mode: 'auto' })).toBe(false);
  expect(hasCreativeTeamIntent(sample + '\n请@阿成 分析', { mode: 'auto' })).toBe(true);
  expect(hasCreativeTeamIntent(sample, { mode: 'auto', count: 2 })).toBe(true);
  expect(hasCreativeTeamIntent(sample, { mode: 'selected' })).toBe(true);
  expect(hasCreativeTeamIntent(sample, { mode: 'solo' })).toBe(true);
});

it('distinguishes selected material labels from invitations without losing other instructions', () => {
  const refs = [{ label: '第一章' }, { label: '第一章 顾问的来信' }, { label: '晚风[1].*' }];
  const auto = (text: string) => hasCreativeTeamIntent(text, { mode: 'auto' }, refs);
  expect(auto('@第一章 顾问的来信 核对上下章')).toBe(false);
  expect(auto('比较＠晚风[1].*、@第一章 顾问的来信。')).toBe(false);
  expect(auto('@第一章 @第一章')).toBe(false);
  expect(auto('@第一章老师 你看呢')).toBe(true);
  expect(auto('@第一章 @晚风 你看呢')).toBe(true);
  expect(auto('让两位助手核对 @第一章')).toBe(true);
  expect(auto('@第一章 请生成大纲')).toBe(true);
  expect(auto('@第一章 @未选择的资料')).toBe(true);
  expect(hasCreativeTeamIntent('@第一章', { mode: 'selected', custom_agent_ids: ['x'] }, refs)).toBe(true);
  expect(hasCreativeTeamIntent('@第一章', { mode: 'solo' }, refs)).toBe(true);
  expect(hasCreativeTeamIntent('@第一章', { mode: 'auto', exclude_agent_ids: ['x'] }, refs)).toBe(true);
});

it('binds a branch invitation to exactly the pending blueprint prefill, never the original draft', () => {
  const { prefillComposer } = useAgentStore.getState();
  prefillComposer('父亲问还要不要添饭。', {
    preserveDraft: true, targetSessionId: 's',
    blueprintTarget: { projectId: 'a', chapter: { id: 'c', title: '晚饭' } },
  });
  const original = useAgentStore.getState().composerRequest;
  expect(inviteBranchTeam('b', 's', 'c')).toBe(false);
  expect(inviteBranchTeam('a', null, 'c')).toBe(false);
  expect(inviteBranchTeam('a', 's', 'd')).toBe(false);
  expect(useAgentStore.getState().composerRequest).toBe(original);
  const ref = { graph_id: 'g', revision: 2, route_id: 'r', node_ids: ['n'] };
  expect(inviteBranchTeam('a', 's', 'c', ref)).toBe(true);
  ref.node_ids.push('changed');
  expect(useAgentStore.getState().composerRequest).toMatchObject({
    preserveDraft: true, creativeTeam: { mode: 'selected', independent_branches: true, graph_ref: { node_ids: ['n'] } },
  });
  prefillComposer('另一个问题');
  expect(useAgentStore.getState().composerRequest?.creativeTeam).toBeUndefined();
});
