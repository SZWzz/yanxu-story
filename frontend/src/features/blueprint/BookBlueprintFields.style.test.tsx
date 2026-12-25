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

    fireEvent.change(screen.getByLabelText('追加自定义禁用词'), { target: { value: '空气凝固' } });
    fireEvent.click(screen.getByRole('button', { name: '添加禁用词' }));

    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        style_profile: expect.objectContaining({
          custom_banned_phrases: ['空气凝固'],
        }),
      }),
    );

    fireEvent.click(screen.getByRole('button', { name: '预览编译指令' }));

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
  });

  it('provides quick section navigation to jump between core fields and style isolation', () => {
    const scrollIntoView = vi.fn();
    Element.prototype.scrollIntoView = scrollIntoView;
    render(
      <BookBlueprintFields
        projectId="alpha"
        content={emptyBook()}
        onChange={vi.fn()}
      />,
    );

    const styleJump = screen.getByRole('button', { name: '文风与拆书' });
    fireEvent.click(styleJump);
    expect(scrollIntoView).toHaveBeenCalled();
  });
});
