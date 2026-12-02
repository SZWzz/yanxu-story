import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { deleteStoryEntity, fetchEntity } from '../../../services/story';
import type { StoryEntityRow } from '../../../services/story';
import { EntityDeletionAction } from './EntityDeletionAction';

vi.mock('../../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  deleteStoryEntity: vi.fn(),
  fetchEntity: vi.fn(),
}));

const entity: StoryEntityRow = {
  id: 'ent_1', project_id: 'alpha', kind: 'character', name: '林九', summary: '调查者',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_1', source_stamp: null,
  created_at: '', updated_at: 'updated_1',
};

function receipt() {
  return {
    kind: 'ok' as const,
    receipt: {
      record_type: 'entity' as const, record_id: entity.id, deleted: true as const,
      document_sync: { changed: true, removed_blocks: 1, results: [] },
      cascaded: { relationships: 0, facts: 0, detached_threads: 0 },
    },
  };
}

describe('EntityDeletionAction', () => {
  beforeEach(() => vi.clearAllMocks());

  it('shows the full cleanup scope and cancel does not write', () => {
    render(
      <EntityDeletionAction
        projectId="alpha" entity={entity} onEntityReloaded={vi.fn()} onDeleted={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole('menuitem', { name: '删除资料' }));
    const dialog = screen.getByRole('alertdialog', { name: '删除故事资料' });
    expect(within(dialog).getByText(/关系、事实、认知、披露、可见名单和图片挂载/)).toBeTruthy();
    expect(within(dialog).getByText(/章节正文和图片文件会保留/)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole('button', { name: '取消' }));

    expect(deleteStoryEntity).not.toHaveBeenCalled();
    expect(screen.queryByRole('alertdialog')).toBeNull();
  });

  it('Escape cancels the confirmation and restores focus to the delete action', async () => {
    render(
      <EntityDeletionAction
        projectId="alpha" entity={entity} onEntityReloaded={vi.fn()} onDeleted={vi.fn()}
      />,
    );

    const trigger = screen.getByRole('menuitem', { name: '删除资料' });
    fireEvent.click(trigger);
    const dialog = await screen.findByRole('alertdialog', { name: '删除故事资料' });
    fireEvent.keyDown(dialog, { key: 'Escape' });

    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
    expect(deleteStoryEntity).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(trigger);
  });

  it('passes the current revision on confirmation and reports successful deletion', async () => {
    vi.mocked(deleteStoryEntity).mockResolvedValueOnce(receipt());
    const onDeleted = vi.fn();
    render(
      <EntityDeletionAction
        projectId="alpha" entity={entity} onEntityReloaded={vi.fn()} onDeleted={onDeleted}
      />,
    );

    fireEvent.click(screen.getByRole('menuitem', { name: '删除资料' }));
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: '确认删除' }));

    await waitFor(() => expect(onDeleted).toHaveBeenCalledTimes(1));
    expect(deleteStoryEntity).toHaveBeenCalledWith('alpha', 'ent_1', 'rev_1', 'updated_1');
  });

  it('requires an explicit read after an unknown result before another delete attempt', async () => {
    vi.mocked(deleteStoryEntity).mockResolvedValueOnce({ kind: 'unknown-outcome', detail: 'network' })
      .mockResolvedValueOnce(receipt());
    const latest = { ...entity, revision_id: 'rev_2', updated_at: 'updated_2' };
    vi.mocked(fetchEntity).mockResolvedValueOnce({ kind: 'ok', entity: latest });
    const onDeleted = vi.fn();
    const onEntityReloaded = vi.fn();
    render(
      <EntityDeletionAction
        projectId="alpha" entity={entity} onEntityReloaded={onEntityReloaded} onDeleted={onDeleted}
      />,
    );

    fireEvent.click(screen.getByRole('menuitem', { name: '删除资料' }));
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: '确认删除' }));
    const dialog = screen.getByRole('alertdialog');
    const reconcile = await within(dialog).findByRole('button', { name: '重新读取核对' });
    expect(deleteStoryEntity).toHaveBeenCalledTimes(1);
    fireEvent.click(reconcile);

    await waitFor(() => expect(onEntityReloaded).toHaveBeenCalledWith(latest));
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: '确认删除' }));
    await waitFor(() => expect(onDeleted).toHaveBeenCalledTimes(1));
    expect(deleteStoryEntity).toHaveBeenLastCalledWith('alpha', 'ent_1', 'rev_2', 'updated_2');
  });

  it('keeps a world with bound rules open and explains the refusal', async () => {
    vi.mocked(deleteStoryEntity).mockResolvedValueOnce({
      kind: 'refused', code: 'world_has_rules', message: 'world still owns rules',
    });
    const onDeleted = vi.fn();
    render(
      <EntityDeletionAction
        projectId="alpha" entity={{ ...entity, kind: 'world' }}
        onEntityReloaded={vi.fn()} onDeleted={onDeleted}
      />,
    );

    fireEvent.click(screen.getByRole('menuitem', { name: '删除资料' }));
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: '确认删除' }));

    expect(await screen.findByText(/先解除或处理规则/)).toBeTruthy();
    expect(onDeleted).not.toHaveBeenCalled();
  });
});
