import { render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchPlaceProfile, patchPlaceProfile } from '../../services/storyPlaceProfile';
import { fetchRelationships, type StoryEntityRow } from '../../services/story';
import { EntityDetailPanel } from './EntityDetailPanel';

vi.mock('../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  fetchEntities: vi.fn(async () => ({ kind: 'ok', entities: [], options: [] })),
  fetchEntity: vi.fn(async () => ({ kind: 'not-found' })),
  fetchEntityTimeline: vi.fn(async () => ({
    kind: 'ok',
    timeline: { entity_id: '', entries: [], positions: [], truncated: false },
  })),
  fetchStoryPositions: vi.fn(async () => ({ kind: 'ok', positions: [] })),
  fetchStoryRecordScope: vi.fn(async () => ({
    kind: 'ok',
    scope: {
      record_type: 'entity', record_id: '', viewer_entity_id: null, purpose: 'author_view',
      visibility: '', pov_grant_count: 0, occurred_at_position_id: null, disclosed_at_position_id: null,
      evidence_state: 'fresh', degraded: false, allowed: true, reasons: [],
    },
  })),
  fetchStoryVisibilityGrants: vi.fn(async () => ({ kind: 'ok', grants: [], hasMore: false })),
  fetchStoryDisclosures: vi.fn(async () => ({ kind: 'ok', disclosures: [], hasMore: false })),
  fetchStoryAssets: vi.fn(async () => ({ kind: 'ok', assets: [], hasMore: false })),
  fetchRelationships: vi.fn(async () => ({ kind: 'ok', relationships: [] })),
  fetchFacts: vi.fn(async () => ({ kind: 'ok', facts: [] })),
  fetchCognitions: vi.fn(async () => ({ kind: 'ok', cognitions: [], hasMore: false })),
  fetchStoryGraph: vi.fn(async () => ({ kind: 'failed', detail: 'not needed here' })),
}));
vi.mock('../../services/storyPlaceProfile', () => ({
  fetchPlaceProfile: vi.fn(),
  patchPlaceProfile: vi.fn(),
}));

const PLACE: StoryEntityRow = {
  id: 'ent_place', project_id: 'alpha', kind: 'place', name: '雾港', summary: '港口北侧的灯塔',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_place_1', source_stamp: null,
  created_at: '', updated_at: '',
};

function renderPanel(entity = PLACE) {
  render(
    <EntityDetailPanel
      projectId="alpha"
      entity={entity}
      namesById={new Map([['ent_other', '守灯人']])}
      entitySummaries={{ ent_other: '这是一段很长的关联资料简介，不应复制进关系摘要。'.repeat(30) }}
      relationTypes={[{ id: 'custom_guard', label: '守护' }]}
      sourcePath={null}
      refreshToken={0}
      onOpenSource={vi.fn()}
      onOpenEntity={vi.fn()}
      onEditStoryline={vi.fn()}
      onOpenLegacyManager={vi.fn()}
      onUpdate={vi.fn()}
      onUpdateRelationship={vi.fn()}
      onEntityReloaded={vi.fn()}
      onDeleteEntity={vi.fn()}
      onCreateRelationship={vi.fn()}
      onRelationshipCreated={vi.fn()}
    />,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchPlaceProfile).mockResolvedValue({
    kind: 'ok',
    profile: { entity_id: PLACE.id, profile: { place_type: '灯塔' }, revision_id: PLACE.revision_id },
  });
  vi.mocked(patchPlaceProfile).mockResolvedValue({ kind: 'ok', profile: {
    entity_id: PLACE.id, profile: { place_type: '灯塔' }, revision_id: PLACE.revision_id,
  } });
});

describe('EntityDetailPanel 简介与档案互不拼接', () => {
  it('长版本号缩写展示，悬停与辅助技术仍可读取完整版本', async () => {
    const revision = 'rev_header_long_1234567890abcdef';
    renderPanel({ ...PLACE, revision_id: revision });
    const meta = await screen.findByTestId('entity-header-meta');
    const version = within(meta).getByTitle(revision);
    expect(version.textContent).toBe(revision.slice(0, 12));
    expect(version.getAttribute('aria-label')).toBe(`资料版本 ${revision}`);
  });

  it('卡头使用真实版本，依据读取失败时不显示零条成功摘要', async () => {
    vi.mocked(fetchRelationships).mockResolvedValueOnce({ kind: 'failed', detail: '离线' });
    renderPanel();
    const meta = await screen.findByTestId('entity-header-meta');
    await waitFor(() => expect(meta.textContent).toContain('关联读取失败'));
    expect(meta.textContent).toContain(PLACE.revision_id);
    expect(meta.textContent).toContain('证据未完整读取');
    expect(meta.textContent).not.toContain('0 条关联');
    expect(meta.textContent).not.toContain('0 条证据');
  });

  it('关联有后续页时卡头只报告已读数量', async () => {
    vi.mocked(fetchRelationships).mockResolvedValueOnce({ kind: 'ok', relationships: [], hasMore: true });
    renderPanel();
    const meta = await screen.findByTestId('entity-header-meta');
    await waitFor(() => expect(meta.textContent).toContain('已读 0 条关联'));
    expect(meta.textContent).toContain('已读 0 条证据');
  });

  it('关联摘要展示对象与关系类型，不把关联资料正文复制进摘要', async () => {
    vi.mocked(fetchRelationships).mockResolvedValueOnce({
      kind: 'ok', relationships: [{
        id: 'rel_guard', project_id: 'alpha', source_entity_id: PLACE.id,
        target_entity_id: 'ent_other', relation_type: 'custom_guard', status: 'active',
        confidence: 'confirmed', visibility: 'public', notes: '', evidence: [],
        direction: null, source: 'manual', source_stamp: null,
        valid_from: null, valid_to: null, metadata: {},
        revision_id: 'rev_relation_1', created_at: '', updated_at: '',
      }],
    });
    renderPanel();

    const summary = within(screen.getByTestId('entity-relations-summary'));
    expect(await summary.findByText(/守灯人（守护）/)).toBeTruthy();
    expect(summary.queryByText(/这是一段很长的关联资料简介/)).toBeNull();
    expect(screen.getByRole('button', { name: '编辑关系' })).toBeTruthy();
  });

  it('简介只出现一次，档案值只出现在档案区', async () => {
    renderPanel();

    expect(await screen.findByRole('heading', { name: '雾港' })).toBeTruthy();
    expect(screen.getAllByText('港口北侧的灯塔')).toHaveLength(1);
    expect(screen.getByText('灯塔')).toBeTruthy();
    // 简介绝不因为档案存在而被并进档案文本。
    expect(screen.getByTestId('profile-read-place_type').textContent).toBe('灯塔');
  });

  it('档案读取失败时保留名字与简介，并给这一块自己的重试入口', async () => {
    vi.mocked(fetchPlaceProfile).mockResolvedValue({ kind: 'failed', detail: '网络不可达' });
    renderPanel();

    expect(await screen.findByRole('heading', { name: '雾港' })).toBeTruthy();
    expect(screen.getByText('港口北侧的灯塔')).toBeTruthy();

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('地点档案读取失败');
    await waitFor(() => expect(screen.getByRole('button', { name: '重新读取' })).toBeTruthy());
  });

  it('空档案只留补充入口，不挤占简介区', async () => {
    vi.mocked(fetchPlaceProfile).mockResolvedValue({
      kind: 'ok',
      profile: { entity_id: PLACE.id, profile: {}, revision_id: PLACE.revision_id },
    });
    renderPanel();

    expect(await screen.findByRole('button', { name: '补充档案' })).toBeTruthy();
    expect(screen.getAllByText('港口北侧的灯塔')).toHaveLength(1);
  });
});
