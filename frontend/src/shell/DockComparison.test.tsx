import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { useDocumentsStore } from '../state/documents';
import { DockComparison, useCompareDocument } from './DockComparison';

function Actions() {
  const compare = useCompareDocument();
  return <button onClick={() => compare?.('d')}>对照</button>;
}

afterEach(() => {
  useDocumentsStore.getState().reset();
  localStorage.clear();
});

it('remembers only the preferred arrangement for this workspace, and ends the comparison if the document closes', () => {
  const doc = { projectId: 'p', documentId: 'd', path: '灯塔.md', content: '水面上亮起一盏灯', fingerprint: 'fp' };
  const open = () => useDocumentsStore.getState().openDocument(doc);
  open();
  const view = (root: string) => render(<DockComparison projectId="p" workspaceRoot={root} focused={false}><Actions /></DockComparison>);
  const compare = () => fireEvent.click(screen.getByRole('button', { name: '对照' }));
  const direction = () => screen.getByRole('button', { name: '上下对照' });
  const one = view('港');
  compare();
  fireEvent.click(direction());
  one.unmount();
  expect(JSON.stringify(localStorage)).not.toContain(doc.content);
  const other = view('雾');
  compare();
  expect(direction().getAttribute('aria-pressed')).toBe('false');
  other.unmount();
  view('港');
  compare();
  expect(direction().getAttribute('aria-pressed')).toBe('true');
  act(() => { useDocumentsStore.getState().requestClose('d'); });
  act(open);
  expect(screen.queryByRole('region', { name: '文稿对照' })).toBeNull();
});
