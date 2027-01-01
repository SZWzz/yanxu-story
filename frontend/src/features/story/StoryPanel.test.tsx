import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  createEntity,
  createFact,
  createRelationship,
  createThreadNode,
  deleteThreadNode,
  createThread,
  createStoryEvent,
  fetchEntities,
  fetchChapters,
  fetchCognitions,
  fetchEntity,
  fetchRelationship,
  fetchEntityTypes,
  fetchStoryGraph,
  fetchStoryChapter,
  fetchStoryEvents,
  fetchStoryEvent,
  fetchFacts,
  fetchRelationships,
  fetchRelationshipEpisodes,
  fetchStoryPositions,
  fetchThreads,
  fetchThreadNodes,
  updateEntity,
  patchFact,
  patchRelationship,
  patchThread,
  patchStoryEvent,
  patchThreadNode,
  deleteStoryEvent,
  deleteStoryEntity,
  storyDocumentPath,
} from '../../services/story';
import { useDocumentsStore } from '../../state/documents';
import { useLayoutStore } from '../../state/layout';
import { useStoryStore } from '../../state/story';
import { useMaterialRecents } from './material-library/materialRecents';
import { fetchWorldProfile, patchWorldProfile } from '../../services/storyWorldProfile';
import { fetchOrganizationProfile, patchOrganizationProfile } from '../../services/storyOrganizationProfile';
import { fetchFactionProfile, patchFactionProfile } from '../../services/storyFactionProfile';
import { fetchPlaceProfile } from '../../services/storyPlaceProfile';
import { fetchTermProfile } from '../../services/storyTermProfile';
import { fetchObjectProfile } from '../../services/storyObjectProfile';
import { fetchWorldRules } from '../../services/storyWorldRules';
import { fetchMaterialHighlights, fetchMaterialLibrary, fetchMaterialTypes, patchMaterialPreferences } from '../../services/storyMaterials';
import { __resetMaterialEditCoordinatorForTests } from './material-editing/materialEditCoordinator';
import { __resetMaterialDraftStorageForTests, loadDraft } from './material-editing/materialDrafts';
import { StoryPanel } from './StoryPanel';
import { StoryThreadNodesPanel } from './StoryThreadNodesPanel';
import { StoryEvidenceList } from './StoryEvidenceList';
import type {
  StoryEntityRow,
  StoryCognitionRow,
  StoryFactRow,
  StoryPositionRow,
  StoryRelationshipEpisodeRow,
  StoryRelationshipRow,
  StoryEventRow,
  StoryThreadRow,
  StoryThreadNodeRow,
} from '../../services/story';

vi.mock('../../services/story', async (importOriginal) => ({
  // 两份状态清单不打桩：面板下拉里的候选必须由真实清单驱动，
  // 否则桩替被测代码答了题（W1b 变异就是这样活下来的）。
  ...(await importOriginal<Record<string, unknown>>()),
  fetchEntityTypes: vi.fn(async () => ({
    kind: 'ok',
    types: [{ id: 'character', label: '人物', creation_mode: 'entity', canonical_kind: 'character' }],
  })),
  fetchRelationTypes: vi.fn(async () => ({ kind: 'ok', types: [{ id: 'friend', label: 'Friend' }] })),
  fetchEntities: vi.fn(async () => ({ kind: 'ok', entities: [], options: [] })),
  fetchEntity: vi.fn(),
  fetchWorldRuleOwner: vi.fn(async () => ({
    kind: 'ok', owner: { rule_id: '', owner_world_id: null, owner_world: null, revision_id: 'rev_ent_1' },
  })),
  fetchWorldRuleProfile: vi.fn(async () => ({
    kind: 'ok', profile: { entity_id: '', profile: {}, revision_id: 'rev_ent_1' },
  })),
  patchWorldRuleProfile: vi.fn(),
  fetchRelationship: vi.fn(async () => ({ kind: 'failed', detail: 'no relationship stub' })),
  fetchChapters: vi.fn(async () => ({ kind: 'ok', chapters: [] })),
  fetchStoryChapter: vi.fn(),
  fetchCognitions: vi.fn(async () => ({ kind: 'ok', cognitions: [], hasMore: false })),
  fetchRelationships: vi.fn(async () => ({ kind: 'ok', relationships: [] })),
  fetchRelationshipEpisodes: vi.fn(async () => ({ kind: 'ok', episodes: [] })),
  fetchStoryPositions: vi.fn(async () => ({ kind: 'ok', positions: [] })),
  // 详情卡尾部两条只读事实：默认「没有名单、没有披露」，判定走服务端的空可见性。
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
  // 详情卡的「关联章节 / 故事线」两行读一次焦点邻域：给一个空图，别让它落到 undefined。
  fetchStoryGraph: vi.fn(async () => ({
    kind: 'ok',
    graph: {
      project_id: 'alpha', nodes: [], edges: [],
      scope: {
        purpose: 'author_view', viewer_entity_id: null, at_position_id: null,
        reader_position_id: null, filtered: false, limited: false,
      },
      page: null, withheld: [],
    },
  })),
  fetchStoryEvents: vi.fn(async () => ({ kind: 'ok', events: [] })),
  fetchStoryEvent: vi.fn(async () => ({ kind: 'not-found' })),
  fetchThreadNodes: vi.fn(async () => ({ kind: 'ok', nodes: [] })),
  fetchFacts: vi.fn(async () => ({ kind: 'ok', facts: [] })),
  fetchThreads: vi.fn(async () => ({ kind: 'ok', threads: [] })),
  createEntity: vi.fn(),
  updateEntity: vi.fn(),
  createRelationship: vi.fn(),
  createFact: vi.fn(),
  patchFact: vi.fn(),
  patchRelationship: vi.fn(),
  createThread: vi.fn(),
  createStoryEvent: vi.fn(),
  createThreadNode: vi.fn(),
  deleteThreadNode: vi.fn(),
  patchThread: vi.fn(),
  patchStoryEvent: vi.fn(),
  patchThreadNode: vi.fn(),
  deleteStoryEvent: vi.fn(),
  deleteStoryEntity: vi.fn(),
  storyDocumentPath: vi.fn(() => null),
}));
vi.mock('../../services/storyWorldProfile', () => ({
  fetchWorldProfile: vi.fn(),
  patchWorldProfile: vi.fn(),
}));
vi.mock('../../services/storyOrganizationProfile', () => ({
  fetchOrganizationProfile: vi.fn(),
  patchOrganizationProfile: vi.fn(),
}));
vi.mock('../../services/storyFactionProfile', () => ({
  fetchFactionProfile: vi.fn(),
  patchFactionProfile: vi.fn(),
}));
vi.mock('../../services/storyPlaceProfile', () => ({
  fetchPlaceProfile: vi.fn(),
  patchPlaceProfile: vi.fn(),
}));
vi.mock('../../services/storyTermProfile', () => ({
  fetchTermProfile: vi.fn(),
  patchTermProfile: vi.fn(),
}));
vi.mock('../../services/storyObjectProfile', () => ({
  fetchObjectProfile: vi.fn(),
  patchObjectProfile: vi.fn(),
}));
vi.mock('../../services/storyWorldRules', () => ({ fetchWorldRules: vi.fn() }));
vi.mock('../../services/storyMaterials', () => ({
  fetchMaterialLibrary: vi.fn(async () => ({
    kind: 'ok' as const,
    page: {
      items: [], total: 0, type_counts: {}, has_more: false, limit: 50, offset: 0,
      collection_revision_id: '',
    },
  })),
  fetchMaterialHighlights: vi.fn(async () => ({
    kind: 'ok' as const,
    page: {
      items: [], total: 0, type_counts: {}, has_more: false, limit: 4, offset: 0,
      collection_revision_id: '',
    },
  })),
  patchMaterialPreferences: vi.fn(),
  // AM15：资料库的按类型筛选要读服务端类型目录（默认空目录 = 只摆“全部类型”）。
  fetchMaterialCandidates: vi.fn(async () => ({ kind: 'ok', value: [] })),
  fetchMaterialFields: vi.fn(async () => ({ kind: 'ok', value: [] })),
  fetchMaterialValues: vi.fn(async () => ({ kind: 'ok', value: { definitions: [], values: {}, revision_id: 'rev_empty' } })),
  fetchMaterialTypes: vi.fn(async () => ({ kind: 'ok' as const, value: [] })),
  fetchMaterialTemplates: vi.fn(async () => ({ kind: 'ok' as const, value: [] })),
  previewMaterialCopy: vi.fn(),
  executeMaterialCopy: vi.fn(),
  fetchMaterialOperation: vi.fn(),
  reconcileMaterialOperation: vi.fn(),
}));


function entity(over: Partial<StoryEntityRow> = {}): StoryEntityRow {
  return {
    id: 'ent_1',
    project_id: 'alpha',
    kind: 'character',
    name: '林九',
    summary: '调查者',
    aliases: [],
    status: 'active',
    metadata: {},
    revision_id: 'rev_ent_1',
    source_stamp: null,
    created_at: '',
    updated_at: '',
    ...over,
  };
}

function relationshipRow(over: Partial<StoryRelationshipRow> = {}): StoryRelationshipRow {
  return {
    id: 'rel_1',
    project_id: 'alpha',
    source_entity_id: 'ent_1',
    target_entity_id: 'ent_2',
    relation_type: 'friend',
    direction: 'symmetric',
    status: 'active',
    confidence: 'confirmed',
    source: 'author',
    visibility: 'public',
    revision_id: 'rev_rel_1',
    source_stamp: null,
    evidence: [{ source: '第一章.md', locator: '段 3', quote: '她握着钥匙' }],
    notes: '',
    valid_from: null,
    valid_to: null,
    metadata: {},
    created_at: '',
    updated_at: '',
    ...over,
  };
}

function cognitionRow(over: Partial<StoryCognitionRow> = {}): StoryCognitionRow {
  return {
    id: 'cog_1', project_id: 'alpha', knower_entity_id: 'ent_1', record_type: 'entity', record_id: 'ent_1',
    stance: 'knows', content: '她知道旧港有一条暗道。', from_position_id: null, until_position_id: null,
    evidence: [], metadata: {}, revision_id: 'rev_cog_1', created_at: '', updated_at: '', ...over,
  };
}

async function openAdvancedMaterialDetails() {
  fireEvent.click(screen.getByText('时点、知情与可见范围', { selector: 'summary' }));
  await screen.findByRole('region', { name: '知情与披露' });
}

async function mount() {
  render(<StoryPanel projectId="alpha" />);
  await waitFor(() => expect(fetchEntities).toHaveBeenCalled());
  await act(async () => {});
}

beforeEach(() => {
  useMaterialRecents.setState({ byProject: {} });
  useStoryStore.getState().reset();
  useDocumentsStore.getState().reset();
  vi.clearAllMocks();
  vi.mocked(fetchEntities).mockReset();
  vi.mocked(fetchEntityTypes).mockResolvedValue({
    kind: 'ok',
    types: [{ id: 'character', label: '人物', creation_mode: 'entity', canonical_kind: 'character' }],
  });
  vi.mocked(fetchEntities).mockResolvedValue({ kind: 'ok', entities: [], options: [] });
  vi.mocked(fetchEntity).mockReset();
  vi.mocked(fetchEntity).mockResolvedValue({ kind: 'not-found' });
  vi.mocked(deleteStoryEntity).mockReset();
  vi.mocked(fetchRelationship).mockReset();
  vi.mocked(fetchStoryGraph).mockReset();
  vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [] });
  vi.mocked(fetchCognitions).mockResolvedValue({ kind: 'ok', cognitions: [], hasMore: false });
  vi.mocked(fetchRelationships).mockResolvedValue({ kind: 'ok', relationships: [] });
  vi.mocked(storyDocumentPath).mockReturnValue(null);
  vi.mocked(fetchWorldProfile).mockResolvedValue({ kind: 'ok', profile: {
    entity_id: '', profile: {}, revision_id: 'rev_ent_1',
  } });
  vi.mocked(patchWorldProfile).mockReset();
  vi.mocked(fetchOrganizationProfile).mockResolvedValue({ kind: 'ok', profile: {
    entity_id: '', profile: {}, revision_id: 'rev_ent_1',
  } });
  vi.mocked(patchOrganizationProfile).mockReset();
  vi.mocked(fetchFactionProfile).mockResolvedValue({ kind: 'ok', profile: {
    entity_id: '', profile: {}, revision_id: 'rev_ent_1',
  } });
  vi.mocked(patchFactionProfile).mockReset();
  vi.mocked(fetchPlaceProfile).mockReset().mockResolvedValue({ kind: 'ok', profile: {
    entity_id: '', profile: {}, revision_id: 'rev_ent_1',
  } });
  vi.mocked(fetchTermProfile).mockReset().mockResolvedValue({ kind: 'ok', profile: {
    entity_id: '', profile: {}, revision_id: 'rev_ent_1',
  } });
  vi.mocked(fetchObjectProfile).mockResolvedValue({ kind: 'ok', profile: {
    entity_id: '', profile: {}, revision_id: 'rev_ent_1',
  } });
  vi.mocked(fetchWorldRules).mockResolvedValue({ kind: 'ok', worldId: '', rules: [], hasMore: false });
});

describe('story panel', () => {
  it('空资料库提供就地创建入口，打开表单不写入资料', async () => {
    await mount();
    const empty = await screen.findByRole('region', { name: '资料库空状态' });
    fireEvent.click(within(empty).getByRole('button', { name: '建立第一条资料' }));
    expect(await screen.findByRole('form', { name: '新建资料表单' })).toBeTruthy();
    expect(createEntity).not.toHaveBeenCalled();
  });

  it('资料空态列出最近三条，点一条才打开（不自动选中）', async () => {
    const listed = [
      entity(),
      entity({ id: 'ent_2', name: '乙示例' }),
      entity({ id: 'ent_3', name: '顾宁' }),
      entity({ id: 'ent_4', name: '陆三' }),
    ];
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: listed, options: [] });
    useMaterialRecents.setState({ byProject: { alpha: [
      { id: 'ent_4', project_id: 'alpha', name: '陆三', kind: 'character' },
      { id: 'ent_3', project_id: 'alpha', name: '顾宁', kind: 'character' },
      { id: 'ent_2', project_id: 'alpha', name: '乙示例', kind: 'character' },
      { id: 'ent_1', project_id: 'alpha', name: '林九', kind: 'character' },
    ] } });
    vi.mocked(fetchEntity).mockResolvedValue({ kind: 'ok', entity: entity({ id: 'ent_4', name: '陆三' }) });
    await mount();

    const empty = await screen.findByRole('region', { name: '资料阅读提示' });
    const buttons = within(empty).getAllByRole('button', { name: /从最近查看打开/ });
    expect(buttons).toHaveLength(3);
    expect(buttons[0].textContent).toContain('陆三');
    // 空态只是入口：没有自动选中，也没读详情。
    expect(screen.queryByTestId('story-entity-detail')).toBeNull();
    expect(fetchEntity).not.toHaveBeenCalled();

    fireEvent.click(buttons[0]);
    expect(await screen.findByTestId('story-entity-detail')).toBeTruthy();
    expect(screen.getByTestId('story-entity-detail').textContent).toContain('陆三');
  });

  it('资料搜索没有结果时提供清除筛选，不误称没有资料', async () => {
    await mount();
    act(() => { useStoryStore.getState().setFilters({ q: '未命中关键词' }); });
    const empty = await screen.findByRole('region', { name: '资料库空状态' });
    expect(within(empty).getByRole('heading', { name: '没有找到匹配的资料' })).toBeTruthy();
    vi.mocked(fetchEntities).mockResolvedValue({ kind: 'ok', entities: [entity()], options: [] });
    fireEvent.click(within(empty).getByRole('button', { name: '清除资料筛选' }));
    expect(useStoryStore.getState().filters.q).toBe('');
    expect(await screen.findByRole('treeitem', { name: '林九' })).toBeTruthy();
    expect(createEntity).not.toHaveBeenCalled();
  });

  it('读取资料失败时保留失败提示，不展示空库创建引导', async () => {
    vi.mocked(fetchEntities).mockResolvedValue({ kind: 'failed', detail: '资料暂时无法读取' });
    await mount();
    expect(screen.queryByRole('region', { name: '资料库空状态' })).toBeNull();
    // 2026-11-23 第三轮审计 P2-2：正文说人话，原文进 `title`。
    const alert = screen.getByRole('alert');
    expect(alert.textContent).toContain('故事资料读取失败');
    expect(alert.querySelector('[title="资料暂时无法读取"]')).toBeTruthy();
  });

  it('故事资料标题不显示类别与条数统计，列表分组仍可读取', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    await mount();
    expect(screen.getByRole('heading', { name: '故事资料' })).toBeTruthy();
    expect(screen.queryByTestId('story-entity-tally')).toBeNull();
    expect(screen.getByRole('treeitem', { name: '林九' })).toBeTruthy();
  });

  it('keeps only core canon faces (资料库, 故事线, and advanced 事实) in the single face bar', async () => {
    await mount();

    expect(screen.queryByRole('button', { name: '切换资料面' })).toBeNull();
    expect(screen.queryByRole('menu')).toBeNull();

    const bar = screen.getByTestId('story-face-bar');
    expect(within(bar).getByRole('button', { name: '资料库' })).toBeTruthy();
    expect(within(bar).getByRole('button', { name: '故事线' })).toBeTruthy();
    expect(within(bar).getByRole('button', { name: '事实' })).toBeTruthy();
    expect(within(bar).queryByRole('button', { name: '关系' })).toBeNull();
    expect(within(bar).queryByRole('button', { name: '时间' })).toBeNull();
    expect(within(bar).queryByRole('button', { name: '工作流' })).toBeNull();
    expect(within(bar).queryByRole('button', { name: '记忆' })).toBeNull();
    expect(within(bar).queryByRole('button', { name: '历史' })).toBeNull();
  });

  it('shows the rows the server listed and names the document it read them from', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    vi.mocked(storyDocumentPath).mockReturnValue('人物.md');
    await mount();

    const row = screen.getByTestId('story-entity-row');
    expect(row.textContent).toContain('林九');
    expect(row.textContent).toContain('调查者');
    // 设计 204 的行只有名字与简介；服务端给的那份文档挂在右边卡片的 ⋯ 里，
    // 所以这里既不摆按钮，也不替它保证"这条记录就在那份文件里"。
    expect(within(row).queryByRole('button', { name: /打开 .*\.md/ })).toBeNull();

    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    const detail = await screen.findByTestId('story-entity-detail');
    fireEvent.click(within(detail).getByRole('button', { name: '更多' }));
    expect(within(detail).getByRole('menuitem', { name: '打开 人物.md' })).toBeTruthy();
  });

  it('returns to the refreshed project entity list after confirming deletion', async () => {
    const remaining = entity({ id: 'ent_2', name: '王七', revision_id: 'rev_ent_2' });
    vi.mocked(fetchEntities)
      .mockResolvedValueOnce({ kind: 'ok', entities: [entity(), remaining], options: [] })
      .mockResolvedValueOnce({ kind: 'ok', entities: [remaining], options: [] });
    vi.mocked(deleteStoryEntity).mockResolvedValueOnce({
      kind: 'ok',
      receipt: {
        record_type: 'entity', record_id: 'ent_1', deleted: true,
        document_sync: { changed: true, removed_blocks: 1, results: [] },
        cascaded: { relationships: 0, facts: 0, detached_threads: 0 },
      },
    });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    const detail = await screen.findByTestId('story-entity-detail');
    fireEvent.click(within(detail).getByRole('button', { name: '更多' }));
    fireEvent.click(within(detail).getByRole('menuitem', { name: '删除资料' }));
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: '确认删除' }));

    await waitFor(() => expect(screen.queryByTestId('story-entity-detail')).toBeNull());
    await waitFor(() => expect(fetchEntities).toHaveBeenCalledTimes(2));
    const remainingButton = screen.getByRole('treeitem', { name: '王七' });
    expect(screen.queryByRole('treeitem', { name: '林九' })).toBeNull();
    expect(remainingButton).toBe(document.activeElement);
    expect(deleteStoryEntity).toHaveBeenCalledWith('alpha', 'ent_1', 'rev_ent_1', '');
  });

  it('starts new entity authoring in the same detail card area without writing until confirmed', async () => {
    await mount();

    fireEvent.click(screen.getByRole('button', { name: '新建资料' }));

    expect(screen.getByRole('complementary', { name: '新建设定' })).toBeTruthy();
    expect(screen.getByLabelText('资料名称')).toBeTruthy();
    expect(screen.getByLabelText('资料简介')).toBeTruthy();
    expect(createEntity).not.toHaveBeenCalled();
  });

  it('opens graph evidence for a visible entity outside the loaded entity page', async () => {
    const listed = entity();
    const remote = entity({ id: 'ent_2', name: '周闻', summary: '灯塔守夜人' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [listed], options: [] });
    vi.mocked(fetchEntity).mockResolvedValue({ kind: 'ok', entity: remote });
    vi.mocked(fetchStoryGraph).mockResolvedValue({
      kind: 'ok',
      graph: {
        project_id: 'alpha',
        nodes: [
          { id: 'ent_1', type: 'entity', kind: 'character', label: '林九', status: 'active', level: 0 },
          { id: 'ent_2', type: 'entity', kind: 'character', label: '周闻', status: 'active', level: 1 },
        ],
        edges: [{
          id: 'rel_1', source: 'ent_1', target: 'ent_2', source_type: 'entity', target_type: 'entity',
          family: 'relationship', type: 'friend', label: '朋友', status: 'active', level: 1,
          phase: { status: 'active', occurrence: 'occurred', reason: '' },
        }],
        scope: {
          purpose: 'author_view', viewer_entity_id: null, at_position_id: null,
          reader_position_id: null, filtered: false, limited: false,
        },
        page: {
          depth: 1, node_limit: 100, edge_limit: 200, truncated: false,
          can_continue: false, continuation: null,
        },
        withheld: [],
      },
    });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    // 局部图收进了卡头的「⋯」（Figma 204：卡头只留 编辑 与 ⋯）。
    fireEvent.click(screen.getByRole('button', { name: '更多' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '查看局部图' }));
    const relationship = await screen.findByRole('button', { name: /林九.*朋友.*周闻/ });
    fireEvent.click(relationship);
    fireEvent.click(screen.getByRole('button', { name: '打开资料与证据' }));

    expect(await screen.findByRole('heading', { name: '周闻' })).toBeTruthy();
    expect(fetchEntity).toHaveBeenCalledWith('alpha', 'ent_2');
  });

  it('lets the author search server-filtered entities and load the next page', async () => {
    const firstPage = Array.from({ length: 50 }, (_, index) => entity({
      id: `ent_${index + 1}`,
      name: `人物 ${String(index + 1).padStart(2, '0')}`,
    }));
    const secondPage = Array.from({ length: 50 }, (_, index) => entity({
      id: `ent_${index + 51}`,
      name: `人物 ${String(index + 51).padStart(2, '0')}`,
    }));
    vi.mocked(fetchEntities)
      .mockResolvedValueOnce({ kind: 'ok', entities: firstPage, options: [] })
      .mockResolvedValueOnce({ kind: 'ok', entities: secondPage, options: [] })
      .mockResolvedValueOnce({ kind: 'ok', entities: [entity({ id: 'ent_search', name: '灯塔守望者' })], options: [] });
    await mount();

    expect(screen.getAllByTestId('story-entity-row')).toHaveLength(50);
    fireEvent.click(screen.getByRole('button', { name: '加载更多设定' }));
    expect(await screen.findByRole('treeitem', { name: '人物 51' })).toBeTruthy();
    await waitFor(() => expect(fetchEntities).toHaveBeenNthCalledWith(2, 'alpha', {
      kind: '', status: 'active', q: '', limit: 50, offset: 50,
    }));
    expect(screen.getAllByTestId('story-entity-row')).toHaveLength(50);
    expect(screen.queryByRole('treeitem', { name: '人物 01' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '上一页设定' }));
    expect(screen.getByRole('treeitem', { name: '人物 01' })).toBeTruthy();
    expect(screen.queryByRole('treeitem', { name: '人物 51' })).toBeNull();

    // 常驻搜索框仍允许回车立即执行服务端搜索。
    fireEvent.change(screen.getByRole('textbox', { name: '搜索设定' }), { target: { value: '灯塔' } });
    fireEvent.keyDown(screen.getByRole('textbox', { name: '搜索设定' }), { key: 'Enter' });
    expect(await screen.findByRole('treeitem', { name: '灯塔守望者' })).toBeTruthy();
    await waitFor(() => expect(fetchEntities).toHaveBeenNthCalledWith(3, 'alpha', {
      kind: '', status: 'active', q: '灯塔', limit: 50, offset: 0,
    }));
  });

  it('常驻搜索输入后自动筛选，回车后保留搜索词并可清空', async () => {
    vi.mocked(fetchEntities)
      .mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] })
      .mockResolvedValueOnce({ kind: 'ok', entities: [entity({ name: '灯塔守望者' })], options: [] })
      .mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    await mount();
    const search = screen.getByRole('textbox', { name: '搜索设定' });
    fireEvent.change(search, { target: { value: '灯塔' } });
    expect(await screen.findByRole('treeitem', { name: '灯塔守望者' })).toBeTruthy();
    expect(search).toHaveProperty('value', '灯塔');
    fireEvent.click(screen.getByRole('button', { name: '清空资料搜索' }));
    expect(await screen.findByRole('treeitem', { name: '林九' })).toBeTruthy();
    expect(search).toHaveProperty('value', '');
  });

  it('打开过的资料可从最近查看返回，入口不改写资料', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity(), entity({ id: 'ent_2', name: '乙示例' })], options: [] });
    await mount();
    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    fireEvent.click(screen.getByRole('treeitem', { name: '乙示例' }));
    fireEvent.click(screen.getByRole('button', { name: '最近查看 林九' }));
    expect(await screen.findByRole('complementary', { name: '林九详情' })).toBeTruthy();
    expect(updateEntity).not.toHaveBeenCalled();
  });

  it('本章资料只读取当前项目已登记关联，不从未保存正文猜测人物', async () => {
    useDocumentsStore.getState().openDocument({ documentId: 'doc_chapter', path: '第一章.md', content: '正文提到另一个名字', fingerprint: 'fp_1' });
    vi.mocked(fetchChapters).mockResolvedValueOnce({ kind: 'ok', chapters: [{
      id: 'ch_1', project_id: 'alpha', note_path: '第一章.md', title: '第一章', status: 'draft',
      pov_entity_id: null, participant_entity_ids: [], contract: {}, current_revision_id: 'rev_ch_1',
      content_hash: 'hash', created_at: '', updated_at: '',
    }] });
    vi.mocked(fetchStoryGraph).mockResolvedValueOnce({ kind: 'ok', graph: {
      project_id: 'alpha', nodes: [{ id: 'ent_port', type: 'entity', label: '旧港', status: 'active', level: 1 }], edges: [],
      scope: { viewer_entity_id: null, at_position_id: null, reader_position_id: null, filtered: false, limited: false },
      page: { depth: 2, node_limit: 50, edge_limit: 100, truncated: false, can_continue: false, continuation: null }, withheld: [],
    } });
    await mount();
    expect(fetchStoryGraph).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '本章资料' }));
    expect(await screen.findByRole('button', { name: '本章资料 旧港' })).toBeTruthy();
    expect(fetchStoryGraph).toHaveBeenCalledWith('alpha', {
      mode: 'focus', focusType: 'chapter', focusId: 'ch_1', depth: 2, nodeLimit: 50, edgeLimit: 100,
    });
    expect(screen.queryByRole('button', { name: '本章资料 另一个名字' })).toBeNull();
  });

  it('正在编辑简介时仍可选择其他编辑区，取消确认后保留原输入', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    await mount();
    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    await waitFor(() => expect(screen.getByRole('button', { name: '编辑扩展属性' })).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: '编辑资料' }));
    fireEvent.change(screen.getByRole('textbox', { name: '简介' }), { target: { value: '未保存的简介' } });
    fireEvent.click(screen.getByRole('button', { name: /选择编辑内容/ }));
    fireEvent.click(await screen.findByRole('option', { name: '扩展属性' }));
    const dialog = await screen.findByRole('alertdialog');
    fireEvent.click(within(dialog).getByRole('button', { name: '取消' }));
    expect(screen.getByRole('textbox', { name: '简介' })).toHaveProperty('value', '未保存的简介');
    expect(updateEntity).not.toHaveBeenCalled();
  });

  it('wraps long entity names in the keyboard-focusable list row', async () => {
    const longName = '北海旧灯塔守望者组织与失落港口航路记录者联合档案编号甲乙丙丁戊己庚辛壬癸';
    vi.mocked(fetchEntities).mockResolvedValueOnce({
      kind: 'ok', entities: [entity({ name: longName })], options: [],
    });
    await mount();

    const row = screen.getByRole('treeitem', { name: longName });
    expect(row.textContent).toContain(longName);
    expect(row.className).toContain('break-words');
    expect(row.className).not.toContain('truncate');
  });

  it('groups the accessible entity tree by server kind and keeps alternate references on one ID', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({
      kind: 'ok',
      entities: [
        entity({ aliases: ['守塔人', '九爷'] }),
        entity({ id: 'ent_place', kind: 'place', name: '旧港' }),
      ],
      options: [],
    });
    await mount();

    const tree = screen.getByRole('tree', { name: '资料库列表' });
    // 分组头跟着**服务端的 kind** 走；内建几类显示中文名（Figma 204 的「人物 3」），
    // 作者自定义的类型照服务端 label 显示。
    const characterGroup = within(tree).getByRole('treeitem', { name: /人物/ });
    const character = within(tree).getByRole('treeitem', { name: '林九' });
    const placeGroup = within(tree).getByRole('treeitem', { name: /地点/ });
    const place = within(tree).getByRole('treeitem', { name: '旧港' });
    expect(tree.textContent).toContain('别名：守塔人、九爷');
    expect(character.getAttribute('aria-level')).toBe('2');

    fireEvent.keyDown(characterGroup, { key: 'ArrowDown' });
    expect(document.activeElement).toBe(character);
    fireEvent.keyDown(character, { key: 'ArrowDown' });
    expect(document.activeElement).toBe(placeGroup);
    fireEvent.keyDown(placeGroup, { key: 'ArrowDown' });
    expect(document.activeElement).toBe(place);
    fireEvent.keyDown(place, { key: 'ArrowLeft' });
    expect(document.activeElement).toBe(placeGroup);
  });

  it('opens the selected stable-ID entity in a detail pane with its server source', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    vi.mocked(storyDocumentPath).mockReturnValue('人物.md');
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));

    const detail = screen.getByRole('complementary', { name: '林九详情' });
    expect(detail.textContent).toContain('调查者');
    fireEvent.click(within(detail).getByRole('button', { name: '更多' }));
    fireEvent.click(within(detail).getByRole('menuitem', { name: '打开 人物.md' }));
    expect(useDocumentsStore.getState().openRequest?.path).toBe('人物.md');
  });

  it('mounts the dedicated world profile on world records only', async () => {
    const world = entity({ id: 'ent_world', kind: 'world', name: '示例世界', summary: '仙门与王朝并立' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [world], options: [] });
    vi.mocked(fetchWorldRules).mockResolvedValueOnce({ kind: 'ok', worldId: world.id, hasMore: false, rules: [
      { id: 'ent_rule', name: '灵气规则', summary: '灵气逐年衰减' },
    ] });
    vi.mocked(fetchWorldProfile).mockResolvedValueOnce({ kind: 'ok', profile: {
      entity_id: world.id,
      profile: { era_context: '灵气衰退时期', geography: '九州' },
      revision_id: world.revision_id,
    } });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '示例世界' }));

    const detail = screen.getByRole('complementary', { name: '示例世界详情' });
    fireEvent.click(await within(detail).findByRole('button', { name: '编辑' }));
    expect(await within(detail).findByRole('textbox', { name: '时代背景' })).toHaveProperty('value', '灵气衰退时期');
    expect(within(detail).getByRole('textbox', { name: '地理格局' })).toHaveProperty('value', '九州');
    expect(await within(detail).findByRole('button', { name: '灵气规则' })).toBeTruthy();
    expect(within(detail).getByRole('region', { name: '所属世界规则' }).textContent).toContain('灵气逐年衰减');
    expect(within(detail).queryByRole('textbox', { name: '规则效果' })).toBeNull();
    expect(fetchWorldProfile).toHaveBeenCalledWith('alpha', world.id);
    expect(fetchWorldRules).toHaveBeenCalledWith('alpha', world.id, { limit: 20, offset: 0 });
  });

  it.each([
    ['event', '事件', '旧版事件'],
    ['thread', '故事线', '旧版故事线'],
    ['fact', '事实', '旧版事实'],
  ])('keeps historical %s records readable but removes generic edit and sections', async (kind, entry, name) => {
    const legacy = entity({ id: `ent_${kind}_legacy`, kind, name, summary: '保留的旧记录摘要' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [legacy], options: [] });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name }));
    const detail = screen.getByRole('complementary', { name: `${name}详情` });
    expect(detail.textContent).toContain('保留的旧记录摘要');
    expect(within(detail).getByRole('region', { name: '专用资料兼容提示' }).textContent).toContain(`${entry}专用区域`);
    expect(within(detail).queryByRole('button', { name: '编辑资料' })).toBeNull();
    expect(within(detail).queryByRole('region', { name: '关联' })).toBeNull();
    expect(within(detail).queryByRole('region', { name: '原文证据' })).toBeNull();
    expect(within(detail).queryByRole('region', { name: '相关事实' })).toBeNull();
    fireEvent.click(within(detail).getByRole('button', { name: '更多' }));
    expect(within(detail).getByRole('menuitem', { name: '删除资料' })).toBeTruthy();
  });

  it.each([
    ['event', '旧版事件', '打开事件面板'],
    ['thread', '旧版故事线', '打开故事线'],
    ['fact', '旧版事实', '打开事实面板'],
  ])('opens the dedicated %s manager from a read-only legacy detail without changing records', async (kind, name, action) => {
    const legacy = entity({ id: `legacy_${kind}_1`, kind, name, summary: '旧兼容摘要' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [legacy], options: [] });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name }));
    const detail = screen.getByRole('complementary', { name: `${name}详情` });
    fireEvent.click(within(detail).getByRole('button', { name: action }));

    if (kind === 'event') {
      await waitFor(() => expect(useStoryStore.getState().face).toBe('threads'));
      expect(await screen.findByRole('region', { name: '项目事件' })).toBeTruthy();
    } else if (kind === 'thread') {
      expect(await screen.findByTestId('story-thread-list')).toBeTruthy();
    } else {
      expect(await screen.findByTestId('story-fact-list')).toBeTruthy();
    }

    fireEvent.click(within(screen.getByTestId('story-face-bar')).getByRole('button', { name: '资料库' }));
    const restoredDetail = await screen.findByRole('complementary', { name: `${name}详情` });
    expect(restoredDetail.textContent).toContain('旧兼容摘要');

    expect(legacy).toMatchObject({
      id: `legacy_${kind}_1`, kind, name, summary: '旧兼容摘要',
    });
    expect(updateEntity).not.toHaveBeenCalled();
    expect(deleteStoryEntity).not.toHaveBeenCalled();
    expect(createEntity).not.toHaveBeenCalled();
    expect(createStoryEvent).not.toHaveBeenCalled();
    expect(createThread).not.toHaveBeenCalled();
    expect(createFact).not.toHaveBeenCalled();
    expect(deleteStoryEvent).not.toHaveBeenCalled();
  });

  it('mounts the organization profile on organization records only', async () => {
    const organization = entity({ id: 'ent_org', kind: 'organization', name: '巡夜司', summary: '王城夜间治安' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [organization], options: [] });
    vi.mocked(fetchOrganizationProfile).mockResolvedValueOnce({ kind: 'ok', profile: {
      entity_id: organization.id,
      profile: { purpose: '守护王城' },
      revision_id: organization.revision_id,
    } });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '巡夜司' }));

    const detail = screen.getByRole('complementary', { name: '巡夜司详情' });
    fireEvent.click(await within(detail).findByRole('button', { name: '编辑' }));
    expect(await within(detail).findByRole('textbox', { name: '宗旨' })).toHaveProperty('value', '守护王城');
    expect(within(detail).getByRole('textbox', { name: '组织结构' })).toBeTruthy();
    expect(within(detail).queryByRole('textbox', { name: '时代背景' })).toBeNull();
    expect(fetchOrganizationProfile).toHaveBeenCalledWith('alpha', organization.id);
  });

  it('mounts the faction profile on faction records without organization fields', async () => {
    const faction = entity({ id: 'ent_faction', kind: 'faction', name: '逐日盟', summary: '反对王朝垄断灵脉' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [faction], options: [] });
    vi.mocked(fetchFactionProfile).mockResolvedValueOnce({ kind: 'ok', profile: {
      entity_id: faction.id,
      profile: { stance: '反对灵脉垄断' },
      revision_id: faction.revision_id,
    } });
    await mount();
    fireEvent.click(screen.getByRole('treeitem', { name: '逐日盟' }));

    const detail = screen.getByRole('complementary', { name: '逐日盟详情' });
    fireEvent.click(await within(detail).findByRole('button', { name: '编辑' }));
    expect(await within(detail).findByRole('textbox', { name: '立场与主张' })).toHaveProperty('value', '反对灵脉垄断');
    expect(within(detail).queryByRole('textbox', { name: '组织结构' })).toBeNull();
    expect(fetchFactionProfile).toHaveBeenCalledWith('alpha', faction.id);
  });

  it('mounts one place profile editor for canonical places and legacy locations', async () => {
    const place = entity({ id: 'ent_place', kind: 'place', name: '雾港' });
    const location = entity({ id: 'ent_location', kind: 'location', name: '旧灯塔' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [place, location], options: [] });
    vi.mocked(fetchPlaceProfile)
      .mockResolvedValueOnce({ kind: 'ok', profile: {
        entity_id: place.id, profile: { place_type: '港城' }, revision_id: place.revision_id,
      } })
      .mockResolvedValueOnce({ kind: 'ok', profile: {
        entity_id: location.id, profile: { place_type: '灯塔' }, revision_id: location.revision_id,
      } });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '雾港' }));
    const placeDetail = screen.getByRole('complementary', { name: '雾港详情' });
    fireEvent.click(await within(placeDetail).findByRole('button', { name: '编辑' }));
    await waitFor(() => expect(within(placeDetail).getByRole('textbox', { name: '地点类别' })).toHaveProperty('value', '港城'));
    expect(within(placeDetail).queryByRole('textbox', { name: '立场与主张' })).toBeNull();

    fireEvent.click(screen.getByRole('treeitem', { name: '旧灯塔' }));
    const locationDetail = screen.getByRole('complementary', { name: '旧灯塔详情' });
    fireEvent.click(await within(locationDetail).findByRole('button', { name: '编辑' }));
    await waitFor(() => expect(within(locationDetail).getByRole('textbox', { name: '地点类别' })).toHaveProperty('value', '灯塔'));
    expect(fetchPlaceProfile).toHaveBeenNthCalledWith(1, 'alpha', place.id);
    expect(fetchPlaceProfile).toHaveBeenNthCalledWith(2, 'alpha', location.id);
  });

  it('mounts the term profile while keeping the definition in the entity summary', async () => {
    const term = entity({ id: 'ent_term', kind: 'term', name: '灵气', summary: '天地间可被修炼者吸收的能量' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [term], options: [] });
    vi.mocked(fetchTermProfile).mockResolvedValueOnce({ kind: 'ok', profile: {
      entity_id: term.id,
      profile: { aliases: ['元气'], domain: '修炼体系' },
      revision_id: term.revision_id,
    } });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '灵气' }));
    const detail = screen.getByRole('complementary', { name: '灵气详情' });
    await waitFor(() => {
      expect(within(detail).getByRole('textbox', { name: '术语别名（每行一条）' })).toHaveProperty('value', '元气');
    });
    expect(within(detail).queryByRole('textbox', { name: '地点类别' })).toBeNull();
    expect(fetchTermProfile).toHaveBeenCalledWith('alpha', term.id);
  });

  it('mounts one object profile editor for canonical objects and legacy items without changing their IDs', async () => {
    const object = entity({ id: 'ent_object', kind: 'object', name: '青铜钥匙' });
    const item = entity({ id: 'ent_legacy_item', kind: 'item', name: '旧钥匙' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [object, item], options: [] });
    vi.mocked(fetchObjectProfile)
      .mockResolvedValueOnce({ kind: 'ok', profile: {
        entity_id: object.id, profile: { category: '钥匙' }, revision_id: object.revision_id,
      } })
      .mockResolvedValueOnce({ kind: 'ok', profile: {
        entity_id: item.id, profile: { category: '旧式钥匙' }, revision_id: item.revision_id,
      } });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '青铜钥匙' }));
    const objectDetail = screen.getByRole('complementary', { name: '青铜钥匙详情' });
    fireEvent.click(await within(objectDetail).findByRole('button', { name: '编辑' }));
    expect(await within(objectDetail).findByRole('textbox', { name: '物件类别' })).toHaveProperty('value', '钥匙');

    fireEvent.click(screen.getByRole('treeitem', { name: '旧钥匙' }));
    const itemDetail = screen.getByRole('complementary', { name: '旧钥匙详情' });
    fireEvent.click(await within(itemDetail).findByRole('button', { name: '编辑' }));
    expect(await within(itemDetail).findByRole('textbox', { name: '物件类别' })).toHaveProperty('value', '旧式钥匙');
    expect(fetchObjectProfile).toHaveBeenNthCalledWith(1, 'alpha', object.id);
    expect(fetchObjectProfile).toHaveBeenNthCalledWith(2, 'alpha', item.id);
  });

  it('edits an entity without a source document, keeps Cancel local, and saves with the selected revision', async () => {
    const original = entity({ name: '林九', summary: '旧简介', revision_id: 'rev_ent_1' });
    const updated = entity({ name: '林九', summary: '新简介', revision_id: 'rev_ent_2' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [original], options: [] });
    vi.mocked(storyDocumentPath).mockReturnValue(null);
    vi.mocked(updateEntity).mockResolvedValueOnce({
      kind: 'ok',
      row: updated,
      sync: { path: null, changed: false, operationId: null, chapterRevisionId: null },
    });

    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    const detail = screen.getByRole('complementary', { name: '林九详情' });
    // 没有承载文档时「⋯」里就不给"打开"那一项，而不是在卡头挂一句灰字。
    fireEvent.click(within(detail).getByRole('button', { name: '更多' }));
    expect(within(detail).queryByRole('menuitem', { name: /^打开 / })).toBeNull();
    fireEvent.click(within(detail).getByRole('button', { name: '更多' }));

    fireEvent.click(within(detail).getByRole('button', { name: '编辑资料' }));
    fireEvent.change(within(detail).getByLabelText('资料简介'), { target: { value: '临时修改' } });
    fireEvent.click(within(detail).getByRole('button', { name: '取消编辑' }));
    expect(updateEntity).not.toHaveBeenCalled();
    expect(detail.textContent).toContain('旧简介');

    fireEvent.click(within(detail).getByRole('button', { name: '编辑资料' }));
    fireEvent.change(within(detail).getByLabelText('资料简介'), { target: { value: '新简介' } });
    fireEvent.click(within(detail).getByRole('button', { name: '保存资料' }));

    await waitFor(() => expect(updateEntity).toHaveBeenCalledWith(
      'alpha', 'ent_1', { summary: '新简介' }, 'rev_ent_1',
    ));
    await waitFor(() => expect(detail.textContent).toContain('新简介'));
    expect(screen.getByRole('status').textContent).toContain('故事资料');
  });

  it('loads the selected entity relationships and facts by stable ID and shows server evidence', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({
      kind: 'ok',
      entities: [entity(), entity({ id: 'ent_2', name: '乙示例', summary: '同伴' })],
      options: [],
    });
    vi.mocked(fetchRelationships).mockResolvedValueOnce({ kind: 'ok', relationships: [relationshipRow()] });
    vi.mocked(fetchFacts).mockResolvedValueOnce({
      kind: 'ok',
      facts: [factRow({ evidence: [{ source: '第一章.md', locator: '段 3', quote: '她握着钥匙' }] })],
    });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    const detail = screen.getByRole('complementary', { name: '林九详情' });

    await waitFor(() => expect(detail.textContent).toContain('乙示例'));
    expect(fetchRelationships).toHaveBeenLastCalledWith('alpha', { entityId: 'ent_1', limit: 50, offset: 0 });
    expect(fetchFacts).toHaveBeenLastCalledWith('alpha', { entityId: 'ent_1', limit: 50, offset: 0 });
    expect(detail.textContent).toContain('朋友');
    expect(detail.textContent).toContain('灯塔');
    expect(detail.textContent).toContain('第一章.md · 段 3 · 她握着钥匙');

    // Figma 204 的「关联」四行式：关系 / 关联章节 / 事实 / 故事线。
    const summary = within(detail).getByTestId('entity-relations-summary').textContent ?? '';
    for (const label of ['关系', '关联章节', '事实', '故事线']) {
      expect(summary, `关联摘要里没有「${label}」那一行`).toContain(label);
    }
    expect(summary).toContain('1 条');
  });

  it('matches the story data action style and right-aligns storyline links', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    vi.mocked(fetchStoryGraph).mockResolvedValueOnce({
      kind: 'ok',
      graph: {
        project_id: 'alpha', nodes: [], edges: [],
        scope: {
          purpose: 'author_view', viewer_entity_id: null, at_position_id: null,
          reader_position_id: null, filtered: false, limited: false,
        },
        page: null, withheld: [],
      },
    });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    await openAdvancedMaterialDetails();
    const detail = await screen.findByTestId('story-entity-detail');
    // 这几格要等邻域读取落地才渲染；同步查询在满负载下会偶发扑空（AM03 执行期实测）。
    const disclosure = await within(detail).findByRole('button', { name: '登记披露' });
    const manageChapters = await within(detail).findByRole('button', { name: '在故事线中管理章节关联' });
    const openStoryline = await within(detail).findByRole('button', { name: '打开故事线' });

    expect(manageChapters.className).toBe(disclosure.className);
    expect(openStoryline.className).toBe(disclosure.className);
    for (const action of [manageChapters, openStoryline]) {
      const row = action.closest('dd');
      expect(row?.className).toMatch(/\bflex\b/);
      expect(row?.querySelector('span.flex-1')).not.toBeNull();
    }
  });

  it('keeps entity detail result cards at or below fifty across all related record groups', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    vi.mocked(fetchRelationships).mockResolvedValue({
      kind: 'ok', relationships: Array.from({ length: 17 }, (_, index) => relationshipRow({
        id: `rel_budget_${index}`, target_entity_id: `other_${index}`, evidence: [],
      })),
    });
    vi.mocked(fetchFacts).mockResolvedValue({
      kind: 'ok', facts: Array.from({ length: 17 }, (_, index) => factRow({ id: `fact_budget_${index}`, evidence: [] })),
    });
    vi.mocked(fetchCognitions).mockResolvedValue({
      kind: 'ok', cognitions: Array.from({ length: 17 }, (_, index) => cognitionRow({ id: `cog_budget_${index}` })),
      hasMore: false,
    });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    const detail = await screen.findByRole('complementary', { name: '林九详情' });
    fireEvent.click(within(detail).getByRole('button', { name: '故事关联' }));
    fireEvent.click(within(detail).getByText('时点、知情与可见范围', { selector: 'summary' }));

    // 三组数据各自异步到；先等到它们都画出来再数，否则数到的是"还没渲染完"的 0。
    // 量的是**结果卡**（data-story-result-card）：这一条管的是“关联记录组最多五十张”，
    // 数所有 <li> 会把后来新增的说明性列表（如三轴信息）也算进去，量的就不是同一件事了。
    await waitFor(() => expect(detail.querySelectorAll('[data-story-result-card]').length).toBeGreaterThan(0));
    await waitFor(() => expect(detail.querySelectorAll('[data-story-result-card]').length).toBe(48));
    expect(detail.querySelectorAll('[data-story-result-card]').length).toBeLessThanOrEqual(50);
  });

  it('loads later relationship and fact pages inside the selected entity card', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    vi.mocked(fetchRelationships)
      .mockResolvedValueOnce({ kind: 'ok', relationships: [relationshipRow({ notes: 'first relation' })], hasMore: true })
      .mockResolvedValueOnce({ kind: 'ok', relationships: [relationshipRow({ id: 'rel_2', notes: 'second relation' })], hasMore: false });
    vi.mocked(fetchFacts)
      .mockResolvedValueOnce({ kind: 'ok', facts: [factRow({ object_value: 'first fact' })], hasMore: true })
      .mockResolvedValueOnce({ kind: 'ok', facts: [factRow({ id: 'fact_2', object_value: 'second fact' })], hasMore: false });
    await mount();
    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    const detail = screen.getByRole('complementary', { name: '林九详情' });

    fireEvent.click(await within(detail).findByRole('button', { name: '加载更多关系' }));
    await waitFor(() => expect(detail.textContent).toContain('second relation'));
    fireEvent.click(within(detail).getByRole('button', { name: '加载更多事实' }));
    await waitFor(() => expect(detail.textContent).toContain('second fact'));
    expect(fetchRelationships).toHaveBeenLastCalledWith('alpha', { entityId: 'ent_1', limit: 50, offset: 1 });
    expect(fetchFacts).toHaveBeenLastCalledWith('alpha', { entityId: 'ent_1', limit: 50, offset: 1 });
  });

  it('edits the related relationship in place and submits the displayed CAS row', async () => {
    const original = relationshipRow({ status: 'active', notes: '仍有往来' });
    const updated = relationshipRow({ status: 'ended', notes: '已经分道扬镳', revision_id: 'rev_rel_2' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({
      kind: 'ok', entities: [entity(), entity({ id: 'ent_2', name: '乙示例' })], options: [],
    });
    vi.mocked(fetchRelationships)
      .mockResolvedValueOnce({ kind: 'ok', relationships: [original] })
      .mockResolvedValueOnce({ kind: 'ok', relationships: [updated] });
    vi.mocked(patchRelationship).mockResolvedValueOnce({
      kind: 'ok', row: updated,
      sync: { path: '关系.md', changed: true, operationId: 'story-sync-rel', chapterRevisionId: null },
    });
    await mount();
    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    const detail = screen.getByRole('complementary', { name: '林九详情' });
    fireEvent.click(await within(detail).findByRole('button', { name: '编辑关系' }));
    await chooseProjectOption('关系状态', '已结束', detail);
    fireEvent.change(within(detail).getByLabelText('关系说明'), { target: { value: '已经分道扬镳' } });
    fireEvent.click(within(detail).getByRole('button', { name: '保存关系' }));

    await waitFor(() => expect(patchRelationship).toHaveBeenCalledWith(
      'alpha', 'rel_1', { status: 'ended', notes: '已经分道扬镳' }, 'rev_rel_1', '',
    ));
    await waitFor(() => expect(detail.textContent).toContain('已经分道扬镳'));
    expect(detail.textContent).toContain('已结束');
    expect(screen.getByRole('status').textContent).toContain('关系.md');
  });

  it('preserves a relationship draft until explicit latest-read and rebase after a CAS conflict', async () => {
    const original = relationshipRow({ notes: '原说明', revision_id: 'rev_rel_1', updated_at: 't1' });
    const latest = relationshipRow({ status: 'ended', notes: '并发说明', revision_id: 'rev_rel_2', updated_at: 't2' });
    const saved = relationshipRow({ status: 'ended', notes: '我的说明', revision_id: 'rev_rel_3', updated_at: 't3' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    vi.mocked(fetchRelationships)
      .mockResolvedValueOnce({ kind: 'ok', relationships: [original] })
      .mockResolvedValueOnce({ kind: 'ok', relationships: [saved] });
    vi.mocked(fetchRelationship).mockResolvedValueOnce({ kind: 'ok', relationship: latest });
    vi.mocked(patchRelationship)
      .mockResolvedValueOnce({ kind: 'refused', message: 'revision conflict' })
      .mockResolvedValueOnce({
        kind: 'ok', row: saved,
        sync: { path: '关系.md', changed: true, operationId: 'story-sync-rel-2', chapterRevisionId: null },
      });
    await mount();
    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    const detail = screen.getByRole('complementary', { name: '林九详情' });
    fireEvent.click(await within(detail).findByRole('button', { name: '编辑关系' }));
    fireEvent.change(within(detail).getByLabelText('关系说明'), { target: { value: '我的说明' } });
    fireEvent.click(within(detail).getByRole('button', { name: '保存关系' }));
    expect(await within(detail).findByText('关系未保存。请读取最新保存的版本，确认后再继续。')).toBeTruthy();
    fireEvent.click(within(detail).getByRole('button', { name: '读取最新保存的版本' }));
    expect(await within(detail).findByText('最新保存的版本：朋友 · 已结束 · 并发说明')).toBeTruthy();
    fireEvent.click(within(detail).getByRole('button', { name: '保留草稿并基于最新版继续' }));
    const rebasedStatus = within(detail).getByRole('button', { name: /关系状态/ });
    expect(rebasedStatus.textContent).toContain('已结束');
    expect(within(detail).getByLabelText('关系说明')).toHaveProperty('value', '我的说明');
    fireEvent.click(within(detail).getByRole('button', { name: '保存关系' }));

    await waitFor(() => expect(patchRelationship).toHaveBeenNthCalledWith(
      2, 'alpha', 'rel_1', { notes: '我的说明' }, 'rev_rel_2', 't2',
    ));
    await waitFor(() => expect(detail.textContent).toContain('我的说明'));
  });

  it.each([
    ['organization', '可先写简要说明；具体成员关系作为关系单独维护。'],
    ['world_rule', '先用一段话概括规则；适用范围、条件、效果与例外在下方分项维护。'],
    ['object', '可先写简要说明；明确的归属关系可在下方登记。'],
    ['term', '可先用一段话解释含义和使用边界。'],
  ])('shows %s-specific guidance in its common editor', async (kind, guidance) => {
    const record = entity({ id: `ent_${kind}`, kind, name: '示例资料' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [record], options: [] });
    await mount();
    fireEvent.click(screen.getByRole('treeitem', { name: '示例资料' }));
    const detail = screen.getByRole('complementary', { name: '示例资料详情' });
    fireEvent.click(within(detail).getByRole('button', { name: '编辑资料' }));
    expect(within(detail).getByText(guidance)).toBeTruthy();
  });

  it('labels a world-rule summary as 简介', async () => {
    const rule = entity({ id: 'ent_rule', kind: 'world_rule', name: '灵气规则' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [rule], options: [] });
    await mount();
    fireEvent.click(screen.getByRole('treeitem', { name: '灵气规则' }));
    const detail = screen.getByRole('complementary', { name: '灵气规则详情' });
    fireEvent.click(within(detail).getByRole('button', { name: '编辑资料' }));

    expect(within(detail).getByText('简介', { selector: 'label' })).toBeTruthy();
    expect(within(detail).queryByText('规则范围、限制与例外', { selector: 'label' })).toBeNull();
  });

  it('shows dedicated rule settings and omits generic story association panels for world rules', async () => {
    const rule = entity({ id: 'ent_rule', kind: 'world_rule', name: '灵气规则' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [rule], options: [] });
    await mount();
    fireEvent.click(screen.getByRole('treeitem', { name: '灵气规则' }));
    const detail = await screen.findByRole('complementary', { name: '灵气规则详情' });

    expect(await within(detail).findByRole('heading', { name: '规则设定' })).toBeTruthy();
    expect(within(detail).getByRole('heading', { name: '所属世界' })).toBeTruthy();
    expect(within(detail).queryByTestId('entity-relations-summary')).toBeNull();
    expect(within(detail).queryByRole('region', { name: '关联人物与地点' })).toBeNull();
    expect(within(detail).queryByRole('region', { name: '相关事实' })).toBeNull();
    expect(within(detail).queryByRole('region', { name: '相关人物认知摘要' })).toBeNull();
    expect(within(detail).queryByRole('region', { name: '知识与披露' })).toBeNull();
  });

  it('loads a character cognition summary by knower ID and keeps unaware, misunderstanding, and doubt distinct', async () => {
    const character = entity();
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [character], options: [] });
    vi.mocked(fetchCognitions).mockResolvedValueOnce({
      kind: 'ok',
      cognitions: [
        cognitionRow({ id: 'cog_unaware', stance: 'unaware', content: '她不知道账簿被调换。' }),
        cognitionRow({ id: 'cog_misbelief', stance: 'misbelieves', content: '她误以为钥匙已经交还。' }),
        cognitionRow({ id: 'cog_doubt', stance: 'doubts', content: '她怀疑乙示例说了谎。' }),
      ],
      hasMore: false,
    });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    await openAdvancedMaterialDetails();
    const summary = await screen.findByRole('region', { name: '人物认知摘要' });
    await within(summary).findByText('明确不知情');

    expect(fetchCognitions).toHaveBeenCalledWith('alpha', {
      knowerEntityId: 'ent_1', limit: 50, offset: 0,
    });
    expect(summary.textContent).toContain('明确不知情');
    expect(summary.textContent).toContain('误解');
    expect(summary.textContent).toContain('怀疑');
  });

  it('shows no cognition registration as unknown rather than claiming the character is unaware', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    vi.mocked(fetchCognitions).mockResolvedValueOnce({ kind: 'ok', cognitions: [], hasMore: false });
    await mount();
    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    await openAdvancedMaterialDetails();

    const summary = await screen.findByRole('region', { name: '人物认知摘要' });
    // 分区先出现、内容后到（服务端答"没有认知行"之后才是这句）；load 期间断言会读到"读取中"。
    await waitFor(() => expect(summary.textContent).toContain('未登记'));
    expect(summary.textContent).not.toContain('明确不知情');
  });

  it('keeps loaded cognition pages reachable while paging the selected entity details', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    vi.mocked(fetchCognitions)
      .mockResolvedValueOnce({
        kind: 'ok',
        cognitions: Array.from({ length: 50 }, (_, index) => cognitionRow({
          id: `cog_${index}`, content: index === 0 ? '第一页认知' : `第 ${index + 1} 条摘要`,
        })),
        hasMore: true,
      })
      .mockResolvedValueOnce({ kind: 'ok', cognitions: [cognitionRow({ id: 'cog_next', content: '第二页认知' })], hasMore: false });
    await mount();
    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    await openAdvancedMaterialDetails();

    const summary = await screen.findByRole('region', { name: '人物认知摘要' });
    await within(summary).findByText('第一页认知');
    expect(summary.textContent).toContain('第一页认知');

    for (let page = 0; page < 3; page += 1) {
      fireEvent.click(within(summary).getByRole('button', { name: '下一页认知摘要' }));
    }
    fireEvent.click(within(summary).getByRole('button', { name: '加载更多认知摘要' }));
    expect(await within(summary).findByText('第二页认知')).toBeTruthy();
    expect(within(summary).queryByText('第一页认知')).toBeNull();
    for (let page = 0; page < 3; page += 1) {
      fireEvent.click(within(summary).getByRole('button', { name: '上一页认知摘要' }));
    }
    expect(await within(summary).findByText('第一页认知')).toBeTruthy();
    expect(fetchCognitions).toHaveBeenNthCalledWith(2, 'alpha', {
      knowerEntityId: 'ent_1', limit: 50, offset: 50,
    });
  });

  it('shows cognition registered about a place without assigning the place a character POV', async () => {
    const place = entity({ id: 'ent_place', kind: 'place', name: '旧港' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [place], options: [] });
    vi.mocked(fetchCognitions).mockResolvedValueOnce({
      kind: 'ok',
      cognitions: [cognitionRow({
        id: 'cog_place', knower_entity_id: 'ent_person', knower_name: '守夜人', record_id: place.id,
        content: '守夜人知道旧港有条暗道。',
      })],
      hasMore: false,
    });
    await mount();
    fireEvent.click(screen.getByRole('treeitem', { name: '旧港' }));
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    await openAdvancedMaterialDetails();

    const summary = await screen.findByRole('region', { name: '相关人物认知摘要' });
    await within(summary).findByText('守夜人知道旧港有条暗道。');
    expect(fetchCognitions).toHaveBeenCalledWith('alpha', {
      recordType: 'entity', recordId: 'ent_place', limit: 50, offset: 0,
    });
    expect(summary.textContent).toContain('守夜人知道旧港有条暗道。');
    expect(summary.textContent).toContain('守夜人');
  });

  it('searches relationship counterparts independently and fixes the selected entity as one endpoint', async () => {
    const current = entity();
    const counterpart = entity({ id: 'ent_2', name: '乙示例' });
    vi.mocked(fetchEntities)
      .mockResolvedValueOnce({ kind: 'ok', entities: [current], options: [] })
      .mockResolvedValueOnce({ kind: 'ok', entities: [counterpart], options: [], hasMore: true })
      .mockResolvedValueOnce({
        kind: 'ok', entities: [entity({ id: 'ent_3', name: '周闻' })], options: [], hasMore: false,
      });
    vi.mocked(createRelationship).mockResolvedValueOnce({
      kind: 'ok', row: relationshipRow({ source_entity_id: 'ent_2', target_entity_id: 'ent_1' }), sync: null,
    });
    await mount();
    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    const detail = screen.getByRole('complementary', { name: '林九详情' });

    fireEvent.click(within(detail).getByRole('button', { name: '登记一条关系' }));
    fireEvent.change(within(detail).getByRole('textbox', { name: '搜索另一端资料' }), {
      target: { value: '乙示例' },
    });
    fireEvent.click(within(detail).getByRole('button', { name: '搜索另一端' }));
    await waitFor(() => expect(fetchEntities).toHaveBeenLastCalledWith('alpha', {
      q: '乙示例', status: 'all', limit: 50, offset: 0,
    }));
    await chooseProjectOption('关系另一端', '乙示例 · 人物', detail);
    fireEvent.click(within(detail).getByRole('button', { name: '加载更多候选' }));
    await waitFor(() => expect(fetchEntities).toHaveBeenLastCalledWith('alpha', {
      q: '乙示例', status: 'all', limit: 50, offset: 1,
    }));
    await chooseProjectOption('关系另一端', '周闻 · 人物', detail);

    await chooseProjectOption('关系类型', '朋友', detail);
    await chooseProjectOption('当前资料在关系中的位置', '当前资料是终点', detail);
    fireEvent.click(within(detail).getByRole('button', { name: '确认登记关系' }));

    await waitFor(() => expect(createRelationship).toHaveBeenCalledWith('alpha', {
      source_entity_id: 'ent_3', target_entity_id: 'ent_1', relation_type: 'friend',
    }));
    expect(fetchEntities).toHaveBeenCalledTimes(3);
  });

  it('re-reads a stale entity and offers an explicit draft rebase before retrying', async () => {
    const original = entity({ summary: '原简介', revision_id: 'rev_original' });
    const latest = entity({ name: '林九并发更新', summary: '另一处刚更新', revision_id: 'rev_latest' });
    const saved = entity({ name: '林九并发更新', summary: '保留我的草稿', revision_id: 'rev_saved' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [original], options: [] });
    vi.mocked(updateEntity)
      .mockResolvedValueOnce({ kind: 'refused', message: 'revision conflict' })
      .mockResolvedValueOnce({
        kind: 'ok', row: saved, sync: { path: null, changed: false, operationId: null, chapterRevisionId: null },
      });
    vi.mocked(fetchEntity).mockResolvedValueOnce({ kind: 'ok', entity: latest });
    await mount();
    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    const detail = screen.getByRole('complementary', { name: '林九详情' });
    fireEvent.click(within(detail).getByRole('button', { name: '编辑资料' }));
    fireEvent.change(within(detail).getByLabelText('资料简介'), { target: { value: '保留我的草稿' } });
    fireEvent.click(within(detail).getByRole('button', { name: '保存资料' }));

    fireEvent.click(await within(detail).findByRole('button', { name: '读取最新保存的版本' }));
    expect(await within(detail).findByText(/最新保存的版本：另一处刚更新/)).toBeTruthy();
    fireEvent.click(within(detail).getByRole('button', { name: '保留草稿并基于最新版继续' }));
    expect(within(detail).getByLabelText('资料名称')).toHaveProperty('value', '林九并发更新');
    fireEvent.click(within(detail).getByRole('button', { name: '保存资料' }));

    await waitFor(() => expect(updateEntity).toHaveBeenNthCalledWith(
      2, 'alpha', 'ent_1', { summary: '保留我的草稿' }, 'rev_latest',
    ));
    await waitFor(() => expect(detail.textContent).toContain('保留我的草稿'));
  });

  it('shows relationship phase and evidence against named story positions on demand', async () => {
    const episode: StoryRelationshipEpisodeRow = {
      id: 'episode_1', project_id: 'alpha', relationship_id: 'rel_1',
      start_position_id: 'pos_1', end_position_id: null, status: 'active',
      occurrence: 'occurred', origin: 'authored', overlap_accepted: false,
      notes: '她把钥匙交给了乙示例', evidence: [{ source: '第一章.md', quote: '钥匙放进她掌心' }],
      metadata: {}, revision_id: 'rev_episode_1', created_at: '', updated_at: '',
    };
    const position: StoryPositionRow = {
      id: 'pos_1', project_id: 'alpha', label: '灯塔初见', chapter_id: null,
      ordinal: 1, calendar_label: '', revision_id: 'rev_pos_1', metadata: {}, created_at: '', updated_at: '',
    };
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    vi.mocked(fetchRelationships).mockResolvedValueOnce({ kind: 'ok', relationships: [relationshipRow()] });
    vi.mocked(fetchRelationshipEpisodes).mockResolvedValueOnce({ kind: 'ok', episodes: [episode] });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [position] });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    await screen.findByText('更多关系操作');
    expect(screen.queryByRole('button', { name: '查看故事阶段' })).toBeNull();
    fireEvent.click(screen.getByText('更多关系操作'));
    fireEvent.click(await screen.findByRole('button', { name: '查看故事阶段' }));

    const detail = screen.getByRole('complementary', { name: '林九详情' });
    await waitFor(() => expect(detail.textContent).toContain('灯塔初见'));
    expect(detail.textContent).toContain('有效 · 已发生');
    expect(detail.textContent).toContain('灯塔初见 → 未标终点（持续）');
    expect(detail.textContent).toContain('钥匙放进她掌心');
    expect(fetchRelationshipEpisodes).toHaveBeenCalledWith('alpha', 'rel_1', { limit: 50, offset: 0 });
    expect(fetchStoryPositions).toHaveBeenCalledWith('alpha', { limit: 50, offset: 0 });
    fireEvent.click(within(detail).getByRole('button', { name: '更多关系操作' }));
    expect(within(detail).queryByRole('button', { name: '查看故事阶段' })).toBeNull();
    expect(within(detail).getByRole('navigation', { name: '关系分页' })).toBeTruthy();
  });

  it('keeps expanded relationship history within the detail-card budget and pages every phase', async () => {
    const firstPage = Array.from({ length: 50 }, (_, index): StoryRelationshipEpisodeRow => ({
      id: `episode_budget_${index}`, project_id: 'alpha', relationship_id: 'rel_1',
      start_position_id: null, end_position_id: null, status: 'active', occurrence: 'occurred',
      origin: 'authored', overlap_accepted: false, notes: `关系阶段 ${index}`, evidence: [],
      metadata: {}, revision_id: `rev_episode_${index}`, created_at: '', updated_at: '',
    }));
    const nextPage = { ...firstPage[0], id: 'episode_budget_50', notes: '关系阶段 50' };
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    vi.mocked(fetchRelationships).mockResolvedValueOnce({ kind: 'ok', relationships: [relationshipRow({ evidence: [] })] });
    vi.mocked(fetchFacts).mockResolvedValueOnce({
      kind: 'ok', facts: Array.from({ length: 17 }, (_, index) => factRow({ id: `fact_budget_${index}`, evidence: [] })),
    });
    vi.mocked(fetchCognitions).mockResolvedValueOnce({
      kind: 'ok', cognitions: Array.from({ length: 17 }, (_, index) => cognitionRow({ id: `cog_budget_${index}` })),
      hasMore: false,
    });
    vi.mocked(fetchRelationshipEpisodes)
      .mockResolvedValueOnce({ kind: 'ok', episodes: firstPage, hasMore: true })
      .mockResolvedValueOnce({ kind: 'ok', episodes: [nextPage], hasMore: false });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    const detail = screen.getByRole('complementary', { name: '林九详情' });
    fireEvent.click(await within(detail).findByText('更多关系操作'));
    fireEvent.click(await within(detail).findByRole('button', { name: '查看故事阶段' }));
    await waitFor(() => expect(detail.querySelectorAll('[data-story-result-card]')).toHaveLength(50));

    fireEvent.click(within(detail).getByRole('button', { name: '下一页故事阶段' }));
    expect(detail.querySelectorAll('[data-story-result-card]')).toHaveLength(2);
    fireEvent.click(within(detail).getByRole('button', { name: '加载更多故事阶段' }));
    await waitFor(() => expect(detail.querySelectorAll('[data-story-result-card]')).toHaveLength(3));
    expect(detail.textContent).toContain('关系阶段 50');
    expect(fetchRelationshipEpisodes).toHaveBeenLastCalledWith('alpha', 'rel_1', { limit: 50, offset: 50 });

    fireEvent.click(within(detail).getByRole('button', { name: '上一页故事阶段' }));
    await waitFor(() => expect(detail.querySelectorAll('[data-story-result-card]')).toHaveLength(50));
    expect(detail.textContent).toContain('关系阶段 0');
    expect(detail.querySelectorAll('[data-story-result-card]').length).toBeLessThanOrEqual(50);
  });

  it('keeps relationship and fact read failures visible in their own detail sections', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    vi.mocked(fetchRelationships).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    vi.mocked(fetchFacts).mockResolvedValueOnce({ kind: 'ok', facts: [] });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));

    expect(await screen.findByText('关系读不到：连接中断，请检查网络或写作服务是否已启动')).toBeTruthy();
    expect(screen.getByText('还没有登记相关事实。')).toBeTruthy();
  });

  it('re-reads the selected entity details with the panel refresh instead of keeping a stale relation row', async () => {
    vi.mocked(fetchEntities).mockResolvedValue({ kind: 'ok', entities: [entity()], options: [] });
    vi.mocked(fetchRelationships)
      .mockResolvedValueOnce({ kind: 'ok', relationships: [relationshipRow({ status: 'active' })] })
      .mockResolvedValueOnce({ kind: 'ok', relationships: [relationshipRow({ status: 'ended' })] });
    await mount();
    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    const detail = screen.getByRole('complementary', { name: '林九详情' });
    await waitFor(() => expect(detail.textContent).toContain('有效'));

    const header = screen.getByTestId('story-panel').querySelector('header');
    fireEvent.click(within(header as HTMLElement).getByRole('button', { name: '重新读取' }));

    await waitFor(() => expect(detail.textContent).toContain('已结束'));
    expect(fetchRelationships).toHaveBeenCalledTimes(2);
  });

  it('asks the document workspace to open the source path instead of opening it here', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    vi.mocked(storyDocumentPath).mockReturnValue('人物.md');
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    const detail = await screen.findByTestId('story-entity-detail');
    fireEvent.click(within(detail).getByRole('button', { name: '更多' }));
    fireEvent.click(within(detail).getByRole('menuitem', { name: '打开 人物.md' }));

    expect(useDocumentsStore.getState().openRequest?.path).toBe('人物.md');
    expect(useLayoutStore.getState().dockOpen).toBe(true);
  });

  it('sends a row filter to the server instead of filtering what it already has', async () => {
    // 上一批是「甲」，换筛选后服务端答的是「乙」：界面必须整批换掉。
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity({ id: 'a', name: '甲' })], options: [] });
    await mount();
    await waitFor(() => expect(screen.getByTestId('story-entity-row').textContent).toContain('甲'));

    fireEvent.click(screen.getByRole('button', { name: '筛选' }));
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity({ id: 'b', name: '乙' })], options: [] });
    await chooseProjectOption('条目类别', '人物');

    await waitFor(() => expect(screen.getAllByTestId('story-entity-row')).toHaveLength(1));
    expect(fetchEntities).toHaveBeenLastCalledWith('alpha', {
      kind: 'character', status: 'active', q: '', limit: 50, offset: 0,
    });
    expect(screen.getByTestId('story-entity-row').textContent).toContain('乙');
  });

  it('only offers entity statuses the story API accepts', async () => {
    await mount();

    fireEvent.click(screen.getByRole('button', { name: '筛选' }));
    fireEvent.click(screen.getByRole('button', { name: /状态/ }));
    const statusOptions = await screen.findAllByRole('option');
    expect(statusOptions.map((option) => option.textContent)).toEqual(['全部', '已确认', '已归档', '待核实']);
  });

  it('says which face it could not read instead of calling it empty', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    await mount();

    // 2026-11-23 第三轮审计 P2-2：文案改成作者能懂的，技术细节进 `title`。
    const alert = screen.getByRole('alert');
    expect(alert.textContent).toContain('故事资料读取失败');
    expect(alert.querySelector('[title="连接中断，请检查网络或写作服务是否已启动"]')).toBeTruthy();
    expect(screen.queryByText('还没有添加这类资料。')).toBeNull();
  });

  it('keeps a refused create off the list and tells the author why', async () => {
    await mount();
    vi.mocked(createEntity).mockResolvedValueOnce({ kind: 'refused', message: 'name is required' });

    fireEvent.click(screen.getByRole('button', { name: '新建资料' }));
    fireEvent.change(screen.getByLabelText('资料名称'), { target: { value: 'x' } });
    fireEvent.click(screen.getByRole('button', { name: '创建资料' }));
    const notice = await screen.findByRole('status');
    expect(notice.textContent).toContain('name is required');
    // 被拒的写在 store 里就不进列表，界面不自己回滚。
    expect(screen.queryAllByTestId('story-entity-row')).toHaveLength(0);
  });

  it('adds the row the server returned after an accepted create', async () => {
    await mount();
    vi.mocked(createEntity).mockResolvedValueOnce({
      kind: 'ok',
      row: entity({ id: 'ent_new', name: '乙示例' }),
      sync: { path: '人物.md', changed: true, operationId: 'op-1', chapterRevisionId: null },
    });

    fireEvent.click(screen.getByRole('button', { name: '新建资料' }));
    fireEvent.change(screen.getByLabelText('资料名称'), { target: { value: '乙示例' } });
    fireEvent.click(screen.getByRole('button', { name: '创建资料' }));

    await waitFor(() => expect(useStoryStore.getState().entities.some((row) => row.name === '乙示例')).toBe(true));
    // 两栏常驻（Figma 204）：建完列表还在原地，新那一条就在里面，右侧换成了它的卡。
    expect(screen.getAllByTestId('story-entity-row').length).toBeGreaterThan(0);
    expect(await screen.findByRole('complementary', { name: '乙示例详情' })).toBeTruthy();
    expect(screen.getAllByRole('status').some((status) => status.textContent?.includes('人物.md'))).toBe(true);
  });
});

// ---- T18 补 第 2 段：事实与伏笔的写面（此前这两面只有读）----

function factRow(over: Partial<StoryFactRow> = {}): StoryFactRow {
  return {
    id: 'fact_1',
    project_id: 'alpha',
    subject_entity_id: 'ent_1',
    predicate: '守着',
    object_entity_id: null,
    object_value: '灯塔',
    status: 'active',
    confidence: 'confirmed',
    source: 'author',
    evidence: [],
    notes: '',
    revision_id: 'r4',
    source_stamp: null,
    metadata: {},
    created_at: '',
    updated_at: '',
    ...over,
  };
}

function threadRow(over: Partial<StoryThreadRow> = {}): StoryThreadRow {
  return {
    id: 'thread_1',
    project_id: 'alpha',
    title: '门外的人是谁',
    summary: '第一条伏笔',
    status: 'open',
    entity_ids: [],
    chapter_ids: [],
    revision_id: 'initial',
    source_stamp: null,
    metadata: {},
    created_at: '',
    updated_at: '',
    ...over,
  };
}

function storyEventRow(over: Partial<StoryEventRow> = {}): StoryEventRow {
  return {
    id: 'evt_1', project_id: 'alpha', title: '门外人现身', summary: '她把账簿放在门槛上',
    position_id: null, occurrence: 'planned', evidence: [], metadata: {}, revision_id: 'rev_evt_1',
    created_at: '', updated_at: '2026-09-28T10:00:00',
    ...over,
  };
}

function storyNodeRow(over: Partial<StoryThreadNodeRow> = {}): StoryThreadNodeRow {
  return {
    id: 'node_1', project_id: 'alpha', thread_id: 'thread_1', stage: 'payoff', event_id: 'evt_1',
    position_id: null, occurrence: 'planned', note: '门外人身份未揭晓', evidence: [], metadata: {},
    revision_id: 'rev_node_1', created_at: '', updated_at: '',
    ...over,
  };
}

async function openFace(label: string) {
  await mount();
  const bar = screen.getByTestId('story-face-bar');
  fireEvent.click(within(bar).getByRole('button', { name: label }));
  await act(async () => {});
}

async function openProjectSelect(label: string, scope?: HTMLElement) {
  const queries = scope ? within(scope) : screen;
  const candidates = await queries.findAllByRole('button', { name: new RegExp(label) });
  const trigger = candidates.find((candidate) => candidate.getAttribute('aria-haspopup') === 'listbox');
  if (!trigger) throw new Error(`No listbox trigger found for ${label}`);
  await waitFor(() => expect((trigger as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(trigger);
  return trigger;
}

async function chooseProjectOption(label: string, optionLabel: string, scope?: HTMLElement) {
  await openProjectSelect(label, scope);
  fireEvent.click(await screen.findByRole('option', { name: optionLabel }));
}

describe('事实与伏笔的写面', () => {
  it('事实那一面能登记：主体只给服务端读到的设定，行是服务端答回来的', async () => {
    vi.mocked(fetchEntities).mockResolvedValue({
      kind: 'ok',
      entities: [entity({ id: 'ent_1', name: '林九' })],
      options: [],
    });
    vi.mocked(fetchFacts).mockResolvedValue({ kind: 'ok', facts: [] });
    await openFace('事实');

    // 主体候选来自服务端读到的设定，且带名字 —— 作者不该在一串 id 里挑。
    await chooseProjectOption('事实主体', '林九');
    fireEvent.change(screen.getByLabelText('事实谓语'), { target: { value: '守着' } });
    fireEvent.change(screen.getByLabelText('事实对象'), { target: { value: '灯塔' } });
    expect((screen.getByRole('button', { name: '登记事实' }) as HTMLButtonElement).disabled).toBe(false);

    vi.mocked(createFact).mockResolvedValueOnce({
      kind: 'ok',
      row: factRow(),
      sync: { path: '事实.md', changed: true, operationId: 'op-1', chapterRevisionId: null },
    });
    fireEvent.click(screen.getByRole('button', { name: '登记事实' }));

    await waitFor(() => expect(createFact).toHaveBeenCalledTimes(1));
    expect(createFact).toHaveBeenCalledWith('alpha', {
      subject_entity_id: 'ent_1',
      predicate: '守着',
      object_value: '灯塔',
    });
    await waitFor(() => expect(screen.getByTestId('story-fact-row').textContent).toContain('灯塔'));
    expect(screen.getByRole('status').textContent).toContain('事实.md');
  });

  it('被拒的登记不进列表，原因留在屏幕上', async () => {
    vi.mocked(fetchEntities).mockResolvedValue({
      kind: 'ok',
      entities: [entity({ id: 'ent_1', name: '林九' })],
      options: [],
    });
    vi.mocked(fetchFacts).mockResolvedValue({ kind: 'ok', facts: [] });
    await openFace('事实');
    vi.mocked(createFact).mockResolvedValueOnce({
      kind: 'refused',
      message: 'fact requires object_entity_id or object_value',
    });

    await chooseProjectOption('事实主体', '林九');
    fireEvent.change(screen.getByLabelText('事实谓语'), { target: { value: '守着' } });
    fireEvent.click(screen.getByRole('button', { name: '登记事实' }));

    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('没有被收下'));
    expect(screen.queryAllByTestId('story-fact-row')).toHaveLength(0);
  });

  it('冷启动直接进入事实面时自动加载实体名录并消除原始 ent_* ID', async () => {
    vi.mocked(fetchEntities).mockResolvedValue({
      kind: 'ok',
      entities: [entity({ id: 'ent_cold_1', name: '沈夜' })],
      options: [],
    });
    vi.mocked(fetchEntity).mockImplementation(async (_projectId, id) => {
      if (id === 'ent_cold_2') return { kind: 'ok', entity: entity({ id: 'ent_cold_2', name: '断虹剑' }) };
      return { kind: 'not-found' };
    });
    vi.mocked(fetchFacts).mockResolvedValue({
      kind: 'ok',
      facts: [
        factRow({
          id: 'fact_cold',
          subject_entity_id: 'ent_cold_1',
          predicate: '佩着',
          object_entity_id: 'ent_cold_2',
          object_value: '',
        }),
      ],
    });
    await act(async () => {
      useStoryStore.setState({ entities: [], entityOffset: 0, entitiesHasMore: false });
      useStoryStore.getState().setFace('facts');
    });
    render(<StoryPanel projectId="alpha" />);

    const row = await screen.findByTestId('story-fact-row');
    await waitFor(() => {
      expect(row.textContent).toContain('沈夜');
      expect(row.textContent).toContain('断虹剑');
    });
    expect(row.textContent).not.toContain('ent_cold_1');
    expect(row.textContent).not.toContain('ent_cold_2');
    expect(await screen.findByRole('button', { name: '登记事实' })).toBeTruthy();
  });

  it('事实主体与客体支持服务端搜索（突破前 50 条）', async () => {
    vi.mocked(fetchEntities).mockImplementation(async (_projectId, args) => {
      if (args.q === '远方') {
        return {
          kind: 'ok',
          entities: [entity({ id: 'ent_55', name: '远方星使' })],
          options: [],
        };
      }
      if (args.q === '玄玉') {
        return {
          kind: 'ok',
          entities: [entity({ id: 'ent_77', name: '玄玉符' })],
          options: [],
        };
      }
      return {
        kind: 'ok',
        entities: [entity({ id: 'ent_1', name: '林九' })],
        options: [],
        hasMore: true,
      };
    });
    vi.mocked(fetchFacts).mockResolvedValue({ kind: 'ok', facts: [] });
    await openFace('事实');

    const subjectSearch = screen.getByLabelText('搜索事实主体');
    fireEvent.change(subjectSearch, { target: { value: '远方' } });
    fireEvent.click(screen.getByRole('button', { name: '搜索主体' }));
    await waitFor(() => expect(fetchEntities).toHaveBeenCalledWith('alpha', expect.objectContaining({ q: '远方' })));
    await chooseProjectOption('事实主体', '远方星使');

    fireEvent.change(screen.getByLabelText('事实谓语'), { target: { value: '持有' } });
    fireEvent.click(screen.getByRole('button', { name: '关联设定客体' }));
    fireEvent.change(screen.getByLabelText('搜索事实客体'), { target: { value: '玄玉' } });
    fireEvent.click(screen.getByRole('button', { name: '搜索客体' }));
    fireEvent.click(await screen.findByRole('button', { name: '选为客体 玄玉符' }));

    vi.mocked(createFact).mockResolvedValueOnce({
      kind: 'ok',
      row: factRow({ subject_entity_id: 'ent_55', predicate: '持有', object_entity_id: 'ent_77', object_value: '' }),
      sync: null,
    });
    fireEvent.click(screen.getByRole('button', { name: '登记事实' }));
    await waitFor(() => expect(createFact).toHaveBeenCalledWith('alpha', {
      subject_entity_id: 'ent_55',
      predicate: '持有',
      object_entity_id: 'ent_77',
    }));
  });

  it('没有读到主体时不摆表单，并说清要先去哪儿', async () => {
    vi.mocked(fetchEntities).mockResolvedValue({ kind: 'ok', entities: [], options: [] });
    vi.mocked(fetchFacts).mockResolvedValue({ kind: 'ok', facts: [] });
    await openFace('事实');

    await waitFor(() => expect(screen.getByText(/登记事实要先有主体/)).toBeTruthy());
    expect(screen.queryByRole('button', { name: '登记事实' })).toBeNull();
  });

  it('改一条事实的状态时，带的是这一行自己的 revision', async () => {
    vi.mocked(fetchFacts).mockResolvedValue({ kind: 'ok', facts: [factRow({ revision_id: 'r4' })] });
    await openFace('事实');

    const row = screen.getByTestId('story-fact-row');
    await openProjectSelect('事实状态', row);
    const statusOptions = await screen.findAllByRole('option');
    expect(statusOptions.map((option) => option.textContent)).toEqual([
      '已确认', '已被取代', '有争议', '已归档',
    ]);
    vi.mocked(patchFact).mockResolvedValueOnce({
      kind: 'ok',
      row: factRow({ status: 'disputed', revision_id: 'r5' }),
      sync: null,
    });
    fireEvent.click(screen.getByRole('option', { name: '有争议' }));

    await waitFor(() =>
      expect(patchFact).toHaveBeenCalledWith('alpha', 'fact_1', { status: 'disputed' }, 'r4'),
    );
    await waitFor(() => expect(screen.getByTestId('story-fact-row').textContent).toContain('有争议'));
  });

  it('一次改动的答复回来之前，同一行不许多改一次', async () => {
    vi.mocked(fetchFacts).mockResolvedValue({ kind: 'ok', facts: [factRow()] });
    await openFace('事实');
    let release: (value: unknown) => void = () => {};
    vi.mocked(patchFact).mockImplementationOnce(
      () => new Promise((resolve) => { release = resolve; }) as never,
    );

    const row = screen.getByTestId('story-fact-row');
    await chooseProjectOption('事实状态', '有争议', row);
    await waitFor(() => expect(patchFact).toHaveBeenCalledTimes(1));
    expect((within(row).getByRole('button', { name: /事实状态/ }) as HTMLButtonElement).disabled).toBe(true);
    release({ kind: 'ok', row: factRow({ status: 'disputed' }), sync: null });
    await waitFor(() => expect((within(row).getByRole('button', { name: /事实状态/ }) as HTMLButtonElement).disabled).toBe(false));
  });

  it('伏笔那一面登记一条，行与状态都来自服务端', async () => {
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [] });
    await openFace('故事线');
    vi.mocked(createThread).mockResolvedValueOnce({
      kind: 'ok',
      row: threadRow({ id: 'thread_new' }),
      sync: { path: '故事线.md', changed: true, operationId: 'op-2', chapterRevisionId: null },
    });

    fireEvent.change(screen.getByLabelText('伏笔标题'), { target: { value: '门外的人是谁' } });
    fireEvent.change(screen.getByLabelText('伏笔简介'), { target: { value: '第一条伏笔' } });
    fireEvent.click(screen.getByRole('button', { name: '登记伏笔' }));

    await waitFor(() =>
      expect(createThread).toHaveBeenCalledWith('alpha', {
        title: '门外的人是谁',
        summary: '第一条伏笔',
        entityIds: [],
      }),
    );
    await waitFor(() => expect(screen.getByTestId('story-thread-row').textContent).toContain('门外的人是谁'));
    expect(screen.getByRole('status').textContent).toContain('故事线.md');
  });

  it('标题没填就不发登记请求', async () => {
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [] });
    await openFace('故事线');
    expect((screen.getByRole('button', { name: '登记伏笔' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '登记伏笔' }));
    expect(createThread).not.toHaveBeenCalled();
  });

  it('作者带 Story Commit 说明后才能改故事线状态', async () => {
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow()] });
    await openFace('故事线');
    vi.mocked(patchThread).mockResolvedValueOnce({
      kind: 'ok',
      row: threadRow({ status: 'resolved', revision_id: 'rev_thread_2' }),
      storyCommit: {
        id: 'commit_1', project_id: 'alpha', message: '本章揭晓', author: 'author',
        parent_id: null, created_at: '2026-09-28T00:00:00',
      },
    });

    fireEvent.click(screen.getByRole('button', { name: '编辑故事线 门外的人是谁' }));
    expect((screen.getByRole('button', { name: '保存故事线' }) as HTMLButtonElement).disabled).toBe(false);
    await chooseProjectOption('故事线状态', '已收束');
    fireEvent.click(screen.getByRole('button', { name: '保存故事线' }));

    await waitFor(() => expect(patchThread).toHaveBeenCalledWith(
      'alpha',
      'thread_1',
      { title: '门外的人是谁', summary: '第一条伏笔', status: 'resolved', entityIds: [], chapterIds: [] },
      'initial',
      '',
      '更新故事线「门外的人是谁」',
    ));
    await waitFor(() => expect(screen.getByTestId('story-thread-row').textContent).toContain('已收束'));
    expect(screen.getByRole('status').textContent).toContain('commit_1');
  });

  it('可用稳定 ID 维护故事线的人物与章节关联', async () => {
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow({
      entity_ids: ['ent_old'], chapter_ids: ['chapter_old'],
    })] });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [
      {
        id: 'chapter_old', project_id: 'alpha', note_path: '旧章.md', title: '旧章节', status: 'published',
        pov_entity_id: null, participant_entity_ids: [], contract: {}, current_revision_id: 'rev_old',
        content_hash: 'old-hash', created_at: '', updated_at: '',
      },
      {
        id: 'chapter_2', project_id: 'alpha', note_path: '第二章.md', title: '第二章', status: 'drafting',
        pov_entity_id: null, participant_entity_ids: [], contract: {}, current_revision_id: 'rev_2',
        content_hash: 'hash-2', created_at: '', updated_at: '',
      },
    ] });
    vi.mocked(fetchEntities).mockImplementation(async (_projectId, args) => ({
      kind: 'ok',
      entities: args.q === '乙示例' && args.status === 'active'
        ? [entity({ id: 'ent_2', name: '乙示例', summary: '搭档' })]
        : [],
      options: [],
    }));
    vi.mocked(patchThread).mockResolvedValueOnce({
      kind: 'ok',
      row: threadRow({ status: 'resolved', entity_ids: ['ent_old', 'ent_2'], chapter_ids: ['chapter_old', 'chapter_2'] }),
      storyCommit: {
        id: 'commit_links', project_id: 'alpha', message: '关联人物与章节', author: 'author',
        parent_id: null, created_at: '2026-09-28T00:00:00',
      },
    });
    await openFace('故事线');
    fireEvent.click(screen.getByRole('button', { name: '编辑故事线 门外的人是谁' }));
    await screen.findByText('第二章 · 写作中 · 第二章.md');
    expect(screen.getByRole('button', { name: '移除关联 ent_old' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '移除章节关联 旧章节' })).toBeTruthy();

    fireEvent.change(screen.getByLabelText('搜索可关联人物与地点'), { target: { value: '乙示例' } });
    fireEvent.click(screen.getByRole('button', { name: '搜索人物与地点' }));
    fireEvent.click(await screen.findByRole('button', { name: '关联 乙示例' }));
    fireEvent.click(screen.getByRole('checkbox', { name: '关联章节 第二章' }));
    fireEvent.change(screen.getByLabelText('本次修改说明'), { target: { value: '关联人物与章节' } });
    fireEvent.click(screen.getByRole('button', { name: '保存故事线' }));

    await waitFor(() => expect(patchThread).toHaveBeenCalledWith(
      'alpha',
      'thread_1',
      {
        title: '门外的人是谁', summary: '第一条伏笔', status: 'open',
        entityIds: ['ent_old', 'ent_2'], chapterIds: ['chapter_old', 'chapter_2'],
      },
      'initial',
      '',
      '关联人物与章节',
    ));
    expect(screen.getByRole('status').textContent).toContain('commit_links');
  });

  it('展开中更换故事线或刷新令牌只重读一次，不随加载状态反复请求', async () => {
    vi.mocked(fetchThreadNodes).mockResolvedValue({ kind: 'ok', nodes: [] });
    vi.mocked(fetchStoryEvents).mockResolvedValue({ kind: 'ok', events: [] });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [] });
    const props = {
      projectId: 'alpha', threadId: 'first', expanded: true, refreshToken: 0, eventRefreshToken: 0,
      onExpandedChange: vi.fn(), onEventCardsRendered: () => false, onOpenEvidence: vi.fn(), onOpenEvent: vi.fn(),
    };
    const { rerender } = render(<StoryThreadNodesPanel {...props} />);
    await screen.findByText('这条故事线还没有进展记录。');
    rerender(<StoryThreadNodesPanel {...props} threadId="second" />);
    expect(fetchThreadNodes).toHaveBeenLastCalledWith('alpha', 'second');
    rerender(<StoryThreadNodesPanel {...props} threadId="second" refreshToken={1} />);
    rerender(<StoryThreadNodesPanel {...props} threadId="second" refreshToken={1} eventRefreshToken={1} />);
    await screen.findByText('这条故事线还没有进展记录。');
    expect(fetchThreadNodes).toHaveBeenCalledTimes(4);
  });

  it('节点读取故事内位置并跟随计划事件，不把计划写成已发生', async () => {
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow()] });
    vi.mocked(fetchThreadNodes).mockResolvedValue({ kind: 'ok', nodes: [] });
    vi.mocked(fetchStoryEvents).mockResolvedValue({
      kind: 'ok',
      events: [{
        id: 'evt_plan', project_id: 'alpha', title: '门外人现身', summary: '揭晓身份',
        position_id: 'pos_1', occurrence: 'planned', evidence: [], metadata: {}, revision_id: 'rev_evt',
        created_at: '', updated_at: '',
      }],
    });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [{
      id: 'pos_1', project_id: 'alpha', label: '第八章门廊', chapter_id: 'ch_8', ordinal: 8,
      calendar_label: '', revision_id: 'rev_pos', metadata: {}, created_at: '', updated_at: '',
    }] });
    vi.mocked(createThreadNode).mockResolvedValueOnce({
      kind: 'ok',
      row: {
        id: 'node_new', project_id: 'alpha', thread_id: 'thread_1', stage: 'progress',
        event_id: 'evt_plan', position_id: 'pos_1', occurrence: 'planned', note: '身份尚未揭晓',
        evidence: [], metadata: {}, revision_id: 'rev_node', created_at: '', updated_at: '',
      },
      storyCommit: {
        id: 'commit_node', project_id: 'alpha', message: '登记节点', author: 'author', parent_id: null, created_at: '',
      },
    });
    await openFace('故事线');

    fireEvent.click(screen.getByRole('button', { name: '查看章节进展' }));
    expect(await screen.findByText('这条故事线还没有进展记录。')).toBeTruthy();
    await chooseProjectOption('进展阶段', '推进');
    await chooseProjectOption('关联事件', '门外人现身 · 计划中');
    await chooseProjectOption('故事位置', '第八章门廊');
    fireEvent.change(screen.getByLabelText('进展说明'), { target: { value: '身份尚未揭晓' } });
    fireEvent.change(screen.getByLabelText('进展登记说明'), { target: { value: '登记节点' } });
    expect(screen.getByText('这条进展将跟随事件记为“计划中，尚未发生”。')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '登记进展' }));

    await waitFor(() => expect(createThreadNode).toHaveBeenCalledWith('alpha', 'thread_1', {
      stage: 'progress', eventId: 'evt_plan', positionId: 'pos_1', note: '身份尚未揭晓', message: '登记节点',
    }));
    await waitFor(() => expect(screen.getByText('推进 · 计划中，尚未发生')).toBeTruthy());
    expect(screen.getByRole('status').textContent).toContain('commit_node');
    expect(within(screen.getByRole('region', { name: '计划中进展' }))
      .getByText(/故事时点（故事内顺序）：第八章门廊/)).toBeTruthy();
  });

  it('按章节筛选故事线节点，并分别展示已发生和计划中的进展', async () => {
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow()] });
    vi.mocked(fetchThreadNodes).mockResolvedValue({ kind: 'ok', nodes: [
      storyNodeRow({
        id: 'node_occurred', stage: 'plant', position_id: 'pos_1', occurrence: 'occurred', note: '第一章埋下旧钥匙',
      }),
      storyNodeRow({
        id: 'node_planned', stage: 'payoff', position_id: 'pos_2', occurrence: 'planned', note: '第八章揭晓持有人',
      }),
    ] });
    vi.mocked(fetchStoryEvents).mockResolvedValue({ kind: 'ok', events: [], hasMore: false });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [
      {
        id: 'pos_1', project_id: 'alpha', label: '故事时点一', chapter_id: 'ch_1', ordinal: 1,
        calendar_label: '', revision_id: 'rev_pos_1', metadata: {}, created_at: '', updated_at: '',
      },
      {
        id: 'pos_2', project_id: 'alpha', label: '故事时点八', chapter_id: 'ch_8', ordinal: 8,
        calendar_label: '', revision_id: 'rev_pos_2', metadata: {}, created_at: '', updated_at: '',
      },
    ] });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [
      {
        id: 'ch_1', project_id: 'alpha', note_path: '第一章.md', title: '第一章', status: 'drafting',
        pov_entity_id: null, participant_entity_ids: [], contract: {}, current_revision_id: 'rev_ch_1',
        content_hash: 'hash_1', created_at: '', updated_at: '',
      },
      {
        id: 'ch_8', project_id: 'alpha', note_path: '第八章.md', title: '第八章', status: 'drafting',
        pov_entity_id: null, participant_entity_ids: [], contract: {}, current_revision_id: 'rev_ch_8',
        content_hash: 'hash_8', created_at: '', updated_at: '',
      },
    ] });

    await openFace('故事线');
    fireEvent.click(screen.getByRole('button', { name: '查看章节进展' }));

    expect(await screen.findByRole('button', { name: /按章节筛选进展/ })).toBeTruthy();
    expect(screen.getByRole('region', { name: '已发生进展' }).textContent).toContain('第一章埋下旧钥匙');
    expect(screen.getByRole('region', { name: '计划中进展' }).textContent).toContain('第八章揭晓持有人');
    expect(screen.getByText(/章节：第一章/)).toBeTruthy();
    expect(screen.getByText(/故事时点（故事内顺序）：故事时点一/)).toBeTruthy();

    await chooseProjectOption('按章节筛选进展', '第八章');

    expect(screen.queryByText('第一章埋下旧钥匙')).toBeNull();
    expect(screen.getByRole('region', { name: '计划中进展' }).textContent).toContain('第八章揭晓持有人');
    expect(screen.getByText(/章节：第八章/)).toBeTruthy();
    expect(screen.getByText(/故事时点（故事内顺序）：故事时点八/)).toBeTruthy();
  });

  it('只允许打开绑定当前章节版本且引文偏移吻合的故事线证据', async () => {
    const event = storyEventRow({
      evidence: [
        {
          source: '第八章.md', locator: '段落4', quote: '信封上没有署名',
          revision_id: 'rev_ch_8', start: '4', end: '11',
        },
        {
          source: '第八章.md', locator: '旧版本段落', quote: '旧证据',
          revision_id: 'rev_ch_7', start: '0', end: '3',
        },
        { source: '第八章.md', locator: '段落未知', quote: '未绑定版本的证据' },
        {
          source: '第八章.md', locator: '段落有误', quote: '旧内容',
          revision_id: 'rev_ch_8', start: '0', end: '3',
        },
      ],
    });
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow()] });
    vi.mocked(fetchThreadNodes).mockResolvedValue({ kind: 'ok', nodes: [storyNodeRow({ event_id: event.id })] });
    vi.mocked(fetchStoryEvents).mockResolvedValue({ kind: 'ok', events: [event], hasMore: false });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [] });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [{
      id: 'ch_8', project_id: 'alpha', note_path: '第八章.md', title: '第八章', status: 'drafting',
      pov_entity_id: null, participant_entity_ids: [], contract: {}, current_revision_id: 'rev_ch_8',
      content_hash: 'sha256_current', created_at: '', updated_at: '',
    }] });
    vi.mocked(fetchStoryChapter).mockResolvedValue({
      kind: 'ok',
      chapter: {
        id: 'ch_8', project_id: 'alpha', note_path: '第八章.md', title: '第八章', status: 'drafting',
        pov_entity_id: null, participant_entity_ids: [], contract: {}, current_revision_id: 'rev_ch_8',
        content_hash: 'sha256_current', content: '第一章。信封上没有署名。', created_at: '', updated_at: '',
      },
    });

    await openFace('故事线');
    fireEvent.click(screen.getByRole('button', { name: '查看章节进展' }));
    const eventCards = await screen.findByRole('region', { name: '本线事件卡片' });
    const evidenceTrigger = await within(eventCards).findByRole('button', { name: '原文证据（4）' });
    expect(evidenceTrigger.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(evidenceTrigger);
    await waitFor(() => expect(evidenceTrigger.getAttribute('aria-expanded')).toBe('true'));

    // 这几句要等证据投影落地才渲染；同步查询在满负载下会偶发扑空（同 AM03 那处加固）。
    expect(await within(eventCards).findByText(/来源版本已过期/)).toBeTruthy();
    expect(await within(eventCards).findByText('证据未绑定章节版本和精确位置，无法安全跳转。')).toBeTruthy();
    await waitFor(() => expect(
      within(eventCards).getAllByRole('button', { name: '核对并打开原文' }),
    ).toHaveLength(2));
    fireEvent.click(within(eventCards).getAllByRole('button', { name: '核对并打开原文' })[0]);

    await waitFor(() => expect(fetchStoryChapter).toHaveBeenCalledWith('alpha', 'ch_8'));
    expect(useDocumentsStore.getState().openRequest).toMatchObject({
      path: '第八章.md',
      selection: {
        start: 4, end: 11, quote: '信封上没有署名', expectedFingerprint: 'sha256_current',
      },
    });

    fireEvent.click(within(eventCards).getAllByRole('button', { name: '核对并打开原文' })[1]);
    expect(await within(eventCards).findByText('来源定位已失效，引文与当前正文不符，未跳转。')).toBeTruthy();
    expect(useDocumentsStore.getState().openRequest?.selection).toMatchObject({ start: 4, end: 11 });
  });

  it('证据列表内容变化后不沿用原证据的跳转结果', async () => {
    const chapter = {
      id: 'ch_8', project_id: 'alpha', note_path: '第八章.md', title: '第八章', status: 'drafting' as const,
      pov_entity_id: null, participant_entity_ids: [], contract: {}, current_revision_id: 'rev_ch_8',
      content_hash: 'hash_8', content: '旧引文新引文', created_at: '', updated_at: '',
    };
    vi.mocked(fetchStoryChapter).mockResolvedValue({ kind: 'ok', chapter });
    const baseProps = {
      projectId: 'alpha', chapters: [chapter], chaptersLoading: false, chaptersError: null,
      onOpenEvidence: vi.fn(),
    };
    const view = render(<StoryEvidenceList
      {...baseProps}
      evidence={[{
        source: '第八章.md', locator: '第一段', quote: '旧引文', revision_id: 'rev_ch_8', start: 0, end: 3,
      }]}
    />);

    fireEvent.click(screen.getByRole('button', { name: '原文证据（1）' }));
    await waitFor(() => expect(screen.getByRole('button', { name: '原文证据（1）' }).getAttribute('aria-expanded')).toBe('true'));
    fireEvent.click(screen.getByRole('button', { name: '核对并打开原文' }));
    expect(await screen.findByText('已请求打开并定位原文。')).toBeTruthy();

    view.rerender(<StoryEvidenceList
      {...baseProps}
      evidence={[{
        source: '第八章.md', locator: '第二段', quote: '新引文', revision_id: 'rev_ch_8', start: 3, end: 6,
      }]}
    />);

    expect(screen.queryByText('已请求打开并定位原文。')).toBeNull();
  });

  it('章节筛选不把未定位节点或尚未读取的后续页说成空章节', async () => {
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow()] });
    vi.mocked(fetchThreadNodes).mockResolvedValue({ kind: 'ok', nodes: [
      storyNodeRow({ id: 'node_unplaced', position_id: null, event_id: null }),
    ], hasMore: true });
    vi.mocked(fetchStoryEvents).mockResolvedValue({ kind: 'ok', events: [], hasMore: false });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [], hasMore: false });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [{
      id: 'ch_8', project_id: 'alpha', note_path: '第八章.md', title: '第八章', status: 'drafting',
      pov_entity_id: null, participant_entity_ids: [], contract: {}, current_revision_id: 'rev_ch_8',
      content_hash: 'hash_8', created_at: '', updated_at: '',
    }] });

    await openFace('故事线');
    fireEvent.click(screen.getByRole('button', { name: '查看章节进展' }));
    await chooseProjectOption('按章节筛选进展', '第八章');

    expect(screen.getByRole('status').textContent).toContain('1 条进展未绑定可读故事时点');
    expect(screen.getByText(/当前已读取进展中暂无已发生项；还有后续进展未读取/)).toBeTruthy();
  });

  it('loads the next bounded storyline-node page on demand', async () => {
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow()] });
    vi.mocked(fetchThreadNodes)
      .mockResolvedValueOnce({ kind: 'ok', nodes: [storyNodeRow({ note: 'first node' })], hasMore: true })
      .mockResolvedValueOnce({ kind: 'ok', nodes: [storyNodeRow({ id: 'node_2', note: 'second node' })], hasMore: false });
    vi.mocked(fetchStoryEvents).mockResolvedValue({ kind: 'ok', events: [], hasMore: false });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [], hasMore: false });
    await openFace('故事线');
    fireEvent.click(screen.getByRole('button', { name: '查看章节进展' }));
    const nextPage = await screen.findByRole('button', { name: '加载更多进展' });

    fireEvent.click(nextPage);

    await waitFor(() => expect(screen.getByText('second node')).toBeTruthy());
    expect(fetchThreadNodes).toHaveBeenLastCalledWith('alpha', 'thread_1', { limit: 50, offset: 1 });
  });

  it('fetches exact event details referenced only by a later storyline-node page', async () => {
    const first = storyNodeRow({ event_id: 'evt_first' });
    const later = storyNodeRow({ id: 'node_later', event_id: 'evt_later', note: '第二页事件节点' });
    const laterEvent = storyEventRow({ id: 'evt_later', title: '只在后续节点引用的事件' });
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow()] });
    vi.mocked(fetchThreadNodes)
      .mockResolvedValueOnce({ kind: 'ok', nodes: [first], hasMore: true })
      .mockResolvedValueOnce({ kind: 'ok', nodes: [later], hasMore: false });
    vi.mocked(fetchStoryEvents).mockResolvedValue({ kind: 'ok', events: [], hasMore: false });
    vi.mocked(fetchStoryEvent)
      .mockResolvedValueOnce({ kind: 'not-found' })
      .mockResolvedValueOnce({ kind: 'ok', event: laterEvent });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [], hasMore: false });
    await openFace('故事线');
    fireEvent.click(screen.getByRole('button', { name: '查看章节进展' }));
    await screen.findByText('加载更多进展');

    fireEvent.click(screen.getByRole('button', { name: '加载更多进展' }));

    const eventCards = screen.getByRole('region', { name: '本线事件卡片' });
    await waitFor(() => expect(eventCards.textContent).toContain('只在后续节点引用的事件'));
    expect(fetchStoryEvent).toHaveBeenCalledWith('alpha', 'evt_later');
  });

  it('shows event cards from the current storyline while keeping unrelated project events as link choices', async () => {
    const linked = storyEventRow({
      id: 'evt_linked', title: '这条线里的事件', position_id: 'pos_8',
      evidence: [{ source: '第八章.md', locator: '段落4', quote: '信封上没有署名' }],
    });
    const unrelated = storyEventRow({ id: 'evt_unrelated', title: '另一条线的事件' });
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow()] });
    vi.mocked(fetchThreadNodes).mockResolvedValue({
      kind: 'ok', nodes: [storyNodeRow({ event_id: linked.id, note: '当前进展' })], hasMore: false,
    });
    vi.mocked(fetchStoryEvents).mockResolvedValue({ kind: 'ok', events: [unrelated], hasMore: true });
    vi.mocked(fetchStoryEvent).mockResolvedValue({ kind: 'ok', event: linked });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [{
      id: 'pos_8', project_id: 'alpha', label: '故事时点八', chapter_id: 'ch_8', ordinal: 8,
      calendar_label: '', revision_id: 'rev_pos_8', metadata: {}, created_at: '', updated_at: '',
    }], hasMore: false });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [{
      id: 'ch_8', project_id: 'alpha', note_path: '第八章.md', title: '第八章', status: 'drafting',
      pov_entity_id: null, participant_entity_ids: [], contract: {}, current_revision_id: 'rev_ch_8',
      content_hash: 'hash_8', created_at: '', updated_at: '',
    }] });
    await openFace('故事线');
    fireEvent.click(screen.getByRole('button', { name: '查看章节进展' }));

    const eventCards = await screen.findByRole('region', { name: '本线事件卡片' });
    await waitFor(() => expect(eventCards.textContent).toContain('这条线里的事件'));
    expect(eventCards.textContent).toContain('这条线里的事件');
    expect(eventCards.textContent).toContain('章节：第八章');
    expect(eventCards.textContent).toContain('故事时点（故事内顺序）：故事时点八');
    const evidenceTrigger = await within(eventCards).findByRole('button', { name: '原文证据（1）' });
    expect(evidenceTrigger.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(evidenceTrigger);
    await waitFor(() => expect(evidenceTrigger.getAttribute('aria-expanded')).toBe('true'));
    expect(eventCards.textContent).toContain('第八章.md · 段落4 · 信封上没有署名');
    expect(screen.queryByRole('list', { name: '同项目事件列表' })).toBeNull();
    await chooseProjectOption('关联事件', '另一条线的事件 · 计划中');
    expect(fetchStoryEvent).toHaveBeenCalledWith('alpha', linked.id);

    const sourceButton = within(eventCards).getByRole('button', { name: `在项目事件中查看 ${linked.title}` });
    sourceButton.focus();
    fireEvent.click(sourceButton);
    const projectEvents = await screen.findByRole('region', { name: '项目事件' });
    expect(projectEvents.textContent).toContain(linked.title);
    expect(projectEvents.textContent).toContain(linked.summary);
    fireEvent.click(within(projectEvents).getByRole('button', { name: '返回故事线' }));
    expect(await screen.findByRole('region', { name: '本线事件卡片' })).toBeTruthy();
    await waitFor(() => expect((document.activeElement as HTMLElement).dataset.storyFocusEvent).toBe(linked.id));
  });

  it('opens and focuses a linked project event that is outside the first event page', async () => {
    const target = storyEventRow({ id: 'evt_later_page', title: '只在后续页的项目事件' });
    const firstPage = storyEventRow({ id: 'evt_first_page', title: '首屏其他项目事件' });
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow()] });
    vi.mocked(fetchThreadNodes).mockResolvedValue({
      kind: 'ok', nodes: [storyNodeRow({ event_id: target.id, note: '后续事件进展' })], hasMore: false,
    });
    vi.mocked(fetchStoryEvents).mockResolvedValue({ kind: 'ok', events: [firstPage], hasMore: true });
    vi.mocked(fetchStoryEvent).mockResolvedValue({ kind: 'ok', event: target });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [] });
    await openFace('故事线');
    fireEvent.click(screen.getByRole('button', { name: '查看章节进展' }));
    const eventCards = await screen.findByRole('region', { name: '本线事件卡片' });
    fireEvent.click(await within(eventCards).findByRole('button', { name: `在项目事件中查看 ${target.title}` }));

    const projectEvents = await screen.findByRole('region', { name: '项目事件' });
    const targetButton = await within(projectEvents).findByRole('button', { name: `查看事件 ${target.title}` });
    expect(document.activeElement).toBe(targetButton);
  });

  it('keeps the project event DOM to one page and returns to earlier events', async () => {
    const firstPage = Array.from({ length: 50 }, (_, index) => storyEventRow({
      id: `evt_page_${index}`, title: `项目事件 ${index}`,
    }));
    const nextPage = storyEventRow({ id: 'evt_page_50', title: '项目事件 50' });
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [] });
    vi.mocked(fetchStoryEvents)
      .mockResolvedValueOnce({ kind: 'ok', events: firstPage, hasMore: true })
      .mockResolvedValueOnce({ kind: 'ok', events: [nextPage], hasMore: false });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [] });
    await openFace('故事线');
    fireEvent.click(screen.getByRole('button', { name: '项目事件' }));

    const projectEvents = await screen.findByRole('region', { name: '项目事件' });
    await waitFor(() => expect(projectEvents.querySelectorAll('[data-story-result-card]')).toHaveLength(50));
    fireEvent.click(within(projectEvents).getByRole('button', { name: '加载更多事件' }));
    await waitFor(() => expect(projectEvents.querySelectorAll('[data-story-result-card]')).toHaveLength(1));
    expect(projectEvents.textContent).toContain('项目事件 50');
    fireEvent.click(within(projectEvents).getByRole('button', { name: '上一页事件' }));
    await waitFor(() => expect(projectEvents.querySelectorAll('[data-story-result-card]')).toHaveLength(50));
    expect(projectEvents.textContent).toContain('项目事件 0');
    expect(projectEvents.querySelectorAll('[data-story-result-card]').length).toBeLessThanOrEqual(50);
    expect(fetchStoryEvents).toHaveBeenLastCalledWith('alpha', { limit: 50, offset: 50 });
  });

  it('精确读取关联事件失败后显示终态提示而不是仍在读取', async () => {
    const target = storyEventRow({ id: 'evt_unavailable', title: '暂时读不到的项目事件' });
    const firstPage = storyEventRow({ id: 'evt_first_page', title: '首屏其他项目事件' });
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow()] });
    vi.mocked(fetchThreadNodes).mockResolvedValue({
      kind: 'ok', nodes: [storyNodeRow({ event_id: target.id, note: '另一页的进展' })], hasMore: false,
    });
    vi.mocked(fetchStoryEvents).mockResolvedValue({ kind: 'ok', events: [firstPage], hasMore: true });
    vi.mocked(fetchStoryEvent)
      .mockResolvedValueOnce({ kind: 'ok', event: target })
      .mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [] });
    await openFace('故事线');
    fireEvent.click(screen.getByRole('button', { name: '查看章节进展' }));
    const eventCards = await screen.findByRole('region', { name: '本线事件卡片' });
    fireEvent.click(await within(eventCards).findByRole('button', { name: `在项目事件中查看 ${target.title}` }));

    const projectEvents = await screen.findByRole('region', { name: '项目事件' });
    expect(await within(projectEvents).findByText('关联事件读不到：连接中断，请检查网络或写作服务是否已启动。')).toBeTruthy();
    expect(within(projectEvents).queryByText('正在查找所选事件…')).toBeNull();
  });

  it('作者可按当前 CAS 编辑节点并留下可恢复提交', async () => {
    const original = storyNodeRow();
    const updated = storyNodeRow({
      stage: 'progress', note: '账簿在渡口出现过', revision_id: 'rev_node_2', updated_at: '2026-09-28T10:02:00',
    });
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow()] });
    vi.mocked(fetchThreadNodes).mockResolvedValue({ kind: 'ok', nodes: [original] });
    vi.mocked(fetchStoryEvents).mockResolvedValue({ kind: 'ok', events: [storyEventRow({ occurrence: 'planned' })] });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [] });
    vi.mocked(patchThreadNode).mockResolvedValueOnce({
      kind: 'ok', row: updated,
      storyCommit: {
        id: 'commit_node_edit', project_id: 'alpha', message: '线索推进到盘问', author: 'author',
        parent_id: null, created_at: '',
      },
    });
    await openFace('故事线');
    fireEvent.click(screen.getByRole('button', { name: '查看章节进展' }));
    await screen.findByText('兑现 · 计划中，尚未发生');
    fireEvent.click(screen.getByRole('button', { name: `编辑进展项 ${original.id}` }));
    await chooseProjectOption('进展阶段', '推进');
    fireEvent.change(screen.getByLabelText('进展说明'), { target: { value: '账簿在渡口出现过' } });
    fireEvent.change(screen.getByLabelText('进展修改说明'), { target: { value: '线索推进到盘问' } });
    fireEvent.click(screen.getByRole('button', { name: '保存进展' }));

    await waitFor(() => expect(patchThreadNode).toHaveBeenCalledWith(
      'alpha', original.id, {
        stage: 'progress', event_id: original.event_id, position_id: original.position_id,
        note: '账簿在渡口出现过',
      }, original.revision_id, original.updated_at, '线索推进到盘问',
    ));
    await screen.findByText('推进 · 计划中，尚未发生');
    expect(screen.getByText('账簿在渡口出现过')).toBeTruthy();
    expect(screen.getByRole('status').textContent).toContain('commit_node_edit');
  });

  it('移除节点须填写提交说明，并按该节点的当前版本删除', async () => {
    const node = storyNodeRow();
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow()] });
    vi.mocked(fetchThreadNodes).mockResolvedValue({ kind: 'ok', nodes: [node] });
    vi.mocked(fetchStoryEvents).mockResolvedValue({ kind: 'ok', events: [storyEventRow()] });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [] });
    vi.mocked(deleteThreadNode).mockResolvedValueOnce({
      kind: 'ok', row: node,
      storyCommit: {
        id: 'commit_node_delete', project_id: 'alpha', message: '移除重复线索', author: 'author',
        parent_id: null, created_at: '',
      },
    });
    await openFace('故事线');
    fireEvent.click(screen.getByRole('button', { name: '查看章节进展' }));
    await screen.findByText('兑现 · 计划中，尚未发生');
    fireEvent.click(screen.getByRole('button', { name: `移除进展项 ${node.id}` }));
    const confirm = screen.getByRole('button', { name: '确认移除进展' }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('进展移除说明'), { target: { value: '移除重复线索' } });
    fireEvent.click(confirm);

    await waitFor(() => expect(deleteThreadNode).toHaveBeenCalledWith('alpha', node, '移除重复线索'));
    await screen.findByText('这条故事线还没有进展记录。');
    expect(screen.getByRole('status').textContent).toContain('commit_node_delete');
  });

  it('作者可登记带提交快照的独立计划事件供故事线复用，不自动创建节点', async () => {
    const createdEvent = {
      id: 'evt_new', project_id: 'alpha', title: '门外人现身', summary: '她把账簿放在门槛上',
      position_id: 'pos_8', occurrence: 'planned' as const, evidence: [], metadata: {}, revision_id: 'rev_evt',
      created_at: '', updated_at: '',
    };
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow()] });
    vi.mocked(fetchThreadNodes).mockResolvedValue({ kind: 'ok', nodes: [] });
    vi.mocked(fetchStoryEvents)
      .mockResolvedValueOnce({ kind: 'ok', events: [] })
      .mockResolvedValueOnce({ kind: 'ok', events: [] })
      .mockResolvedValueOnce({ kind: 'ok', events: [createdEvent] });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [{
      id: 'pos_8', project_id: 'alpha', label: '第八章门廊', chapter_id: 'chapter_8', ordinal: 8,
      calendar_label: '', revision_id: 'rev_pos', metadata: {}, created_at: '', updated_at: '',
    }] });
    vi.mocked(createStoryEvent).mockResolvedValueOnce({
      kind: 'ok',
      row: createdEvent,
      storyCommit: {
        id: 'commit_evt', project_id: 'alpha', message: '登记门外人现身', author: 'author',
        parent_id: null, created_at: '',
      },
    });
    await openFace('故事线');
    fireEvent.click(screen.getByRole('button', { name: '查看章节进展' }));
    await screen.findByText('这条故事线还没有进展记录。');
    fireEvent.click(screen.getByRole('button', { name: '项目事件' }));
    const projectEvents = await screen.findByRole('region', { name: '项目事件' });
    fireEvent.click(within(projectEvents).getByRole('button', { name: '新增项目事件' }));
    fireEvent.change(within(projectEvents).getByLabelText('事件标题'), { target: { value: '门外人现身' } });
    fireEvent.change(within(projectEvents).getByLabelText('事件简介'), { target: { value: '她把账簿放在门槛上' } });
    await chooseProjectOption('事件发生状态', '计划中，尚未发生', projectEvents);
    await chooseProjectOption('故事时点', '第八章门廊', projectEvents);
    fireEvent.change(within(projectEvents).getByLabelText('事件登记说明'), { target: { value: '登记门外人现身' } });
    fireEvent.click(within(projectEvents).getByRole('button', { name: '登记事件' }));

    await waitFor(() => expect(createStoryEvent).toHaveBeenCalledWith('alpha', {
      title: '门外人现身', summary: '她把账簿放在门槛上', positionId: 'pos_8', occurrence: 'planned',
    }, '登记门外人现身'));
    expect(within(projectEvents).getByRole('status').textContent).toContain('commit_evt');
    expect(within(projectEvents).getByRole('status').textContent).toContain('请分别为它们添加进展');
    expect(createThreadNode).not.toHaveBeenCalled();
    fireEvent.click(within(projectEvents).getByRole('button', { name: '返回故事线' }));
    await chooseProjectOption('关联事件', '门外人现身 · 计划中');
  });

  it('编辑事件带当前 CAS 与 Story Commit，并重读被同步的线节点', async () => {
    const planned = storyEventRow();
    const occurred = storyEventRow({
      title: '门外人身份揭晓', occurrence: 'occurred', revision_id: 'rev_evt_2', updated_at: '2026-09-28T10:02:00',
    });
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow()] });
    vi.mocked(fetchThreadNodes)
      .mockResolvedValueOnce({ kind: 'ok', nodes: [storyNodeRow()] })
      .mockResolvedValueOnce({ kind: 'ok', nodes: [storyNodeRow({ occurrence: 'occurred', revision_id: 'rev_node_2' })] });
    vi.mocked(fetchStoryEvents)
      .mockResolvedValueOnce({ kind: 'ok', events: [planned] })
      .mockResolvedValueOnce({ kind: 'ok', events: [planned] })
      .mockResolvedValueOnce({ kind: 'ok', events: [occurred] });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [] });
    vi.mocked(patchStoryEvent).mockResolvedValueOnce({
      kind: 'ok', row: occurred,
      storyCommit: {
        id: 'commit_evt_2', project_id: 'alpha', message: '门外人已经现身', author: 'author',
        parent_id: null, created_at: '',
      },
    });
    await openFace('故事线');
    fireEvent.click(screen.getByRole('button', { name: '查看章节进展' }));
    await screen.findByText('兑现 · 计划中，尚未发生');
    const eventCards = await screen.findByRole('region', { name: '本线事件卡片' });
    fireEvent.click(within(eventCards).getByRole('button', { name: '在项目事件中查看 门外人现身' }));
    const projectEvents = await screen.findByRole('region', { name: '项目事件' });
    fireEvent.click(within(projectEvents).getByRole('button', { name: '编辑事件 门外人现身' }));
    fireEvent.change(within(projectEvents).getByLabelText('事件标题'), { target: { value: '门外人身份揭晓' } });
    await chooseProjectOption('事件发生状态', '已发生', projectEvents);
    fireEvent.change(within(projectEvents).getByLabelText('事件修改说明'), { target: { value: '门外人已经现身' } });
    fireEvent.click(within(projectEvents).getByRole('button', { name: '保存事件' }));

    await waitFor(() => expect(patchStoryEvent).toHaveBeenCalledWith(
      'alpha', 'evt_1', {
        title: '门外人身份揭晓', summary: planned.summary, position_id: null, occurrence: 'occurred',
      }, 'rev_evt_1', '2026-09-28T10:00:00', '门外人已经现身',
    ));
    expect(await screen.findByText('门外人身份揭晓 · 已发生')).toBeTruthy();
    expect(within(projectEvents).getByRole('status').textContent).toContain('commit_evt_2');
    expect(createStoryEvent).not.toHaveBeenCalled();
    fireEvent.click(within(projectEvents).getByRole('button', { name: '返回故事线' }));
    await screen.findByText('兑现 · 已发生');
  });

  it('移除事件要有 Story Commit 说明并从服务端重读已解除的节点', async () => {
    const event = storyEventRow({ occurrence: 'occurred' });
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow()] });
    vi.mocked(fetchThreadNodes)
      .mockResolvedValueOnce({ kind: 'ok', nodes: [storyNodeRow({ occurrence: 'occurred' })] })
      .mockResolvedValueOnce({ kind: 'ok', nodes: [storyNodeRow({ event_id: null, occurrence: 'occurred' })] });
    vi.mocked(fetchStoryEvents)
      .mockResolvedValueOnce({ kind: 'ok', events: [event] })
      .mockResolvedValueOnce({ kind: 'ok', events: [event] })
      .mockResolvedValueOnce({ kind: 'ok', events: [] });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [] });
    vi.mocked(deleteStoryEvent).mockResolvedValueOnce({
      kind: 'ok', row: event,
      storyCommit: {
        id: 'commit_evt_remove', project_id: 'alpha', message: '移除误记事件', author: 'author',
        parent_id: null, created_at: '',
      },
    });
    await openFace('故事线');
    fireEvent.click(screen.getByRole('button', { name: '查看章节进展' }));
    await screen.findByText('兑现 · 已发生');
    const eventCards = await screen.findByRole('region', { name: '本线事件卡片' });
    fireEvent.click(within(eventCards).getByRole('button', { name: '在项目事件中查看 门外人现身' }));
    const projectEvents = await screen.findByRole('region', { name: '项目事件' });
    fireEvent.click(within(projectEvents).getByRole('button', { name: '移除事件 门外人现身' }));
    fireEvent.change(within(projectEvents).getByLabelText('事件移除说明'), { target: { value: '移除误记事件' } });
    fireEvent.click(within(projectEvents).getByRole('button', { name: '确认移除事件 门外人现身' }));

    await waitFor(() => expect(deleteStoryEvent).toHaveBeenCalledWith(
      'alpha', 'evt_1', 'rev_evt_1', '2026-09-28T10:00:00', '移除误记事件',
    ));
    expect(within(projectEvents).getByRole('status').textContent).toContain('commit_evt_remove');
    fireEvent.click(within(projectEvents).getByRole('button', { name: '返回故事线' }));
    await screen.findByText(/关联事件：未关联/);
    expect(screen.getByText('当前故事线还没有关联事件。')).toBeTruthy();
  });

  it('事件写入结果未知时锁住再次登记，重读同项目事件后才解锁', async () => {
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow()] });
    vi.mocked(fetchThreadNodes).mockResolvedValue({ kind: 'ok', nodes: [] });
    vi.mocked(fetchStoryEvents)
      .mockResolvedValueOnce({ kind: 'ok', events: [] })
      .mockResolvedValueOnce({ kind: 'ok', events: [{
        id: 'evt_landed', project_id: 'alpha', title: '门外人现身', summary: '', position_id: null,
        occurrence: 'planned', evidence: [], metadata: {}, revision_id: 'rev_evt', created_at: '', updated_at: '',
      }] });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [] });
    vi.mocked(createStoryEvent).mockResolvedValueOnce({ kind: 'unknown-outcome', detail: 'network' });
    await openFace('故事线');
    fireEvent.click(screen.getByRole('button', { name: '项目事件' }));
    const projectEvents = await screen.findByRole('region', { name: '项目事件' });
    fireEvent.click(within(projectEvents).getByRole('button', { name: '新增项目事件' }));
    fireEvent.change(within(projectEvents).getByLabelText('事件标题'), { target: { value: '门外人现身' } });
    fireEvent.change(within(projectEvents).getByLabelText('事件登记说明'), { target: { value: '登记门外人现身' } });
    const save = within(projectEvents).getByRole('button', { name: '登记事件' }) as HTMLButtonElement;
    fireEvent.click(save);

    expect(await within(projectEvents).findByText('暂时无法确认事件是否已保存。请先刷新事件列表，避免重复登记。')).toBeTruthy();
    expect(save.disabled).toBe(true);
    fireEvent.click(within(projectEvents).getByRole('button', { name: '重新读取事件列表' }));
    await waitFor(() => expect(fetchStoryEvents).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(save.disabled).toBe(false));
    expect(within(projectEvents).getByRole('button', { name: '查看事件 门外人现身' })).toBeTruthy();
    expect(createStoryEvent).toHaveBeenCalledTimes(1);
  });

  it('节点登记连接中断时标为结果未知，必须先重读才能决定是否重试', async () => {
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow()] });
    vi.mocked(fetchThreadNodes).mockResolvedValue({ kind: 'ok', nodes: [] });
    vi.mocked(fetchStoryEvents).mockResolvedValue({ kind: 'ok', events: [] });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [] });
    vi.mocked(createThreadNode).mockResolvedValueOnce({ kind: 'unknown-outcome', detail: 'network' });
    await openFace('故事线');
    fireEvent.click(screen.getByRole('button', { name: '查看章节进展' }));
    await screen.findByText('这条故事线还没有进展记录。');

    fireEvent.change(screen.getByLabelText('进展登记说明'), { target: { value: '登记这条节点' } });
    fireEvent.click(screen.getByRole('button', { name: '登记进展' }));
    expect(await screen.findByText('进展登记结果未知。请重新读取进展核对，再决定是否重试。')).toBeTruthy();
    expect(createThreadNode).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: '重新读取进展与事件选项' }));
    await waitFor(() => expect(fetchThreadNodes).toHaveBeenCalledTimes(2));
    expect(createThreadNode).toHaveBeenCalledTimes(1);
  });
});

describe('资料库列表面（AM02）', () => {
  it('这一面按中文名「资料库」出现，返回按钮说的是「返回资料库」', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    await mount();

    expect(within(screen.getByTestId('story-face-bar')).getByRole('button', { name: '资料库' })).toBeTruthy();
    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));

    expect(screen.getByRole('button', { name: '返回资料库' })).toBeTruthy();
  });

  it('每行给出中文类型名，历史别名并进规范分组但行保留原 kind', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({
      kind: 'ok',
      entities: [
        entity({ id: 'ent_place', kind: 'place', name: '雾港', summary: '港口北侧的灯塔' }),
        entity({ id: 'ent_loc', kind: 'location', name: '旧灯塔', summary: '' }),
      ],
      options: [],
    });
    await mount();

    const tree = screen.getByRole('tree', { name: '资料库列表' });
    const placeHeader = within(tree).getByRole('treeitem', { name: /地点/ });
    expect(placeHeader.textContent).toContain('2');
    expect(within(tree).queryByRole('treeitem', { name: /旧地点|别名地点/ })).toBeNull();

    const rows = within(tree).getAllByTestId('story-entity-row');
    expect(rows).toHaveLength(2);
    expect(rows.map((row) => row.getAttribute('data-material-kind'))).toEqual(['place', 'location']);
    // 分组头已经写着「地点」：行里不再重复类型名，只留简介（2026-12-14）。
    expect(within(rows[0]).getByTestId('material-row-meta').textContent).toBe('港口北侧的灯塔');
    // 简介为空、类型也与分组相同时，整行 meta 都不占位。
    expect(within(rows[1]).queryByTestId('material-row-meta')).toBeNull();
  });

  it('同名的组织与地点各按自己的 ID 打开，各自挂上对应的档案', async () => {
    const organization = entity({ id: 'ent_org', kind: 'organization', name: '青云宗' });
    const place = entity({ id: 'ent_place', kind: 'place', name: '青云宗' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({
      kind: 'ok', entities: [organization, place], options: [],
    });
    await mount();

    const rows = screen.getAllByRole('treeitem', { name: '青云宗' });
    // 展示分组顺序是 人物→地点→组织…，所以地点那行在前；两行各自带自己的稳定 ID。
    expect(rows.map((row) => row.closest('[data-material-id]')?.getAttribute('data-material-id')))
      .toEqual(['ent_place', 'ent_org']);

    // 点哪一行就选哪一行：两条同名资料不会互相顶掉（挂哪个档案编辑器由图一的五条既有用例覆盖）。
    fireEvent.click(rows[0]);
    await waitFor(() => expect(screen.getAllByRole('treeitem', { name: '青云宗' })[0]
      .getAttribute('aria-selected')).toBe('true'));
    expect(screen.getAllByRole('treeitem', { name: '青云宗' })[1].getAttribute('aria-selected')).toBe('false');

    fireEvent.click(screen.getAllByRole('treeitem', { name: '青云宗' })[1]);
    await waitFor(() => expect(screen.getAllByRole('treeitem', { name: '青云宗' })[1]
      .getAttribute('aria-selected')).toBe('true'));
    expect(screen.getAllByRole('treeitem', { name: '青云宗' })[0].getAttribute('aria-selected')).toBe('false');
    expect(screen.getByRole('complementary', { name: '青云宗详情' })).toBeTruthy();
  });

  it('行里的更多菜单是真按钮，能直接打开来源文档', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    vi.mocked(storyDocumentPath).mockReturnValue('人物.md');
    await mount();

    const more = screen.getByRole('button', { name: '林九（人物）的更多操作' });
    expect(more.getAttribute('aria-haspopup')).toBe('menu');
    fireEvent.click(more);
    fireEvent.click(within(screen.getByRole('menu', { name: '林九（人物）的更多操作' }))
      .getByRole('menuitem', { name: '打开来源文档' }));

    expect(useDocumentsStore.getState().openRequest?.path).toBe('人物.md');
  });
});

describe('资料草稿与离开确认（AM03）', () => {
  beforeEach(() => {
    __resetMaterialEditCoordinatorForTests();
    __resetMaterialDraftStorageForTests();
    window.localStorage.clear();
  });

  it('还有未保存输入时切换资料先问作者，选「保留草稿」后新资料打开且草稿留在浏览器里', async () => {
    const first = entity({ id: 'ent_a', name: '林九', summary: '旧简介' });
    const second = entity({ id: 'ent_b', name: '王七', summary: '另一个人' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({
      kind: 'ok', entities: [first, second], options: [],
    });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    fireEvent.click(screen.getByRole('button', { name: '编辑资料' }));
    fireEvent.change(screen.getByLabelText('资料简介'), { target: { value: '改过的简介' } });

    fireEvent.click(screen.getByRole('treeitem', { name: '王七' }));

    const dialog = await screen.findByRole('alertdialog', { name: '还有未保存的输入' });
    expect(dialog.textContent).toContain('要打开另一条资料');
    // 作者还没决定之前不许换资料。
    expect(screen.getByRole('complementary', { name: '林九详情', hidden: true })).toBeTruthy();

    fireEvent.click(within(dialog).getByRole('button', { name: '保留草稿并离开' }));

    expect(await screen.findByRole('complementary', { name: '王七详情' })).toBeTruthy();
    await waitFor(() => expect(loadDraft('alpha', 'ent_a', 'summary')?.payload).toEqual({
      name: '林九', summary: '改过的简介',
    }));
  });

  it('选「取消」就留在原资料上，一个字都没丢', async () => {
    const first = entity({ id: 'ent_a', name: '林九', summary: '旧简介' });
    const second = entity({ id: 'ent_b', name: '王七', summary: '另一个人' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({
      kind: 'ok', entities: [first, second], options: [],
    });
    await mount();

    fireEvent.click(screen.getByRole('treeitem', { name: '林九' }));
    fireEvent.click(screen.getByRole('button', { name: '编辑资料' }));
    fireEvent.change(screen.getByLabelText('资料简介'), { target: { value: '改过的简介' } });
    fireEvent.click(screen.getByRole('treeitem', { name: '王七' }));

    const dialog = await screen.findByRole('alertdialog', { name: '还有未保存的输入' });
    fireEvent.click(within(dialog).getByRole('button', { name: '取消' }));

    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
    expect(screen.getByRole('complementary', { name: '林九详情' })).toBeTruthy();
    expect(screen.getByLabelText('资料简介')).toHaveProperty('value', '改过的简介');
    expect(loadDraft('alpha', 'ent_a', 'summary')).toBeNull();
  });
});

describe('资料库重点卡片与设重点（AM06）', () => {
  const projectionItem = {
    id: 'ent_h', kind: 'character', type_id: 'builtin:character', type_label: '人物',
    base_kind: 'character', name: '顾宁', summary: '守望者', aliases: [], status: 'active',
    revision_id: 'rev_h', tags: ['主线'], highlight_order: 0, display_fields: [],
    preference_revision_id: 'mpref_h', updated_at: '',
  };
  const projectionPage = {
    kind: 'ok' as const,
    page: {
      items: [projectionItem], total: 1, type_counts: { 'builtin:character': 1 },
      has_more: false, limit: 50, offset: 0, collection_revision_id: 'mpo_1',
    },
  };

  it('重点卡片来自服务端投影；取消重点带上偏好 revision 与集合 revision', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({
      kind: 'ok', entities: [entity({ id: 'ent_h', name: '顾宁' })], options: [],
    });
    vi.mocked(fetchMaterialLibrary).mockResolvedValue(projectionPage);
    vi.mocked(fetchMaterialHighlights).mockResolvedValue({
      ...projectionPage,
      page: { ...projectionPage.page, limit: 4 },
    });
    vi.mocked(patchMaterialPreferences).mockResolvedValue({
      kind: 'ok',
      preferences: {
        entity_id: 'ent_h', highlight_order: null, display_fields: [], tags: ['主线'],
        revision_id: 'mpref_h2', collection_revision_id: 'mpo_2',
      },
    });
    await mount();

    expect(await screen.findByTestId('material-highlight-card')).toBeTruthy();
    expect(screen.getByText('重点资料')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '顾宁（人物）的更多操作' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '取消重点' }));

    await waitFor(() => expect(patchMaterialPreferences).toHaveBeenCalledWith(
      'alpha', 'ent_h', { highlight_order: null }, 'mpref_h',
      { expectedCollectionRevision: 'mpo_1' },
    ));
    expect((await screen.findByTestId('material-notice')).textContent).toContain('已取消');
  });
});

describe('资料库标签（AM06 收尾）', () => {
  it('行内编辑标签走偏好接口，用偏好自己的 revision 做 CAS', async () => {
    const projectionItem = {
      id: 'ent_t', kind: 'character', type_id: 'builtin:character', type_label: '人物',
      base_kind: 'character', name: '顾宁', summary: '', aliases: [], status: 'active',
      revision_id: 'rev_t', tags: ['主线'], highlight_order: null, display_fields: [],
      preference_revision_id: 'mpref_t', updated_at: '',
    };
    vi.mocked(fetchEntities).mockResolvedValueOnce({
      kind: 'ok', entities: [entity({ id: 'ent_t', name: '顾宁' })], options: [],
    });
    vi.mocked(fetchMaterialLibrary).mockResolvedValue({
      kind: 'ok',
      page: {
        items: [projectionItem], total: 1, type_counts: { 'builtin:character': 1 },
        has_more: false, limit: 50, offset: 0, collection_revision_id: 'mpo_t',
      },
    });
    vi.mocked(patchMaterialPreferences).mockResolvedValue({
      kind: 'ok',
      preferences: {
        entity_id: 'ent_t', highlight_order: null, display_fields: [], tags: ['主线', '支线'],
        revision_id: 'mpref_t2', collection_revision_id: 'mpo_t',
      },
    });
    await mount();

    await waitFor(() => expect(screen.getByTestId('material-row-tags').textContent).toBe('主线'));

    fireEvent.click(screen.getByRole('button', { name: '顾宁（人物）的更多操作' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '编辑标签' }));
    fireEvent.change(screen.getByLabelText('顾宁的标签'), { target: { value: '主线、支线' } });
    fireEvent.click(screen.getByRole('button', { name: '保存标签' }));

    await waitFor(() => expect(patchMaterialPreferences).toHaveBeenCalledWith(
      'alpha', 'ent_t', { tags: ['主线', '支线'] }, 'mpref_t',
    ));
    expect((await screen.findByTestId('material-notice')).textContent).toContain('标签已保存');
  });
});

/**
 * 2026-11-23 第三轮审计 P2-1 / P2-2 / P2-3。
 *
 * 故事资料面在 API 失败时只把错误塞进空态文案（「故事资料读取失败：entities 不是一行列表」），
 * 没有重试入口 —— 而图谱面有「重新读取图谱」、交付面有「重新检查」。
 * 文案本身也是给开发者看的（`entities 不是一行列表`、`http_500`）。
 * 慢网络下「读取中」不是 `role="status"`，读屏听不到。
 */
describe('故事资料面的失败与加载态', () => {
  it('读不到时给出重试入口，而不是只留一行技术文案', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    await mount();

    const retry = screen.getByRole('button', { name: '重新读取资料' });
    expect(retry).toBeTruthy();

    // 点它真的会重读，并且读到之后错误消失。
    vi.mocked(fetchEntities).mockResolvedValue({ kind: 'ok', entities: [], options: [], hasMore: false });
    fireEvent.click(retry);
    await waitFor(() => expect(screen.queryByText(/故事资料读取失败/)).toBeNull());
  });

  it('错误文案说人话，不把内部字段名丢给作者', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'failed', detail: 'entities 不是一行列表' });
    await mount();

    const alert = screen.getByRole('alert');
    expect(alert.textContent).not.toContain('entities');
    expect(alert.textContent).not.toContain('不是一行列表');
    // 仍然说清楚"没读到"，不假装是空。
    expect(alert.textContent).toMatch(/读不到|读取失败/);
    expect(screen.queryByText('还没有添加这类资料。')).toBeNull();
  });

  it('读取中是 live region，读屏能听到', async () => {
    vi.mocked(fetchEntities).mockReturnValue(new Promise(() => {}));
    await mount();

    const status = screen.getByRole('status');
    expect(status.textContent).toMatch(/读取中/);
  });
});

describe('W1-T9：类型筛选分页与双数据源同步', () => {
  const makeItem = (i: number) => ({
    id: `ent_char_${i}`,
    kind: 'character',
    type_id: 'builtin:character',
    type_label: '人物',
    base_kind: 'character',
    name: `人物${i}`,
    summary: '',
    aliases: [],
    status: 'active',
    revision_id: `rev_${i}`,
    tags: [],
    highlight_order: null,
    display_fields: [],
    preference_revision_id: `mpref_${i}`,
    updated_at: '',
  });

  it('类型筛选态下 120 条人物可连续加载并翻到第 3 页（第 101–120 条）', async () => {
    const allItems = Array.from({ length: 120 }, (_, idx) => makeItem(idx + 1));
    vi.mocked(fetchMaterialTypes).mockResolvedValue({
      kind: 'ok',
      value: [{
        id: 'builtin:character',
        label: '人物',
        base_kind: 'character',
        builtin: true,
        active: true,
        fields: [],
        revision_id: 'mt_1',
        description: '',
      } as never],
    });
    vi.mocked(fetchEntities).mockResolvedValue({ kind: 'ok', entities: [], options: [], hasMore: false });
    vi.mocked(fetchMaterialLibrary).mockImplementation(async (_projectId, args) => {
      const offset = args?.offset ?? 0;
      const limit = args?.limit ?? 50;
      const slice = allItems.slice(offset, offset + limit);
      return {
        kind: 'ok',
        page: {
          items: slice,
          total: allItems.length,
          type_counts: { 'builtin:character': allItems.length },
          has_more: offset + slice.length < allItems.length,
          limit,
          offset,
          collection_revision_id: 'mpo_120',
          display_field_labels: {},
        },
      };
    });

    await mount();
    const typeNav = await screen.findByRole('navigation', { name: '资料类型' });
    fireEvent.click(within(typeNav).getByRole('button', { name: '人物' }));
    expect(await screen.findByText('显示 1–50 条，还有后续')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '加载更多设定' }));
    expect(await screen.findByText('显示 51–100 条，还有后续')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '加载更多设定' }));
    expect(await screen.findByText('显示 101–120 条')).toBeTruthy();
    expect(screen.getByText('人物115')).toBeTruthy();
  });

  it('类型筛选态透传状态筛选、新建实体后刷新投影并支持复制筛选列表中的条目', async () => {
    let created = false;
    vi.mocked(fetchMaterialTypes).mockResolvedValue({
      kind: 'ok',
      value: [{
        id: 'builtin:character',
        label: '人物',
        base_kind: 'character',
        builtin: true,
        active: true,
        fields: [],
        revision_id: 'mt_1',
        description: '',
      } as never],
    });
    vi.mocked(fetchEntities).mockResolvedValue({ kind: 'ok', entities: [], options: [], hasMore: false });
    vi.mocked(fetchMaterialLibrary).mockImplementation(async (_projectId, args) => {
      if (args?.status === 'archived') {
        return {
          kind: 'ok',
          page: {
            items: [makeItem(999)],
            total: 1,
            type_counts: { 'builtin:character': 1 },
            has_more: false,
            limit: 50,
            offset: 0,
            collection_revision_id: 'mpo_arch',
            display_field_labels: {},
          },
        };
      }
      const items = created ? [makeItem(1), { ...makeItem(2), id: 'ent_new', name: '新角色小陆' }] : [makeItem(1)];
      return {
        kind: 'ok',
        page: {
          items,
          total: items.length,
          type_counts: { 'builtin:character': items.length },
          has_more: false,
          limit: 50,
          offset: 0,
          collection_revision_id: created ? 'mpo_2' : 'mpo_1',
          display_field_labels: {},
        },
      };
    });
    vi.mocked(createEntity).mockImplementation(async (_projectId, args) => {
      created = true;
      return {
        kind: 'ok',
        row: entity({ id: 'ent_new', kind: args.kind, name: args.name, summary: args.summary ?? '' }),
        sync: { path: '人物.md', changed: true, operationId: 'op-new', chapterRevisionId: null },
      };
    });

    await mount();
    const typeNav = await screen.findByRole('navigation', { name: '资料类型' });
    fireEvent.click(within(typeNav).getByRole('button', { name: '人物' }));
    expect(await screen.findByText('人物1')).toBeTruthy();
    const callsBeforeCreate = vi.mocked(fetchMaterialLibrary).mock.calls.length;

    // 新建实体后必须刷新 materialLibrary
    fireEvent.click(screen.getByRole('button', { name: '新建资料' }));
    fireEvent.change(await screen.findByLabelText('资料名称'), { target: { value: '新角色小陆' } });
    fireEvent.click(screen.getByRole('button', { name: '创建资料' }));
    await waitFor(() => expect(vi.mocked(fetchMaterialLibrary).mock.calls.length).toBeGreaterThan(callsBeforeCreate));
    const listPane = screen.getByTestId('story-entity-list-pane');
    expect(await within(listPane).findByText('新角色小陆')).toBeTruthy();

    // 切换状态为已归档时必须透传 status: 'archived'
    act(() => { useStoryStore.getState().setFilters({ status: 'archived' }); });
    await waitFor(() => expect(fetchMaterialLibrary).toHaveBeenCalledWith(
      'alpha',
      expect.objectContaining({ status: 'archived' }),
    ));
  });
});
