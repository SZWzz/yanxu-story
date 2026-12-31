import { useCallback, useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import {
  authorErrorDetail,
  errorCodeLabel,
  findingSeverityLabel,
  seamRuleLabel,
} from '../../lib/authorLabels';
import {
  fetchLatestSeamReview,
  runChapterSeamReview,
  waiveSeamFinding,
} from './services';
import type { ChapterSeamReviewResult } from './types';

const DEFAULT_WAIVER_REASON = '有意跳跃/悬念留白';

function severityToneClass(severity: string): string {
  if (severity === 'error') return 'border-red/40 text-red';
  if (severity === 'warning') return 'border-orange/40 text-orange';
  return 'border-line text-ink-2';
}

export function ChapterSeamReviewPanel({
  projectId,
  chapterId,
  prevChapterId,
  onAuditChanged,
}: {
  projectId: string;
  chapterId: string;
  prevChapterId?: string;
  onAuditChanged?: () => void;
}) {
  const [review, setReview] = useState<ChapterSeamReviewResult | null>(null);
  const [loadState, setLoadState] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [running, setRunning] = useState(false);
  const [waivingId, setWaivingId] = useState<string | null>(null);
  const [reasonDrafts, setReasonDrafts] = useState<Record<string, string>>({});
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const scopeKey = JSON.stringify([projectId, chapterId, prevChapterId]);
  const [version, notify] = useChapterWorkflowChanges(projectId, 'seam', chapterId);
  const matches = useCallback((item: ChapterSeamReviewResult) =>
    item.chapter_id === chapterId && (!prevChapterId || item.prev_chapter_id === prevChapterId),
  [chapterId, prevChapterId]);
  const scopeKeyRef = useRef(scopeKey);
  const mountedRef = useRef(true);
  const loadAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      loadAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    scopeKeyRef.current = scopeKey;
    setReview(null);
    setReasonDrafts({});
    setWaivingId(null);
    setRunning(false);
    setNotice(null);
    setErrorMessage(null);
    setLoadState('loading');
  }, [projectId, chapterId, scopeKey]);

  const load = useCallback(async () => {
    const targetScope = scopeKey;
    loadAbortRef.current?.abort();
    const controller = new AbortController();
    loadAbortRef.current = controller;
    const effectiveSignal = controller.signal;
    setLoadState('loading');
    setNotice(null);
    setErrorMessage(null);
    let result: Awaited<ReturnType<typeof fetchLatestSeamReview>>;
    try {
      result = await fetchLatestSeamReview(projectId, chapterId, effectiveSignal, prevChapterId);
    } catch (error) {
      if (effectiveSignal.aborted || (error as Error)?.name === 'AbortError') return;
      if (!mountedRef.current || scopeKeyRef.current !== targetScope) return;
      setLoadState('failed');
      setErrorMessage('衔接检查读取失败，请检查服务是否在线。');
      return;
    }
    if (!mountedRef.current || scopeKeyRef.current !== targetScope || effectiveSignal?.aborted) return;
    if (result.kind === 'ok') {
      const latest = result.value.seam_review;
      setReview(latest && matches(latest) ? latest : null);
      setLoadState('ready');
      return;
    }
    setLoadState('failed');
    setErrorMessage(
      result.kind === 'refused'
        ? result.message
        : result.kind === 'failed'
          ? `衔接检查读取失败：${authorErrorDetail(result.detail)}`
          : '衔接检查记录暂不可访问。',
    );
  }, [projectId, chapterId, scopeKey, matches, prevChapterId]);

  useEffect(() => {
    void load();
    return () => loadAbortRef.current?.abort();
  }, [load, version]);

  const handleRun = async () => {
    if (running) return;
    const targetScope = scopeKey;
    setRunning(true);
    setErrorMessage(null);
    setNotice(null);
    const result = prevChapterId
      ? await runChapterSeamReview(projectId, chapterId, { prevChapterId })
      : await runChapterSeamReview(projectId, chapterId);
    if (result.kind === 'ok' && matches(result.seamReview)) notify('seam');
    if (!mountedRef.current || scopeKeyRef.current !== targetScope) return;
    setRunning(false);
    if (result.kind === 'ok') {
      if (!matches(result.seamReview)) {
        setErrorMessage('检查结果与所选章节不符，请重新检查。');
        return;
      }
      loadAbortRef.current?.abort();
      setLoadState('ready');
      setReview(result.seamReview);
      setNotice(
        result.seamReview.findings.length === 0
          ? '衔接检查完成，没有发现衔接问题。'
          : `衔接检查完成，发现 ${result.seamReview.findings.length} 处待核对衔接点。`,
      );
      onAuditChanged?.();
      return;
    }
    if (result.kind === 'unauthorized') {
      setErrorMessage('登录状态已失效，无法执行衔接检查。');
      return;
    }
    const label = result.code ? errorCodeLabel(result.code) : '衔接检查失败';
    setErrorMessage(`${label}：${result.message}`);
  };

  const handleWaive = async (findingId: string) => {
    if (waivingId) return;
    const targetScope = scopeKey;
    const reason = (reasonDrafts[findingId] ?? DEFAULT_WAIVER_REASON).trim() || DEFAULT_WAIVER_REASON;
    setWaivingId(findingId);
    setErrorMessage(null);
    setNotice(null);
    const result = await waiveSeamFinding(projectId, findingId, reason);
    if (result.kind === 'ok') notify('seam');
    if (!mountedRef.current || scopeKeyRef.current !== targetScope) return;
    setWaivingId(null);
    if (result.kind === 'ok') {
      setReview((current) => {
        if (!current) return current;
        return {
          ...current,
          findings: current.findings.map((item) =>
            item.id === findingId
              ? {
                  ...item,
                  waived: true,
                  waivers: [
                    {
                      id: result.waiver.id,
                      reason: result.waiver.reason,
                      scope: result.waiver.scope,
                      created_at: new Date().toISOString(),
                    },
                    ...item.waivers,
                  ],
                }
              : item,
          ),
        };
      });
      setNotice('已将该发现标记为有意跳跃，当前章节修订下不再重复提醒。');
      onAuditChanged?.();
      return;
    }
    if (result.kind === 'unauthorized') {
      setErrorMessage('登录状态已失效，无法忽略这条提醒。');
      return;
    }
    setErrorMessage(`未能忽略提醒：${result.message}`);
  };

  const stale = review?.freshness && review.freshness.state !== 'fresh';
  const suppressedCount = review?.suppressed_findings?.length ?? 0;

  return (
    <section
      aria-label="衔接检查"
      data-testid="chapter-seam-review-panel"
      className="@container grid min-w-0 grid-cols-1 gap-2 rounded-control border border-line bg-inset p-3 [overflow-wrap:anywhere]"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-ui font-semibold text-ink">衔接检查</h3>
          {review ? (
            <span className="rounded-full border border-line-strong bg-surface px-2 py-0.5 text-meta text-ink-2">
              对比：{review.prev_chapter_title || '上一章'}
            </span>
          ) : (
            <span className="text-meta text-ink-3">
              {loadState === 'loading' ? '正在读取…' : loadState === 'failed' ? '读取失败' : '暂无检查报告'}
            </span>
          )}
          {suppressedCount > 0 ? (
            <span
              data-testid="seam-suppressed-count"
              className="rounded-full border border-line bg-surface px-2 py-0.5 text-meta text-ink-3"
            >
              已忽略 {suppressedCount} 条提醒
            </span>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-1">
          <Button size="xs" variant="quiet" disabled={running || Boolean(waivingId)} onClick={() => { void load(); }}>
            刷新
          </Button>
          <Button size="xs" variant="secondary" disabled={running || Boolean(waivingId)} onClick={() => { void handleRun(); }}>
            {running ? '正在审稿…' : '检查章节衔接'}
          </Button>
        </div>
      </div>

      {errorMessage ? (
        <p role="alert" data-testid="seam-review-error" className="rounded-control border border-red/40 bg-surface px-2.5 py-1.5 text-meta text-red">
          {errorMessage}
        </p>
      ) : null}
      {notice && !stale && loadState === 'ready' ? <p role="status" className="text-meta text-green">{notice}</p> : null}

      {review && stale ? (
        <p role="status" className="text-meta text-orange">
          {review.freshness?.reason === 'chapter_revision_changed' || review.freshness?.reason === 'seam_source_changed'
            ? '正文已变更，需重新检查。'
            : review.freshness?.reason === 'seam_source_unverified'
              ? '无法核验这次检查的依据，需重新检查。' : '检查依据已变更，需重新检查。'}
        </p>
      ) : review && loadState === 'ready' ? (
        <div className="grid gap-2">
          {review.summary ? (
            <p data-testid="seam-review-summary" className="rounded-control border border-line bg-surface px-2.5 py-2 text-meta text-ink-2">
              {review.summary}
            </p>
          ) : null}

          {review.findings.length === 0 ? (
            <p className="rounded-control border border-line bg-surface px-2.5 py-2 text-meta text-green">
              没有发现明显的衔接问题。
            </p>
          ) : (
            <ul className="grid gap-2">
              {review.findings.map((finding) => (
                <li
                  key={finding.id}
                  data-testid={`seam-finding-${finding.id}`}
                  className="grid gap-2 rounded-control border border-line bg-surface p-2.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded-full border border-line-strong bg-inset px-2 py-0.5 text-meta text-ink">
                        {seamRuleLabel(finding.rule_id)}
                      </span>
                      <span className={`rounded-full border bg-inset px-2 py-0.5 text-meta ${severityToneClass(finding.severity)}`}>
                        {findingSeverityLabel(finding.severity)}
                      </span>
                    </div>
                    {finding.waived ? (
                      <span className="rounded-full border border-line bg-inset px-2 py-0.5 text-meta text-green">
                        已忽略（有意跳跃）
                      </span>
                    ) : null}
                  </div>

                  <p className="text-ui text-ink">{finding.message}</p>

                  {finding.source?.prev_quote || finding.source?.curr_quote ? (
                    <div className="grid gap-2 @md:grid-cols-2">
                      {finding.source.prev_quote ? (
                        <div className="rounded-control border border-line bg-inset px-2.5 py-1.5">
                          <p className="text-meta text-ink-3">上一章结尾证据</p>
                          <p className="text-meta text-ink-2">{finding.source.prev_quote}</p>
                        </div>
                      ) : null}
                      {finding.source.curr_quote ? (
                        <div className="rounded-control border border-line bg-inset px-2.5 py-1.5">
                          <p className="text-meta text-ink-3">本章开头证据</p>
                          <p className="text-meta text-ink-2">{finding.source.curr_quote}</p>
                        </div>
                      ) : null}
                    </div>
                  ) : null}

                  {finding.source?.suggestion ? (
                    <p className="text-meta text-ink-2">
                      <span className="text-ink-3">建议：</span>
                      {finding.source.suggestion}
                    </p>
                  ) : null}

                  {finding.waived ? (
                    finding.waivers[0]?.reason ? (
                      <p className="text-meta text-ink-3">
                        忽略原因：{finding.waivers[0].reason}
                      </p>
                    ) : null
                  ) : (
                    <div className="flex flex-wrap items-end gap-2">
                      <div className="min-w-0 grow basis-44">
                        <ProjectTextField
                          label="忽略原因"
                          value={reasonDrafts[finding.id] ?? DEFAULT_WAIVER_REASON}
                          onChange={(value) =>
                            setReasonDrafts((prev) => ({ ...prev, [finding.id]: value }))
                          }
                        />
                      </div>
                      <Button
                        size="xs"
                        variant="quiet"
                        disabled={waivingId === finding.id || running}
                        onClick={() => { void handleWaive(finding.id); }}
                      >
                        {waivingId === finding.id ? '正在忽略…' : '标记为有意跳跃'}
                      </Button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : null}

      <p className="text-meta text-ink-3">
        点「检查章节衔接」会请助手另做一次检查，生成可逐条处理的报告。正文保持不变。
      </p>
    </section>
  );
}
