import { afterEach, expect, it, vi } from 'vitest';
import { fetchChapterRevision } from './version';

const revision = {
  id: 'written', project_id: 'alpha', chapter_id: 'ch', base_revision_id: 'previous',
  content: '一盏灯', content_length: 3, content_hash: 'hash', author: 'agent', created_at: '2026-12-31',
};

afterEach(() => vi.unstubAllGlobals());

it('按回执读取指定章节版本，保留项目和前一版编号，可中止请求', async () => {
  const fetch = vi.fn().mockResolvedValue(Response.json({ revision }));
  vi.stubGlobal('fetch', fetch);
  const { signal } = new AbortController();
  expect(await fetchChapterRevision('alpha', 'ch', 'written', signal)).toEqual({ kind: 'ok', revision });
  expect(fetch).toHaveBeenCalledWith('/api/story/chapters/ch/revisions/written?project_id=alpha',
    expect.objectContaining({ signal }));
});

it.each([{ project_id: 'other' }, { chapter_id: 'different' }, { id: 'next' }, { content: null }])(
  '不接受身份不符或正文缺失的版本 %j', async (patch) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ revision: { ...revision, ...patch } })));
    expect((await fetchChapterRevision('alpha', 'ch', 'written')).kind).toBe('failed');
  },
);
