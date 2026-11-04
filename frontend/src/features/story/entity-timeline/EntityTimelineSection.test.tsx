import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  fetchEntityTimeline,
  fetchStoryPositions,
  type StoryEntityTimelineProjection,
  type StoryEntityRow,
  type StoryPositionRow,
  type StoryRelationshipEpisodeRow,
  type StoryRelationshipRow,
} from '../../../services/story';
import { EntityTimelineSection } from './EntityTimelineSection';

vi.mock('../../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>() ),
  fetchEntityTimeline: vi.fn(),
  fetchStoryPositions: vi.fn(),
}));

const PERSON: StoryEntityRow = {
  id: 'ent_person', project_id: 'alpha', kind: 'character', name: '示例人物', summary: '',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_1', source_stamp: null,
  created_at: '', updated_at: '',
};

const POSITION: StoryPositionRow = {
  id: 'pos_1', project_id: 'alpha', label: '灯塔初见', chapter_id: null, ordinal: null,
  calendar_label: '', revision_id: 'rev_1', metadata: {}, created_at: '', updated_at: '',
};

const RELATIONSHIP: StoryRelationshipRow = {
  id: 'rel_1', project_id: 'alpha', source_entity_id: PERSON.id, target_entity_id: 'ent_other',
  relation_type: 'friend', direction: null, status: 'active', confidence: 'confirmed', source: 'author',
  visibility: 'public', revision_id: 'rev_1', source_stamp: null, evidence: [], notes: '',
  valid_from: null, valid_to: null, metadata: {}, created_at: '', updated_at: '',
};

const DISPUTED_EPISODES: StoryRelationshipEpisodeRow[] = [
  {
    id: 'ep_occurred', project_id: 'alpha', relationship_id: RELATIONSHIP.id,
    start_position_id: POSITION.id, end_position_id: null, status: 'active', occurrence: 'occurred',
    origin: 'authored', overlap_accepted: true, notes: '', evidence: [{ source: '作者证据甲', locator: '第1段' }],
    metadata: {}, revision_id: 'rev_1', created_at: '', updated_at: '',
  },
  {
    id: 'ep_planned', project_id: 'alpha', relationship_id: RELATIONSHIP.id,
    start_position_id: POSITION.id, end_position_id: null, status: 'ended', occurrence: 'planned',
    origin: 'authored', overlap_accepted: true, notes: '', evidence: [{ source: '作者证据乙', locator: '大纲第2幕' }],
    metadata: {}, revision_id: 'rev_1', created_at: '', updated_at: '',
  },
];

const TIMELINE = {
  entity: PERSON,
  position: { ...POSITION, chapter: null },
  relationships: [{
    relationship: RELATIONSHIP,
    at_position: {
      relationship_id: RELATIONSHIP.id, at_position_id: POSITION.id, status: 'disputed',
      episode: null, candidates: DISPUTED_EPISODES, occurrence: null,
      reason: 'several episodes cover this position with different statuses',
    },
    episodes: DISPUTED_EPISODES,
    episodes_truncated: false,
  }], unplaced_relationships: [],
  events: [{
    event: {
      id: 'event_1', project_id: 'alpha', title: '归还钥匙', summary: '', position_id: 'pos_1',
      occurrence: 'planned', evidence: [{ source: 'chapters/chapter-3.md', locator: '第2段', quote: '他把钥匙放下。' }],
      metadata: {}, revision_id: 'rev_1', created_at: '', updated_at: '',
    },
    storyline_refs: [],
  }, {
    event: {
      id: 'event_2', project_id: 'alpha', title: '没有原文的事件', summary: '', position_id: 'pos_1',
      occurrence: 'occurred', evidence: [], metadata: {}, revision_id: 'rev_1', created_at: '', updated_at: '',
    },
    storyline_refs: [],
  }],
  untimed_events: [], untimed_facts: [],
  coverage: {
    relationship_count: 1, unplaced_relationship_count: 0, event_count: 2,
    untimed_event_count: 0, fact_count: 0, truncated: {},
  },
} as StoryEntityTimelineProjection;

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [POSITION], hasMore: false });
  vi.mocked(fetchEntityTimeline).mockResolvedValue({ kind: 'ok', timeline: TIMELINE });
});

describe('EntityTimelineSection', () => {
  it('loads a chosen position and preserves planned status and source evidence', async () => {
    const onOpenSource = vi.fn();
    render(<EntityTimelineSection
      projectId="alpha" entity={PERSON} relationTypes={[]} namesById={new Map()}
      refreshToken={0} onOpenSource={onOpenSource}
    />);

    expect(fetchEntityTimeline).not.toHaveBeenCalled();
    const positionSelect = screen.getByRole('button', { name: /查看时点/ });
    expect(positionSelect.tagName).toBe('BUTTON');
    await waitFor(() => expect(positionSelect.hasAttribute('disabled')).toBe(false));
    fireEvent.click(positionSelect);
    const position = await screen.findByRole('option', { name: '灯塔初见 · 顺序待定' });
    fireEvent.click(position);

    expect((await screen.findByText('归还钥匙')).textContent).toContain('归还钥匙');
    expect(screen.getAllByText(/计划中/)).toHaveLength(2);
    expect(screen.getByText(/第2段/).textContent).toContain('第2段');
    expect(screen.getByText('作者证据甲 · 第1段').textContent).toContain('作者证据甲');
    expect(screen.getByText('作者证据乙 · 大纲第2幕').textContent).toContain('作者证据乙');
    expect(screen.getByText(/存在争议/).textContent).toContain('存在争议');
    expect(screen.getByText(/多个阶段覆盖此位置，状态不同/).textContent).toContain('多个阶段覆盖此位置');
    expect(screen.getAllByText('暂无登记的原文证据。')).toHaveLength(1);
    expect(fetchEntityTimeline).toHaveBeenCalledWith('alpha', PERSON.id, 'pos_1');
    fireEvent.click(screen.getByRole('button', { name: '打开来源' }));
    expect(onOpenSource).toHaveBeenCalledWith('chapters/chapter-3.md');
    expect(positionSelect.textContent).toContain('灯塔初见');
  });

  it('shows empty and failed states without selecting a position implicitly', async () => {
    vi.mocked(fetchStoryPositions).mockResolvedValueOnce({ kind: 'ok', positions: [], hasMore: false });
    const { rerender } = render(<EntityTimelineSection
      projectId="alpha" entity={PERSON} relationTypes={[]} namesById={new Map()}
      refreshToken={0} onOpenSource={vi.fn()}
    />);
    expect((await screen.findByText(/还没有故事位置/)).textContent).toContain('还没有故事位置');
    expect(fetchEntityTimeline).not.toHaveBeenCalled();

    vi.mocked(fetchStoryPositions).mockResolvedValueOnce({ kind: 'failed', detail: '服务不可用' });
    rerender(<EntityTimelineSection
      projectId="alpha" entity={PERSON} relationTypes={[]} namesById={new Map()}
      refreshToken={1} onOpenSource={vi.fn()}
    />);
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('服务不可用'));
  });
});
