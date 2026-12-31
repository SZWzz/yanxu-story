import { describe, expect, it } from 'vitest';

import { memoryScopeNotice, runningActivityLabel, toolChipSummary } from './eventProjection';
import { extractProposalLinkFromResult } from './proposalLinks';
import { resolveToolLabel } from './toolLabels';

const memoryEvent = (payload: Record<string, unknown>) => ({
  type: 'memory_scope',
  sequence: 1,
  status: 'withheld',
  payload,
}) as never;

describe('memory scope notice', () => {
  it('counts withheld and unjudged memories', () => {
    const notice = memoryScopeNotice([
      memoryEvent({ withheld: [{ reason: '视角范围' }], unjudged_prose: 2 }),
    ]);

    expect(notice).toEqual({ withheld: 1, unjudged: 2, reason: '视角范围' });
  });

  it('returns null when nothing was withheld', () => {
    expect(memoryScopeNotice([memoryEvent({ withheld: [], unjudged_prose: 0 })])).toBeNull();
  });

  it('returns null when there is no memory event', () => {
    expect(memoryScopeNotice([])).toBeNull();
  });
});

describe('toolChipSummary and runningActivityLabel', () => {
  it('maps core story and skill tools to readable Chinese labels', () => {
    const contextSummary = toolChipSummary({
      key: 'c1',
      toolName: 'get_current_context',
      status: '已完成',
      sequence: 1,
      steps: [],
      args: {},
      result: null,
    });
    expect(contextSummary.detail).toBe('查看本次写作参考');
    expect(contextSummary.mono).toBe(false);

    const storeSummary = toolChipSummary({
      key: 'c2',
      toolName: 'skill_store_inspect',
      status: '已完成',
      sequence: 2,
      steps: [],
      args: { namespace: 'jaden', slug: 'novel-tools' },
      result: null,
    });
    expect(storeSummary.detail).toContain('检查 SkillHub 技能');

    const emptySearchSummary = toolChipSummary({
      key: 'c3',
      toolName: 'search_story_context',
      status: '已完成',
      sequence: 3,
      steps: [],
      args: {},
      result: null,
    });
    expect(emptySearchSummary.label).toBe('搜索');
    expect(emptySearchSummary.detail).toBe('查找相关剧情');
    expect(emptySearchSummary.mono).toBe(false);

    const storyDetailSummary = toolChipSummary({
      key: 'c4',
      toolName: 'get_material_detail',
      status: '已完成',
      sequence: 4,
      steps: [],
      args: { entity_id: '顾宁' },
      result: null,
    });
    expect(storyDetailSummary.label).toBe('读取');
    expect(storyDetailSummary.detail).toBe('读取故事资料详情 · 顾宁');
    expect(storyDetailSummary.mono).toBe(false);

    const gitSummary = toolChipSummary({
      key: 'c5',
      toolName: 'git_status',
      status: '已完成',
      sequence: 5,
      steps: [],
      args: {},
      result: null,
    });
    expect(gitSummary.label).toBe('查看');
    expect(gitSummary.detail).toBe('查看 Git 变更状态');
    expect(gitSummary.mono).toBe(false);

    const mcpSummary = toolChipSummary({
      key: 'c6',
      toolName: 'mcp.demo.bump.544657016b3b',
      status: '已完成',
      sequence: 6,
      steps: [],
      args: {},
      result: null,
    });
    expect(mcpSummary.label).toBe('扩展');
    expect(mcpSummary.detail).toBe('外部工具 · demo / bump');
    expect(mcpSummary.mono).toBe(false);
  });

  it('derives semantic running activity labels without exposing private args', () => {
    expect(runningActivityLabel([{ type: 'run_started', sequence: 1 }] as never)).toBe('正在运行');
    expect(
      runningActivityLabel([
        { type: 'run_started', sequence: 1 },
        {
          type: 'tool_requested',
          sequence: 2,
          payload: { tool_name: 'read_file', tool_call_id: 'secret-id', args: { path: 'secret.md' } },
        },
      ] as never),
    ).toBe('正在运行 · 正在读取文件');
    expect(
      runningActivityLabel([
        { type: 'run_started', sequence: 1 },
        { type: 'assistant_message_delta', sequence: 2, payload: { text_delta: '正文' } },
      ] as never),
    ).toBe('正在运行 · 正在生成回答');
  });

  it('defines a friendly Chinese label for continue_child_run', () => {
    expect(resolveToolLabel('continue_child_run')).toMatchObject({
      detail: '继续追问协作助手',
      running: '正在继续追问协作助手',
    });
  });

  it('defines a friendly Chinese label for define_subagent', () => {
    expect(resolveToolLabel('define_subagent')).toEqual({
      label: '设置助手',
      detail: '为本次对话设置协作助手',
      running: '正在设置协作助手',
      icon: 'tool',
    });
  });

  it('defines friendly Chinese labels for manage_subagents and send_subagent_message', () => {
    expect(resolveToolLabel('manage_subagents')).toEqual({
      label: '管理协作助手',
      detail: '查看或终止运行中的协作助手',
      running: '正在管理协作助手',
      icon: 'tool',
    });
    expect(resolveToolLabel('send_subagent_message')).toEqual({
      label: '补充说明',
      detail: '向协作助手发送补充指令或续聊消息',
      running: '正在向协作助手发送消息',
      icon: 'tool',
    });
  });
});

it.each([
  ['stage_story_changeset', '一组故事资料修改'],
  ['stage_chapter_change', '修改章节信息'],
  ['stage_semantic_refactor', '统一修改故事内容'],
])('用作者能看懂的操作命名提案链接 %s', (tool, label) => {
  const link = extractProposalLinkFromResult(tool, { proposal_id: 'proposal_1' });
  expect(link?.label).toBe(label);
  expect(link?.target).toEqual({ kind: 'version-proposals', proposalId: 'proposal_1' });
});
