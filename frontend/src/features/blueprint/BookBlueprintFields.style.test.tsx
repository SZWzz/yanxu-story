import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('./services', async () => {
  const actual = await vi.importActual<typeof import('./services')>('./services');
  return {
    ...actual,
    previewBlueprintStyle: vi.fn(),
  };
});

import { previewBlueprintStyle } from './services';
import { BookBlueprintFields } from './BookBlueprintFields';
import type { BookBlueprintContent } from './types';

function emptyBook(): BookBlueprintContent {
  return {
    kind: 'book',
    premise: '',
    themes: '',
    synopsis: '',
    structure: '',
    style_requirements: '白描见骨',
    author_notes: '',
    references: [],
    thread_plans: [],
    chapter_notes: [],
  };
}

describe('BookBlueprintFields style compiler', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('改动文风后不显示旧输入迟到的示例结果和人数', async () => {
    let finish!: () => void;
    vi.mocked(previewBlueprintStyle).mockImplementationOnce(async () => new Promise(resolve => {
      finish = () => resolve({kind:'ok',value:{ compiled_text:'旧示例',scene_type:'daily',scene_label:'日常',
        estimated_tokens:20,voice_card_count:3,active_banned_phrases:[],forbidden_proper_nouns:[],rule_subset_labels:[] }});
    }));
    const {rerender}=render(<BookBlueprintFields projectId="alpha" content={emptyBook()} onChange={vi.fn()}/>);
    fireEvent.click(screen.getByTestId('book-style-isolation-disclosure').querySelector('summary')!);
    fireEvent.click(screen.getByRole('button',{name:'预览文风要求'}));
    rerender(<BookBlueprintFields projectId="alpha" content={{...emptyBook(),style_requirements:'短句'}} onChange={vi.fn()}/>);
    finish();
    await screen.findByRole('button',{name:'预览文风要求'});
    expect(screen.queryByTestId('style-compiler-preview')).toBeNull();
  });

  it('修改风格要求或再次预览失败后清除旧的示例', async () => {
    const example = {kind:'ok',value:{ compiled_text:'旧示例',scene_type:'daily',scene_label:'日常',
      estimated_tokens:20,voice_card_count:1,active_banned_phrases:[],forbidden_proper_nouns:[],rule_subset_labels:[] }} as const;
    vi.mocked(previewBlueprintStyle).mockResolvedValueOnce(example as never).mockResolvedValueOnce(example as never)
      .mockResolvedValueOnce({kind:'failed',detail:'offline'});
    const form = (original: boolean) => <BookBlueprintFields projectId="alpha" content={{...emptyBook(),
      style_requirements: original ? '原文风' : '新文风'}} onChange={vi.fn()}/>;
    const {rerender}=render(form(true));
    fireEvent.click(screen.getByTestId('book-style-isolation-disclosure').querySelector('summary')!);
    const preview = () => fireEvent.click(screen.getByRole('button',{name:'预览文风要求'}));
    preview();
    await screen.findByText('旧示例');
    rerender(form(false));
    expect(screen.queryByTestId('style-compiler-preview')).toBeNull();
    rerender(form(true));
    expect(screen.queryByTestId('style-compiler-preview')).toBeNull();
    preview();
    await screen.findByText('旧示例');
    preview();
    await screen.findByText('暂时无法预览文风要求');
    expect(screen.queryByTestId('style-compiler-preview')).toBeNull();
  });

  it('edits style_profile custom banned phrases and previews compiled style instructions', async () => {
    const onChange = vi.fn();
    vi.mocked(previewBlueprintStyle).mockResolvedValue({
      kind: 'ok',
      value: {
        compiled_text: '<compiled-style-rules scene="confrontation" strictness="strict">\n[节奏:对峙戏]\n</compiled-style-rules>',
        scene_type: 'confrontation',
        scene_label: '对峙戏',
        estimated_tokens: 148,
        active_banned_phrases: ['不禁'],
        forbidden_proper_nouns: [],
        rule_subset_labels: ['对峙戏'],
      },
    });

    render(
      <BookBlueprintFields
        projectId="alpha"
        content={emptyBook()}
        onChange={onChange}
      />,
    );

    const styleDisclosure = screen.getByTestId('book-style-isolation-disclosure') as HTMLDetailsElement;
    expect(styleDisclosure.open).toBe(false);
    fireEvent.click(styleDisclosure.querySelector('summary')!);

    fireEvent.change(screen.getByLabelText('追加自定义禁用词'), { target: { value: '空气凝固' } });
    fireEvent.click(screen.getByRole('button', { name: '添加禁用词' }));

    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        style_profile: expect.objectContaining({
          custom_banned_phrases: ['空气凝固'],
        }),
      }),
    );

    fireEvent.click(screen.getByRole('button', { name: '预览文风要求' }));

    await waitFor(() => {
      expect(previewBlueprintStyle).toHaveBeenCalledWith(
        'alpha',
        expect.objectContaining({
          style_requirements: '白描见骨',
        }),
      );
    });
    expect(await screen.findByTestId('style-compiler-preview')).toBeTruthy();
    expect(screen.getByTestId('style-compiler-preview').textContent).toContain('148 tokens');
    expect(screen.getByRole('heading', { name: '文风设置' })).toBeTruthy();
    expect(screen.queryByText(/Style Compiler/i)).toBeNull();
  });

  it('never previews legacy book voice cards, still passes forbidden proper nouns', async () => {
    vi.mocked(previewBlueprintStyle).mockResolvedValue({
      kind: 'ok',
      value: {
        compiled_text: '<compiled-style-rules />',
        scene_type: 'confrontation',
        scene_label: '对峙戏',
        estimated_tokens: 180,
        voice_card_count: 1,
        active_banned_phrases: [],
        forbidden_proper_nouns: ['顾长安'],
        rule_subset_labels: ['对峙戏'],
      },
    });

    render(
      <BookBlueprintFields
        projectId="alpha"
        content={{
          ...emptyBook(),
          character_voice_cards: [
            {
              entity_id: 'ent_lin',
              speech_traits: '短句冷静',
              catchphrases: ['慢着'],
              taboo_phrases: [],
            },
          ],
          reference_isolation: {
            source_analysis_path: '',
            template_name: '',
            forbidden_proper_nouns: ['顾长安'],
            local_replacement_hints: {},
          },
        }}
        onChange={vi.fn()}
      />,
    );

    const styleDisclosure = screen.getByTestId('book-style-isolation-disclosure') as HTMLDetailsElement;
    fireEvent.click(styleDisclosure.querySelector('summary')!);
    fireEvent.click(screen.getByRole('button', { name: '预览文风要求' }));

    await waitFor(() => {
      expect(previewBlueprintStyle).toHaveBeenCalledWith(
        'alpha',
        expect.objectContaining({
          forbidden_proper_nouns: ['顾长安'],
        }),
      );
    });
    const sent = vi.mocked(previewBlueprintStyle).mock.calls[0][1];
    expect(sent).not.toHaveProperty('character_voice_cards');
    expect(sent).not.toHaveProperty('onstage_entity_ids');
    const preview = (await screen.findByTestId('style-compiler-preview')).textContent;
    expect(preview).toContain('示例预览');
    expect(preview).toContain('声音卡 1 张');
    expect(preview).toContain('当前章');
  });

  it('collapses voice cards and style isolation by default and drops the anchor jump bar', () => {
    render(
      <BookBlueprintFields
        projectId="alpha"
        content={{
          ...emptyBook(),
          character_voice_cards: [
            { entity_id: 'ent_lin', speech_traits: '简练', catchphrases: [], taboo_phrases: [] },
          ],
          style_profile: {
            custom_banned_phrases: ['空气凝固'],
          },
          reference_isolation: {
            source_analysis_path: '',
            template_name: '',
            forbidden_proper_nouns: ['顾长安'],
            local_replacement_hints: {},
          },
        }}
        onChange={vi.fn()}
      />,
    );

    expect(screen.queryByRole('navigation', { name: '全书蓝图分段跳转' })).toBeNull();
    expect(screen.getByRole('textbox', { name: '创作前提' })).toBeTruthy();

    const voiceDisclosure = screen.getByTestId('book-voice-cards-disclosure') as HTMLDetailsElement;
    const styleDisclosure = screen.getByTestId('book-style-isolation-disclosure') as HTMLDetailsElement;
    expect(voiceDisclosure.open).toBe(false);
    expect(styleDisclosure.open).toBe(false);
    expect(voiceDisclosure.querySelector('summary')?.textContent).toBe('角色声音总览');
    expect(styleDisclosure.querySelector('summary')?.textContent).toContain('禁用词 1');
    expect(styleDisclosure.querySelector('summary')?.textContent).toContain('隔离词 1');
  });
});
