import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

vi.mock('./services', () => ({
  fetchBlueprintHistory: vi.fn(),
  fetchBlueprintRevision: vi.fn(),
  restoreBlueprintRevision: vi.fn(),
}));

import { fetchBlueprintHistory } from './services';
import { BlueprintHistory } from './BlueprintHistory';
import type { BlueprintCurrent } from './types';

const current: BlueprintCurrent = {
  project_id: 'alpha',
  scope: { kind: 'book' },
  content: {
    kind: 'book', premise: '', themes: '', synopsis: '', structure: '', style_requirements: '',
    author_notes: '', references: [], thread_plans: [], chapter_notes: [],
  },
  adopted_revision_id: 'rev_1',
  content_hash: 'hash_1',
  alignment: 'adopted',
  chapter_revision_id: null,
  chapter_updated_at: null,
  target_ref: {
    scope_key: 'book', current_content_hash: 'hash_1', adopted_revision_id: 'rev_1',
    book_revision_id: null, book_hash: null,
  },
  draft_source: null,
  diagnostics: [],
};

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(fetchBlueprintHistory).mockResolvedValue({
    kind: 'ok',
    value: {
      project_id: 'alpha',
      scope_key: 'book',
      items: [{
        id: 'rev_1', scope_key: 'book', content_hash: 'hash_1', parent_revision_id: null,
        draft_id: null, source: { kind: 'draft_adoption' }, adopted_at: '2026-10-08T00:00:00Z', created_at: '2026-10-08T00:00:00Z',
      }],
      next_cursor: null,
      has_more: false,
    },
  });
});

describe('BlueprintHistory', () => {
  it('keeps adoption history collapsed and loads it only when opened', async () => {
    render(<BlueprintHistory projectId="alpha" scopeKey="book" current={current} onRefresh={vi.fn()} />);

    expect(screen.queryByText('rev_1')).toBeNull();
    expect(fetchBlueprintHistory).not.toHaveBeenCalled();

    const disclosure = screen.getByRole('button', { name: /采用历史/ });
    expect(disclosure.getAttribute('aria-expanded')).toBe('false');

    fireEvent.click(disclosure);

    expect(await screen.findByText('rev_1')).toBeTruthy();
    expect(disclosure.getAttribute('aria-expanded')).toBe('true');
    await waitFor(() => expect(fetchBlueprintHistory).toHaveBeenCalledTimes(1));
  });
});
