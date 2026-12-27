import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import { RemoteChange } from './RemoteChange';
import { useDocumentsStore } from '../../state/documents';

function conflict() {
  const store = useDocumentsStore.getState();
  store.openDocument({ documentId: 'd1', path: 'a.md', content: '服务器版本', fingerprint: 'f1' });
  store.updateDraft('d1', '我写到一半');
  store.noteRemoteVersion('d1', { content: 'Agent 改过的正文', fingerprint: 'f2' });
}

beforeEach(() => {
  useDocumentsStore.getState().reset();
});

describe('RemoteChange', () => {
  it('says nothing when there is nothing to decide', () => {
    const { container } = render(<RemoteChange documentId="d1" />);
    expect(container.textContent).toBe('');
  });

  it('keeps the draft visible as the decision point and never auto-applies the server text', () => {
    conflict();
    render(<RemoteChange documentId="d1" />);
    expect(screen.getByRole('alert').textContent).toContain('未被覆盖');
    expect(useDocumentsStore.getDraft('d1')!.draft).toBe('我写到一半');
  });

  it('opens a comparison of the two versions on request', () => {
    conflict();
    render(<RemoteChange documentId="d1" />);
    fireEvent.click(screen.getByRole('button', { name: '比较两版' }));
    expect(screen.getByText('你的草稿')).toBeTruthy();
    const columns = screen.getAllByText(/我写到一半|Agent 改过的正文/);
    expect(columns).toHaveLength(2);
    expect(screen.getByTestId('draft-diff-viewer')).toBeTruthy();
  });

  it('only shows the conflict on the conflicted tab and names the document (W2A-T6)', () => {
    conflict();
    useDocumentsStore.getState().openDocument({
      documentId: 'd2',
      path: 'b.md',
      content: '另一篇正文',
      fingerprint: 'f9',
    });
    const { container, rerender } = render(<RemoteChange documentId="d2" />);
    expect(container.textContent).toBe('');

    rerender(<RemoteChange documentId="d1" />);
    expect(screen.getByRole('alert').textContent).toContain('a.md');
  });

  it('accepting the server version rewrites the buffer and clears the decision', () => {
    conflict();
    render(<RemoteChange documentId="d1" />);
    fireEvent.click(screen.getByRole('button', { name: '采用服务器版本' }));
    expect(useDocumentsStore.getDraft('d1')!.draft).toBe('Agent 改过的正文');
    expect(useDocumentsStore.getDraft('d1')!.dirty).toBe(false);
    expect(useDocumentsStore.getState().conflictFor).toBeNull();
  });

  it('keeping the local copy clears the version it may write against and asks for a re-check', () => {
    conflict();
    const onRecheck = vi.fn();
    render(<RemoteChange documentId="d1" onRecheck={onRecheck} />);
    fireEvent.click(screen.getByRole('button', { name: '保留我的并重新保存' }));
    expect(useDocumentsStore.getDraft('d1')!.draft).toBe('我写到一半');
    expect(useDocumentsStore.getDraft('d1')!.baseFingerprint).toBeNull();
    expect(onRecheck).toHaveBeenCalledTimes(1);
  });

  it('uses different words when the file itself is gone', () => {
    useDocumentsStore.getState().openDocument({
      documentId: 'd1',
      path: 'a.md',
      content: 'A',
      fingerprint: 'f1',
    });
    useDocumentsStore.getState().setSaveState('d1', { phase: 'blocked', detail: 'remote-trashed' });
    render(<RemoteChange documentId="d1" />);
    expect(screen.getByRole('status').textContent).toContain('回收区');
  });
});
