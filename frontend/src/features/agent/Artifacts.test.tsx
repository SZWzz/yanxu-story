import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, renderHook, screen } from '@testing-library/react';

import { ArtifactList } from './Artifacts';
import { DraftReviewPanel } from './DraftReviewPanel';
import { useDraftReviewStore } from '../../state/draftReview';
import { focusPlotDraft } from './plotDraftFocus';
import { usePlotNavigation } from '../plotNavigation';
import { useArtifactsStore } from '../../state/artifacts';
import { invalidateChapterRead } from '../../state/chapterReadVersions';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import { applyDraftCandidate, fetchDraftCandidate, fetchStoryChapter } from '../../services/story';
import {
  applyArtifact,
  continueRecoveryCandidate,
  fetchArtifact,
  fetchProjectArtifact,
  fetchProjectArtifactPage,
  previewArtifactApply,
  reviseArtifact,
  stageArtifactDraft,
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
  stageArtifactDraft: vi.fn(),
  previewArtifactApply: vi.fn(),
}));

vi.mock('../../services/documents', async () => {
  const actual = await vi.importActual<typeof import('../../services/documents')>('../../services/documents');
  return { ...actual, readDocument: vi.fn() };
});

vi.mock('../../services/story', () => ({
  applyDraftCandidate: vi.fn(), fetchDraftCandidate: vi.fn(), fetchStoryChapter: vi.fn(),
  rejectDraftCandidate: vi.fn(), saveDraftCandidate: vi.fn(),
}));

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
  useDraftReviewStore.getState().closeDraft();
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

function renderList(onOpenCandidate?: (id: string) => void) {
  const view = render(<>
    <ArtifactList projectId="alpha" sessionId="s1" turnId="t1" onOpenCandidate={onOpenCandidate} />
    <DraftReviewPanel projectId="alpha" sessionId="s1" />
  </>);
  const button = screen.queryByTestId('draft-review-trigger');
  if (button) fireEvent.click(button);
  return view;
}

const plotDraft = () => row({
  kind: 'chapter_continuation', target_chapter_id: 'c', title: '以下是正文草稿（整章重起、不写入、不暂存）',
  source_manifest: { source: 'chapter', plot_graph_id: 'g', plot_revision: 2, plot_confirmation_id: 'approved' },
});

describe('artifact card', () => {
  it('生成时不预读草稿，剧情图跳转只打开同一份对照', () => {
    useArtifactsStore.setState({ rows: [plotDraft()] });
    render(<ArtifactList projectId="alpha" sessionId="s1" turnId="t1" />);
    expect(readDocument).not.toHaveBeenCalled();
    expect(focusPlotDraft('alpha', 's1', 'g', 1)).toBe(false);
    expect(useDraftReviewStore.getState().selected).toBeNull();
    act(() => { expect(focusPlotDraft('alpha', 's1', 'g', 2)).toBe(true); });
    expect(useDraftReviewStore.getState().selected).toMatchObject({
      projectId: 'alpha', sessionId: 's1', turnId: 't1', artifactId: 'a1',
    });
    expect(applyArtifact).not.toHaveBeenCalled();
  });

  it('主对话只保留正文对照按钮，已应用回执和长编号不进入对话', () => {
    useArtifactsStore.setState({ rows: [{ ...plotDraft(), status: 'applied', applied_result: {
      path: '第一卷/第三章.md', operation_id: 'operation-private', content_fingerprint: 'fingerprint-private',
      chapter_revision_id: 'revision-private',
    } }] });
    const { container } = render(<ArtifactList projectId="alpha" sessionId="s1" turnId="t1" />);
    expect(screen.getAllByRole('button')).toHaveLength(1);
    const trigger = screen.getByTestId('draft-review-trigger');
    expect(trigger.dataset.artifact).toBe('a1');
    expect(trigger.textContent).toContain('第三章');
    expect(trigger.textContent).toContain('已应用');
    expect(container.textContent).toBe(trigger.textContent);
    expect(container.textContent).not.toMatch(/修改记录|private|已保存到|第一卷|依据剧情图/);
    expect(previewArtifactApply).not.toHaveBeenCalled();
    expect(applyArtifact).not.toHaveBeenCalled();
  });

  it('丢弃剧情草稿后立即重读本章剧情图和记录，不等待事件流', async () => {
    const { result } = renderHook(() => [
      useChapterWorkflowChanges('alpha', 'plot', 'c')[0],
      useChapterWorkflowChanges('alpha', 'narrative', 'c')[0],
      useChapterWorkflowChanges('alpha', 'narrative', 'other')[0],
    ]);
    useArtifactsStore.setState({ rows: [plotDraft()] });
    vi.mocked(reviseArtifact).mockResolvedValueOnce({ kind: 'ok', artifact: {
      ...plotDraft(), artifact_version: 2, status: 'discarded',
    } });
    await act(async () => {
      await useArtifactsStore.getState().revise('alpha', 's1', 'a1', { expectedArtifactVersion: 1, status: 'discarded' });
    });
    expect(result.current).toEqual([1, 1, 0]);
  });

  it('没有外部跳转回调时，就地分段修稿，确认后原草稿不再提供第二次写入', async () => {
    useArtifactsStore.setState({ rows: [plotDraft()] });
    vi.mocked(stageArtifactDraft).mockResolvedValueOnce({ kind: 'ok', candidateId: 'draft-from-server' });
    vi.mocked(fetchDraftCandidate).mockResolvedValue({ kind: 'ok', candidate: {
      id: 'draft-from-server', chapter_id: 'c', status: 'staged', base_revision_id: 'r1',
      content: COMPOSED, content_hash: 'cfp', freshness: { state: 'fresh' }, has_working_copy: true,
    } });
    vi.mocked(fetchStoryChapter).mockResolvedValue({ kind: 'ok', chapter: {
      id: 'c', project_id: 'alpha', note_path: '章节/第一章.md', title: '第一章', status: 'drafting',
      current_revision_id: 'r1', content_hash: 'fp-new', content: TARGET, content_available: true,
      pov_entity_id: null, participant_entity_ids: [], contract: {}, created_at: 't1', updated_at: 't2',
    } });
    vi.mocked(applyDraftCandidate).mockResolvedValue({ kind: 'ok', receipt: {
      draft: { id: 'draft-from-server', status: 'applied', applied_revision_id: 'r2', content_hash: 'cfp' },
      chapter: { id: 'c', current_revision_id: 'r2', content_hash: 'cfp', updated_at: 't2' },
    } });
    renderList();
    await screen.findByTestId('artifact-diff');
    fireEvent.click(await screen.findByRole('button', { name: '存为修稿候选' }));
    await screen.findByRole('region', { name: '修稿候选审阅' });
    expect(fetchDraftCandidate).toHaveBeenCalledWith('alpha', 'draft-from-server');
    expect(screen.queryByTestId('artifact-apply')).toBeNull();
    expect(applyDraftCandidate).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole('button', { name: '确认并写入正文' }));
    await screen.findByText('修订已写入章节。');
    fireEvent.click(screen.getByRole('button', { name: '收起' }));
    expect(screen.getByTestId('draft-review-trigger').textContent).toContain('修稿已写入');
    expect(screen.getByTestId('draft-review-trigger').textContent).not.toContain('待审阅');
    fireEvent.click(screen.getByRole('button', { name: '收起正文对照' }));
    fireEvent.click(screen.getByTestId('draft-review-trigger'));
    expect(screen.getByRole('button', { name: '查看已写入的修稿' })).toBeTruthy();
    expect(screen.queryByTestId('artifact-apply')).toBeNull();
    expect(applyArtifact).not.toHaveBeenCalled();
    expect(applyDraftCandidate).toHaveBeenCalledTimes(1);
  });

  it('收起右栏后保留本稿未保存的修订，切到另一稿不带入', async () => {
    vi.mocked(fetchArtifact).mockResolvedValue({ kind: 'ok', artifact: row({ content: '原来的正文。' }) });
    renderList();
    await screen.findByTestId('artifact-diff');
    fireEvent.click(screen.getByRole('button', { name: '修订' }));
    fireEvent.change(await screen.findByLabelText('成果正文'), { target: { value: '尚未保存。' } });
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByLabelText('成果正文')).toBeNull();
    fireEvent.click(screen.getByTestId('draft-review-trigger'));
    expect((screen.getByLabelText('成果正文') as HTMLTextAreaElement).value).toBe('尚未保存。');
    act(() => useArtifactsStore.setState({ rows: [row({ artifact_id: 'a2' })] }));
    fireEvent.click(screen.getByTestId('draft-review-trigger'));
    await screen.findByTestId('artifact-diff');
    expect(screen.queryByLabelText('成果正文')).toBeNull();
    expect(applyArtifact).not.toHaveBeenCalled();
    expect(reviseArtifact).not.toHaveBeenCalled();
  });

  it('同一章另处写入时刷新草稿预览，不沿用原确认按钮', async () => {
    useArtifactsStore.setState({ rows: [plotDraft()] });
    renderList();
    await screen.findByTestId('artifact-apply');
    vi.mocked(previewArtifactApply).mockResolvedValueOnce({ kind: 'ok', status: 'stale', detail: '章节已变化' });
    act(() => invalidateChapterRead('beta', 'c'));
    act(() => invalidateChapterRead('alpha', 'different'));
    expect(previewArtifactApply).toHaveBeenCalledTimes(1);
    act(() => invalidateChapterRead('alpha', 'c'));
    await screen.findByText('章节已变化');
    expect(screen.getByTestId('draft-review-trigger').textContent).not.toContain('待审阅');
    expect(screen.queryByTestId('artifact-apply')).toBeNull();
  });

  it('丢失草稿写入回执后允许只重查，不要求作者重复提交确认', async () => {
    useArtifactsStore.setState({ rows: [plotDraft()] });
    vi.mocked(applyArtifact).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    vi.mocked(previewArtifactApply).mockResolvedValueOnce({
      kind: 'ok', status: 'ready', targetVersion: 'fp-new', placement: 'append', writtenText: COMPOSED,
    }).mockResolvedValueOnce({ kind: 'ok', status: 'already_applied', detail: '已应用' });
    vi.mocked(fetchArtifact).mockResolvedValueOnce({ kind: 'ok', artifact: { ...plotDraft(), status: 'applied' } });
    renderList();
    fireEvent.click(await screen.findByTestId('artifact-apply'));
    fireEvent.click(await screen.findByRole('button', { name: '重新核对' }));
    await screen.findByTestId('artifact-applied-result');
    expect(screen.getByTestId('draft-review-trigger').textContent).toContain('已应用');
    expect(applyArtifact).toHaveBeenCalledTimes(1);
  });

  it('opens with a comparison and allows reading the full server preview before confirmation', async () => {
    useArtifactsStore.setState({ rows: [plotDraft()] });
    vi.mocked(previewArtifactApply).mockResolvedValueOnce({
      kind: 'ok', status: 'ready', placement: 'append', writtenText: TARGET + '\n\n她进了屋。', targetVersion: 'fp-new',
    });
    const { container } = renderList();
    const confirm = await screen.findByRole('button', { name: '确认写入正文' });
    expect(container.textContent).toContain('追加到章末');
    expect(container.textContent).toContain('章节/第一章.md');
    expect(container.textContent).not.toContain('以下是正文草稿');
    expect(screen.getByTestId('artifact-diff')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '查看正文' }));
    expect(screen.getByTestId('artifact-preview').textContent).toBe(TARGET + '\n\n她进了屋。');
    expect(confirm.compareDocumentPosition(screen.getByTestId('artifact-preview')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByTestId('artifact-diff')).toBeNull();
    expect(screen.queryByRole('button', { name: '丢弃' })).toBeNull();
    expect(applyArtifact).not.toHaveBeenCalled();
    fireEvent.click(confirm);
    expect(applyArtifact).toHaveBeenCalledWith('alpha', 's1', 'a1', expect.objectContaining({
      artifactVersion: 1, targetVersion: 'fp-new',
    }));
    await screen.findByTestId('artifact-applied-result');
    expect(screen.getByTestId('draft-review-trigger').textContent).toContain('已应用');
    expect(stageArtifactDraft).not.toHaveBeenCalled();
  });

  it('requires an explicit whole chapter decision for a restart, and edits only the clean draft', async () => {
    const text = '# 第一章 渡口\n\n她进了屋。';
    const hash = 'a'.repeat(64);
    useArtifactsStore.setState({ rows: [plotDraft()] });
    vi.mocked(previewArtifactApply).mockResolvedValueOnce({
      kind: 'ok', status: 'ready', placement: 'replace', writtenText: text, targetVersion: 'fp-new',
      reviewContent: text, replacementHash: hash,
    });
    renderList();
    const confirm = await screen.findByRole('button', { name: '确认替换整章' });
    const { textStats } = await import('../../domain/markdown');
    expect(screen.getByText(/写入后/).textContent).toContain('写入后 ' + textStats(text).characters + ' 字');
    expect(screen.getByText(/原计划续写/).compareDocumentPosition(confirm) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByTestId('artifact-diff').compareDocumentPosition(confirm) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByRole('button', { name: '确认写入正文' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '修订' }));
    expect((await screen.findByLabelText('成果正文') as HTMLTextAreaElement).value).toBe(text);
    expect((screen.getByRole('button', { name: '保存修订' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByRole('button', { name: '确认替换整章' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '放弃修改' }));
    expect(applyArtifact).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '确认替换整章' }));
    expect(applyArtifact).toHaveBeenCalledWith('alpha', 's1', 'a1', expect.objectContaining({
      artifactVersion: 1, targetVersion: 'fp-new', replacementHash: hash,
    }));
    await screen.findByTestId('artifact-applied-result');
    expect(screen.getByTestId('draft-review-trigger').textContent).toContain('已应用');
  });

  it('does not offer confirmation after a refused or unchanged plot preview', async () => {
    useArtifactsStore.setState({ rows: [plotDraft()] });
    vi.mocked(previewArtifactApply).mockResolvedValueOnce({
      kind: 'ok', status: 'stale', detail: '原稿已经变化',
    }).mockResolvedValueOnce({
      kind: 'ok', status: 'ready', placement: 'replace', writtenText: TARGET, targetVersion: 'fp-new',
    });
    renderList();
    expect(await screen.findByText('原稿已经变化')).toBeTruthy();
    expect(screen.queryByTestId('artifact-apply')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '重新核对' }));
    expect(await screen.findByText(/正文没有变化/)).toBeTruthy();
    expect(screen.queryByTestId('artifact-apply')).toBeNull();
    expect(applyArtifact).not.toHaveBeenCalled();
  });

  it('loads the original before editing and prevents unchanged text and source submissions', async () => {
    vi.mocked(fetchArtifact).mockResolvedValueOnce({ kind: 'ok', artifact: row({ content: '原来的正文。' }) });
    renderList();
    fireEvent.click(screen.getByRole('button', { name: '修订' }));
    const editor = await screen.findByLabelText('成果正文') as HTMLTextAreaElement;
    expect(editor.value).toBe('原来的正文。');
    const save = screen.getByRole('button', { name: '保存修订' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(editor, { target: { value: '改了结尾。' } });
    expect(save.disabled).toBe(false);
    fireEvent.change(editor, { target: { value: '原来的正文。' } });
    expect(save.disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '放弃修改' }));
    fireEvent.click(screen.getByRole('button', { name: '关联来源' }));
    await screen.findByLabelText('来源成果');
    expect((screen.getByRole('button', { name: '保存来源关系' }) as HTMLButtonElement).disabled).toBe(true);
    expect(reviseArtifact).not.toHaveBeenCalled();
  });

  it('saves a confirmed plot preview for review without applying or sending the text', async () => {
    useArtifactsStore.setState({ rows: [row({ target_chapter_id: 'c', source_manifest: {
      source: 'chapter', plot_graph_id: 'g', plot_revision: 3, plot_confirmation_id: 'approved',
    } })] });
    vi.mocked(stageArtifactDraft).mockResolvedValue({ kind: 'ok', candidateId: 'draft-from-server' });
    const onOpenCandidate = vi.fn();
    renderList(onOpenCandidate);
    expect(screen.queryByRole('button', { name: '存为修稿候选' })).toBeNull();
    fireEvent.click(await screen.findByRole('button', { name: '存为修稿候选' }));
    expect(stageArtifactDraft).toHaveBeenCalledWith('alpha', 's1', 'a1', 1);
    fireEvent.click(await screen.findByRole('button', { name: /按段落选择/ }));
    expect(onOpenCandidate).toHaveBeenCalledWith('draft-from-server');
    expect(applyArtifact).not.toHaveBeenCalled();
  });
  it('locates the confirmed graph independently of the artifact version', () => {
    useArtifactsStore.setState({ rows: [row({ target_chapter_id: 'c', source_manifest: {
      source: 'chapter_rewrite', plot_graph_id: 'g', plot_revision: 6, plot_route_id: 'main',
    } })] });
    renderList();
    fireEvent.click(screen.getByRole('button', { name: /剧情图 V6/ }));
    expect(usePlotNavigation.getState().request).toMatchObject({ projectId: 'alpha', sessionId: 's1', chapterId: 'c', graphId: 'g' });
    expect(applyArtifact).not.toHaveBeenCalled();
    usePlotNavigation.getState().consume();
  });
  it('opens the write only through the preview, and says where the text lands', async () => {
    const { container } = renderList();
    // No target has been read and no write computed, so there is nothing to approve yet.
    expect(container.querySelector('[data-testid="artifact-apply"]')).toBeNull();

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

    await screen.findByTestId('artifact-applied-result');
    expect(screen.getByTestId('draft-review-trigger').textContent).toContain('已应用');
    expect(container.textContent).toContain('修改记录');
    expect(screen.getByText('req-1').closest('details')?.open).toBe(false);
    // Once it is applied the card stops offering another write.
    expect(container.querySelector('[data-testid="artifact-apply"]')).toBeNull();
  });

  it('will not read a target or compute a write for an artifact with no target', async () => {
    vi.mocked(fetchArtifact).mockResolvedValueOnce({ kind: 'ok', artifact: row({ content: '这是一份独立草稿。' }) });
    useArtifactsStore.setState({
      rows: [row({ target_document_id: null, applicable: false, source_manifest: {} })],
    });
    const { container } = renderList();

    await screen.findByText('这是一份独立草稿。');
    expect(screen.queryByTestId('artifact-compare')).toBeNull();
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

    expect(container.textContent).toContain('任务超过时限');
    expect(container.textContent).toContain('lease_expired');
    expect(container.textContent).not.toContain('应用服务已重启');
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

    expect(await screen.findByText('找回的残稿 · 已丢弃')).toBeTruthy();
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
    expect(await screen.findByText('找回的残稿 · 已继续')).toBeTruthy();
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
    expect(container.textContent).toContain('暂时无法读取来源成果');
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
    renderList(onOpenCandidate);

    const button = await screen.findByTestId('artifact-paragraph-merge');
    expect(button.textContent).toContain('cand_9');
    // 绝不把成果 id 当候选 id 用。
    expect(button.textContent).not.toContain('a1');

    fireEvent.click(button);
    expect(onOpenCandidate).toHaveBeenCalledWith('cand_9');
  });
});
