import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('./services', async () => {
  const actual = await vi.importActual<typeof import('./services')>('./services');
  return {
    ...actual,
    fetchChapterContextManifest: vi.fn(),
    generateBranchSandbox: vi.fn(),
    adoptBranchSandbox: vi.fn(),
  };
});

import {
  adoptBranchSandbox,
  fetchChapterContextManifest,
  generateBranchSandbox,
} from './services';
import { BranchSandboxPanel } from './BranchSandboxPanel';

const MANIFEST_FIXTURE = {
  project_id: 'alpha',
  chapter_id: 'ch_8',
  chapter_title: '第8章',
  overdue_thread_count: 1,
  approaching_thread_count: 1,
  unsettled_threads: [{ thread_id: 'th_1', title: '青铜印信', urgency_status: 'overdue' }],
  resource_snapshot_count: 4,
  depleted_resource_count: 1,
  limited_resource_count: 1,
  cognition_gap_count: 3,
  style_scene_type: 'confrontation',
  style_scene_label: '对峙戏',
  style_estimated_tokens: 148,
};

describe('BranchSandboxPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(fetchChapterContextManifest).mockResolvedValue({
      kind: 'ok',
      value: MANIFEST_FIXTURE,
    });
  });

  it('displays context manifest, generates parallel branches, and adopts one into a blueprint draft', async () => {
    const onAdoptedDraft = vi.fn();
    vi.mocked(generateBranchSandbox).mockResolvedValue({
      kind: 'ok',
      value: {
        sandbox_id: 'sbx_1',
        project_id: 'alpha',
        chapter_id: 'ch_8',
        read_only: true,
        context_manifest: MANIFEST_FIXTURE,
        branches: [
          {
            id: 'branch_1',
            title: '分支 A：暗中抵押印信换线索',
            summary: '守住伤势与资源边界。',
            status_tag: 'recommended',
            downstream_impact: ['回收线 1 部分悬念'],
            consistency_risks: ['符合当前人物资源快照'],
            suggested_direction: '暗中抵押印信',
          },
          {
            id: 'branch_2',
            title: '分支 B：当场翻脸抢回账册',
            summary: '高冲突硬破局。',
            status_tag: 'high_conflict',
            downstream_impact: ['提前引爆冲突'],
            consistency_risks: ['通行火漆令已耗尽'],
            suggested_direction: '当场翻脸',
          },
        ],
        adopted_branch_id: null,
        created_at: '2026-12-22T00:00:00Z',
      },
    });
    vi.mocked(adoptBranchSandbox).mockResolvedValue({
      kind: 'ok',
      value: {
        sandbox_id: 'sbx_1',
        branch_id: 'branch_1',
        draft: { draft_id: 'draft_sb_1', scope_key: 'chapter:ch_8', revision: 1 },
      },
    });

    render(<BranchSandboxPanel projectId="alpha" chapterId="ch_8" onAdoptedDraft={onAdoptedDraft} />);

    const bar = await screen.findByTestId('context-manifest-bar');
    expect(bar.textContent).toContain('未兑现伏笔 2 条');
    expect(bar.textContent).toContain('角色资源快照 4 项');
    expect(bar.textContent).toContain('在场认知差 3 条');
    expect(bar.textContent).toContain('对峙戏子集 148 tok');

    fireEvent.click(screen.getByRole('button', { name: '生成平行分支对比' }));
    expect(await screen.findByText('分支 A：暗中抵押印信换线索')).toBeTruthy();

    fireEvent.click(screen.getAllByRole('button', { name: '选定此分支生成蓝图草案' })[0]);

    await waitFor(() => {
      expect(adoptBranchSandbox).toHaveBeenCalledWith(
        'alpha',
        'ch_8',
        'sbx_1',
        expect.objectContaining({ branchId: 'branch_1' }),
      );
    });
    expect(onAdoptedDraft).toHaveBeenCalled();
  });
});
