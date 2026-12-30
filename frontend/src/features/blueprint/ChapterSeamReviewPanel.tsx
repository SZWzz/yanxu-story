import { useCallback, useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import {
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
  onAuditChanged,
}: {
  projectId: string;
  chapterId: string;
  onAuditChanged?: () => void;
}) {
  const [review, setReview] = useState<ChapterSeamReviewResult | null>(null);
  const [loadState, setLoadState] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [running, setRunning] = useState(false);
  const [waivingId, setWaivingId] = useState<string | null>(null);
  const [reasonDrafts, setReasonDrafts] = useState<Record<string, string>>({});
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const scopeKey = `${projectId}:${chapterId}`;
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

  const load = useCallback(async (signal?: AbortSignal) => {
    const targetScope = `${projectId}:${chapterId}`;
    loadAbortRef.current?.abort();
    const controller = signal ? null : new AbortController();
    const effectiveSignal = signal ?? controller?.signal;
    if (controller) loadAbortRef.current = controller;
    setLoadState('loading');
    setErrorMessage(null);
    let result: Awaited<ReturnType<typeof fetchLatestSeamReview>>;
    try {
      result = await fetchLatestSeamReview(projectId, chapterId, effectiveSignal);
    } catch (error) {
      if ((error as Error)?.name === 'AbortError') return;
      if (!mountedRef.current || scopeKeyRef.current !== targetScope) return;
      setLoadState('failed');
      setErrorMessage('接缝审稿读取失败，请检查服务是否在线。');
      return;
    }
    if (!mountedRef.current || scopeKeyRef.current !== targetScope || effectiveSignal?.aborted) return;
    if (result.kind === 'ok') {
      setReview(result.value.seam_review);
      setLoadState('ready');
      return;
    }
    setLoadState('failed');
    setErrorMessage(
      result.kind === 'refused'
        ? result.message
        : result.kind === 'failed'
          ? `接缝审稿读取失败：${result.detail}`
          : '章界接缝审稿记录暂不可访问。',
    );
  }, [projectId, chapterId]);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => {
      controller.abort();
    };
  }, [load]);

  const handleRun = async () => {
    if (running) return;
    const targetScope = scopeKey;
    setRunning(true);
    setErrorMessage(null);
    setNotice(null);
    const result = await runChapterSeamReview(projectId, chapterId);
    if (!mountedRef.current || scopeKeyRef.current !== targetScope) return;
    setRunning(false);
    if (result.kind === 'ok') {
      setReview(result.seamReview);
      setNotice(
        result.seamReview.findings.length === 0
          ? '接缝审稿完成，未发现需要处理的跳变。'
          : `接缝审稿完成，发现 ${result.seamReview.findings.length} 处待核对衔接点。`,
      );
      onAuditChanged?.();
      return;
    }
    if (result.kind === 'unauthorized') {
      setErrorMessage('登录状态已失效，无法执行章界接缝审稿。');
      return;
    }
    const label = result.code ? errorCodeLabel(result.code) : '接缝审稿失败';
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
      setErrorMessage('登录状态已失效，无法豁免该发现。');
      return;
    }
    setErrorMessage(`豁免失败：${result.message}`);
  };

  const suppressedCount = review?.suppressed_findings?.length ?? 0;

  return (
    <section
      aria-label="章界接缝审稿"
      data-testid="chapter-seam-review-panel"
      className="grid gap-2 rounded-control border border-line bg-inset p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-ui font-semibold text-ink">章界接缝审稿</h3>
          {review ? (
            <span className="rounded-full border border-line-strong bg-surface px-2 py-0.5 text-meta text-ink-2">
              对比：{review.prev_chapter_title || '上一章'}
            </span>
          ) : (
            <span className="text-meta text-ink-3">
              {loadState === 'loading' ? '正在读取…' : '尚未执行章界接缝审稿'}
            </span>
          )}
          {suppressedCount > 0 ? (
            <span
              data-testid="seam-suppressed-count"
              className="rounded-full border border-line bg-surface px-2 py-0.5 text-meta text-ink-3"
            >
              已忽略 {suppressedCount} 条豁免项
            </span>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-1">
          <Button size="xs" variant="quiet" disabled={running || Boolean(waivingId)} onClick={() => { void load(); }}>
            刷新
          </Button>
          <Button size="xs" variant="secondary" disabled={running || Boolean(waivingId)} onClick={() => { void handleRun(); }}>
            {running ? '正在审稿…' : '运行章界接缝审稿'}
          </Button>
        </div>
      </div>

      {errorMessage ? (
        <p role="alert" data-testid="seam-review-error" className="rounded-control border border-red/40 bg-surface px-2.5 py-1.5 text-meta text-red">
          {errorMessage}
        </p>
      ) : null}
      {notice ? <p role="status" className="text-meta text-green">{notice}</p> : null}

      {review ? (
        <div className="grid gap-2">
          {review.summary ? (
            <p data-testid="seam-review-summary" className="rounded-control border border-line bg-surface px-2.5 py-2 text-meta text-ink-2">
              {review.summary}
            </p>
          ) : null}

          {review.findings.length === 0 ? (
            <p className="rounded-control border border-line bg-surface px-2.5 py-2 text-meta text-green">
              未发现明显接缝跳变。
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
                        已豁免（有意跳跃）
                      </span>
                    ) : null}
                  </div>

                  <p className="text-ui text-ink">{finding.message}</p>

                  {finding.source?.prev_quote || finding.source?.curr_quote ? (
                    <div className="grid gap-2 sm:grid-cols-2">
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
                        豁免说明：{finding.waivers[0].reason}
                      </p>
                    ) : null
                  ) : (
                    <div className="flex flex-wrap items-end gap-2">
                      <div className="min-w-[180px] flex-1">
                        <ProjectTextField
                          label="豁免说明"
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
                        {waivingId === finding.id ? '豁免中…' : '标记为有意跳跃'}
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
        接缝审稿只记录审计发现，不会自动修改章节正文。
      </p>
    </section>
  );
}
