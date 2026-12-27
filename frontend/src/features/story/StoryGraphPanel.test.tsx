import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  fetchRelationTypes,
  fetchStoryGraph,
  fetchStoryPositions,
  type StoryGraphProjection,
} from '../../services/story';
import { StoryGraphPanel } from './StoryGraphPanel';

vi.mock('../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  fetchRelationTypes: vi.fn(async () => ({ kind: 'ok', types: [{ id: 'friend', label: '朋友' }] })),
  fetchStoryPositions: vi.fn(async () => ({ kind: 'ok', positions: [
    { id: 'pos_1', label: '灯塔初见', ordinal: 1 },
    { id: 'pos_2', label: '夜航', ordinal: 2 },
  ] })),
  fetchStoryGraph: vi.fn(),
}));

function graph(over: Partial<StoryGraphProjection> = {}): StoryGraphProjection {
  return {
    project_id: 'alpha',
    nodes: [
      { id: 'ent_1', type: 'entity', kind: 'character', label: '林九', status: 'active', level: 0 },
      { id: 'ent_2', type: 'entity', kind: 'character', label: '周闻', status: 'active', level: 1 },
    ],
    edges: [{
      id: 'rel_1', source: 'ent_1', target: 'ent_2', source_type: 'entity', target_type: 'entity',
      family: 'relationship', type: 'friend', label: '朋友', status: 'active', level: 1,
    }],
    scope: {
      purpose: 'author_view', viewer_entity_id: null, at_position_id: null,
      reader_position_id: null, filtered: false, limited: false,
    },
    page: {
      depth: 1, node_limit: 100, edge_limit: 200, truncated: false,
      can_continue: true, continuation: 'increase-depth',
    },
    withheld: [],
    ...over,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchRelationTypes).mockResolvedValue({ kind: 'ok', types: [{ id: 'friend', label: '朋友' }] });
  vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [
    { id: 'pos_1', label: '灯塔初见', ordinal: 1, project_id: 'alpha', chapter_id: null, calendar_label: '', revision_id: '1', metadata: {}, created_at: '', updated_at: '' },
    { id: 'pos_2', label: '夜航', ordinal: 2, project_id: 'alpha', chapter_id: null, calendar_label: '', revision_id: '1', metadata: {}, created_at: '', updated_at: '' },
  ] });
  vi.mocked(fetchStoryGraph).mockResolvedValue({ kind: 'ok', graph: graph() });
});

describe('StoryGraphPanel', () => {
  it('sends relationship, story-time, reader-progress, and POV filters to the backend', async () => {
    render(
      <StoryGraphPanel
        projectId="alpha"
        initialFocus={{ id: 'ent_1', type: 'entity', label: '林九' }}
        onOpenEntity={vi.fn()}
      />,
    );
    await waitFor(() => expect(fetchStoryGraph).toHaveBeenCalled());
    const choose = async (label: string, option: string) => {
      fireEvent.click(screen.getByRole('button', { name: new RegExp(label) }));
      fireEvent.click(await screen.findByRole('option', { name: option }));
    };
    await choose('关系类型', '朋友');
    await choose('故事时点', '1 · 灯塔初见');
    await choose('读者进度', '2 · 夜航');
    await choose('视角人物', '周闻');
    await choose('展开深度', '二跳');

    await waitFor(() => expect(fetchStoryGraph).toHaveBeenLastCalledWith('alpha', {
      focusType: 'entity', focusId: 'ent_1', relationshipType: 'friend',
      atPositionId: 'pos_1', readerPositionId: 'pos_2', viewerEntityId: 'ent_2',
      depth: 2, nodeLimit: 100, edgeLimit: 200,
    }));
  });

  it('保留“全部关系/不指定/作者范围”的显式清除选项', async () => {
    render(
      <StoryGraphPanel
        projectId="alpha"
        initialFocus={{ id: 'ent_1', type: 'entity', label: '林九' }}
        onOpenEntity={vi.fn()}
      />,
    );
    await waitFor(() => expect(fetchStoryGraph).toHaveBeenCalled());
    const choose = async (label: string, option: string) => {
      fireEvent.click(screen.getByRole('button', { name: new RegExp(label) }));
      fireEvent.click(await screen.findByRole('option', { name: option }));
    };
    await choose('关系类型', '朋友');
    await choose('故事时点', '1 · 灯塔初见');
    await choose('读者进度', '2 · 夜航');
    await choose('视角人物', '周闻');

    await choose('关系类型', '全部关系');
    await choose('故事时点', '不指定');
    await choose('读者进度', '不指定');
    await choose('视角人物', '作者范围');

    await waitFor(() => expect(fetchStoryGraph).toHaveBeenLastCalledWith('alpha', expect.objectContaining({
      relationshipType: '', atPositionId: '', readerPositionId: '', viewerEntityId: '',
    })));
  });

  it('lets the author continue from a visible node and open relationship evidence', async () => {
    const onOpenEntity = vi.fn();
    render(
      <StoryGraphPanel
        projectId="alpha"
        initialFocus={{ id: 'ent_1', type: 'entity', label: '林九' }}
        onOpenEntity={onOpenEntity}
      />,
    );
    await screen.findByRole('button', { name: '围绕「周闻」聚焦' });
    fireEvent.click(screen.getByRole('button', { name: '围绕「周闻」聚焦' }));
    await waitFor(() => expect(fetchStoryGraph).toHaveBeenLastCalledWith('alpha', expect.objectContaining({ focusId: 'ent_2' })));

    fireEvent.click(screen.getByRole('button', { name: '再展开一层' }));
    await waitFor(() => expect(fetchStoryGraph).toHaveBeenLastCalledWith('alpha', expect.objectContaining({ depth: 2 })));
    fireEvent.click(screen.getByRole('button', { name: /林九.*朋友.*周闻/ }));
    const details = screen.getByText(/关系阶段：进行中/);
    expect(details).toBeTruthy();
    fireEvent.click(within(details.parentElement as HTMLElement).getByRole('button', { name: '打开资料与证据' }));
    expect(onOpenEntity).toHaveBeenCalledWith('ent_1');
  });

  it('makes SVG nodes clickable to open entities, supports zoom/pan controls, and curves intra-column edges', async () => {
    const onOpenEntity = vi.fn();
    vi.mocked(fetchStoryGraph).mockResolvedValueOnce({
      kind: 'ok',
      graph: graph({
        nodes: [
          { id: 'ent_1', type: 'entity', kind: 'character', label: '林九', status: 'active', level: 0 },
          { id: 'ent_2', type: 'entity', kind: 'character', label: '周闻', status: 'active', level: 1 },
          { id: 'ent_3', type: 'entity', kind: 'character', label: '沈青', status: 'active', level: 1 },
          { id: 'ent_4', type: 'entity', kind: 'character', label: '顾宁', status: 'active', level: 1 },
        ],
        edges: [
          {
            id: 'rel_1', source: 'ent_1', target: 'ent_2', source_type: 'entity', target_type: 'entity',
            family: 'relationship', type: 'friend', label: '朋友', status: 'active', level: 1,
          },
          {
            id: 'rel_col', source: 'ent_2', target: 'ent_4', source_type: 'entity', target_type: 'entity',
            family: 'relationship', type: 'ally', label: '同盟', status: 'active', level: 1,
          },
        ],
      }),
    });
    render(
      <StoryGraphPanel
        projectId="alpha"
        initialFocus={{ id: 'ent_1', type: 'entity', label: '林九' }}
        onOpenEntity={onOpenEntity}
      />,
    );

    const canvas = await screen.findByRole('img', { name: '局部关系图画布' });
    expect(canvas.closest('[aria-hidden="true"]')).toBeNull();
    // Intra-column edge renders as curved path instead of overlapping straight line
    expect(canvas.querySelectorAll('path').length).toBeGreaterThanOrEqual(1);

    fireEvent.click(within(canvas).getByRole('button', { name: /打开资料 周闻/ }));
    expect(onOpenEntity).toHaveBeenCalledWith('ent_2');

    expect(screen.getByTestId('story-graph-zoom-label').textContent).toBe('100%');
    fireEvent.click(screen.getByRole('button', { name: '放大' }));
    expect(screen.getByTestId('story-graph-zoom-label').textContent).not.toBe('100%');
    fireEvent.click(screen.getByRole('button', { name: '重置视图' }));
    expect(screen.getByTestId('story-graph-zoom-label').textContent).toBe('100%');
  });
});
