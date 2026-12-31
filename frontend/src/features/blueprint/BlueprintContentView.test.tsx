import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { BlueprintContentView } from './BlueprintContentView';
import type { BookBlueprintContent } from './types';

const content: BookBlueprintContent = {
  kind: 'book', premise: '守灯人在潮线闭合前整理一份未完成的远航手稿。\n'.repeat(30),
  themes: '记忆与代价', synopsis: '一次归航改变了港口的规矩。', structure: '三卷结构',
  style_requirements: '克制叙述', author_notes: '保留人物的沉默。', references: [], thread_plans: [], chapter_notes: [],
};

describe('BlueprintContentView reading', () => {
  it('renders full blueprint text directly without sticky nav, overview/full toggle, or expand buttons', () => {
    render(<BlueprintContentView content={content} />);
    expect(screen.queryByRole('navigation', { name: '蓝图阅读导航' })).toBeNull();
    expect(screen.queryByRole('tab', { name: '概览' })).toBeNull();
    expect(screen.queryByRole('tab', { name: '全文' })).toBeNull();
    expect(screen.queryByRole('button', { name: '展开创作前提' })).toBeNull();
    const premise = screen.getByRole('region', { name: '立意' }).querySelector('dd')!;
    expect(premise.className).not.toMatch(/line-clamp/);
    expect(premise.textContent).toBe(content.premise);
  });

  it('hides empty fields and empty groups instead of rendering 未填写 walls', () => {
    render(
      <BlueprintContentView
        content={{
          ...content,
          themes: '',
          synopsis: '',
          structure: '',
          style_requirements: '',
          author_notes: '',
        }}
      />,
    );
    expect(screen.getByRole('region', { name: '立意' })).toBeTruthy();
    expect(screen.queryByText('主题')).toBeNull();
    expect(screen.queryByRole('region', { name: '故事' })).toBeNull();
    expect(screen.queryByRole('region', { name: '执行' })).toBeNull();
    expect(document.body.textContent).not.toContain('未填写');
  });

  it('renders one calm empty state inside 立意 for an empty book blueprint', () => {
    render(
      <BlueprintContentView
        content={{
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
        }}
      />,
    );
    const region = screen.getByRole('region', { name: '立意' });
    expect(region.textContent).toContain('还没有写全书蓝图');
    expect(screen.queryByRole('region', { name: '故事' })).toBeNull();
    expect(screen.queryByRole('region', { name: '执行' })).toBeNull();
    expect(document.body.textContent).not.toContain('未填写');
  });

  it('renders one calm empty state inside 本章目标 for an empty chapter blueprint', () => {
    render(
      <BlueprintContentView
        content={{
          kind: 'chapter',
          title: '第1章',
          purpose: '',
          goals: [],
          direction: '',
          outline: [],
          conflict_and_emotion: '',
          author_notes: '',
          pov_entity_id: null,
          participant_entity_ids: [],
          references: [],
          thread_plans: [],
        }}
      />,
    );
    const region = screen.getByRole('region', { name: '本章目标' });
    expect(region.textContent).toContain('这一章还没有规划');
    expect(screen.queryByRole('region', { name: '怎么写' })).toBeNull();
    expect(screen.queryByRole('region', { name: '备注' })).toBeNull();
    expect(document.body.textContent).not.toContain('未填写');
  });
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
        reason: '上一章的蓝图已更新，请核对本章的章首情况。',
        warnings: [],
      }}
    />,
  );
  const text = document.body.textContent ?? '';
  expect(text).toContain('时间跳跃');
  expect(text).toContain('跳过雨夜赶路');
  expect(text).toContain('城南废祠');
  expect(text).toContain('神龛下响起叩击');
  expect(screen.getByTestId('continuity-stale-banner').textContent).toContain('上一章的蓝图已更新');
  expect(text).not.toContain('time_skip');
  expect(text).not.toContain('predecessor_changed');
});

it('章节阅读面展示从剧情图带回的场景和自定义类型', () => {
  const scene = {
    id: 'dinner', beat_kind: '余韵', title: '饭后', action: '父亲坐了下来。', outcome: '女儿把包挂上椅背。',
    emotion: '松了口气', subtext: '不着急了',
  };
  render(<BlueprintContentView content={{
    kind: 'chapter', title: '晚饭', purpose: '', direction: '', goals: [], outline: [],
    scene_beats: [scene, { id: 'day', title: '清晨', beat_kind: 'scene', subtext: '' }],
    summary: '父女共进晚餐。', conflict_and_emotion: '', author_notes: '',
    pov_entity_id: null, participant_entity_ids: [], references: [], thread_plans: [],
  }} />);
  const text = document.body.textContent;
  for (const value of [scene.outcome, scene.action, scene.emotion, scene.beat_kind, scene.subtext, '父女共进晚餐。']) {
    expect(text).toContain(value);
  }
  expect(text).not.toContain('scene');
});

it('章节阅读面渲染仅提及人物并将空标题场景节拍类型译为中文', () => {
  render(
    <BlueprintContentView
      content={{
        kind: 'chapter',
        title: '第4章',
        purpose: '借回忆交代旧怨',
        goals: [],
        direction: '',
        outline: [],
        conflict_and_emotion: '',
        author_notes: '',
        pov_entity_id: 'ent_shen',
        participant_entity_ids: ['ent_gu'],
        mentioned_entity_ids: ['ent_master'],
        references: [],
        thread_plans: [],
        scene_beats: [
          { id: 'b1', title: '', beat_kind: 'opening', subtext: '雾夜起笔' },
          { id: 'b2', title: '', beat_kind: 'conflict', subtext: '言语交锋' },
          { id: 'b3', title: '', beat_kind: 'reveal', subtext: '露出旧伤' },
          { id: 'b4', title: '', beat_kind: 'hook', subtext: '门外脚步' },
        ],
      }}
      actors={[
        { id: 'ent_shen', name: '沈青' },
        { id: 'ent_gu', name: '顾遥' },
        { id: 'ent_master', name: '故去的师父' },
      ]}
    />,
  );
  const text = document.body.textContent ?? '';
  expect(text).toContain('仅提及人物');
  expect(text).toContain('故去的师父');
  expect(text).toContain('本章场景');
  expect(text).not.toContain('Scene Beats');
  expect(text).toContain('开篇切入');
  expect(text).toContain('冲突回合');
  expect(text).toContain('揭示信息');
  expect(text).toContain('章末钩子');
  expect(text).not.toContain('opening');
  expect(text).not.toContain('ent_master');
});

it('全书蓝图阅读面渲染角色声音卡与结构化文风参数', () => {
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
        character_voice_cards: [
          {
            entity_id: 'ent_shen',
            speech_traits: '语句简短，习惯先给结论',
            catchphrases: ['账还没清'],
            taboo_phrases: ['命运的齿轮'],
          },
        ],
      }}
      actors={[{ id: 'ent_shen', name: '沈青' }]}
    />,
  );
  const text = document.body.textContent ?? '';
  expect(text).toContain('文风偏好');
  expect(text).not.toContain('编译文风引擎参数');
  expect(text).toContain('角色声音卡');
  expect(text).toContain('沈青');
  expect(text).toContain('语句简短，习惯先给结论');
  expect(text).toContain('口头禅：账还没清');
  expect(text).toContain('禁用表达：命运的齿轮');
});
