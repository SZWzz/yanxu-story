import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import { StorySyncNotice } from './StorySyncNotice';
import { useStorySyncNoticeStore } from '../../state/storySync';

/**
 * Plan B Task 5 Step 6 / Task 7 Step 4：作者可见的同步状态。
 *
 * 后端"报了字段"不等于作者看得见。这一块的验收是三件事：
 * 1. **保存成功与同步待处理分开显示** —— 正文确实保存了，只是规则同步还没结算完；
 * 2. **键盘可达 + ARIA**：Tab 能进到这块，Enter 能重查，读屏能听到它在说什么；
 * 3. **跨项目清理**：alpha 的通知绝不出现在 beta 下。
 *
 * 并且明确**不做**点选配对、也不做自动修复：这里只有"打开文稿"和只读重查。
 */

const requery = vi.fn();

function note(overrides: Partial<Parameters<ReturnType<typeof useStorySyncNoticeStore.getState>['noteStorySync']>[0]> = {}) {
  useStorySyncNoticeStore.getState().noteStorySync({
    projectId: 'alpha',
    documentId: 'd1',
    path: '人物.md',
    operationId: 'op_1',
    promotionId: 'story-marker:p1',
    phase: 'held',
    status: 'skipped',
    needsDecision: ['duplicate_identity'],
    warnings: [],
    blockedDependency: null,
    promotionStatus: 'cas_conflict',
    savedOk: true,
    ...overrides,
  });
}

function renderNotice(overrides: Partial<Parameters<typeof StorySyncNotice>[0]> = {}) {
  return render(
    <StorySyncNotice
      projectId="alpha"
      documentId="d1"
      documentPath="人物.md"
      onOpenManuscript={vi.fn()}
      requery={requery}
      {...overrides}
    />,
  );
}

beforeEach(() => {
  useStorySyncNoticeStore.getState().reset();
  requery.mockReset();
});

describe('StorySyncNotice', () => {
  it('renders nothing when this document has no sync state', () => {
    renderNotice();
    expect(screen.queryByTestId('story-sync-notice')).toBeNull();
  });

  it('says the body was saved and the sync is pending, as two different things', () => {
    note();
    renderNotice();

    const region = screen.getByTestId('story-sync-notice');
    // "Saved, but the rules are not in sync yet" — not a save failure. Saying otherwise
    // would make the author re-save a body that is already on disk.
    expect(region.textContent).toContain('正文已保存');
    expect(region.textContent).toContain('同步待处理');
    expect(region.textContent).not.toContain('保存失败');
    // The stable codes reach the author instead of staying a server-side field.
    expect(region.textContent).toContain('duplicate_identity');
    expect(region.textContent).toContain('cas_conflict');
  });

  it('offers only an open and a read-only requery — no pairing picker, no auto-repair', () => {
    note();
    renderNotice();

    expect(screen.getByRole('button', { name: /打开文稿/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /重新查询/ })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /配对/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /自动修复|修复/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /点选/ })).toBeNull();
  });

  it('is reachable and operable from the keyboard, and says so in ARIA', () => {
    const onOpenManuscript = vi.fn();
    note();
    renderNotice({ onOpenManuscript });

    const region = screen.getByTestId('story-sync-notice');
    // Tab has to be able to land here, and the region has to be announceable.
    expect(region.getAttribute('tabindex')).toBe('0');
    expect(region.getAttribute('role')).toBe('status');
    expect(region.getAttribute('aria-live')).toBe('polite');
    expect(region.getAttribute('aria-labelledby')).toBeTruthy();
    expect(screen.getByRole('status')).toBe(region);

    // Enter on the focused notice opens the manuscript it is talking about.
    region.focus();
    expect(document.activeElement).toBe(region);
    fireEvent.keyDown(region, { key: 'Enter' });
    expect(onOpenManuscript).toHaveBeenCalledWith('人物.md');
  });

  it('requeries the persisted receipt read-only and shows the server’s answer', async () => {
    note();
    requery.mockResolvedValue({
      kind: 'ok',
      receipt: {
        status: 'synced',
        receiptId: 'r',
        authorOperationId: 'op_1',
        triggerModule: null,
        needsDecision: [],
        warnings: [],
        blockedDependency: null,
        skipped: [],
        documents: {},
      },
      phase: 'synced',
    });
    renderNotice();

    fireEvent.click(screen.getByRole('button', { name: /重新查询/ }));

    expect(requery).toHaveBeenCalledWith('alpha', 'd1', 'op_1');
    expect(await screen.findByText(/服务器回复：synced/)).toBeTruthy();
    // Read-only: the requery reports, it never repairs. Nothing was applied and nothing
    // was unfrozen behind the author's back.
    expect(useStorySyncNoticeStore.getState().notices[0].phase).toBe('held');
  });

  it('surfaces whether the requery actually settled the frozen promotion', async () => {
    note();
    requery.mockResolvedValue({
      kind: 'ok',
      receipt: {
        status: 'synced', receiptId: 'r', authorOperationId: 'op_1', triggerModule: null,
        needsDecision: [], warnings: [], blockedDependency: null, skipped: [], documents: {},
      },
      phase: 'synced',
    });
    const resolve = vi.fn().mockResolvedValue({ kind: 'resolved', reason: 'settled' });
    renderNotice({ resolve });

    fireEvent.click(screen.getByRole('button', { name: /重新查询/ }));

    expect(await screen.findByText(/本机已结算并解除同步冻结/)).toBeTruthy();
    expect(resolve).toHaveBeenCalledWith('d1');
  });

  it('says the hold is kept when the requery cannot prove the receipt', async () => {
    note();
    requery.mockResolvedValue({ kind: 'none' });
    const resolve = vi.fn().mockResolvedValue({ kind: 'held', reason: 'receipt-none' });
    renderNotice({ resolve });

    fireEvent.click(screen.getByRole('button', { name: /重新查询/ }));

    expect(await screen.findByText(/本机仍未结算，不会自动写入/)).toBeTruthy();
  });

  it('tells the author when there is no persisted receipt to read back', async () => {
    note();
    requery.mockResolvedValue({ kind: 'none' });
    renderNotice({ resolve: vi.fn().mockResolvedValue({ kind: 'held', reason: 'receipt-none' }) });

    fireEvent.click(screen.getByRole('button', { name: /重新查询/ }));

    expect(await screen.findByText(/没有已持久化的回执/)).toBeTruthy();
  });

  it('keeps one notice per project and document, and never leaks across projects', () => {
    note();
    note({ documentId: 'd2', path: '关系.md' });
    // A second receipt for the same document replaces the first: the state is bounded by
    // open documents, not by receipts.
    note({ phase: 'unknown', promotionStatus: 'outcome_unknown' });

    expect(useStorySyncNoticeStore.getState().notices).toHaveLength(2);

    const other = renderNotice({ projectId: 'beta' });
    expect(screen.queryByTestId('story-sync-notice')).toBeNull();
    other.unmount();

    renderNotice();
    expect(screen.getByTestId('story-sync-notice').textContent).toContain('outcome_unknown');
  });

  it('drops another project’s notices when the project changes', () => {
    note();
    note({ projectId: 'beta', documentId: 'd9', path: '世界.md' });

    useStorySyncNoticeStore.getState().retainProject('beta');

    const kept = useStorySyncNoticeStore.getState().notices;
    expect(kept).toHaveLength(1);
    expect(kept[0].projectId).toBe('beta');
  });

  it('lets the author dismiss the notice without touching the body', () => {
    note();
    renderNotice();

    fireEvent.click(screen.getByRole('button', { name: /知道了|收起提示/ }));

    expect(screen.queryByTestId('story-sync-notice')).toBeNull();
    expect(useStorySyncNoticeStore.getState().notices).toHaveLength(0);
  });
});
