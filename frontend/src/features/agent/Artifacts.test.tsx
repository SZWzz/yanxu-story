import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import { ArtifactList } from './Artifacts';
import { useArtifactsStore } from '../../state/artifacts';
import {
  applyArtifact,
  continueRecoveryCandidate,
  fetchArtifact,
  fetchProjectArtifact,
  fetchProjectArtifactPage,
  previewArtifactApply,
  reviseArtifact,
} from '../../services/agent';
import { readDocument } from '../../services/documents';
import type { AgentArtifactRow } from '../../services/agent';

vi.mock('../../services/agent', () => ({
  fetchArtifactPage: vi.fn(async () => ({ kind: 'ok', artifacts: [], nextCursor: null, hasMore: false })),
  fetchArtifact: vi.fn(async () => ({ kind: 'ok', artifact: {} })),
  fetchProjectArtifactPage: vi.fn(async () => ({ kind: 'ok', artifacts: [], nextCursor: null, hasMore: false })),
  fetchProjectArtifact: vi.fn(async () => ({ kind: 'not-found' })),
  reviseArtifact: vi.fn(async () => ({ kind: 'ok', artifact: {} })),
  continueRecoveryCandidate: vi.fn(async () => ({ kind: 'accepted', created: true, session: {}, turn: { id: 'follow-up', status: 'queued' } })),
  applyArtifact: vi.fn(),
  previewArtifactApply: vi.fn(),
}));

vi.mock('../../services/documents', async () => {
  const actual = await vi.importActual<typeof import('../../services/documents')>('../../services/documents');
  return { ...actual, readDocument: vi.fn() };
});

const row = (overrides: Partial<AgentArtifactRow> = {}): AgentArtifactRow => ({
  artifact_id: 'a1',
  project_id: 'alpha',
  session_id: 's1',
  turn_id: 't1',
  attempt_id: 'at1',
  kind: 'draft',
  title: '第一章结尾',
  artifact_version: 1,
  target_document_id: 'doc-1',
  target_chapter_id: null,
  base_fingerprint: 'fp-base',
  content_ref: 'sha256:abc',
  content_sha256: 'abc',
  content_chars: 8,
  source_manifest: { source: 'selection', path: '章节/第一章.md', start: 0, end: 6 },
  status: 'staged',
  incomplete: false,
  applicable: true,
  applied_operation_id: null,
  created_at: '2026-09-20T10:00:00+00:00',
  updated_at: '2026-09-20T10:00:00+00:00',
  ...overrides,
});

const TARGET = '原来的开头\n第二行保持不变';
const COMPOSED = '重写后的开头\n第二行保持不变';

beforeEach(() => {
  vi.clearAllMocks();
  useArtifactsStore.getState().reset();
  useArtifactsStore.setState({ projectId: 'alpha', sessionId: 's1', status: 'ready', rows: [row()] });
  vi.mocked(readDocument).mockResolvedValue({
    kind: 'ok',
    path: '章节/第一章.md',
    content: TARGET,
    fingerprint: 'fp-new',
    truncated: false,
  });
  vi.mocked(previewArtifactApply).mockResolvedValue({
    kind: 'ok',
    status: 'ready',
    placement: 'splice',
    writtenText: COMPOSED,
    targetVersion: 'fp-new',
  });
  vi.mocked(applyArtifact).mockResolvedValue({
    kind: 'ok',
    status: 'applied',
    replayed: false,
    operationId: 'req-1',
    artifact: row({ status: 'applied', applied_operation_id: 'req-1' }),
  });
});

const renderList = () => render(<ArtifactList projectId="alpha" sessionId="s1" turnId="t1" />);

describe('artifact card', () => {
  it('opens the write only through the preview, and says where the text lands', async () => {
    const { container } = renderList();
    // No target has been read and no write computed, so there is nothing to approve yet.
    expect(container.querySelector('[data-testid="artifact-apply"]')).toBeNull();

    fireEvent.click(screen.getByTestId('artifact-compare'));
    const apply = await screen.findByTestId('artifact-apply');
    const panel = container.querySelector('[data-testid="artifact-diff"]');

    // The card shows the placement the server will honour, not a whole-file overwrite.
    expect(panel?.textContent).toContain('替换你所引用的那一段');
    // It diffs the target against the text the server says it would write.
    expect(panel?.textContent).toContain('原来的开头');
    expect(panel?.textContent).toContain('重写后的开头');
    expect(panel?.textContent).toContain('+1 −1 行');

    fireEvent.click(apply);
    expect(applyArtifact).toHaveBeenCalledTimes(1);
    const args = vi.mocked(applyArtifact).mock.calls[0][3];
    expect(args).toMatchObject({ artifactVersion: 1, targetVersion: 'fp-new' });
    expect(args.requestId).toMatch(/[0-9a-f-]{8,}/);

    expect(await screen.findByText('已应用')).toBeTruthy();
    expect(container.textContent).toContain('写入凭据');
    // Once it is applied the card stops offering another write.
    expect(container.querySelector('[data-testid="artifact-apply"]')).toBeNull();
  });

  it('will not read a target or compute a write for an artifact with no target', async () => {
    useArtifactsStore.setState({
      rows: [row({ target_document_id: null, applicable: false, source_manifest: {} })],
    });
    const { container } = renderList();

    const compare = screen.getByTestId('artifact-compare');
    expect(compare.getAttribute('disabled')).not.toBeNull();
    fireEvent.click(compare);
    await Promise.resolve();
    // A click on a disabled control must not reach any service.
    expect(readDocument).not.toHaveBeenCalled();
    expect(previewArtifactApply).not.toHaveBeenCalled();
    expect(container.querySelector('[data-testid="artifact-apply"]')).toBeNull();
  });

  it('shows the server refusal instead of a write button', async () => {
    vi.mocked(previewArtifactApply).mockResolvedValueOnce({
      kind: 'ok',
      status: 'stale',
      detail: '目标已经不是引用时的那一版，请重新引用选段后再应用',
    });
    const { container } = renderList();
    fireEvent.click(screen.getByTestId('artifact-compare'));

    const refused = await screen.findByTestId('artifact-refused');
    expect(refused.textContent).toContain('重新引用选段');
    expect(container.querySelector('[data-testid="artifact-apply"]')).toBeNull();
    expect(applyArtifact).not.toHaveBeenCalled();
  });

  it('lets the author read and copy an incomplete recovery candidate without edit or write actions', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText },
    });
    vi.mocked(fetchArtifact).mockResolvedValueOnce({
      kind: 'ok',
      artifact: row({
        incomplete: true,
        applicable: false,
        source_manifest: {
          source: 'chapter',
          recovery: { failure_code: 'provider_failed' },
        },
        content: '保留下来的半句，',
      }),
    });
    useArtifactsStore.setState({
      rows: [row({
        incomplete: true,
        applicable: false,
        source_manifest: {
          source: 'chapter',
          recovery: { failure_code: 'provider_failed' },
        },
      })],
    });
    const { container } = renderList();

    expect(container.textContent).toContain('模型服务中断');
    fireEvent.click(screen.getByRole('button', { name: '查看全文' }));
    expect(await screen.findByText('保留下来的半句，')).toBeTruthy();
    const copy = await screen.findByRole('button', { name: '复制残稿' });
    fireEvent.click(copy);

    expect(writeText).toHaveBeenCalledWith('保留下来的半句，');
    expect(await screen.findByText('已复制')).toBeTruthy();
    expect(container.querySelector('[data-testid="artifact-compare"]')).toBeNull();
    expect(screen.queryByRole('button', { name: '修订' })).toBeNull();
    expect(screen.queryByRole('button', { name: '关联来源' })).toBeNull();
    expect(container.querySelector('[data-testid="artifact-apply"]')).toBeNull();
    expect(reviseArtifact).not.toHaveBeenCalled();
    expect(applyArtifact).not.toHaveBeenCalled();
  });

  it('labels lease_expired recovery candidates accurately without claiming a service restart', () => {
    useArtifactsStore.setState({
      rows: [row({
        incomplete: true,
        applicable: false,
        source_manifest: {
          source: 'chapter',
          recovery: { failure_code: 'lease_expired' },
        },
      })],
    });
    const { container } = renderList();

    expect(container.textContent).toContain('租约过期');
    expect(container.textContent).toContain('lease_expired');
    expect(container.textContent).not.toContain('服务重启');
  });

  it('shows that an incomplete recovery candidate was discarded', async () => {
    const discarded = row({
      status: 'discarded',
      incomplete: true,
      applicable: false,
      source_manifest: {
        source: 'chapter',
        recovery: { failure_code: 'provider_failed', resolution_state: 'discarded' },
      },
      content: '已丢弃的残稿',
    });
    vi.mocked(reviseArtifact).mockResolvedValueOnce({ kind: 'ok', artifact: discarded });
    useArtifactsStore.setState({
      rows: [row({
        incomplete: true,
        applicable: false,
        source_manifest: {
          source: 'chapter',
          recovery: { failure_code: 'provider_failed', resolution_state: 'open' },
        },
      })],
    });
    const { container } = renderList();

    fireEvent.click(screen.getByRole('button', { name: '丢弃' }));

    expect(await screen.findByText('恢复候选 · 已丢弃')).toBeTruthy();
    expect(container.querySelector('[data-status="discarded"]')).not.toBeNull();
  });

  it('offers candidate-bound continuation only after the author opens the recovery text', async () => {
    const openCandidate = row({
      target_document_id: null,
      target_chapter_id: null,
      incomplete: true,
      applicable: false,
      source_manifest: {
        source: 'chapter',
        recovery: { failure_code: 'provider_failed', resolution_state: 'open' },
      },
    });
    vi.mocked(fetchArtifact).mockResolvedValueOnce({
      kind: 'ok', artifact: { ...openCandidate, content: '保留的结尾，' },
    });
    vi.mocked(continueRecoveryCandidate).mockResolvedValueOnce({
      kind: 'accepted',
      created: true,
      session: { id: 's1' } as never,
      turn: { id: 'follow-up', session_id: 's1', status: 'queued' },
      artifact: row({
        artifact_version: 2,
        incomplete: true,
        applicable: false,
        source_manifest: {
          source: 'chapter',
          recovery: { failure_code: 'provider_failed', resolution_state: 'continued' },
        },
      }),
    });
    useArtifactsStore.setState({ rows: [openCandidate] });
    renderList();

    expect(screen.queryByRole('button', { name: '从残稿继续' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '查看全文' }));
    expect(await screen.findByText('保留的结尾，')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '从残稿继续' }));

    expect(continueRecoveryCandidate).toHaveBeenCalledWith('alpha', 's1', 'a1');
    const recoveryStatus = await screen.findByRole('status');
    expect(recoveryStatus.textContent).toContain('已创建独立续写任务；原残稿仍待阅读或复制。');
    expect(await screen.findByText('恢复候选 · 已继续')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '从残稿继续' })).toBeNull();
    expect(reviseArtifact).not.toHaveBeenCalled();
    expect(applyArtifact).not.toHaveBeenCalled();
  });

  it('admits when the comparison is too large to show instead of writing anyway', async () => {
    vi.mocked(readDocument).mockResolvedValueOnce({
      kind: 'ok',
      path: '章节/第一章.md',
      content: 'a\n'.repeat(2100),
      fingerprint: 'fp-new',
      truncated: false,
    });
    vi.mocked(previewArtifactApply).mockResolvedValueOnce({
      kind: 'ok',
      status: 'ready',
      placement: 'replace',
      writtenText: 'b\n'.repeat(2100),
      targetVersion: 'fp-new',
    });
    const { container } = renderList();
    fireEvent.click(screen.getByTestId('artifact-compare'));
    const apply = await screen.findByTestId('artifact-apply');

    expect(container.textContent).toContain('差异过大');
    expect(apply.getAttribute('disabled')).not.toBeNull();
    fireEvent.click(apply);
    expect(applyArtifact).not.toHaveBeenCalled();
  });

  it('lets the author link a same-project source artifact with an explicit clear option', async () => {
    vi.mocked(fetchProjectArtifactPage).mockResolvedValueOnce({
      kind: 'ok',
      artifacts: [
        row({ artifact_id: 'a1' }),
        row({ artifact_id: 'source-2', session_id: 's2', turn_id: 'old-turn', title: '上一版结尾', artifact_version: 4 }),
      ],
      nextCursor: null,
      hasMore: false,
    });
    vi.mocked(reviseArtifact).mockResolvedValueOnce({
      kind: 'ok', artifact: row({ artifact_version: 2, parent_artifact_id: 'source-2' }),
    });
    renderList();

    fireEvent.click(screen.getByRole('button', { name: '关联来源' }));
    const select = await screen.findByLabelText('来源成果');
    expect(select.textContent).toContain('不关联来源');
    expect(select.textContent).toContain('上一版结尾');
    fireEvent.change(select, { target: { value: 'source-2' } });
    fireEvent.click(screen.getByRole('button', { name: '保存来源关系' }));

    expect(reviseArtifact).toHaveBeenCalledWith('alpha', 's1', 'a1', {
      expectedArtifactVersion: 1,
      parentArtifactId: 'source-2',
    });
  });

  it('shows a linked source and the durable target fingerprint after apply', async () => {
    vi.mocked(fetchProjectArtifact).mockResolvedValueOnce({
      kind: 'ok',
      artifact: row({
        artifact_id: 'source-1', session_id: 's2', turn_id: 'old-turn', title: '最初的草稿',
        artifact_version: 3, content: '原始段落正文', task_id: 'task-source', item_id: 'item-source',
      }),
    });
    useArtifactsStore.setState({
      rows: [row({
        parent_artifact_id: 'source-1',
        task_id: 'task-current',
        item_id: 'item-current',
        status: 'applied',
        applied_operation_id: 'op-applied',
        applied_result: {
          operation_id: 'op-applied', document_id: 'doc-1', path: '章节/第一章.md',
          content_fingerprint: 'sha256-result', status: 'applied', replayed: false,
        },
      })],
    });
    const { container } = renderList();

    expect(await screen.findByText(/最初的草稿/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '查看来源正文' }));
    expect(await screen.findByText('原始段落正文')).toBeTruthy();
    expect(container.textContent).toContain('章节/第一章.md');
    expect(container.textContent).toContain('task-current');
    expect(container.textContent).toContain('task-source');
    expect(container.textContent).toContain('sha256-result');
    expect(container.textContent).toContain('op-applied');
  });

  it('keeps an old source id visible when its source artifact is no longer readable', async () => {
    vi.mocked(fetchProjectArtifact).mockResolvedValueOnce({ kind: 'not-found' });
    useArtifactsStore.setState({ rows: [row({ parent_artifact_id: 'legacy-source-id' })] });
    const { container } = renderList();

    expect(await screen.findByRole('status')).toBeTruthy();
    expect(container.textContent).toContain('来源成果当前不可读取');
    expect(container.textContent).toContain('legacy-source-id');
  });

  it('shows the durable version audit trail after loading the artifact body', async () => {
    vi.mocked(fetchArtifact).mockResolvedValueOnce({
      kind: 'ok',
      artifact: row({
        content: '当前修订正文',
        artifact_version: 2,
        revision_history: [
          {
            sequence: 10, type: 'artifact_staged', artifact_version: 1, status: 'staged',
            content_sha256: 'hash-original', content_chars: 8, created_at: '2026-09-30T10:00:00Z',
          },
          {
            sequence: 12, type: 'artifact_revised', artifact_version: 2, status: 'staged',
            content_sha256: 'hash-current', content_chars: 6, created_at: '2026-09-30T10:05:00Z',
          },
        ],
      }),
    });
    const { container } = renderList();
    fireEvent.click(screen.getByRole('button', { name: '查看全文' }));

    const history = await screen.findByTestId('artifact-revision-history');
    fireEvent.click(history.querySelector('summary') as HTMLElement);
    expect(history.textContent).toContain('第 1 版 · 初次生成');
    expect(history.textContent).toContain('第 2 版 · 作者修订');
    expect(history.textContent).toContain('hash-current');
    expect(container.textContent).toContain('旧版正文未保存');
  });
  it('says what the comparison applies to, and offers paragraph choices only with a server-proven candidate link', async () => {
    const { container } = renderList();
    fireEvent.click(screen.getByTestId('artifact-compare'));
    const panel = await screen.findByTestId('artifact-diff');

    // 主界面说清应用范围：这里是整份成果的差异与写入。
    expect(panel.textContent).toContain('整份成果');
    // 没有服务端可证明的候选关联：不画段落级选择。
    expect(container.querySelector('[data-testid="artifact-paragraph-merge"]')).toBeNull();
  });

  it('opens paragraph choices with the candidate id the server linked, never the artifact id', async () => {
    const onOpenCandidate = vi.fn();
    useArtifactsStore.setState({
      projectId: 'alpha',
      sessionId: 's1',
      status: 'ready',
      rows: [row({ source_manifest: { source: 'candidate', draft_candidate_id: 'cand_9' } })],
    });
    render(<ArtifactList projectId="alpha" sessionId="s1" turnId="t1" onOpenCandidate={onOpenCandidate} />);

    fireEvent.click(screen.getByTestId('artifact-compare'));
    const button = await screen.findByTestId('artifact-paragraph-merge');
    expect(button.textContent).toContain('cand_9');
    // 绝不把成果 id 当候选 id 用。
    expect(button.textContent).not.toContain('a1');

    fireEvent.click(button);
    expect(onOpenCandidate).toHaveBeenCalledWith('cand_9');
  });
});
