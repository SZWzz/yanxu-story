import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';

import { BlueprintReferences } from './BlueprintReferences';
import { fetchEntity, fetchStoryThread } from '../../services/story';
import type { BookBlueprintContent } from './types';

vi.mock('../../services/story', async () => ({
  ...(await vi.importActual<typeof import('../../services/story')>('../../services/story')),
  fetchEntity: vi.fn(),
  fetchStoryThread: vi.fn(),
}));

const entity = (id: string, name: string) => ({
  id,
  project_id: 'alpha',
  kind: 'character',
  name,
  summary: '',
  aliases: [],
  status: 'active',
  metadata: {},
  revision_id: 'rev-1',
  source_stamp: null,
  created_at: '',
  updated_at: '',
});

const thread = (id: string, title: string) => ({
  id,
  project_id: 'alpha',
  title,
  summary: '',
  status: 'planned',
  entity_ids: [],
  chapter_ids: [],
  revision_id: 'rev-1',
  source_stamp: null,
  metadata: {},
  created_at: '',
  updated_at: '',
});

const bookContent = (overrides: Partial<BookBlueprintContent> = {}): BookBlueprintContent => ({
  kind: 'book',
  premise: '',
  themes: '',
  synopsis: '',
  structure: '',
  style_requirements: '',
  author_notes: '',
  references: [],
  thread_plans: [],
  chapter_notes: [],
  ...overrides,
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchEntity).mockResolvedValue({ kind: 'ok', entity: entity('ent-1', '灯塔守望者') });
  vi.mocked(fetchStoryThread).mockResolvedValue({ kind: 'ok', thread: thread('thr-1', '回家的路') });
});

describe('蓝图引用（B07）：按 id 核对，删掉的显示缺失，不按名字顶替', () => {
  it('shows the real name of a reference that still resolves, and can jump to the story face', async () => {
    const onOpenStory = vi.fn();
    render(
      <BlueprintReferences
        projectId="alpha"
        content={bookContent({ references: [{ kind: 'entity', id: 'ent-1' }] })}
        chapters={[]}
        onOpenStory={onOpenStory}
      />,
    );

    await waitFor(() => expect(screen.getByText(/灯塔守望者/)).toBeTruthy());
    expect(fetchEntity).toHaveBeenCalledWith('alpha', 'ent-1');
  });

  it('marks a deleted reference as missing even when another record still carries that name', async () => {
    // 被引用的那个 id 已经不在了；库里另有一条**同名**记录（不同 id）。
    vi.mocked(fetchEntity).mockImplementation(async (_projectId, entityId) =>
      entityId === 'ent-1' ? { kind: 'not-found' } : { kind: 'ok', entity: entity(entityId, '灯塔守望者') },
    );
    render(
      <BlueprintReferences
        projectId="alpha"
        content={bookContent({ references: [{ kind: 'entity', id: 'ent-1' }] })}
        chapters={[]}
      />,
    );

    await waitFor(() => expect(screen.getByText(/已删除/)).toBeTruthy());
    // 名字不能从别处按名字搜出来顶替：这一行只认 id。
    expect(screen.queryByText(/灯塔守望者/)).toBeNull();
    expect(screen.getByText(/ent-1/)).toBeTruthy();
  });

  it('tells a deleted chapter apart from a live one in the chapter notes', async () => {
    render(
      <BlueprintReferences
        projectId="alpha"
        content={bookContent({
          chapter_notes: [
            { chapter_id: 'chapter-live', note: '这一章的伏笔要收' },
            { chapter_id: 'chapter-gone', note: '删掉的那一章' },
          ],
        })}
        chapters={[{ id: 'chapter-live', title: '第一章 灯塔初见' }]}
      />,
    );

    expect(await screen.findByText(/第一章 灯塔初见/)).toBeTruthy();
    expect(screen.getByText(/chapter-gone/)).toBeTruthy();
    expect(screen.getByText(/已删除/)).toBeTruthy();
  });

  it('says the check never reached the server instead of pretending the reference is empty', async () => {
    vi.mocked(fetchEntity).mockResolvedValue({ kind: 'failed', detail: 'network' });
    render(
      <BlueprintReferences
        projectId="alpha"
        content={bookContent({ references: [{ kind: 'entity', id: 'ent-1' }] })}
        chapters={[]}
      />,
    );

    await waitFor(() => expect(screen.getByText(/连接中断，尚未核对引用/)).toBeTruthy());
  });

  it('keeps thread plans pointed at their own face', async () => {
    const onOpenStory = vi.fn();
    render(
      <BlueprintReferences
        projectId="alpha"
        content={bookContent({ thread_plans: [{ thread_id: 'thr-1', note: '第三幕收' }] })}
        chapters={[]}
        onOpenStory={onOpenStory}
      />,
    );

    await waitFor(() => expect(screen.getByText(/回家的路/)).toBeTruthy());
    expect(fetchStoryThread).toHaveBeenCalledWith('alpha', 'thr-1');
    screen.getByRole('button', { name: /到图谱/ }).click();
    expect(onOpenStory).toHaveBeenCalledWith('graph');
  });
});
