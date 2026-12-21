import { describe, expect, it } from 'vitest';

import { memoryScopeNotice, runningActivityLabel, toolChipSummary } from './eventProjection';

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
    expect(contextSummary.detail).toBe('获取当前上下文');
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
    expect(emptySearchSummary.detail).toBe('检索相关剧情上下文');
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
});
