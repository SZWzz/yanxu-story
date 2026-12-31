import { useEffect, useState } from 'react';
import { Button } from '../../components/ui/Button';
import { lineDiff, type DiffResult } from '../../domain/diff';
import type { AgentArtifactRow } from '../../services/agent';
import { fetchChapterRevision, type ChapterRevisionDetail } from '../../services/version';
import { writtenChapterId } from '../../state/chapterWrite';
import { DraftDiffLines } from './DraftDiffLines';

const fingerprint = /^[a-f0-9]{64}$/;
const unavailable = <p className="text-meta text-ink-2">未能核实写入前后的章节版本，无法对照原稿。</p>;

// Older revisions can retain a hash and length with an empty body. Only a
// verified empty string is evidence that a chapter was actually blank.
async function verified(revision: ChapterRevisionDetail, expected: string) {
  if (revision.content_hash !== expected || Array.from(revision.content).length !== revision.content_length) {
    return false;
  }
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(revision.content));
  return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('') === expected;
}

interface RevisionPair {
  projectId: string;
  chapterId: string;
  revisionId: string;
  beforeHash: string;
  afterHash: string;
}

function HistoricalDiff({ projectId, chapterId, revisionId, beforeHash, afterHash }: RevisionPair) {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<DiffResult | 'loading' | 'unavailable' | 'failed'>('loading');

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    async function compare(): Promise<DiffResult | 'failed' | 'unavailable'> {
      const after = await fetchChapterRevision(projectId, chapterId, revisionId, signal);
      if (after.kind !== 'ok') return after.kind === 'not-found' ? 'unavailable' : 'failed';
      const base = after.revision.base_revision_id;
      if (!base || base === revisionId || !await verified(after.revision, afterHash) || signal.aborted) {
        return 'unavailable';
      }
      const before = await fetchChapterRevision(projectId, chapterId, base, signal);
      if (before.kind !== 'ok') return before.kind === 'not-found' ? 'unavailable' : 'failed';
      if (!await verified(before.revision, beforeHash) || signal.aborted) return 'unavailable';
      return lineDiff(before.revision.content, after.revision.content);
    }
    void compare().then(value => {
      if (!signal.aborted) setResult(value);
    }).catch(() => {
      if (!signal.aborted) setResult('failed');
    });
    return () => controller.abort();
  }, [projectId, chapterId, revisionId, beforeHash, afterHash, attempt]);

  if (result === 'loading') return <p role="status">正在核对写入前后的章节版本…</p>;
  if (result === 'unavailable') return unavailable;
  if (result === 'failed') return (
    <div className="flex flex-wrap items-center gap-1 text-meta text-ink-2">
      <span role="status">暂时读不到章节版本。</span>
      <Button size="xs" variant="quiet" onClick={() => {
        setResult('loading');
        setAttempt(value => value + 1);
      }}>重新读取版本</Button>
    </div>
  );
  if (result.coarse) return <p className="text-meta text-ink-2">两版差异过大，无法逐行对照。</p>;
  const { added, removed } = result.stats;
  return (
    <div className="flex min-w-0 flex-col gap-1" data-testid="artifact-applied-diff">
      <p className="text-ui text-ink-2 tabular-nums">
        写入前后对照 · {added || removed ? `+${added} −${removed} 行` : '正文没有变化'}
      </p>
      {added || removed ? <DraftDiffLines diff={result} /> : null}
    </div>
  );
}

/** The saved chapter may include more than the draft (a splice or an append). */
export function AppliedDraftDiff({ row }: { row: AgentArtifactRow }) {
  if (row.status !== 'applied') return null;
  const chapterId = writtenChapterId(row);
  const receipt = row.applied_result;
  const revisionId = receipt?.chapter_revision_id;
  const beforeHash = row.base_fingerprint;
  const afterHash = receipt?.content_fingerprint;
  if (row.incomplete || !row.project_id || !chapterId || !revisionId || !beforeHash || !afterHash
    || !fingerprint.test(beforeHash) || !fingerprint.test(afterHash) || !globalThis.crypto?.subtle
    || (receipt.status && receipt.status !== 'applied')
    || (receipt.operation_id && row.applied_operation_id && receipt.operation_id !== row.applied_operation_id)
    || (receipt.document_id && row.target_document_id && receipt.document_id !== row.target_document_id)
  ) return unavailable;
  const pair = { projectId: row.project_id, chapterId, revisionId, beforeHash, afterHash };
  return <HistoricalDiff key={JSON.stringify(pair)} {...pair} />;
}
