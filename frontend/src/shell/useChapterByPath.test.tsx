import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { useChapterByPath } from './useChapterByPath';
import { fetchChapters } from '../services/story';
import { invalidateChapterReadByPath, useChapterReadVersions } from '../state/chapterReadVersions';

vi.mock('../services/story', () => ({
  fetchChapters: vi.fn(),
}));

const chapter = (revisionId: string) => ({
  id: 'ch-1',
  project_id: 'alpha',
  note_path: '章节/1.md',
  title: '第一章',
  status: 'draft',
  pov_entity_id: null,
  participant_entity_ids: [],
  contract: {},
  current_revision_id: revisionId,
  content_hash: `hash-${revisionId}`,
  content_available: true,
  created_at: '',
  updated_at: '',
});

describe('useChapterByPath', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useChapterReadVersions.getState().reset();
  });

  it('registers chapter paths and refreshes savedRevisionId when chapterReadVersions invalidates', async () => {
    vi.mocked(fetchChapters)
      .mockResolvedValueOnce({ kind: 'ok', chapters: [chapter('rev-1')] })
      .mockResolvedValueOnce({ kind: 'ok', chapters: [chapter('rev-2')] });

    const { result } = renderHook(() => useChapterByPath({ projectId: 'alpha', enabled: true, epoch: 0 }));

    await waitFor(() => {
      expect(result.current.chapterByPath['章节/1.md']?.savedRevisionId).toBe('rev-1');
    });

    act(() => {
      invalidateChapterReadByPath('alpha', '章节/1.md');
    });

    await waitFor(() => {
      expect(result.current.chapterByPath['章节/1.md']?.savedRevisionId).toBe('rev-2');
    });
    expect(fetchChapters).toHaveBeenCalledTimes(2);
  });
});
