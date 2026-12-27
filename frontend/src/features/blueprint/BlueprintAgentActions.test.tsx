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
  return onPrefill;
}

describe('BlueprintAgentActions', () => {
  it('asks in natural language and leaves sending to the author', () => {
    const onPrefill = renderActions();

    fireEvent.click(screen.getByRole('button', { name: '拟定全书蓝图提案' }));

    expect(onPrefill).toHaveBeenCalledTimes(1);
    const text = onPrefill.mock.calls[0]![0] as string;
    // 自然语言、可编辑；不点名工具/Provider。
    expect(text).toContain('全书蓝图提案');
    expect(text).not.toMatch(/stage_blueprint_proposal|read_blueprint|provider|openai/i);
    // 只是预填：没有发送动作可言。
    expect(screen.getByText(/由你决定是否发送/)).toBeTruthy();
  });

  it('appends to existing input instead of replacing it', () => {
    const onPrefill = renderActions({ currentDraft: '作者正在写的另一件事' });

    fireEvent.click(screen.getByRole('button', { name: '拟定全书蓝图提案' }));

    const merged = onPrefill.mock.calls[0]![0] as string;
    expect(merged.startsWith('作者正在写的另一件事')).toBe(true);
    expect(merged).toContain('全书蓝图提案');
    expect(screen.getByText(/追加到现有输入，不替换、也不自动发送/)).toBeTruthy();
  });

  it('writes about the chapter when the chapter scope is open', () => {
    const onPrefill = renderActions({ scopeKey: 'chapter:ch_1' });

    fireEvent.click(screen.getByRole('button', { name: '拟定章节蓝图提案' }));

    expect(onPrefill.mock.calls[0]![0] as string).toContain('章节蓝图提案');
  });

  it('cannot prefill without a task, and says what to do instead', () => {
    const onPrefill = renderActions({ sessionId: null });

    const button = screen.getByRole('button', { name: '拟定全书蓝图提案' }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.click(button);

    expect(onPrefill).not.toHaveBeenCalled();
    expect(screen.getByText(/先选择或新建一个对话/)).toBeTruthy();
  });

  it('builds requests and merges them purely', () => {
    expect(blueprintRequestFor('book')).toBe(blueprintRequestFor('book'));
    expect(blueprintRequestFor('chapter:ch_1')).not.toBe(blueprintRequestFor('book'));
    expect(mergeBlueprintRequest('', '请求')).toBe('请求');
    expect(mergeBlueprintRequest('已有\n', '请求')).toBe('已有\n\n请求');
  });

  it('prefills natural Chinese when asking assistant to configure writing style', () => {
    const onPrefill = renderActions({ scopeKey: 'book' });
    fireEvent.click(screen.getByRole('button', { name: '让助手配文风' }));
    const text = onPrefill.mock.calls[0]![0] as string;
    expect(text).toContain('全书蓝图');
    expect(text).not.toMatch(/read_blueprint\(|stage_blueprint_proposal|pov_distance|sentence_rhythm|anti_ai_strictness/i);
  });
});
