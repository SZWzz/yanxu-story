import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import { BlueprintAgentActions, blueprintRequestFor, mergeBlueprintRequest } from './BlueprintAgentActions';

function renderActions(overrides: Partial<Parameters<typeof BlueprintAgentActions>[0]> = {}) {
  const onPrefill = vi.fn();
  render(
    <BlueprintAgentActions
      scopeKey="book"
      sessionId="s1"
      currentDraft=""
      onPrefill={onPrefill}
      {...overrides}
    />,
  );
  fireEvent.click(screen.getByText('帮我构思'));
  return onPrefill;
}

it('binds the exact chapter for a plot request separately from a blueprint proposal', () => {
  const onPlanChapter = vi.fn();
  const onPrefill = renderActions({ scopeKey: 'chapter:ch_1', chapterBeatsPrompt: '请按蓝图写正文。', onPlanChapter });
  fireEvent.click(screen.getByRole('button', { name: '编排整章剧情' }));
  expect(onPlanChapter).toHaveBeenCalledWith('请按蓝图写正文。');
  expect(onPrefill).not.toHaveBeenCalled();
});

describe('BlueprintAgentActions', () => {
  it('asks in natural language and leaves sending to the author', () => {
    const onPrefill = renderActions();

    expect(screen.getByRole('heading', { name: '交给助手' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '拟定全书蓝图提案' }));

    expect(onPrefill).toHaveBeenCalledTimes(1);
    const text = onPrefill.mock.calls[0]![0] as string;
    // 自然语言、可编辑；不点名工具/Provider。
    expect(text).toContain('全书蓝图提案');
    expect(text).not.toMatch(/stage_blueprint_proposal|read_blueprint|provider|openai/i);
    // 只是预填：没有发送动作可言。
    expect(screen.getByText(/由你确认后发送/)).toBeTruthy();
  });

  it('appends to existing input instead of replacing it', () => {
    const onPrefill = renderActions({ currentDraft: '作者正在写的另一件事' });

    fireEvent.click(screen.getByRole('button', { name: '拟定全书蓝图提案' }));

    const merged = onPrefill.mock.calls[0]![0] as string;
    expect(merged.startsWith('作者正在写的另一件事')).toBe(true);
    expect(merged).toContain('全书蓝图提案');
  });

  it('writes about the chapter and names it when chapterTitle is provided', () => {
    const onPrefill = renderActions({ scopeKey: 'chapter:ch_1', chapterTitle: '雾港夜话' });

    fireEvent.click(screen.getByRole('button', { name: '拟定章节蓝图提案' }));

    const text = onPrefill.mock.calls[0]![0] as string;
    expect(text).toContain('请阅读当前章节蓝图');
    expect(text).toContain('《雾港夜话》');
    expect(text).toContain('章节蓝图提案');
  });

  it('shows only the minimal chapter draft action alongside the primary proposal button', () => {
    const onPrefill = renderActions({
      scopeKey: 'chapter:ch_1',
      chapterTitle: '雾港夜话',
      chapterBeatsPrompt: '请按提纲起草《雾港夜话》正文。',
      currentDraft: '保留已有草稿',
    });

    fireEvent.click(screen.getByRole('button', { name: '编排整章剧情' }));
    expect(onPrefill.mock.calls[0]![0]).toBe('保留已有草稿\n\n请按提纲起草《雾港夜话》正文。');

    expect(screen.queryByRole('button', { name: '推演剧情分支' })).toBeNull();
    expect(screen.queryByRole('button', { name: '盲读检查本章' })).toBeNull();
    expect(screen.queryByRole('button', { name: '结算并核对设定' })).toBeNull();
    expect(screen.queryByRole('button', { name: '查看请求预览' })).toBeNull();
  });

  it('hides the chapter draft button when chapterBeatsPrompt is absent', () => {
    renderActions({ scopeKey: 'chapter:ch_1', chapterTitle: '雾港夜话' });
    expect(screen.queryByRole('button', { name: '编排整章剧情' })).toBeNull();
    expect(screen.getByRole('button', { name: '拟定章节蓝图提案' })).toBeTruthy();
  });

  it('针对当前章节可只拟定本章大纲，并限定提案范围', () => {
    const prefill = renderActions({scopeKey:'chapter:ch_1',chapterTitle:'晚饭',excerpt:'女儿没有离开。'});
    fireEvent.click(screen.getByRole('button',{name:'拟定本章大纲'}));
    const text = prefill.mock.calls[0][0];
    expect(text).toContain('《晚饭》');
    expect(text).toContain('只拟定本章大纲');
    expect(text).toContain('只更新本章大纲');
    expect(text).toContain('章节蓝图提案');
    expect(text).toContain('女儿没有离开。');
    expect(screen.getByTestId('blueprint-request-text').textContent).not.toContain('女儿没有离开。');
  });

  it('cannot prefill without a task, and says what to do instead', () => {
    const onPrefill = renderActions({ sessionId: null });

    const button = screen.getByRole('button', { name: '拟定全书蓝图提案' }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.click(button);

    expect(onPrefill).not.toHaveBeenCalled();
    expect(screen.getByText(/先选择一个对话/)).toBeTruthy();
  });

  it('builds requests and merges them purely', () => {
    expect(blueprintRequestFor('book')).toBe(blueprintRequestFor('book'));
    expect(blueprintRequestFor('chapter:ch_1')).not.toBe(blueprintRequestFor('book'));
    expect(blueprintRequestFor('chapter:ch_1', '第一章')).toContain('《第一章》');
    expect(mergeBlueprintRequest('', '请求')).toBe('请求');
    expect(mergeBlueprintRequest('已有\n', '请求')).toBe('已有\n\n请求');
  });

  it('omits style-card button and exposes the request text only to screen readers', () => {
    renderActions({ scopeKey: 'book' });
    expect(screen.queryByRole('button', { name: '让助手配文风与声音卡' })).toBeNull();
    expect(screen.queryByRole('button', { name: '查看请求预览' })).toBeNull();
    const requestNode = screen.getByTestId('blueprint-request-text');
    expect(requestNode.classList.contains('sr-only')).toBe(true);
    expect(requestNode.textContent).toBe(blueprintRequestFor('book'));
  });
});

it('能根据眼前这版想法试写，绝不预设整章编排', () => {
  const explore = vi.fn();
  const plan = vi.fn();
  render(<BlueprintAgentActions scopeKey="chapter:ch_1" sessionId="s" currentDraft="原本的话" chapterTitle="晚饭"
    chapterBeatsPrompt="整章编排" onPlanChapter={plan} onPrefill={vi.fn()} onExplore={explore} excerpt="女儿挂好了包。" />);
  fireEvent.click(screen.getByText('帮我构思'));
  expect(screen.queryByRole('button', { name: '对照已有正文' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '更多写法' }));
  expect(screen.getByRole('button', { name: '对照已有正文' })).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '试写这一场' }));
  expect(plan).not.toHaveBeenCalled();
  expect(explore.mock.calls[0][0]).toContain('女儿挂好了包。');
  expect(explore.mock.calls[0][0]).toContain('原本的话');
  expect(explore.mock.calls[0][0]).toContain('试写');
});

it('创作入口先收起，按需展开全书大纲和完整蓝图', () => {
  const onPrefill = vi.fn();
  render(<BlueprintAgentActions scopeKey="book" sessionId="s1" currentDraft="" onPrefill={onPrefill} />);
  expect(screen.queryByRole('button', { name: '拟定全书大纲' })).toBeNull();
  fireEvent.click(screen.getByText('帮我构思'));
  fireEvent.click(screen.getByRole('button', { name: '拟定全书大纲' }));
  expect(onPrefill.mock.calls[0][0]).toContain('只更新整体结构');
});
