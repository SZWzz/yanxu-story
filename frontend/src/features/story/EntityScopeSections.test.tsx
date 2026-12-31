import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  addStoryVisibilityGrant,
  createStoryDisclosure,
  fetchStoryDisclosures,
  fetchStoryPositions,
  fetchStoryRecordScope,
  fetchStoryVisibilityGrants,
  removeStoryVisibilityGrant,
  type StoryRecordScope,
} from '../../services/story';
import { EntityScopeSections } from './EntityScopeSections';

vi.mock('../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  fetchStoryRecordScope: vi.fn(),
  fetchStoryVisibilityGrants: vi.fn(),
  addStoryVisibilityGrant: vi.fn(),
  createStoryDisclosure: vi.fn(),
  removeStoryVisibilityGrant: vi.fn(),
  fetchStoryDisclosures: vi.fn(),
  fetchStoryPositions: vi.fn(),
}));

/**
 * 这两段是**只读事实**，合同有三条：
 * 1. `visibility` 空串不等于公开：那是「这一类资料没有逐条可见性」，要说出来；
 * 2. 名单名字只画在作者屏幕上；模型那一面只有计数（报数不报名）；
 * 3. 披露说的是「谁在第几幕知道」，位置读不到就原样报 id，不猜一个章节名。
 */
function scope(over: Partial<StoryRecordScope> = {}): StoryRecordScope {
  return {
    record_type: 'entity',
    record_id: 'ent_1',
    viewer_entity_id: null,
    purpose: 'author_view',
    visibility: '',
    pov_grant_count: 0,
    occurred_at_position_id: null,
    disclosed_at_position_id: null,
    evidence_state: 'fresh',
    degraded: false,
    allowed: true,
    reasons: [],
    ...over,
  };
}

const namesById = new Map([['ent_1', '示例人物'], ['ent_2', '李元朗']]);

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchStoryRecordScope).mockResolvedValue({ kind: 'ok', scope: scope() });
  vi.mocked(fetchStoryVisibilityGrants).mockResolvedValue({ kind: 'ok', grants: [], hasMore: false });
  vi.mocked(addStoryVisibilityGrant).mockResolvedValue({
    kind: 'ok',
    grant: {
      id: 'g2', project_id: 'alpha', record_type: 'entity', record_id: 'ent_1',
      entity_id: 'ent_2', created_at: '', updated_at: '',
    },
  });
  vi.mocked(createStoryDisclosure).mockResolvedValue({
    kind: 'refused', message: '测试拒绝',
  });
  vi.mocked(removeStoryVisibilityGrant).mockResolvedValue({
    kind: 'ok',
    grant: {
      id: 'g1', project_id: 'alpha', record_type: 'entity', record_id: 'ent_1',
      entity_id: 'ent_1', created_at: '', updated_at: '',
    },
  });
  vi.mocked(fetchStoryDisclosures).mockResolvedValue({ kind: 'ok', disclosures: [], hasMore: false });
  vi.mocked(fetchStoryPositions).mockResolvedValue({
    kind: 'ok',
    positions: [
      {
        id: 'pos_2', project_id: 'alpha', label: '第二章末', chapter_id: null, ordinal: 2,
        calendar_label: '', revision_id: 'r1', metadata: {}, created_at: '', updated_at: '',
      },
    ],
  });
});

function mount(refreshToken = 0, entityOptions: Array<{ id: string; label: string }> = []) {
  render(
    <EntityScopeSections
      projectId="alpha"
      recordType="entity"
      recordId="ent_1"
      namesById={namesById}
      entityOptions={entityOptions}
      refreshToken={refreshToken}
    />,
  );
}

describe('EntityScopeSections', () => {
  it('says a record type without a visibility column has none, instead of calling it public', async () => {
    mount();
    await waitFor(() => expect(screen.getByText(/这一类资料没有逐条可见性/)).toBeTruthy());
    expect(screen.getByText(/看不到名单上的名字/)).toBeTruthy();
    // 没有可见性列就没有名单那一行，也不假装「0 位」。
    expect(screen.queryByTestId('visibility-grants')).toBeNull();
    expect(screen.getByText('还没有登记披露；这不等于「没人知道」。')).toBeTruthy();
  });

  it('shows a pov-limited grant list by name, with the reason and the count the model sees', async () => {
    vi.mocked(fetchStoryRecordScope).mockResolvedValue({
      kind: 'ok',
      scope: scope({ visibility: 'pov-limited', pov_grant_count: 2 }),
    });
    vi.mocked(fetchStoryVisibilityGrants).mockResolvedValue({
      kind: 'ok',
      hasMore: false,
      grants: [
        { id: 'g1', project_id: 'alpha', record_type: 'entity', record_id: 'ent_1', entity_id: 'ent_1', created_at: '', updated_at: '' },
        { id: 'g2', project_id: 'alpha', record_type: 'entity', record_id: 'ent_1', entity_id: 'ent_2', created_at: '', updated_at: '' },
      ],
    });
    mount();

    await waitFor(() => expect(screen.getByTestId('visibility-grants').textContent).toContain('2 位'));
    expect(screen.getByTestId('visibility-grants').textContent).toContain('示例人物 · 李元朗');
    expect(screen.getByText('仅指名')).toBeTruthy();
    expect(screen.getByText('这条资料只有名单里点名的人能用；其余资料沿用「公开」。')).toBeTruthy();
  });

  it('lets the author manage the list from the 名单 row, and says who is on it', async () => {
    vi.mocked(fetchStoryRecordScope).mockResolvedValue({
      kind: 'ok', scope: scope({ visibility: 'pov-limited', pov_grant_count: 1 }),
    });
    vi.mocked(fetchStoryVisibilityGrants).mockResolvedValue({
      kind: 'ok', hasMore: false,
      grants: [{
        id: 'g1', project_id: 'alpha', record_type: 'entity', record_id: 'ent_1',
        entity_id: 'ent_1', created_at: '', updated_at: '',
      }],
    });
    mount(0, [
      { id: 'ent_1', label: '示例人物' },
      { id: 'ent_2', label: '李元朗' },
    ]);

    const manage = await screen.findByRole('button', { name: '管理' });
    expect(manage.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(manage);
    await screen.findByTestId('visibility-manage');

    // 已经在名单上的人不再出现在候选里；候选只带名字，不带别的资料内容。
    const grantSelect = screen.getByRole('button', { name: /点名给/ });
    fireEvent.click(grantSelect);
    expect(screen.queryByRole('option', { name: '示例人物' })).toBeNull();
    fireEvent.click(await screen.findByRole('option', { name: '李元朗' }));
    fireEvent.click(screen.getByRole('button', { name: '加入名单' }));
    await waitFor(() => expect(addStoryVisibilityGrant).toHaveBeenCalledWith('alpha', {
      recordType: 'entity', recordId: 'ent_1', entityId: 'ent_2',
    }));

    fireEvent.click(await screen.findByRole('button', { name: '撤下' }));
    await waitFor(() => expect(removeStoryVisibilityGrant).toHaveBeenCalledWith('alpha', 'g1'));
  });

  it('states a private record never enters model input, author scope included', async () => {
    vi.mocked(fetchStoryRecordScope).mockResolvedValue({ kind: 'ok', scope: scope({ visibility: 'private' }) });
    mount();

    await waitFor(() => expect(screen.getByText('不公开')).toBeTruthy());
    expect(screen.getByText('这条资料不进任何模型输入，作者档也一样。')).toBeTruthy();
  });

  it('lists who knows by position, keeping the reader axis separate from the story axis', async () => {
    vi.mocked(fetchStoryDisclosures).mockResolvedValue({
      kind: 'ok',
      hasMore: true,
      disclosures: [
        { id: 'd1', project_id: 'alpha', record_type: 'entity', record_id: 'ent_1', audience: 'reader', position_id: 'pos_2', evidence: [], metadata: {}, revision_id: 'r1', created_at: '', updated_at: '' },
        { id: 'd2', project_id: 'alpha', record_type: 'entity', record_id: 'ent_1', audience: 'ent_2', position_id: 'pos_missing', evidence: [], metadata: {}, revision_id: 'r1', created_at: '', updated_at: '' },
      ],
    });
    mount();

    await waitFor(() => expect(screen.getByText('读者')).toBeTruthy());
    // 位置标签是第二次读的（只在真有披露要画时才去读），所以这里也要等它到。
    await waitFor(() => expect(screen.getByText('第二章末')).toBeTruthy());
    // 位置读不到就报 id：猜一个章节名比说不知道更坏。
    expect(screen.getByText(/未读到位置（pos_missing）/)).toBeTruthy();
    const scopeHelp = screen.getByRole('button', { name: /查看故事轴与披露轴说明/ });
    expect(scopeHelp.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(scopeHelp);
    await waitFor(() => expect(scopeHelp.getAttribute('aria-expanded')).toBe('true'));
    expect(screen.getByText(/披露轴与故事轴分开记/)).toBeTruthy();
  });

  it('records a disclosure with stable audience and position IDs from HeroUI selects', async () => {
    mount(0, [{ id: 'ent_2', label: '李元朗' }]);
    fireEvent.click(await screen.findByRole('button', { name: '登记披露' }));

    const audience = await screen.findByRole('button', { name: /谁知道/ });
    fireEvent.click(audience);
    fireEvent.click(await screen.findByRole('option', { name: '李元朗' }));
    const position = screen.getByRole('button', { name: /披露位置/ });
    fireEvent.click(position);
    fireEvent.click(await screen.findByRole('option', { name: '第二章末' }));
    fireEvent.click(screen.getByRole('button', { name: '保存披露' }));

    await waitFor(() => expect(createStoryDisclosure).toHaveBeenCalledWith('alpha', {
      record_type: 'entity',
      record_id: 'ent_1',
      audience: 'ent_2',
      position_id: 'pos_2',
    }));
    expect(screen.getByRole('alert').textContent).toContain('测试拒绝');
  });

  it('re-reads the scope when the card is saved', async () => {
    const { rerender } = render(
      <EntityScopeSections projectId="alpha" recordType="entity" recordId="ent_1" namesById={namesById} refreshToken={0} />,
    );
    await waitFor(() => expect(vi.mocked(fetchStoryRecordScope)).toHaveBeenCalledTimes(1));
    rerender(
      <EntityScopeSections projectId="alpha" recordType="entity" recordId="ent_1" namesById={namesById} refreshToken={1} />,
    );
    await waitFor(() => expect(vi.mocked(fetchStoryRecordScope)).toHaveBeenCalledTimes(2));
  });
});
