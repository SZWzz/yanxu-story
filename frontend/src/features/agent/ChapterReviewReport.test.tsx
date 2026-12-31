import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import {
  confirmChapterReviewRevision,
  fetchChapterReviewRevisionState,
  fetchDraftCandidate,
  fetchStoryChapter,
  fetchLatestNarrativeReviewReport,
  runNarrativeRun,
  stageNarrativeDraftCandidate,
  type ChapterReviewRevisionState,
  type NarrativeRunExecutionResult,
  type ChapterReviewRevisionWriteResult,
  type DraftCandidateResult,
  type LatestNarrativeReviewProjection,
  type LatestNarrativeReviewResult,
} from '../../services/story';
import { useDocumentsStore } from '../../state/documents';
import { useReviewDrafts } from '../../state/reviewDrafts';
import { ChapterReviewReport } from './ChapterReviewReport';

vi.mock('../../services/story', () => ({
  confirmChapterReviewRevision: vi.fn(),
  fetchChapterReviewRevisionState: vi.fn(),
  fetchDraftCandidate: vi.fn(),
  fetchStoryChapter: vi.fn(),
  saveDraftCandidate: vi.fn(),
  applyDraftCandidate: vi.fn(),
  fetchLatestNarrativeReviewReport: vi.fn(),
  runNarrativeRun: vi.fn(),
  stageNarrativeDraftCandidate: vi.fn(),
}));

const freshProjection: LatestNarrativeReviewProjection = {
  run: { id: 'run_1', status: 'succeeded', created_at: '2026-10-01T01:00:00Z', error_code: null },
  chapter: { id: 'chapter_1', title: '第一章' },
  source_path: '章节/第一章.md',
  goal_report: {
    protocol_version: 3,
    state: 'valid',
    goal_state: 'configured',
    verification: 'pending_author_review',
    chapter_id: 'chapter_1',
    chapter_revision_id: 'revision_1',
    body_hash: 'body_1',
    goals_fingerprint: 'goals_1',
    goals: [
      { id: 'g_completed', text: '密信内容必须出现' },
      { id: 'g_unmet', text: '解释主角为何迟疑' },
      { id: 'g_unknown', text: '保留开放式结尾' },
    ],
    results: [
      {
        goal_id: 'g_completed', status: 'completed', reason: '正文出现了密信。',
        evidence: [{ quote: '密信内容', start: 3, end: 7, revision_id: 'revision_1' }],
      },
      {
        goal_id: 'g_unmet', status: 'unmet', reason: '还没有交代迟疑原因。',
        evidence: [{ quote: '她停了一下', start: 8, end: 13, revision_id: 'revision_1' }],
      },
      { goal_id: 'g_unknown', status: 'unknown', reason: '现有段落无法判断结尾走向。', evidence: [] },
    ],
    freshness: { state: 'fresh', reason: 'chapter_revision_current' },
  },
  findings: [],
  report_fingerprint: 'a'.repeat(64),
};

function renderReport(projection = freshProjection) {
  vi.mocked(fetchLatestNarrativeReviewReport).mockResolvedValue({ kind: 'ok', projection });
  return render(
    <ol>
      <ChapterReviewReport projectId="alpha" chapterId="chapter_1" refreshKey="turn_1:succeeded" />
    </ol>,
  );
}

const noRevision: ChapterReviewRevisionState = {
  report_run_id: 'run_1', revision_run: null, candidate: null,
};

const queuedRevisionResult: ChapterReviewRevisionWriteResult = {
  kind: 'ok',
  run: {
    id: 'revision_run_1', status: 'queued',
    created_at: 't1', updated_at: 't1', error_code: null,
  },
};

const queuedExecutionResult: NarrativeRunExecutionResult = {
  kind: 'ok',
  run: {
    id: 'revision_run_1', kind: 'draft', job_id: 'job_1', status: 'queued',
    created_at: 't1', updated_at: 't1', error_code: null,
  },
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((accept) => { resolve = accept; });
  return { promise, resolve };
}

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  useDocumentsStore.getState().reset();
  useReviewDrafts.getState().reset();
  vi.mocked(fetchChapterReviewRevisionState).mockResolvedValue({ kind: 'ok', state: noRevision });
  vi.mocked(confirmChapterReviewRevision).mockResolvedValue(queuedRevisionResult);
  vi.mocked(runNarrativeRun).mockResolvedValue(queuedExecutionResult);
  vi.mocked(stageNarrativeDraftCandidate).mockResolvedValue({ kind: 'failed', detail: 'not staged' });
  vi.mocked(fetchDraftCandidate).mockResolvedValue({ kind: 'failed', detail: 'not loaded' });
  vi.mocked(fetchStoryChapter).mockResolvedValue({
    kind: 'ok',
    chapter: {
      id: 'chapter_1', project_id: 'alpha', note_path: '章节/第一章.md', title: '第一章', status: 'drafting',
      pov_entity_id: null, participant_entity_ids: [], contract: {}, current_revision_id: 'revision_1',
      content_hash: 'body_1', content: '章节原稿正文。', content_available: true, created_at: 't1', updated_at: 't2',
    },
  });
});

describe('chapter review report', () => {
  it('describes review findings by message and urgency without exposing rule IDs', async () => {
    renderReport({ ...freshProjection, findings: [
      { rule_id: 'word_choice_02', severity: 'warning', message: '结尾重复出现同一个比喻' },
    ] });
    const findings = await screen.findByRole('region', { name: '审稿发现' });
    expect(findings.textContent).toContain('警告');
    expect(findings.textContent).not.toMatch(/warning|word_choice_02/);
    expect(within(findings).getByRole('checkbox', { name: '纳入修稿：结尾重复出现同一个比喻' })).toBeTruthy();
  });

  it('shows goal judgements without preselecting unmet or unknown items', async () => {
    renderReport();

    expect(await screen.findByText('本章最近审稿')).toBeTruthy();
    expect(screen.getByText('密信内容必须出现')).toBeTruthy();
    expect(screen.getByText('未完成')).toBeTruthy();
    expect(screen.getByText('无法判断')).toBeTruthy();
    expect(screen.getByTestId('review-insight-summary').textContent).toContain('目标完成 1');
    expect(screen.getByTestId('review-insight-summary').textContent).toContain('待达成 1');
    expect(screen.getByTestId('review-insight-summary').textContent).toContain('未判断 1');
    expect(screen.getByText(/待作者核对/)).toBeTruthy();

    const choices = screen.getAllByRole('checkbox');
    expect(choices).toHaveLength(3);
    expect(choices.every((choice) => !(choice as HTMLInputElement).checked)).toBe(true);
  });

  it('requires an explicit selection, then confirms the exact author choices and restores queued status', async () => {
    const queuedState: ChapterReviewRevisionState = {
      report_run_id: 'run_1',
      revision_run: {
        id: 'revision_run_1', status: 'queued', created_at: 't1', updated_at: 't1', error_code: null,
      },
      candidate: null,
    };
    vi.mocked(fetchChapterReviewRevisionState)
      .mockResolvedValueOnce({ kind: 'ok', state: noRevision })
      .mockResolvedValueOnce({ kind: 'ok', state: queuedState });
    vi.mocked(confirmChapterReviewRevision).mockResolvedValue(queuedRevisionResult);
    vi.mocked(runNarrativeRun).mockResolvedValue(queuedExecutionResult);
    renderReport();

    const confirm = await screen.findByRole('button', { name: '确认并生成修稿' });
    expect((confirm as HTMLButtonElement).disabled).toBe(true);
    const choice = await screen.findByRole('checkbox', { name: '纳入修稿：解释主角为何迟疑' });
    fireEvent.click(choice);
    await waitFor(() => expect((choice as HTMLInputElement).checked).toBe(true));
    fireEvent.change(screen.getByRole('textbox', { name: '解释主角为何迟疑的改写意见' }), {
      target: { value: '补充她迟疑的具体原因。' },
    });
    fireEvent.change(screen.getByRole('textbox', { name: '修稿时补充要求' }), {
      target: { value: '保留第一人称。' },
    });
    fireEvent.click(confirm);

    await waitFor(() => expect(confirmChapterReviewRevision).toHaveBeenCalledTimes(1));
    const [projectId, runId, payload] = vi.mocked(confirmChapterReviewRevision).mock.calls[0];
    expect(projectId).toBe('alpha');
    expect(runId).toBe('run_1');
    expect(payload).toMatchObject({
      report_fingerprint: 'a'.repeat(64),
      selections: [{ key: 'goal:g_unmet', note: '补充她迟疑的具体原因。' }],
      author_instruction: '保留第一人称。',
    });
    expect(payload.idempotency_key).toMatch(/^chapter-review:run_1:/);
    await waitFor(() => expect(runNarrativeRun).toHaveBeenCalledWith('alpha', 'revision_run_1'));
    expect(await screen.findByText('修稿任务排队中')).toBeTruthy();
  });

  it('reconciles an unknown confirmation and retries with the same idempotency key only after status lookup', async () => {
    const queuedState: ChapterReviewRevisionState = {
      report_run_id: 'run_1',
      revision_run: {
        id: 'revision_run_1', status: 'queued', created_at: 't1', updated_at: 't1', error_code: null,
      },
      candidate: null,
    };
    vi.mocked(fetchChapterReviewRevisionState)
      .mockResolvedValueOnce({ kind: 'ok', state: noRevision })
      .mockResolvedValueOnce({ kind: 'ok', state: noRevision })
      .mockResolvedValueOnce({ kind: 'ok', state: noRevision })
      .mockResolvedValueOnce({ kind: 'ok', state: queuedState });
    vi.mocked(confirmChapterReviewRevision)
      .mockResolvedValueOnce({ kind: 'unknown-outcome', detail: 'network' })
      .mockResolvedValueOnce(queuedRevisionResult);
    renderReport();
    fireEvent.click(await screen.findByRole('checkbox', { name: '纳入修稿：解释主角为何迟疑' }));
    await waitFor(() => expect((screen.getByRole('checkbox', { name: '纳入修稿：解释主角为何迟疑' }) as HTMLInputElement).checked).toBe(true));
    fireEvent.click(screen.getByRole('button', { name: '确认并生成修稿' }));

    const retry = await screen.findByRole('button', { name: '核对后重试' });
    expect(confirmChapterReviewRevision).toHaveBeenCalledTimes(1);
    fireEvent.click(retry);
    await waitFor(() => expect(confirmChapterReviewRevision).toHaveBeenCalledTimes(2));
    const firstKey = vi.mocked(confirmChapterReviewRevision).mock.calls[0][2].idempotency_key;
    const retryKey = vi.mocked(confirmChapterReviewRevision).mock.calls[1][2].idempotency_key;
    expect(retryKey).toBe(firstKey);
    expect(runNarrativeRun).toHaveBeenCalledWith('alpha', 'revision_run_1');
    expect(await screen.findByText('修稿任务排队中')).toBeTruthy();
  });

  it('starts a queued confirmed revision restored after reload', async () => {
    const queuedState: ChapterReviewRevisionState = {
      report_run_id: 'run_1',
      revision_run: {
        id: 'revision_run_1', status: 'queued', created_at: 't1', updated_at: 't1', error_code: null,
      },
      candidate: null,
    };
    window.localStorage.setItem('storyide:chapter-review-revision:alpha:chapter_1', 'run_1');
    vi.mocked(fetchChapterReviewRevisionState).mockResolvedValue({ kind: 'ok', state: queuedState });

    renderReport();

    expect(await screen.findByText('修稿任务排队中')).toBeTruthy();
    await waitFor(() => expect(runNarrativeRun).toHaveBeenCalledWith('alpha', 'revision_run_1'));
  });

  it('stages successful generated output once and leaves the candidate for author review', async () => {
    const succeededWithoutCandidate: ChapterReviewRevisionState = {
      report_run_id: 'run_1',
      revision_run: {
        id: 'revision_run_1', status: 'succeeded', created_at: 't1', updated_at: 't2', error_code: null,
      },
      candidate: null,
    };
    const stagedState: ChapterReviewRevisionState = {
      ...succeededWithoutCandidate,
      candidate: {
        id: 'candidate_1', title: '第一章', status: 'staged', created_at: 't2', updated_at: 't2',
        source_review: {
          run_id: 'run_1', report_fingerprint: 'a'.repeat(64), chapter_revision_id: 'revision_1', body_hash: 'body_1',
        },
      },
    };
    vi.mocked(fetchChapterReviewRevisionState)
      .mockResolvedValueOnce({ kind: 'ok', state: noRevision })
      .mockResolvedValueOnce({ kind: 'ok', state: succeededWithoutCandidate })
      .mockResolvedValueOnce({ kind: 'ok', state: stagedState });
    vi.mocked(confirmChapterReviewRevision).mockResolvedValue({
      ...queuedRevisionResult,
      run: { ...queuedRevisionResult.run, status: 'succeeded' },
    });
    vi.mocked(stageNarrativeDraftCandidate).mockResolvedValue({
      kind: 'ok', candidate: { id: 'candidate_1', title: '第一章', content: '修订候选正文。', status: 'staged' },
    });
    vi.mocked(fetchDraftCandidate).mockResolvedValue({
      kind: 'ok', candidate: {
        id: 'candidate_1', title: '第一章', content: '修订候选正文。', status: 'staged',
        content_hash: 'candidate_hash', original_content_hash: 'candidate_hash', has_working_copy: false,
      },
    } satisfies DraftCandidateResult);
    renderReport();
    fireEvent.click(await screen.findByRole('checkbox', { name: '纳入修稿：解释主角为何迟疑' }));
    await waitFor(() => expect((screen.getByRole('checkbox', { name: '纳入修稿：解释主角为何迟疑' }) as HTMLInputElement).checked).toBe(true));
    fireEvent.click(screen.getByRole('button', { name: '确认并生成修稿' }));

    expect(await screen.findByRole('button', { name: '打开修稿候选' })).toBeTruthy();
    expect(stageNarrativeDraftCandidate).toHaveBeenCalledTimes(1);
    expect(stageNarrativeDraftCandidate).toHaveBeenCalledWith('alpha', 'revision_run_1');
    expect(screen.queryByRole('button', { name: '应用修稿' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '打开修稿候选' }));
    const candidateReview = screen.getByRole('region', { name: '修稿候选审阅' });
    expect((await screen.findByRole('textbox', { name: '混合修订正文' }) as HTMLTextAreaElement).value)
      .toBe('章节原稿正文。');
    expect(candidateReview.textContent).toContain('修订候选正文。');
    expect((within(candidateReview).getByRole('checkbox', { name: /接受修稿/ }) as HTMLInputElement).checked).toBe(false);
    expect(screen.queryByRole('button', { name: '应用修稿' })).toBeNull();
    expect(fetchDraftCandidate).toHaveBeenCalledWith('alpha', 'candidate_1');
  });

  it('restores a previously confirmed report after a newer review replaces the latest report', async () => {
    const previousReportId = 'run_previous';
    const currentProjection: LatestNarrativeReviewProjection = {
      ...freshProjection,
      run: { ...freshProjection.run!, id: 'run_2' },
      report_fingerprint: 'b'.repeat(64),
    };
    const restoredState: ChapterReviewRevisionState = {
      report_run_id: previousReportId,
      revision_run: {
        id: 'revision_run_previous', status: 'succeeded', created_at: 't1', updated_at: 't2', error_code: null,
      },
      candidate: {
        id: 'candidate_previous', title: '第一章', status: 'staged', created_at: 't2', updated_at: 't2',
        source_review: {
          run_id: previousReportId, report_fingerprint: 'a'.repeat(64),
          chapter_revision_id: 'revision_1', body_hash: 'body_1',
        },
      },
    };
    window.localStorage.setItem('storyide:chapter-review-revision:alpha:chapter_1', previousReportId);
    vi.mocked(fetchChapterReviewRevisionState).mockResolvedValue({ kind: 'ok', state: restoredState });
    vi.mocked(fetchDraftCandidate).mockResolvedValue({
      kind: 'ok', candidate: {
        id: 'candidate_previous', content: '之前报告生成的候选。', status: 'staged',
        content_hash: 'previous_hash', original_content_hash: 'previous_hash', has_working_copy: false,
      },
    });
    renderReport(currentProjection);

    expect(await screen.findByText(/此修稿来自之前的审稿报告/)).toBeTruthy();
    expect(fetchChapterReviewRevisionState).toHaveBeenCalledWith('alpha', previousReportId);
    fireEvent.click(screen.getByRole('button', { name: '打开修稿候选' }));
    const candidateReview = screen.getByRole('region', { name: '修稿候选审阅' });
    expect((await screen.findByRole('textbox', { name: '混合修订正文' }) as HTMLTextAreaElement).value)
      .toBe('章节原稿正文。');
    expect(candidateReview.textContent).toContain('之前报告生成的候选。');
    expect((within(candidateReview).getByRole('checkbox', { name: /接受修稿/ }) as HTMLInputElement).checked).toBe(false);
  });

  it('opens the candidate owner for evidence when the report reviewed a candidate, not the manuscript', async () => {
    // B11：报告的 source_kind 是候选时，证据 offset 是对候选成立的 → 开候选，不开 Markdown。
    const candidateReport = 'run_candidate_source';
    const projection: LatestNarrativeReviewProjection = {
      ...freshProjection,
      run: { ...freshProjection.run!, id: candidateReport },
      source_kind: 'candidate_review',
      source_id: 'candidate_previous',
      source_hash: 'candidate_hash_1',
      base_revision_id: 'revision_1',
    };
    vi.mocked(fetchChapterReviewRevisionState).mockResolvedValue({
      kind: 'ok',
      state: {
        report_run_id: candidateReport,
        revision_run: {
          id: 'revision_run_candidate', status: 'succeeded', created_at: 't1', updated_at: 't2', error_code: null,
        },
        candidate: {
          id: 'candidate_previous', title: '第一章', status: 'staged', created_at: 't2', updated_at: 't2',
          source_review: {
            run_id: candidateReport, report_fingerprint: freshProjection.report_fingerprint ?? '',
            chapter_revision_id: 'revision_1', body_hash: 'body_1',
          },
        },
      },
    });
    vi.mocked(fetchDraftCandidate).mockResolvedValue({
      kind: 'ok', candidate: {
        id: 'candidate_previous', content: '候选正文。', status: 'staged',
        content_hash: 'candidate_hash_1', original_content_hash: 'candidate_hash_1', has_working_copy: false,
      },
    });
    renderReport(projection);

    fireEvent.click((await screen.findAllByRole('button', { name: '查看原文' }))[0]);

    expect(await screen.findByRole('region', { name: '修稿候选审阅' })).toBeTruthy();
    // 没有去开当前 Markdown：证据不属于它。
    expect(useDocumentsStore.getState().openRequest).toBeNull();
  });

  it('keeps item notes and extra instructions editable as an author-owned draft', async () => {
    renderReport();
    const choice = await screen.findByRole('checkbox', { name: '纳入修稿：解释主角为何迟疑' });
    fireEvent.click(choice);

    const note = await screen.findByRole('textbox', { name: '解释主角为何迟疑的改写意见' }) as HTMLTextAreaElement;
    fireEvent.change(note, { target: { value: '补充她迟疑的具体原因。' } });
    const extra = screen.getByRole('textbox', { name: '修稿时补充要求' }) as HTMLTextAreaElement;
    fireEvent.change(extra, { target: { value: '保留原来的叙述视角。' } });
    expect(note.value).toBe('补充她迟疑的具体原因。');
    expect(extra.value).toBe('保留原来的叙述视角。');

    fireEvent.click(screen.getByRole('button', { name: '清空修稿选择' }));
    expect((screen.getByRole('checkbox', { name: '纳入修稿：解释主角为何迟疑' }) as HTMLInputElement).checked).toBe(false);
    expect(extra.value).toBe('保留原来的叙述视角。');
    expect(screen.getByText(/你的选择和意见会保存在本机/)).toBeTruthy();
    expect(fetchLatestNarrativeReviewReport).toHaveBeenCalledTimes(2);
  });

  it('keeps author notes, choices and instructions across a report refresh and a remount', async () => {
    const view = renderReport();
    fireEvent.click(await screen.findByRole('checkbox', { name: '纳入修稿：解释主角为何迟疑' }));
    fireEvent.change(
      await screen.findByRole('textbox', { name: '解释主角为何迟疑的改写意见' }),
      { target: { value: '补上她迟疑的原因。' } },
    );
    fireEvent.change(screen.getByRole('textbox', { name: '修稿时补充要求' }), {
      target: { value: '保留原来的叙述视角。' },
    });

    // 服务端重读（重新挂载）不会清掉作者写下的意见。
    view.unmount();
    renderReport();
    expect(await screen.findByRole('checkbox', { name: '纳入修稿：解释主角为何迟疑' })).toBeTruthy();
    expect((screen.getByRole('checkbox', { name: '纳入修稿：解释主角为何迟疑' }) as HTMLInputElement).checked).toBe(true);
    expect((screen.getByRole('textbox', { name: '解释主角为何迟疑的改写意见' }) as HTMLTextAreaElement).value)
      .toBe('补上她迟疑的原因。');
    expect((screen.getByRole('textbox', { name: '修稿时补充要求' }) as HTMLTextAreaElement).value)
      .toBe('保留原来的叙述视角。');
  });

  it('opens a fresh evidence quote in the existing document request path', async () => {
    renderReport();
    fireEvent.click((await screen.findAllByRole('button', { name: '查看原文' }))[0]);

    await waitFor(() => expect(useDocumentsStore.getState().openRequest).toEqual({
      path: '章节/第一章.md',
      token: 1,
      selection: { start: 3, end: 7, quote: '密信内容', expectedFingerprint: 'body_1' },
    }));
  });

  it('rechecks server freshness after the chapter document is saved', async () => {
    const stale: LatestNarrativeReviewProjection = {
      ...freshProjection,
      source_path: null,
      goal_report: {
        ...freshProjection.goal_report!,
        freshness: { state: 'stale', reason: 'chapter_revision_changed' },
      },
    };
    useDocumentsStore.getState().openDocument({
      documentId: 'doc-1', path: '章节/第一章.md', content: '她拆开密信内容', fingerprint: 'file-v1',
    });
    vi.mocked(fetchLatestNarrativeReviewReport)
      .mockResolvedValueOnce({ kind: 'ok', projection: freshProjection })
      .mockResolvedValueOnce({ kind: 'ok', projection: stale });
    render(
      <ol>
        <ChapterReviewReport projectId="alpha" chapterId="chapter_1" refreshKey="turn_1:succeeded" />
      </ol>,
    );
    expect(await screen.findByRole('checkbox', { name: '纳入修稿：密信内容必须出现' })).toHaveProperty('disabled', false);

    act(() => useDocumentsStore.getState().markSaved('doc-1', 'file-v2'));

    expect(await screen.findByText(/章节版本已变化/)).toBeTruthy();
    expect(fetchLatestNarrativeReviewReport).toHaveBeenCalledTimes(2);
    expect((screen.getByRole('checkbox', { name: '纳入修稿：密信内容必须出现' }) as HTMLInputElement).disabled).toBe(true);
  });

  it('rechecks when the open chapter changes while the initial report request is in flight', async () => {
    const stale: LatestNarrativeReviewProjection = {
      ...freshProjection,
      source_path: null,
      goal_report: {
        ...freshProjection.goal_report!,
        freshness: { state: 'stale', reason: 'chapter_revision_changed' },
      },
    };
    const initialRead = deferred<LatestNarrativeReviewResult>();
    useDocumentsStore.getState().openDocument({
      documentId: 'doc-1', path: '章节/第一章.md', content: '她拆开密信内容', fingerprint: 'file-v1',
    });
    vi.mocked(fetchLatestNarrativeReviewReport)
      .mockImplementationOnce(() => initialRead.promise)
      .mockResolvedValueOnce({ kind: 'ok', projection: stale });
    render(
      <ol>
        <ChapterReviewReport projectId="alpha" chapterId="chapter_1" refreshKey="turn_1:succeeded" />
      </ol>,
    );
    await waitFor(() => expect(fetchLatestNarrativeReviewReport).toHaveBeenCalledTimes(1));
    act(() => useDocumentsStore.getState().markSaved('doc-1', 'file-v2'));
    await act(async () => {
      initialRead.resolve({ kind: 'ok', projection: freshProjection });
      await initialRead.promise;
    });

    expect(await screen.findByText(/章节版本已变化/)).toBeTruthy();
    expect(fetchLatestNarrativeReviewReport).toHaveBeenCalledTimes(2);
    expect((screen.getByRole('checkbox', { name: '纳入修稿：密信内容必须出现' }) as HTMLInputElement).disabled).toBe(true);
  });

  it('revalidates again on evidence click and does not navigate if the revision changed meanwhile', async () => {
    const stale: LatestNarrativeReviewProjection = {
      ...freshProjection,
      source_path: null,
      goal_report: {
        ...freshProjection.goal_report!,
        freshness: { state: 'stale', reason: 'chapter_revision_changed' },
      },
    };
    renderReport();
    const evidenceButton = (await screen.findAllByRole('button', { name: '查看原文' }))[0];
    vi.mocked(fetchLatestNarrativeReviewReport).mockResolvedValueOnce({ kind: 'ok', projection: stale });

    fireEvent.click(evidenceButton);

    expect(await screen.findByText(/章节版本已变化/)).toBeTruthy();
    expect(useDocumentsStore.getState().openRequest).toBeNull();
  });

  it('does not navigate when the chapter changes during the click-time freshness request', async () => {
    const stale: LatestNarrativeReviewProjection = {
      ...freshProjection,
      source_path: null,
      goal_report: {
        ...freshProjection.goal_report!,
        freshness: { state: 'stale', reason: 'chapter_revision_changed' },
      },
    };
    useDocumentsStore.getState().openDocument({
      documentId: 'doc-1', path: '章节/第一章.md', content: '她拆开密信内容', fingerprint: 'file-v1',
    });
    renderReport();
    const evidenceButton = (await screen.findAllByRole('button', { name: '查看原文' }))[0];
    const actionCheck = deferred<LatestNarrativeReviewResult>();
    vi.mocked(fetchLatestNarrativeReviewReport).mockImplementationOnce(() => actionCheck.promise);

    fireEvent.click(evidenceButton);
    await waitFor(() => expect(fetchLatestNarrativeReviewReport).toHaveBeenCalledTimes(2));
    act(() => useDocumentsStore.getState().markSaved('doc-1', 'file-v2'));
    vi.mocked(fetchLatestNarrativeReviewReport).mockResolvedValueOnce({ kind: 'ok', projection: stale });
    await act(async () => {
      actionCheck.resolve({ kind: 'ok', projection: freshProjection });
      await actionCheck.promise;
    });

    expect(await screen.findByText(/章节版本已变化/)).toBeTruthy();
    expect(useDocumentsStore.getState().openRequest).toBeNull();
  });

  it('does not let an in-flight include action undo clearing the author selection', async () => {
    renderReport();
    const completedGoal = await screen.findByRole('checkbox', { name: '纳入修稿：密信内容必须出现' });
    const unmetGoal = screen.getByRole('checkbox', { name: '纳入修稿：解释主角为何迟疑' });
    fireEvent.click(completedGoal);
    await waitFor(() => expect((completedGoal as HTMLInputElement).checked).toBe(true));

    const pendingCheck = deferred<LatestNarrativeReviewResult>();
    vi.mocked(fetchLatestNarrativeReviewReport).mockImplementationOnce(() => pendingCheck.promise);
    fireEvent.click(unmetGoal);
    await waitFor(() => expect(fetchLatestNarrativeReviewReport).toHaveBeenCalledTimes(3));
    const clearButton = screen.getByRole('button', { name: '清空修稿选择' });
    fireEvent.click(clearButton);
    await act(async () => {
      pendingCheck.resolve({ kind: 'ok', projection: freshProjection });
      await pendingCheck.promise;
    });

    await waitFor(() => {
      expect((completedGoal as HTMLInputElement).checked).toBe(false);
      expect((unmetGoal as HTMLInputElement).checked).toBe(false);
    });
  });

  it('does not accept a choice or navigate when freshness revalidation fails', async () => {
    renderReport();
    const evidenceButton = (await screen.findAllByRole('button', { name: '查看原文' }))[0];
    vi.mocked(fetchLatestNarrativeReviewReport).mockRejectedValueOnce(new Error('offline'));

    fireEvent.click(evidenceButton);

    expect((await screen.findByRole('alert')).textContent).toMatch(/无法重新核对章节版本/);
    expect(useDocumentsStore.getState().openRequest).toBeNull();
    expect((screen.getByRole('checkbox', { name: '纳入修稿：密信内容必须出现' }) as HTMLInputElement).disabled).toBe(true);
  });

  it('keeps a stale report visible but disables selection and navigation', async () => {
    const stale: LatestNarrativeReviewProjection = {
      ...freshProjection,
      source_path: null,
      goal_report: {
        ...freshProjection.goal_report!,
        freshness: { state: 'stale', reason: 'chapter_revision_changed' },
      },
    };
    renderReport(stale);

    expect(await screen.findByText(/章节版本已变化/)).toBeTruthy();
    expect(screen.queryByText(/chapter_revision_changed/)).toBeNull();
    expect(screen.getAllByRole('button', { name: '查看原文' }).every((button) => (button as HTMLButtonElement).disabled)).toBe(true);
    expect((screen.getByRole('checkbox', { name: '纳入修稿：密信内容必须出现' }) as HTMLInputElement).disabled).toBe(true);
    expect(useDocumentsStore.getState().openRequest).toBeNull();
  });
});
