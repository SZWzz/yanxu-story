import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  createRelationType,
  fetchRelationTypes,
  patchRelationType,
} from '../../../services/story';
import { RelationTypeManager } from './RelationTypeManager';

vi.mock('../../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>() ),
  createRelationType: vi.fn(),
  deleteRelationType: vi.fn(),
  fetchRelationTypes: vi.fn(),
  patchRelationType: vi.fn(),
}));

const CUSTOM = {
  id: 'custom_1', label: '盟约', aliases: ['同盟'], direction: 'symmetric' as const,
  source_kinds: ['character'], target_kinds: ['organization'], active: true,
  custom: true, revision_id: 'rev_1',
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchRelationTypes).mockResolvedValue({ kind: 'ok', types: [CUSTOM] });
});

describe('RelationTypeManager', () => {
  it('creates a project-scoped custom type and refreshes the catalog', async () => {
    vi.mocked(createRelationType).mockResolvedValue({ kind: 'ok', relationType: CUSTOM });
    const onTypesChange = vi.fn();
    render(<RelationTypeManager projectId="alpha" types={[]} onTypesChange={onTypesChange} />);

    fireEvent.click(screen.getByRole('button', { name: '管理关系类型' }));
    fireEvent.click(screen.getByRole('button', { name: '新增关系类型' }));
    fireEvent.change(screen.getByLabelText('类型名称'), { target: { value: '盟约' } });
    fireEvent.change(screen.getByLabelText('别名'), { target: { value: '同盟' } });
    fireEvent.click(screen.getByRole('button', { name: /关系方向/ }));
    fireEvent.click(await screen.findByRole('option', { name: '双向（两端对等）' }));
    fireEvent.click(within(screen.getByRole('group', { name: '允许起点资料类型' }))
      .getByRole('checkbox', { name: '人物' }));
    fireEvent.click(within(screen.getByRole('group', { name: '允许终点资料类型' }))
      .getByRole('checkbox', { name: '组织' }));
    fireEvent.click(screen.getByRole('button', { name: '保存类型' }));

    await waitFor(() => expect(createRelationType).toHaveBeenCalledWith('alpha', {
      label: '盟约', aliases: ['同盟'], direction: 'symmetric',
      source_kinds: ['character'], target_kinds: ['organization'],
    }));
    expect(fetchRelationTypes).toHaveBeenCalledWith('alpha');
    await waitFor(() => expect(onTypesChange).toHaveBeenCalledWith([CUSTOM]));
    expect(screen.getByRole('status').textContent).toContain('已保存');
  });

  it('关闭管理窗口后焦点回到打开它的按钮', async () => {
    render(<RelationTypeManager projectId="alpha" types={[]} onTypesChange={vi.fn()} />);

    const trigger = screen.getByRole('button', { name: '管理关系类型' });
    fireEvent.click(trigger);
    await screen.findByRole('dialog', { name: '关系类型' });
    fireEvent.click(screen.getByRole('button', { name: '关闭' }));

    await waitFor(() => expect(document.activeElement).toBe(trigger));
  });

  it('keeps the draft visible when the server rejects a stale edit', async () => {
    vi.mocked(patchRelationType).mockResolvedValue({
      kind: 'refused', message: '版本已变化，请重新读取。', code: 'revision_conflict',
    });
    render(<RelationTypeManager projectId="alpha" types={[CUSTOM]} onTypesChange={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: '管理关系类型' }));
    fireEvent.click(screen.getByRole('button', { name: '编辑 盟约' }));
    fireEvent.change(screen.getByLabelText('类型名称'), { target: { value: '新盟约' } });
    fireEvent.click(screen.getByRole('button', { name: '保存类型' }));

    await screen.findByRole('alert');
    expect((screen.getByLabelText('类型名称') as HTMLInputElement).value).toBe('新盟约');
    expect(screen.getByRole('alert').textContent).toContain('版本已变化');
  });
});
