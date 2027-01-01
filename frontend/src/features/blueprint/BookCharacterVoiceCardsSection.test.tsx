import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ChapterActions } from '../chapters/ChapterActions';
import { BookBlueprintFields } from './BookBlueprintFields';
import type { BookBlueprintContent } from './types';

const content: BookBlueprintContent = {
  kind: 'book', premise: '', themes: '', synopsis: '', structure: '', style_requirements: '',
  author_notes: '', references: [], thread_plans: [], chapter_notes: [],
  character_voice_cards: [{ entity_id: 'ent_1', speech_traits: '旧的蓝图记录', catchphrases: [], taboo_phrases: [] }],
};
const voice = {
  entity_id: 'ent_1', name: '小满', speech_traits: '用问句代替道谢',
  catchphrases: ['吃了没？'], taboo_phrases: ['谢谢'], dialogue_example: '饭好了，坐吧。',
};
function show() {
  const onChange = vi.fn();
  const open = vi.fn();
  const navigation = { projectId: 'alpha', sessionId: 's', task: vi.fn(), openBookTask: vi.fn(), open, document: vi.fn(), workflow: vi.fn() };
  const panel = (visible: boolean) => <ChapterActions.Provider value={navigation}>
    <BookBlueprintFields projectId="alpha" visible={visible} content={content} onChange={onChange} />
  </ChapterActions.Provider>;
  const view = render(panel(true));
  const summary = screen.getByText('角色声音总览');
  return { reveal: () => fireEvent.click(summary), onChange, open, hide: () => view.rerender(panel(false)) };
}
afterEach(() => { vi.unstubAllGlobals(); });

describe('角色声音总览', () => {
  it('展开才读取人物资料，按 ID 打开同名角色，不读旧蓝图卡也不修改蓝图', async () => {
    const fetch = vi.fn(async (_url: string) => Response.json({ project_id: 'alpha', total: 2,
      items: [voice, { entity_id: 'ent_2', name: '小满', speech_traits: '惜字如金' }] }));
    vi.stubGlobal('fetch', fetch);
    const { reveal, open, onChange } = show();
    expect(fetch).not.toHaveBeenCalled();
    reveal();
    await screen.findByText('用问句代替道谢');
    for (const text of ['吃了没？', '谢谢', '饭好了，坐吧。']) expect(screen.getByText(text)).toBeTruthy();
    expect(screen.queryByText('旧的蓝图记录')).toBeNull();
    expect(screen.queryByRole('button', { name: '添加声音卡' })).toBeNull();
    expect(fetch.mock.calls[0][0]).toContain('/api/story/blueprints/character-voices?project_id=alpha');
    fireEvent.click(screen.getAllByRole('button', { name: /查看小满的人物资料/ })[1]);
    expect(open).toHaveBeenCalledWith({ kind: 'story-entity', entityId: 'ent_2' });
    expect(onChange).not.toHaveBeenCalled();
  });

  it('翻页和搜索按真实偏移请求，资料有变时重新核对', async () => {
    const fetch = vi.fn(async (url: string) => {
      const params = new URL(url, 'http://local').searchParams;
      const offset = Number(params.get('offset'));
      const limit = Number(params.get('limit'));
      const total = params.has('query') ? 0 : limit + 1;
      const items = Array.from({ length: Math.min(total - offset, limit) }, (_, i) =>
        ({ ...voice, entity_id: 'id_' + (offset + i), name: '角色' + (offset + i) }));
      return Response.json({ project_id: 'alpha', total, items });
    });
    vi.stubGlobal('fetch', fetch);
    show().reveal();
    fireEvent.click(await screen.findByRole('button', { name: '下一页' }));
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
    const limit = new URL(fetch.mock.calls[0][0], 'http://local').searchParams.get('limit');
    expect(fetch.mock.calls[1][0]).toContain('offset=' + limit);
    fireEvent.change(screen.getByRole('textbox', { name: '检索角色' }), { target: { value: '新角色' } });
    fireEvent.click(screen.getByRole('button', { name: '搜索角色' }));
    await screen.findByText('没有匹配的角色声音。');
    expect(fetch.mock.calls[2][0]).toContain('offset=0');
    act(() => { window.dispatchEvent(new CustomEvent('storyide:story-changed', { detail: { projectId: 'alpha' } })); });
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(4));
  });

  it('忽略其他项目和收起后的响应，失败时允许重试', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(Response.json({ project_id: 'other', total: 1, items: [voice] }))
      .mockResolvedValueOnce(Response.json({ project_id: 'alpha', total: 1, items: [voice] }));
    vi.stubGlobal('fetch', fetch);
    const { reveal, hide } = show();
    reveal();
    fireEvent.click(await screen.findByRole('button', { name: '重试' }));
    await screen.findByText('吃了没？');
    hide();
    expect(screen.queryByText('吃了没？')).toBeNull();
  });
});
