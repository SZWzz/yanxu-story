import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { ChapterPrewriteChecklistDrawer } from './ChapterPrewriteChecklistDrawer';
import { StoryFaceBar } from '../story/StoryFaceBar';
import { ToolCallDetails } from '../agent/timeline/ToolCalls';

vi.mock('../../services/story', () => ({
  fetchThreadPayoffStatus: vi.fn(async () => ({
    kind: 'ok',
    status: {
      project_id: 'alpha',
      chapter_id: 'ch_1',
      current_chapter_order: 3,
      overdue_count: 1,
      approaching_count: 0,
      on_track_count: 0,
      settled_count: 0,
      unscheduled_count: 0,
      items: [
        {
          thread_id: 'th_1',
          title: '银钥匙下落',
          status: 'active',
          thread_kind: 'foreshadowing',
          payoff_priority: 'high',
          payoff_min_chapter: 1,
          payoff_max_chapter: 2,
          urgency_status: 'overdue',
          overdue_by: 1,
          payoff_nodes_occurred: 0,
          payoff_nodes_planned: 1,
          node_count: 1,
        },
      ],
    },
  })),
}));

vi.mock('../blueprint/services', () => ({
  fetchChapterCognitionGaps: vi.fn(async () => ({
    kind: 'ok',
    value: {
      project_id: 'alpha',
      chapter_id: 'ch_1',
      actor_count: 2,
      gap_count: 1,
      items: [
        {
          record_id: 'ent_secret',
          record_type: 'entity',
          record_label: '失踪名单',
          hints: [
            { entity_id: 'e1', entity_name: '林渡', stance: 'knows', stance_label: '已知', content: '' },
            { entity_id: 'e2', entity_name: '沈岸', stance: 'unaware', stance_label: '未知', content: '' },
          ],
        },
      ],
    },
  })),
}));

describe('P2 创作流畅度组件', () => {
  it('ChapterPrewriteChecklistDrawer 展开后展示临期/超期伏笔、认知差并可跳转故事资料', async () => {
    const onOpenStoryTarget = vi.fn();
    render(
      <ChapterPrewriteChecklistDrawer
        projectId="alpha"
        chapterId="ch_1"
        onOpenStoryTarget={onOpenStoryTarget}
      />,
    );

    const summary = screen.getByText(/写前提醒（伏笔与人物视角）/);
    fireEvent.click(summary);
    const details = screen.getByTestId('chapter-prewrite-checklist') as HTMLDetailsElement;
    details.open = true;
    fireEvent(details, new Event('toggle'));

    expect(await screen.findByText(/银钥匙下落/)).toBeTruthy();
    expect(screen.getByText(/需要留意的伏笔/)).toBeTruthy();
    expect(screen.getByText(/同场人物各自知道什么/)).toBeTruthy();
    expect(screen.getByText(/失踪名单/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '前往伏笔与故事线' }));
    expect(onOpenStoryTarget).toHaveBeenCalledWith('threads');
    fireEvent.click(screen.getByRole('button', { name: '查看角色资料与资源' }));
    expect(onOpenStoryTarget).toHaveBeenCalledWith('entities');
  });

  it('inline 模式默认收起为轻触发入口，展开后才渲染卡片底色', () => {
    render(
      <ChapterPrewriteChecklistDrawer
        inline
        projectId="alpha"
        chapterId="ch_1"
      />,
    );

    const details = screen.getByTestId('chapter-prewrite-checklist');
    expect(details.className).toContain('open:basis-full');
    expect(details.className).toContain('open:bg-inset');
    expect(details.className).not.toMatch(/(^|\s)bg-inset(\s|$)/);
    expect(screen.getByText('写前速览')).toBeTruthy();
  });

  it('StoryFaceBar 允许单次点击切换核心资料面', () => {
    const onChangeFace = vi.fn();
    render(<StoryFaceBar face="entities" onChangeFace={onChangeFace} />);

    fireEvent.click(screen.getByRole('button', { name: '故事线' }));
    expect(onChangeFace).toHaveBeenCalledWith('threads');
    fireEvent.click(screen.getByRole('button', { name: '事实' }));
    expect(onChangeFace).toHaveBeenCalledWith('facts');
    expect(screen.queryByRole('button', { name: '记忆' })).toBeNull();
    expect(screen.queryByRole('button', { name: '历史' })).toBeNull();
    expect(screen.queryByRole('button', { name: '关系' })).toBeNull();
    expect(screen.queryByRole('button', { name: '时间' })).toBeNull();
    expect(screen.queryByRole('button', { name: '工作流' })).toBeNull();
  });

  it('ToolCallDetails 为已完成的暂存工具提供版本管理与对应工作面直达入口', () => {
    const onOpenVersion = vi.fn();
    const onOpenNarrativeTarget = vi.fn();
    render(
      <ToolCallDetails
        call={{
          key: 'tc_1',
          sequence: 1,
          toolName: 'stage_blueprint_proposal',
          status: '已完成',
          args: { summary: '补充设定' },
          result: {},
          steps: [],
        }}
        onOpenVersion={onOpenVersion}
        onOpenNarrativeTarget={onOpenNarrativeTarget}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: '前往版本管理采用' }));
    expect(onOpenVersion).toHaveBeenCalledWith('proposals');
    fireEvent.click(screen.getByRole('button', { name: '查看全书蓝图' }));
    expect(onOpenNarrativeTarget).toHaveBeenCalledWith('book-blueprint');
  });
});
