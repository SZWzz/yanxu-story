import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('./services', async () => {
  const actual = await vi.importActual<typeof import('./services')>('./services');
  return {
    ...actual,
    importBlueprintAnalysis: vi.fn(),
  };
});

import { importBlueprintAnalysis } from './services';
import { BookBlueprintFields } from './BookBlueprintFields';
import type { BookBlueprintContent } from './types';

function emptyBook(): BookBlueprintContent {
  return {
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
  };
}

describe('BookBlueprintFields analysis import & reference isolation', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('imports book analysis structure and reference proper noun isolation list', async () => {
    const onChange = vi.fn();
    vi.mocked(importBlueprintAnalysis).mockResolvedValue({
      kind: 'ok',
      value: {
        source_analysis_path: 'notes/ref.md',
        template_name: '参考样本甲',
        suggested_structure: '- 第1章：雨夜切入',
        reference_isolation: {
          source_analysis_path: 'notes/ref.md',
          template_name: '参考样本甲',
          forbidden_proper_nouns: ['顾长安', '天机阁'],
          local_replacement_hints: {},
        },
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
    fireEvent.click(styleDisclosure.querySelector('summary')!);
    fireEvent.click(screen.getByRole('button', { name: '从拆书导入' }));
    fireEvent.change(screen.getByLabelText('项目内拆书笔记路径'), { target: { value: 'notes/ref.md' } });
    fireEvent.click(screen.getByRole('button', { name: '提取结构与隔离专名' }));

    await waitFor(() => {
      expect(importBlueprintAnalysis).toHaveBeenCalledWith(
        'alpha',
        { sourcePath: 'notes/ref.md', markdownText: '' },
      );
    });
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        structure: '- 第1章：雨夜切入',
        reference_isolation: expect.objectContaining({
          template_name: '参考样本甲',
          forbidden_proper_nouns: ['顾长安', '天机阁'],
        }),
      }),
    );
  });
});
