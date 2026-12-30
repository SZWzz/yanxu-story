import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { BlueprintContentView } from './BlueprintContentView';
import type { BookBlueprintContent } from './types';

const content: BookBlueprintContent = {
  kind: 'book', premise: '守灯人在潮线闭合前整理一份未完成的远航手稿。\n'.repeat(30),
  themes: '记忆与代价', synopsis: '一次归航改变了港口的规矩。', structure: '三卷结构',
  style_requirements: '克制叙述', author_notes: '保留人物的沉默。', references: [], thread_plans: [], chapter_notes: [],
};

// jsdom has no layout engine. Browser coverage checks actual four-line geometry.
beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockImplementation(function (this: HTMLElement) {
    return this.tagName === 'DD' && (this.textContent?.length ?? 0) > 100 ? 200 : 20;
  });
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(80);
});
afterEach(() => vi.restoreAllMocks());

describe('BlueprintContentView reading', () => {
  it('expands long fields locally and can show the whole blueprint without changing its content', () => {
    render(<BlueprintContentView content={content} />);
    const expand = screen.getByRole('button', { name: '展开创作前提' });
    const valueId = expand.getAttribute('aria-controls')!;
    expect(expand.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(expand);
    expect(screen.getByRole('button', { name: '收起创作前提' }).getAttribute('aria-expanded')).toBe('true');
    fireEvent.click(screen.getByRole('tab', { name: '全文' }));
    expect(screen.queryByRole('button', { name: '收起创作前提' })).toBeNull();
    expect(document.getElementById(valueId)?.textContent).toBe(content.premise);
  });

  it('jumps to a named group and moves keyboard focus there', () => {
    const scroll = vi.fn();
    const previous = HTMLElement.prototype.scrollIntoView;
    HTMLElement.prototype.scrollIntoView = scroll;
    try {
      render(<BlueprintContentView content={content} />);
      const navigation = screen.getByRole('navigation', { name: '蓝图阅读导航' });
      fireEvent.click(within(navigation).getByRole('button', { name: '定位执行' }));
      const group = screen.getByRole('region', { name: '执行' });
      expect(document.activeElement).toBe(group);
      expect(scroll).toHaveBeenCalledOnce();
    } finally {
      if (previous) HTMLElement.prototype.scrollIntoView = previous;
      else delete (HTMLElement.prototype as { scrollIntoView?: unknown }).scrollIntoView;
    }
  });
});

it('概览把长字段限制为四行，单项展开和全文保留完整内容', () => {
  render(<BlueprintContentView content={content} />);
  const button = screen.getByRole('button', { name: '展开创作前提' });
  const text = document.getElementById(button.getAttribute('aria-controls')!)!;
  expect(text.classList.contains('line-clamp-4')).toBe(true);
  fireEvent.click(button);
  expect(text.className).not.toMatch(/line-clamp/);
  expect(text.textContent).toBe(content.premise);
  fireEvent.click(screen.getByRole('tab', { name: '全文' }));
  expect(text.className).not.toMatch(/line-clamp/);
});

it('较短但在窄列实际溢出的字段也能展开，不依赖固定字数', () => {
  const scroll = vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockReturnValue(160);
  const client = vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(80);
  try {
    render(<BlueprintContentView content={{ ...content, premise: '一句有边界的前提。'.repeat(12) }} />);
    expect(screen.getByRole('button', { name: '展开创作前提' })).toBeTruthy();
  } finally { scroll.mockRestore(); client.mockRestore(); }
});

it('蓝图字段是文档式分隔，不再是一张张嵌套卡片', () => {
  render(<BlueprintContentView content={content} />);
  const field = screen.getByRole('region', { name: '立意' }).querySelector('dl > div')!;
  expect(field.className).not.toMatch(/rounded-card|bg-field/);
  expect(field.className).toMatch(/border-b/);
  const label = field.querySelector('dt')!;
  expect(label.className).toMatch(/text-meta/);
});

it('章节阅读面显示人物与故事线名称，不暴露原始 ent_/thread_ ID', () => {
  render(
    <BlueprintContentView
      content={{
        kind: 'chapter',
        title: '第八章 茶棚试探',
        purpose: '试探口风',
        goals: [],
        direction: '克制对话',
        outline: [],
        conflict_and_emotion: '',
        author_notes: '',
        pov_entity_id: 'ent_shen_123',
        participant_entity_ids: ['ent_gu_456', 'ent_unknown_789'],
        references: [],
        thread_plans: [{ thread_id: 'thread_jade_1', note: '暗中换手' }],
      }}
      actors={[
        { id: 'ent_shen_123', name: '沈青' },
        { id: 'ent_gu_456', name: '顾遥' },
      ]}
      threads={[{ id: 'thread_jade_1', title: '青铜印信' }]}
    />,
  );
  const text = document.body.textContent ?? '';
  expect(text).toContain('沈青');
  expect(text).toContain('顾遥');
  expect(text).toContain('青铜印信');
  expect(text).toContain('暗中换手');
  expect(text).not.toContain('ent_shen_123');
  expect(text).not.toContain('ent_gu_456');
  expect(text).not.toContain('ent_unknown_789');
  expect(text).not.toContain('thread_jade_1');
});

it('全书蓝图阅读面将文风引擎枚举翻译为作者可读中文', () => {
  render(
    <BlueprintContentView
      content={{
        ...content,
        style_profile: {
          pov_distance: 'close_third',
          sentence_rhythm: 'action_short',
          default_scene_type: 'auto',
          anti_ai_strictness: 'strict',
        },
      }}
    />,
  );
  const text = document.body.textContent ?? '';
  expect(text).toContain('贴身第三人称限知');
  expect(text).toContain('短句动作推动');
  expect(text).toContain('自动随场景切换');
  expect(text).toContain('严格');
  expect(text).not.toContain('close_third');
  expect(text).not.toContain('action_short');
  expect(text).not.toContain('strict');
});

it('章节阅读面渲染跨章承接并用中文展示过渡方式与上游改版告警', () => {
  render(
    <BlueprintContentView
      content={{
        kind: 'chapter',
        title: '第2章',
        purpose: '承接上一章危机',
        goals: [],
        direction: '',
        outline: [],
        conflict_and_emotion: '',
        author_notes: '',
        pov_entity_id: null,
        participant_entity_ids: [],
        references: [],
        thread_plans: [],
        continuity: {
          transition_mode: 'time_skip',
          transition_note: '跳过雨夜赶路',
          entry_state: { time_anchor: '破晓', location: '城南废祠' },
          exit_state: { hook: '神龛下响起叩击' },
        },
      }}
      predecessorHandoff={{
        available: true,
        source_kind: 'blueprint_exit',
        chapter_id: 'ch_1',
        chapter_title: '第1章',
        blueprint_revision_id: 'bp_v2',
        settlement_id: null,
        exit_state: { location: '茶棚' },
      }}
      continuityStatus={{
        state: 'predecessor_changed',
        reason: '上游章节蓝图已改版，当前承接引用可能已过期。',
        warnings: [],
      }}
    />,
  );
  const text = document.body.textContent ?? '';
  expect(text).toContain('时间跳跃');
  expect(text).toContain('跳过雨夜赶路');
  expect(text).toContain('城南废祠');
  expect(text).toContain('神龛下响起叩击');
  expect(screen.getByTestId('continuity-stale-banner').textContent).toContain('上游章节蓝图已改版');
  expect(text).not.toContain('time_skip');
  expect(text).not.toContain('predecessor_changed');
});
