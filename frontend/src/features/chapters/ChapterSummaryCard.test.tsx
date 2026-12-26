import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ChapterSummaryCard } from './ChapterSummaryCard';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('ChapterSummaryCard', () => {
  it('stages an AI summary draft without overwriting the field until accepted', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          chapter_id: 'ch_1',
          revision_id: 'rev_1',
          summary_draft: '林砚在旧站台捡到半张车票。',
          model: 'stub-model',
          provider: 'openai',
          char_count: 13,
          staged: true,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );

    const onSaved = vi.fn();
    render(
      <ChapterSummaryCard
        projectId="default"
        chapterId="ch_1"
        value="旧摘要"
        showSaveButton
        expectedRevisionId="rev_1"
        onSaved={onSaved}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /AI 起草摘要/ }));
    expect(await screen.findByTestId('chapter-summary-staged')).toBeTruthy();
    expect((screen.getByLabelText('章节摘要内容') as HTMLTextAreaElement).value).toBe('旧摘要');
    expect(onSaved).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '填入编辑框' }));
    expect((screen.getByLabelText('章节摘要内容') as HTMLTextAreaElement).value).toBe('林砚在旧站台捡到半张车票。');
    expect(fetchMock).toHaveBeenCalledTimes(1);

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          id: 'ch_1',
          current_revision_id: 'rev_1',
          contract: { summary: '林砚在旧站台捡到半张车票。' },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    fireEvent.click(screen.getByRole('button', { name: '保存摘要' }));
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
  });

  it('surfaces provider errors explicitly without modifying existing text', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(
        JSON.stringify({ detail: { code: 'provider_unavailable', message: '没有配置可用的 Agent 模型服务' } }),
        { status: 503, headers: { 'Content-Type': 'application/json' } },
      ),
    );

    render(<ChapterSummaryCard projectId="default" chapterId="ch_1" value="原摘要" />);
    fireEvent.click(screen.getByRole('button', { name: /AI 起草摘要/ }));
    expect((await screen.findByRole('alert')).textContent).toContain('没有配置可用的 Agent 模型服务');
    expect((screen.getByLabelText('章节摘要内容') as HTMLTextAreaElement).value).toBe('原摘要');
  });

  it('blocks saving when summary exceeds 500 characters', () => {
    render(
      <ChapterSummaryCard
        projectId="default"
        chapterId="ch_1"
        value={'长'.repeat(501)}
        showSaveButton
      />,
    );
    expect(screen.getByTestId('chapter-summary-count').textContent).toBe('501 / 500');
    expect(screen.getByRole('alert').textContent).toContain('不能超过 500 字');
    expect((screen.getByRole('button', { name: '保存摘要' }) as HTMLButtonElement).disabled).toBe(true);
  });
});
