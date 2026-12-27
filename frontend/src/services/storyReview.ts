import type {
  ChapterGoalReport,
  ChapterReviewRevisionRequest,
  ChapterReviewRevisionState,
  ChapterReviewRevisionStateResult,
  ChapterReviewRevisionWriteResult,
  DraftCandidateApplyReceipt,
  DraftCandidateApplyResult,
  DraftCandidateResult,
  DraftCandidateView,
  DraftCandidateWriteReceipt,
  DraftCandidateWriteResult,
  Failure,
  LatestNarrativeReviewProjection,
  LatestNarrativeReviewResult,
  NarrativeRunExecutionResult,
  NarrativeRunRecoveryState,
  NarrativeRunRetryResult,
  NotFound,
  Refused,
  StoryChapterRow,
  Unauthorized,
  UnknownOutcome,
} from './storyTypes';
import {
  STORY_ENDPOINT as ENDPOINT,
  isObjectRecord,
  isTransport,
  refused,
  send,
  storyQuery as query,
  unknownWriteOutcome,
} from './storyClient';

function isChapterGoalReport(value: unknown): value is ChapterGoalReport {
  if (!isObjectRecord(value)) return false;
  if (
    !['valid', 'unconfigured'].includes(String(value.state)) ||
    !['configured', 'unconfigured'].includes(String(value.goal_state)) ||
    value.verification !== 'pending_author_review' ||
    !['fresh', 'stale'].includes(String((value.freshness as Record<string, unknown> | null)?.state)) ||
    typeof (value.freshness as Record<string, unknown> | null)?.reason !== 'string' ||
    typeof value.chapter_id !== 'string' ||
    typeof value.chapter_revision_id !== 'string' ||
    typeof value.body_hash !== 'string' ||
    typeof value.goals_fingerprint !== 'string' ||
    !Array.isArray(value.goals) ||
    !Array.isArray(value.results)
  ) return false;
  const goalsValid = value.goals.every((goal) =>
    isObjectRecord(goal) && typeof goal.id === 'string' && typeof goal.text === 'string');
  const resultsValid = value.results.every((result) => {
    if (
      !isObjectRecord(result) ||
      typeof result.goal_id !== 'string' ||
      !['completed', 'unmet', 'unknown'].includes(String(result.status)) ||
      typeof result.reason !== 'string' ||
      !Array.isArray(result.evidence)
    ) return false;
    return result.evidence.every((evidence) =>
      isObjectRecord(evidence) &&
      typeof evidence.quote === 'string' &&
      Number.isInteger(evidence.start) &&
      Number.isInteger(evidence.end) &&
      Number(evidence.start) >= 0 &&
      Number(evidence.end) > Number(evidence.start) &&
      typeof evidence.revision_id === 'string');
  });
  return goalsValid && resultsValid;
}

function isLatestNarrativeReviewProjection(value: unknown): value is LatestNarrativeReviewProjection {
  if (!isObjectRecord(value) || !isObjectRecord(value.chapter)) return false;
  if (typeof value.chapter.id !== 'string' || typeof value.chapter.title !== 'string') return false;
  if (value.run !== null && (
    !isObjectRecord(value.run) ||
    typeof value.run.id !== 'string' ||
    typeof value.run.status !== 'string' ||
    typeof value.run.created_at !== 'string' ||
    !(value.run.error_code === null || typeof value.run.error_code === 'string')
  )) return false;
  if (!(value.source_path === null || typeof value.source_path === 'string')) return false;
  if (!(value.goal_report === null || isChapterGoalReport(value.goal_report))) return false;
  if (!Array.isArray(value.findings) || !value.findings.every((finding) =>
    isObjectRecord(finding) &&
    typeof finding.rule_id === 'string' &&
    typeof finding.severity === 'string' &&
    typeof finding.message === 'string' &&
    (finding.source === undefined || isObjectRecord(finding.source)))) return false;
  if (!(value.report_fingerprint === null || typeof value.report_fingerprint === 'string')) return false;
  if (value.goal_report && value.goal_report.chapter_id !== value.chapter.id) return false;
  if (value.goal_report?.freshness.state !== 'fresh' && value.source_path !== null) return false;
  return true;
}

export async function fetchLatestNarrativeReviewReport(
  projectId: string,
  chapterId: string,
): Promise<LatestNarrativeReviewResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/narrative-runs/latest-review?${query(projectId, { chapter_id: chapterId })}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  if (!isLatestNarrativeReviewProjection(result.payload)) {
    return { kind: 'failed', detail: 'latest narrative review report response is malformed' };
  }
  return { kind: 'ok', projection: result.payload };
}

function isChapterReviewRevisionState(value: unknown): value is ChapterReviewRevisionState {
  if (!isObjectRecord(value) || typeof value.report_run_id !== 'string') return false;
  if (value.revision_run !== null && (
    !isObjectRecord(value.revision_run) ||
    typeof value.revision_run.id !== 'string' ||
    typeof value.revision_run.status !== 'string' ||
    typeof value.revision_run.created_at !== 'string' ||
    typeof value.revision_run.updated_at !== 'string' ||
    !(value.revision_run.error_code === null || typeof value.revision_run.error_code === 'string')
  )) return false;
  if (value.candidate !== null && (
    !isObjectRecord(value.candidate) ||
    typeof value.candidate.id !== 'string' ||
    typeof value.candidate.title !== 'string' ||
    typeof value.candidate.status !== 'string' ||
    typeof value.candidate.created_at !== 'string' ||
    typeof value.candidate.updated_at !== 'string' ||
    !isObjectRecord(value.candidate.source_review) ||
    typeof value.candidate.source_review.run_id !== 'string' ||
    typeof value.candidate.source_review.report_fingerprint !== 'string' ||
    typeof value.candidate.source_review.chapter_revision_id !== 'string' ||
    typeof value.candidate.source_review.body_hash !== 'string'
  )) return false;
  return true;
}

export async function fetchChapterReviewRevisionState(
  projectId: string,
  reviewRunId: string,
): Promise<ChapterReviewRevisionStateResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/narrative-runs/${encodeURIComponent(reviewRunId)}/revision?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  if (!isChapterReviewRevisionState(result.payload) || result.payload.report_run_id !== reviewRunId) {
    return { kind: 'failed', detail: 'review revision state response is malformed' };
  }
  return { kind: 'ok', state: result.payload };
}

export async function confirmChapterReviewRevision(
  projectId: string,
  reviewRunId: string,
  request: ChapterReviewRevisionRequest,
): Promise<ChapterReviewRevisionWriteResult> {
  const result = await send(
    'POST',
    `${ENDPOINT}/narrative-runs/${encodeURIComponent(reviewRunId)}/revise?${query(projectId, {})}`,
    request,
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as Record<string, unknown> | null;
  if (
    !payload || typeof payload.id !== 'string' ||
    typeof payload.status !== 'string' ||
    typeof payload.created_at !== 'string' || typeof payload.updated_at !== 'string' ||
    !(payload.error_code === null || typeof payload.error_code === 'string')
  ) return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  return {
    kind: 'ok',
    run: {
      id: payload.id,
      status: payload.status,
      created_at: payload.created_at,
      updated_at: payload.updated_at,
      error_code: payload.error_code,
    },
  };
}

export async function runNarrativeRun(
  projectId: string,
  runId: string,
): Promise<NarrativeRunExecutionResult> {
  const result = await send(
    'POST',
    `${ENDPOINT}/narrative-runs/${encodeURIComponent(runId)}/run?${query(projectId, {})}`,
    {},
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as Record<string, unknown> | null;
  if (
    !payload || typeof payload.id !== 'string' || payload.kind !== 'draft' ||
    typeof payload.status !== 'string' || typeof payload.job_id !== 'string' ||
    typeof payload.created_at !== 'string' || typeof payload.updated_at !== 'string'
  ) return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  const error = payload.error;
  const errorCode = isObjectRecord(error) && typeof error.code === 'string' ? error.code : null;
  return {
    kind: 'ok',
    run: {
      id: payload.id,
      kind: 'draft',
      status: payload.status,
      job_id: payload.job_id,
      created_at: payload.created_at,
      updated_at: payload.updated_at,
      error_code: errorCode,
    },
  };
}

function narrativeRunRecoveryState(payload: unknown): NarrativeRunRecoveryState | null {
  if (!isObjectRecord(payload)) return null;
  if (
    typeof payload.id !== 'string' || typeof payload.kind !== 'string' ||
    typeof payload.status !== 'string' || typeof payload.updated_at !== 'string'
  ) return null;
  const error = isObjectRecord(payload.error) ? payload.error : null;
  const errorCode = typeof error?.code === 'string'
    ? error.code
    : typeof payload.error_code === 'string'
      ? payload.error_code
      : null;
  return {
    id: payload.id,
    kind: payload.kind,
    status: payload.status,
    updated_at: payload.updated_at,
    error_code: errorCode,
  };
}

async function readNarrativeRunRecoveryState(
  projectId: string,
  runId: string,
): Promise<{ kind: 'ok'; run: NarrativeRunRecoveryState } | NotFound | Refused | Unauthorized | Failure> {
  const result = await send(
    'GET',
    `${ENDPOINT}/narrative-runs/${encodeURIComponent(runId)}?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const run = narrativeRunRecoveryState(result.payload);
  return run ? { kind: 'ok', run } : { kind: 'failed', detail: 'malformed_narrative_run' };
}

export async function retryAndRunNarrativeRun(
  projectId: string,
  runId: string,
  idempotencyKey: string,
): Promise<NarrativeRunRetryResult> {
  const retried = await send(
    'POST',
    `${ENDPOINT}/narrative-runs/${encodeURIComponent(runId)}/retry?${query(projectId, {})}`,
    { idempotency_key: idempotencyKey },
  );
  const retryUnknown = unknownWriteOutcome(retried);
  if (retryUnknown) {
    const observed = await readNarrativeRunRecoveryState(projectId, runId);
    if (observed.kind !== 'ok') return retryUnknown;
    if (observed.run.status === 'succeeded') return observed;
    if (observed.run.status !== 'queued') {
      return { kind: 'unknown-outcome', detail: `retry_response_lost_status_${observed.run.status}` };
    }
  } else if (isTransport(retried)) {
    return retried;
  } else {
    if (retried.response.status === 404) return { kind: 'not-found' };
    const refusal = refused(retried, [400, 409, 413]);
    if (refusal) return refusal;
    if (!retried.response.ok) return { kind: 'failed', detail: `http_${retried.response.status}` };
    const queuedRun = narrativeRunRecoveryState(retried.payload);
    if (!queuedRun) {
      const observed = await readNarrativeRunRecoveryState(projectId, runId);
      if (observed.kind === 'ok' && observed.run.status === 'succeeded') return observed;
      if (observed.kind !== 'ok' || observed.run.status !== 'queued') {
        return { kind: 'unknown-outcome', detail: 'malformed_retry_response' };
      }
    } else if (queuedRun.status !== 'queued') {
      return { kind: 'ok', run: queuedRun };
    }
  }

  const executed = await send(
    'POST',
    `${ENDPOINT}/narrative-runs/${encodeURIComponent(runId)}/run?${query(projectId, {})}`,
    {},
  );
  const executeUnknown = unknownWriteOutcome(executed);
  if (executeUnknown) {
    const observed = await readNarrativeRunRecoveryState(projectId, runId);
    if (observed.kind === 'ok' && ['succeeded', 'failed', 'stale', 'canceled'].includes(observed.run.status)) {
      return observed;
    }
    return executeUnknown;
  }
  if (isTransport(executed)) return executed;
  if (executed.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(executed, [400, 409, 413]);
  if (refusal) return refusal;
  if (!executed.response.ok) return { kind: 'failed', detail: `http_${executed.response.status}` };
  const run = narrativeRunRecoveryState(executed.payload);
  if (run) return { kind: 'ok', run };
  const observed = await readNarrativeRunRecoveryState(projectId, runId);
  if (observed.kind === 'ok' && ['succeeded', 'failed', 'stale', 'canceled'].includes(observed.run.status)) {
    return observed;
  }
  return { kind: 'unknown-outcome', detail: 'malformed_run_response' };
}

export async function stageNarrativeDraftCandidate(
  projectId: string,
  runId: string,
): Promise<DraftCandidateResult> {
  const result = await send(
    'POST',
    `${ENDPOINT}/narrative-runs/${encodeURIComponent(runId)}/stage-draft?${query(projectId, {})}`,
    {},
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as DraftCandidateView | null;
  if (!payload || typeof payload.id !== 'string') return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  return { kind: 'ok', candidate: payload };
}

export async function fetchDraftCandidate(
  projectId: string,
  candidateId: string,
): Promise<DraftCandidateResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/draft-candidates/${encodeURIComponent(candidateId)}?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as DraftCandidateView | null;
  if (!payload || typeof payload.id !== 'string' || typeof payload.content !== 'string') {
    return { kind: 'failed', detail: 'draft candidate response is malformed' };
  }
  return { kind: 'ok', candidate: payload };
}

export type ChapterCreateResult =
  | { kind: 'ok'; chapter: StoryChapterRow }
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

export async function createStoryChapter(
  projectId: string,
  args: { title: string; note_path: string; operation_id: string; status?: string; content?: string },
): Promise<ChapterCreateResult> {
  const result = await send('POST', `${ENDPOINT}/chapters?${query(projectId, {})}`, {
    status: 'planned',
    ...args,
    content: args.content ?? '',
  });
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const chapter = result.payload as StoryChapterRow | null;
  if (!chapter || typeof chapter.id !== 'string' || typeof chapter.note_path !== 'string') {
    return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  }
  return { kind: 'ok', chapter };
}

export async function saveDraftCandidate(
  projectId: string,
  candidateId: string,
  args: { content: string; expected_content_hash: string; expected_revision_id: string },
): Promise<DraftCandidateWriteResult> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/draft-candidates/${encodeURIComponent(candidateId)}?${query(projectId, {})}`,
    args,
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const receipt = result.payload as DraftCandidateWriteReceipt | null;
  if (
    !receipt
    || typeof receipt.id !== 'string'
    || typeof receipt.content_hash !== 'string'
    || typeof receipt.base_revision_id !== 'string'
    || typeof receipt.updated_at !== 'string'
    || typeof receipt.has_working_copy !== 'boolean'
  ) return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  return { kind: 'ok', receipt };
}

export async function applyDraftCandidate(
  projectId: string,
  candidateId: string,
  args: { expected_revision_id: string; expected_candidate_hash: string },
): Promise<DraftCandidateApplyResult> {
  const result = await send(
    'POST',
    `${ENDPOINT}/draft-candidates/${encodeURIComponent(candidateId)}/apply?${query(projectId, {})}`,
    args,
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const receipt = result.payload as DraftCandidateApplyReceipt | null;
  if (
    !receipt
    || typeof receipt.draft?.id !== 'string'
    || typeof receipt.draft.status !== 'string'
    || typeof receipt.chapter?.id !== 'string'
    || typeof receipt.chapter.current_revision_id !== 'string'
  ) return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  return { kind: 'ok', receipt };
}

export async function rejectDraftCandidate(
  projectId: string,
  candidateId: string,
): Promise<DraftCandidateResult> {
  const result = await send(
    'POST',
    `${ENDPOINT}/draft-candidates/${encodeURIComponent(candidateId)}/reject?${query(projectId, {})}`,
    {},
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const candidate = result.payload as DraftCandidateView | null;
  if (!candidate || typeof candidate.id !== 'string' || typeof candidate.status !== 'string') {
    return { kind: 'failed', detail: 'malformed_candidate' };
  }
  return { kind: 'ok', candidate };
}
