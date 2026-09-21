import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';

import { Composer } from './Composer';
import { useAgentStore } from '../../state/agent';
import { useDocumentsStore, type DocumentDraft } from '../../state/documents';

vi.mock('../../services/agent', async () => {
  const actual = await vi.importActual<typeof import('../../services/agent')>('../../services/agent');
  return {
    ...actual,
    fetchSessionPage: vi.fn(async () => ({ kind: 'ok', sessions: [], nextCursor: null, hasMore: false })),
    sendMessage: vi.fn(async () => ({ kind: 'failed', detail: 'stubbed' })),
  };
});

const draft = (overrides: Partial<DocumentDraft> = {}): DocumentDraft => ({
  documentId: 'd1',
  path: '章节/第一章.md',
  content: '夜色压下来。',
  fingerprint: 'fp-1',
  draft: '夜色压下来。',
  baseContent: '夜色压下来。',
  baseFingerprint: 'fp-1',
  dirty: false,
  selection: null,
  scrollTop: 0,
  ...overrides,
});

beforeEach(() => {
  useAgentStore.getState().reset();
  useDocumentsStore.setState({ activeDocumentId: 'd1', openDocuments: [draft()] });
});

const tabs = () => Array.from(document.querySelectorAll('[aria-label="任务类型"] button'));
const tab = (label: string) => tabs().find((node) => node.textContent === label);

describe('composer task type', () => {
  it('offers the three delivered tasks plus a plain answer', () => {
    render(<Composer projectId="alpha" sessionId="s1" />);
    expect(tabs().map((node) => node.textContent)).toEqual([
      '普通回答',
      '续写本章',
      '局部重写',
      '连续性检查',
    ]);
  });

  it('will not let a passage rewrite be chosen without a quoted range', () => {
    render(<Composer projectId="alpha" sessionId="s1" />);
    const rewrite = tab('局部重写');
    expect(rewrite?.getAttribute('aria-disabled')).toBe('true');
    fireEvent.click(rewrite as Element);
    expect(useAgentStore.getState().workflow).toBe('');
    // An inert option must not even start the fallback dance: nothing was chosen, so
    // there is nothing to explain away.
    expect(screen.queryByRole('alert')).toBeNull();

    // With a real selection the same click works, and the hint says what will happen.
    act(() => useDocumentsStore.getState().setSelection('d1', { start: 0, end: 5 }));
    fireEvent.click(tab('局部重写') as Element);
    expect(useAgentStore.getState().workflow).toBe('rewrite_selection');
    expect(screen.getAllByRole('status').map((node) => node.textContent).join(' ')).toContain('只替换你引用的那一段');
  });

  it('falls back to a plain answer when the quote a task depended on disappears', () => {
    act(() => useDocumentsStore.getState().setSelection('d1', { start: 0, end: 5 }));
    render(<Composer projectId="alpha" sessionId="s1" />);
    fireEvent.click(tab('局部重写') as Element);
    expect(useAgentStore.getState().workflow).toBe('rewrite_selection');

    act(() => useDocumentsStore.getState().setSelection('d1', null));
    expect(useAgentStore.getState().workflow).toBe('');
    // The author must be told why the choice moved, not watch a control jump on its own.
    expect(screen.getByRole('alert').textContent).toContain('需要先选中一段文字');
  });

  it('sends the chosen task type on the wire', async () => {
    const { sendMessage } = await import('../../services/agent');
    useAgentStore.getState().setWorkflow('continuity_check');
    await useAgentStore.getState().submit('alpha', 's1');
    // An empty draft never reaches the server, so seed one first.
    useAgentStore.getState().setDraft('s1', '检查伏笔');
    await useAgentStore.getState().submit('alpha', 's1');
    expect(sendMessage).toHaveBeenCalledTimes(1);
    expect(vi.mocked(sendMessage).mock.calls[0][1]).toMatchObject({ workflow: 'continuity_check' });
  });
});
