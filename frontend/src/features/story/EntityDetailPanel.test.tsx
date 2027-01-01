import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchPlaceProfile, patchPlaceProfile } from '../../services/storyPlaceProfile';
import {
  fetchCognitions,
  fetchEntity,
  fetchEntityAppearances,
  fetchFacts,
  fetchRelationships,
  fetchStoryGraph,
  type StoryEntityRow,
  type StoryFactRow,
} from '../../services/story';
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
  // 2026-11-24 创作者缺失功能 5：出场章节。
  fetchEntityAppearances: vi.fn(async () => ({ kind: 'ok', appearances: { chapters: [], total: 0 } })),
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
vi.mock('../../services/storyMaterials', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  fetchMaterialCandidates: vi.fn(async () => ({ kind: 'ok', value: [] })),
  fetchMaterialFields: vi.fn(async () => ({ kind: 'ok', value: [] })),
  fetchMaterialValues: vi.fn(async () => ({ kind: 'ok', value: { definitions: [], values: {}, revision_id: 'rev_empty' } })),
  fetchMaterialTemplates: vi.fn(async () => ({ kind: 'ok', value: [] })),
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
  const onOpenEntity = vi.fn();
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
      onOpenEntity={onOpenEntity}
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
  return { onOpenEntity };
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
  it('长简介默认收起，可展开阅读全文且不改原文', async () => {
    const summary = '港口北侧的灯塔记录了守灯人每一次出航和归来的经历。'.repeat(15);
    renderPanel({ ...PLACE, summary });
    const toggle = await screen.findByRole('button', { name: '展开简介' });
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(screen.getByTestId('entity-summary').textContent).toBe(summary);
    fireEvent.click(toggle);
    expect(screen.getByRole('button', { name: '收起简介' }).getAttribute('aria-expanded')).toBe('true');
    expect(screen.getByTestId('entity-summary').textContent).toBe(summary);
  });

  it('简介编辑明确标注简介，与人物性格等设定分开', async () => {
    renderPanel();
    fireEvent.click(await screen.findByRole('button', { name: '编辑资料' }));
    expect(screen.getByText('简介', { selector: 'label' })).toBeTruthy();
    expect(screen.getByRole('textbox', { name: '简介' })).toHaveProperty('value', PLACE.summary);
  });

  it('事实中的未加载对象按项目读取名称，名称可打开资料', async () => {
    const target = { ...PLACE, id: 'ent_remote_object', name: '航海日志' };
    vi.mocked(fetchEntity).mockResolvedValue({ kind: 'ok', entity: target });
    vi.mocked(fetchFacts).mockResolvedValueOnce({ kind: 'ok', facts: [{
      id: 'fact_reference', project_id: 'alpha', subject_entity_id: PLACE.id,
      predicate: '保存', object_entity_id: target.id, object_value: null,
      status: 'active', confidence: 'confirmed', evidence: [], notes: '', metadata: {}, source: 'manual', source_stamp: null,
      revision_id: 'rev_fact', created_at: '', updated_at: '',
    } as StoryFactRow] });
    const { onOpenEntity } = renderPanel();
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    const facts = await screen.findByRole('region', { name: '相关事实' });
    fireEvent.click(await within(facts).findByRole('button', { name: '打开资料 航海日志' }));
    expect(onOpenEntity).toHaveBeenCalledExactlyOnceWith(target.id);
    expect(facts.textContent).not.toContain(target.id);
    expect(fetchEntity).toHaveBeenCalledWith('alpha', target.id);
  });

  it('先读设定，故事关联和技术信息按需查看', async () => {
    renderPanel();
    expect(await screen.findByText('灯塔')).toBeTruthy();
    const extensions = screen.getByRole('region', { name: '扩展属性' });
    expect(within(extensions).getByText('这条资料还没有扩展属性。')).toBeTruthy();
    expect(within(extensions).queryByRole('button', { name: '收起扩展属性' })).toBeNull();
    const profile = screen.getByRole('region', { name: '地点档案' });
    expect(extensions.compareDocumentPosition(profile) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByRole('button', { name: '设定', pressed: true })).toBeTruthy();
    expect(screen.queryByRole('region', { name: '关联' })).toBeNull();
    const info = screen.getByText('资料信息').closest('details');
    expect(info?.open).toBe(false);

    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    expect(screen.getByRole('region', { name: '关联' })).toBeTruthy();
    expect(screen.queryByRole('region', { name: '地点档案' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '设定' }));
    expect(screen.getByRole('region', { name: '地点档案' })).toBeTruthy();
  });

  it('切换内容时保留尚未保存的设定草稿', async () => {
    renderPanel();
    const profile = await screen.findByRole('region', { name: '地点档案' });
    fireEvent.click(within(profile).getByRole('button', { name: '编辑' }));
    fireEvent.change(screen.getByRole('textbox', { name: '环境' }), { target: { value: '未保存的海雾' } });
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    fireEvent.click(screen.getByRole('button', { name: '设定' }));
    expect(screen.getByRole('textbox', { name: '环境' })).toHaveProperty('value', '未保存的海雾');
    expect(patchPlaceProfile).not.toHaveBeenCalled();
  });

  it('日常关联先显示关系和事实，高级设置默认收起且展开后可继续使用', async () => {
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    expect(await screen.findByRole('region', { name: '相关事实' })).toBeTruthy();
    expect(screen.queryByRole('region', { name: '知情与披露' })).toBeNull();
    const summary = screen.getByText('时点、知情与可见范围', { selector: 'summary' });
    expect(summary.closest('details')?.open).toBe(false);
    fireEvent.click(summary);
    expect(await screen.findByRole('region', { name: '知情与披露' })).toBeTruthy();
  });

  it('资料顶部可以直接选择编辑档案，不进入简介编辑，也不写入数据', async () => {
    renderPanel();
    await screen.findByText('灯塔');
    fireEvent.click(screen.getByRole('button', { name: /选择编辑内容/ }));
    fireEvent.click(await screen.findByRole('option', { name: '详细设定' }));
    expect(await screen.findByRole('textbox', { name: '环境' })).toBeTruthy();
    expect(screen.queryByRole('textbox', { name: '简介' })).toBeNull();
    expect(patchPlaceProfile).not.toHaveBeenCalled();
  });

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
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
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
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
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

    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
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

/**
 * 2026-11-24 创作者缺失功能 5：出场章节。
 *
 * `entities` 表没有 chapter 列，出场只能经三条来源推断。界面必须说清
 * 「按已登记的证据推断」——不能把「关系存在」当成「确定出场」。
 */
describe('资料详情 · 出场章节', () => {
  it('有出场时列出章节，并说明是按证据推断的', async () => {
    vi.mocked(fetchEntityAppearances).mockResolvedValue({
      kind: 'ok',
      appearances: {
        chapters: [
          { chapter_id: 'ch1', title: '第一章 夜航', note_path: '第一卷/第一章 夜航.md', via: ['relationship'] },
          { chapter_id: 'ch2', title: '第二章 灯影', note_path: '第一卷/第二章 灯影.md', via: ['cognition', 'thread'] },
        ],
        total: 2,
      },
    });
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));

    const section = await screen.findByTestId('entity-appearances');
    expect(section.textContent).toContain('2 章');
    expect(section.textContent).toContain('按已登记的关系、认知与故事线推断');
    // `section` 用 `aria-label` 而不是 role，所以直接查它内部的按钮。
    expect(section.querySelector('[aria-label="打开出场章节 第一章 夜航"]')).toBeTruthy();
  });

  it('没有出场时不画那一节（不摆一个空壳）', async () => {
    vi.mocked(fetchEntityAppearances).mockResolvedValue({
      kind: 'ok',
      appearances: { chapters: [], total: 0 },
    });
    renderPanel();
    await screen.findByRole('heading', { name: '雾港' });
    expect(screen.queryByTestId('entity-appearances')).toBeNull();
  });

  it('opens a character lazily without firing story/advanced/resource requests or rendering 未读取 stub', async () => {
    const character: StoryEntityRow = {
      ...PLACE,
      id: 'ent_char',
      kind: 'character',
      name: '林九',
      summary: '灯塔调查员',
    };
    renderPanel(character);
    await screen.findByRole('heading', { name: '林九' });
    expect(screen.queryByText(/读者揭示/)).toBeNull();
    expect(fetchRelationships).not.toHaveBeenCalled();
    expect(fetchFacts).not.toHaveBeenCalled();
    expect(fetchCognitions).not.toHaveBeenCalled();
    expect(fetchStoryGraph).not.toHaveBeenCalled();
    expect(fetchEntityAppearances).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    await waitFor(() => {
      expect(fetchRelationships).toHaveBeenCalledTimes(1);
      expect(fetchFacts).toHaveBeenCalledTimes(1);
      expect(fetchStoryGraph).toHaveBeenCalledTimes(1);
      expect(fetchEntityAppearances).toHaveBeenCalledTimes(1);
    });
    expect(fetchCognitions).not.toHaveBeenCalled();

    fireEvent.click(screen.getByText('时点、知情与可见范围', { selector: 'summary' }));
    await waitFor(() => expect(fetchCognitions).toHaveBeenCalledTimes(1));
  });

  it('places save and cancel inline next to the summary editor and keeps conflict banner visible across tabs', async () => {
    const onUpdate = vi.fn(async () => 'failed' as const);
    render(
      <EntityDetailPanel
        projectId="alpha"
        entity={PLACE}
        namesById={new Map()}
        relationTypes={[]}
        sourcePath={null}
        refreshToken={0}
        onOpenSource={vi.fn()}
        onOpenEntity={vi.fn()}
        onEditStoryline={vi.fn()}
        onOpenLegacyManager={vi.fn()}
        onUpdate={onUpdate}
        onUpdateRelationship={vi.fn()}
        onEntityReloaded={vi.fn()}
        onDeleteEntity={vi.fn()}
        onCreateRelationship={vi.fn()}
        onRelationshipCreated={vi.fn()}
      />,
    );
    fireEvent.click(await screen.findByRole('button', { name: '编辑资料' }));
    const header = screen.getByRole('banner');
    expect(within(header).getByRole('button', { name: '保存资料' })).toBeTruthy();
    expect(within(header).getByRole('button', { name: '取消编辑' })).toBeTruthy();

    fireEvent.change(screen.getByRole('textbox', { name: '简介' }), { target: { value: '改动后的简介' } });
    fireEvent.click(within(header).getByRole('button', { name: '保存资料' }));
    await screen.findByRole('region', { name: '资料版本冲突处理' });

    fireEvent.click(screen.getByRole('button', { name: '故事关联' }));
    expect(screen.getByRole('region', { name: '资料版本冲突处理' })).toBeTruthy();
  });
});
