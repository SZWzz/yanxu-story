import { useCallback, useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { authorErrorDetail, errorCodeLabel, findingSeverityLabel } from '../../lib/authorLabels';
import {
  fetchLatestBlindReader,
  runChapterBlindReader,
  waiveSeamFinding,
} from './services';
import type {
  BlindReaderChannelItem,
  BlindReaderPersonaId,
  ChapterBlindReaderResult,
} from './types';

const PERSONA_OPTIONS: { id: BlindReaderPersonaId; label: string }[] = [
  { id: 'general_first_reader', label: '普通首读读者' },
  { id: 'fanqie_fast_paced', label: '番茄快节奏读者' },
  { id: 'qidian_world_builder', label: '起点设定考据读者' },
  { id: 'jinjiang_emotion', label: '晋江情感向读者' },
  { id: 'custom', label: '自定义画像' },
];

const CHANNEL_LIST: { id: 'transportation' | 'aesthetic' | 'social_simulation' | 'curiosity_prediction' | 'flow'; label: string }[] = [
  { id: 'transportation', label: '沉浸入戏' },
  { id: 'aesthetic', label: '审美感受' },
  { id: 'social_simulation', label: '人物社交模拟' },
  { id: 'curiosity_prediction', label: '好奇与预测' },
  { id: 'flow', label: '阅读流畅度' },
];

const SIGNAL_LABELS: Record<string, string> = {
  positive: '正向',
  friction: '摩擦',
  spoiler_risk: '泄底风险',
  drop_interest: '失去兴趣',
};

const FINDING_SIGNAL_TEXT_LABELS: ReadonlyArray<[string, string]> = [
  ['spoiler_risk', '剧透风险'],
  ['drop_interest', '弃读风险'],
  ['friction', '阅读卡顿'],
];

function formatBlindFindingMessage(message: string): string {
  let out = message;
  for (const [token, label] of FINDING_SIGNAL_TEXT_LABELS) {
    out = out.replaceAll(token, label);
  }
  return out;
}

const DEFAULT_WAIVER_REASON = '作者确认此反馈为有意设计';

function signalTone(signal: string): string {
  if (signal === 'spoiler_risk' || signal === 'drop_interest') return 'border-red/40 bg-red/10 text-red';
  if (signal === 'friction') return 'border-orange/40 bg-surface text-orange';
  return 'border-line bg-surface text-ink-2';
}

function ChannelList({ items }: { items: BlindReaderChannelItem[] }) {
  if (!items.length) {
    return <p className="text-meta text-ink-3">读者在这方面没有特别的反馈。</p>;
  }
  return (
    <ul className="grid gap-2">
      {items.map((item, index) => (
        <li
          key={`${item.quote}-${item.paragraph_index}-${index}`}
          data-testid={`blind-channel-item-${item.signal}`}
          className={`grid gap-1 rounded-control border px-2.5 py-1.5 text-meta ${signalTone(item.signal)}`}
        >
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{SIGNAL_LABELS[item.signal] ?? item.signal}</span>
            <span className="text-ink-3">第 {item.paragraph_index + 1} 段</span>
          </div>
          <p className="text-ink-2">摘录：「{item.quote}」</p>
          <p className="text-ink">{item.reaction}</p>
        </li>
      ))}
    </ul>
  );
}

export function ChapterBlindReaderPanel({
  projectId,
  chapterId,
  onAuditChanged,
}: {
  projectId: string;
  chapterId: string;
  onAuditChanged?: () => void;
}) {
  const [review, setReview] = useState<ChapterBlindReaderResult | null>(null);
  const [loadState, setLoadState] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [persona, setPersona] = useState<BlindReaderPersonaId>('general_first_reader');
  const [customNote, setCustomNote] = useState('');
  const [windowChapters, setWindowChapters] = useState(3);
  const [running, setRunning] = useState(false);
  const [waivingId, setWaivingId] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const scopeKey = `${projectId}:${chapterId}`;
  const [version, notify] = useChapterWorkflowChanges(projectId, 'blind', chapterId);
  const editingPersona = useRef(false);
  const editingWindow = useRef(false);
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
    editingPersona.current = false;
    editingWindow.current = false;
    setReview(null);
    setPersona('general_first_reader');
    setWindowChapters(3);
    setCustomNote('');
    setWaivingId(null);
    setRunning(false);
    setErrorMessage(null);
    setNotice(null);
    setLoadState('loading');
  }, [projectId, chapterId, scopeKey]);

  const load = useCallback(async () => {
    const targetScope = `${projectId}:${chapterId}`;
    loadAbortRef.current?.abort();
    const controller = new AbortController();
    loadAbortRef.current = controller;
    const effectiveSignal = controller.signal;
    setLoadState('loading');
    setErrorMessage(null);
    setNotice(null);
    let result: Awaited<ReturnType<typeof fetchLatestBlindReader>>;
    try {
      result = await fetchLatestBlindReader(projectId, chapterId, effectiveSignal);
    } catch (error) {
      if (effectiveSignal.aborted || (error as Error)?.name === 'AbortError') return;
      if (!mountedRef.current || scopeKeyRef.current !== targetScope) return;
      setLoadState('failed');
      setErrorMessage('盲读审稿读取失败，请检查服务是否在线。');
      return;
    }
    if (!mountedRef.current || scopeKeyRef.current !== targetScope || effectiveSignal?.aborted) return;
    if (result.kind === 'ok') {
      setReview(result.value.blind_reader);
      if (!editingPersona.current && result.value.blind_reader?.persona) {
        setPersona(result.value.blind_reader.persona as BlindReaderPersonaId);
        setCustomNote(result.value.blind_reader.custom_persona_note ?? '');
      }
      const size = result.value.blind_reader?.window_chapters;
      if (!editingWindow.current && size && Number.isInteger(size) && size >= 1 && size <= 5) {
        setWindowChapters(size);
      }
      setLoadState('ready');
      return;
    }
    setLoadState('failed');
    setErrorMessage(
      result.kind === 'refused'
        ? result.message
        : result.kind === 'failed'
          ? `盲读审稿读取失败：${authorErrorDetail(result.detail)}`
          : '本章盲读审稿记录暂不可访问。',
    );
  }, [projectId, chapterId]);

  useEffect(() => {
    void load();
    return () => loadAbortRef.current?.abort();
  }, [load, version]);

  const handleRun = async () => {
    if (running) return;
    if (persona === 'custom' && !customNote.trim()) {
      setErrorMessage('选择自定义画像时必须填写画像说明。');
      return;
    }
    const targetScope = scopeKey;
    setRunning(true);
    setErrorMessage(null);
    setNotice(null);
    const result = await runChapterBlindReader(projectId, chapterId, {
      persona,
      customPersonaNote: persona === 'custom' ? customNote.trim() : undefined,
      windowChapters,
    });
    if (result.kind === 'ok') notify('blind');
    if (!mountedRef.current || scopeKeyRef.current !== targetScope) return;
    setRunning(false);
    if (result.kind === 'ok') {
      loadAbortRef.current?.abort();
      setLoadState('ready');
      editingPersona.current = false;
      editingWindow.current = false;
      setReview(result.blindReader);
      setNotice(`盲读审稿完成（画像：${PERSONA_OPTIONS.find((item) => item.id === result.blindReader.persona)?.label ?? result.blindReader.persona}）。`);
      onAuditChanged?.();
      return;
    }
    if (result.kind === 'unauthorized') {
      setErrorMessage('登录状态已失效，无法执行盲读审稿。');
      return;
    }
    const label = result.code ? errorCodeLabel(result.code) : '盲读审稿失败';
    setErrorMessage(`${label}：${result.message}`);
  };

  const handleWaive = async (findingId: string) => {
    if (waivingId) return;
    const targetScope = scopeKey;
    setWaivingId(findingId);
    setErrorMessage(null);
    const result = await waiveSeamFinding(projectId, findingId, DEFAULT_WAIVER_REASON);
    if (result.kind === 'ok') notify('blind');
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
      setNotice('已忽略这条盲读提醒。');
      onAuditChanged?.();
      return;
    }
    if (result.kind === 'unauthorized') {
      setErrorMessage('登录状态已失效，无法忽略这条提醒。');
      return;
    }
    setErrorMessage(`未能忽略提醒：${result.message}`);
  };

  const isStale = review?.freshness?.state === 'stale';
  const coverage = review?.window_coverage ?? [];
  const excerpts = coverage.filter(row => row.read_chars < row.total_chars).length;

  return (
    <section
      aria-label="盲读审稿"
      data-testid="chapter-blind-reader-panel"
      className="grid gap-2 rounded-control border border-line bg-inset p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-ui font-semibold text-ink">盲读审稿</h3>
          {review ? (
            <span
              data-testid="blind-reader-persona-badge"
              className="rounded-full border border-line-strong bg-surface px-2 py-0.5 text-meta text-ink-2"
            >
              画像：{review.persona_label || PERSONA_OPTIONS.find((item) => item.id === review.persona)?.label || review.persona}
            </span>
          ) : (
            <span className="text-meta text-ink-3">
              {loadState === 'loading' ? '正在读取…' : '尚未执行盲读审稿'}
            </span>
          )}
          {isStale ? (
            <span className="rounded-full border border-orange/40 bg-surface px-2 py-0.5 text-meta text-orange">
              {review?.freshness?.reason === 'reader_window_changed' ? '盲读范围内的章节已变化，请重新盲读。'
                : review?.freshness?.reason === 'reader_window_unverified' ? '旧报告无法核对前文，请重新盲读。'
                : review?.freshness?.reason === 'source_material_changed' ? '报告依据已变化，请重新盲读。'
                : '已过期，正文已修改'}
            </span>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-1">
          <Button size="xs" variant="quiet" disabled={running || Boolean(waivingId)} onClick={() => { void load(); }}>
            刷新
          </Button>
          <Button size="xs" variant="secondary" disabled={running || Boolean(waivingId)} onClick={() => { void handleRun(); }}>
            {running ? '正在盲读…' : '运行盲读审稿'}
          </Button>
        </div>
      </div>

      <div className="flex flex-wrap items-end gap-2">
        <label className="grid gap-1 text-meta text-ink-2">
          <span>读者画像</span>
          <select
            aria-label="读者画像"
            className="min-h-9 rounded-control border border-line-strong bg-surface px-2 text-ui text-ink"
            value={persona}
            disabled={running}
            onChange={(event) => {
              editingPersona.current = true;
              setPersona(event.target.value as BlindReaderPersonaId);
            }}
          >
            {PERSONA_OPTIONS.map((option) => (
              <option key={option.id} value={option.id}>{option.label}</option>
            ))}
          </select>
        </label>
        <label className="grid gap-1 text-meta text-ink-2">
          <span>读最近几章</span>
          <select
            aria-label="读最近几章"
            className="min-h-9 rounded-control border border-line-strong bg-surface px-2 text-ui text-ink"
            value={windowChapters}
            disabled={running}
            onChange={(event) => {
              editingWindow.current = true;
              setWindowChapters(Number(event.target.value));
            }}
          >
            {[1, 2, 3, 4, 5].map((count) => (
              <option key={count} value={count}>{count}</option>
            ))}
          </select>
        </label>
      </div>

      {persona === 'custom' ? (
        <ProjectTextAreaField
          label="自定义画像说明（≤300 字）"
          rows={2}
          value={customNote}
          disabled={running}
          onChange={(value) => {
            editingPersona.current = true;
            setCustomNote(value.slice(0, 300));
          }}
        />
      ) : null}

      {errorMessage ? (
        <p role="alert" data-testid="blind-reader-error" className="rounded-control border border-red/40 bg-surface px-2.5 py-1.5 text-meta text-red">
          {errorMessage}
        </p>
      ) : null}
      {notice ? <p role="status" className="text-meta text-green">{notice}</p> : null}

      {review ? (
        <div className="grid gap-3">
          {coverage.length > 0 ? (
            <details className="text-meta text-ink-2">
              <summary className="cursor-pointer rounded-control py-1 focus-visible:ring-2 focus-visible:ring-accent">
                实际阅读 {coverage.length} 章 · {excerpts ? `${excerpts} 章仅取首尾` : '均为全文'}
              </summary>
              <ul className="mt-1 grid gap-1">
                {coverage.map(row => (
                  <li key={row.chapter_id} className="flex flex-wrap items-baseline justify-between gap-x-2">
                    <span className="min-w-0 break-words">{row.title || '未命名章节'}</span>
                    <span className="numeric">{row.read_chars === row.total_chars
                      ? `全文 · ${row.total_chars} 字符`
                      : `首尾 · ${row.read_chars} / ${row.total_chars} 字符`}</span>
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
          {review.summary ? (
            <p data-testid="blind-reader-summary" className="rounded-control border border-line bg-surface px-2.5 py-2 text-meta text-ink-2">
              {review.summary}
            </p>
          ) : null}

          {CHANNEL_LIST.map((channel) => (
            <div
              key={channel.id}
              data-testid={`blind-channel-${channel.id}`}
              className="grid gap-2 rounded-control border border-line bg-surface p-2.5"
            >
              <h4 className="text-meta font-semibold text-ink-2">{channel.label}</h4>
              <ChannelList items={review.channels[channel.id] ?? []} />
            </div>
          ))}

          {review.findings.length > 0 ? (
            <ul className="grid gap-2" data-testid="blind-reader-findings">
              {review.findings.map((finding) => (
                <li
                  key={finding.id}
                  data-testid={`blind-finding-${finding.id}`}
                  className="grid gap-2 rounded-control border border-line bg-surface p-2.5 text-meta"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className={`rounded-full border bg-inset px-2 py-0.5 ${finding.severity === 'error' ? 'border-red/40 text-red' : finding.severity === 'warning' ? 'border-orange/40 text-orange' : 'border-line text-ink-2'}`}>
                      {findingSeverityLabel(finding.severity)}
                    </span>
                    {finding.waived ? (
                      <span className="rounded-full border border-line bg-inset px-2 py-0.5 text-green">已忽略</span>
                    ) : !isStale && loadState === 'ready' ? (
                      <Button
                        size="xs"
                        variant="quiet"
                        disabled={waivingId === finding.id || running}
                        onClick={() => { void handleWaive(finding.id); }}
                      >
                        {waivingId === finding.id ? '正在忽略…' : '忽略这条提醒'}
                      </Button>
                    ) : null}
                  </div>
                  <p className="text-ui text-ink">{formatBlindFindingMessage(finding.message)}</p>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      <p className="text-meta text-ink-3">
        模拟读者只读到本章为止，看不到大纲、设定和后文。篇幅过长时会节选各章首尾。盲读只提供感受和疑问，不会修改正文。
      </p>
    </section>
  );
}
