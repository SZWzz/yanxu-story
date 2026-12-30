import { useCallback, useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import {
  errorCodeLabel,
  settlementOriginLabel,
  settlementStatusLabel,
} from '../../lib/authorLabels';
import {
  fetchChapterSettlement,
  runChapterSettlement,
  saveAuthorSettlement,
} from './services';
import type { ChapterSettlementPayload, ChapterSettlementRecord } from './types';

function linesToList(value: string): string[] {
  return value
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);
}

function listToLines(items?: string[]): string {
  return Array.isArray(items) ? items.join('\n') : '';
}

function emptyPayload(): ChapterSettlementPayload {
  return {
    actual_exit_state: {
      time_anchor: '',
      location: '',
      pov_knowledge: [],
      open_threads: [],
      emotional_state: '',
      hook: '',
    },
    deviations: [],
    new_facts: [],
    resolved_threads: [],
  };
}

function toEditablePayload(record?: ChapterSettlementRecord | null): ChapterSettlementPayload {
  if (!record?.payload) return emptyPayload();
  const exit = record.payload.actual_exit_state ?? {};
  return {
    actual_exit_state: {
      time_anchor: exit.time_anchor ?? '',
      location: exit.location ?? '',
      pov_knowledge: [...(exit.pov_knowledge ?? [])],
      open_threads: [...(exit.open_threads ?? [])],
      emotional_state: exit.emotional_state ?? '',
      hook: exit.hook ?? '',
    },
    deviations: [...(record.payload.deviations ?? [])],
    new_facts: [...(record.payload.new_facts ?? [])],
    resolved_threads: [...(record.payload.resolved_threads ?? [])],
  };
}

const FRESHNESS_LABELS: Record<string, string> = {
  fresh: '基于当前正文',
  stale: '已过期，正文已修改',
};

export function ChapterSettlementPanel({
  projectId,
  chapterId,
  refreshToken,
  onSettled,
}: {
  projectId: string;
  chapterId: string;
  refreshToken?: number;
  onSettled?: () => void;
}) {
  const [effective, setEffective] = useState<ChapterSettlementRecord | null>(null);
  const [latest, setLatest] = useState<ChapterSettlementRecord | null>(null);
  const [loadState, setLoadState] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [running, setRunning] = useState(false);
  const [saving, setSaving] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<ChapterSettlementPayload>(emptyPayload());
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
    setEffective(null);
    setLatest(null);
    setEditing(false);
    setRunning(false);
    setSaving(false);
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
    let result: Awaited<ReturnType<typeof fetchChapterSettlement>>;
    try {
      result = await fetchChapterSettlement(projectId, chapterId, effectiveSignal);
    } catch (error) {
      if ((error as Error)?.name === 'AbortError') return;
      if (!mountedRef.current || scopeKeyRef.current !== targetScope) return;
      setLoadState('failed');
      setErrorMessage('结算读取失败，请检查服务是否在线。');
      return;
    }
    if (!mountedRef.current || scopeKeyRef.current !== targetScope || effectiveSignal?.aborted) return;
    if (result.kind === 'ok') {
      setEffective(result.value.effective_settlement);
      setLatest(result.value.latest_settlement);
      setLoadState('ready');
      return;
    }
    setLoadState('failed');
    setErrorMessage(
      result.kind === 'refused'
        ? result.message
        : result.kind === 'failed'
          ? `结算读取失败：${result.detail}`
          : '本章结算暂不可访问。',
    );
  }, [projectId, chapterId]);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => {
      controller.abort();
    };
  }, [load, refreshToken]);

  const handleRun = async () => {
    if (running) return;
    const targetScope = scopeKey;
    setRunning(true);
    setErrorMessage(null);
    setNotice(null);
    const result = await runChapterSettlement(projectId, chapterId);
    if (!mountedRef.current || scopeKeyRef.current !== targetScope) return;
    setRunning(false);
    if (result.kind === 'ok') {
      setEffective(result.settlement);
      setLatest(result.settlement);
      setEditing(false);
      setNotice('已根据当前正文生成最新结算观察。');
      onSettled?.();
      return;
    }
    if (result.kind === 'unauthorized') {
      setErrorMessage('登录状态已失效，无法生成正文结算。');
      return;
    }
    if (result.settlement) {
      setLatest(result.settlement);
    }
    const label = result.code ? errorCodeLabel(result.code) : '结算失败';
    setErrorMessage(`${label}：${result.message}`);
  };

  const handleOpenEdit = () => {
    setDraft(toEditablePayload(effective));
    setEditing(true);
    setErrorMessage(null);
    setNotice(null);
  };

  const handleSave = async () => {
    if (saving) return;
    const targetScope = scopeKey;
    setSaving(true);
    setErrorMessage(null);
    setNotice(null);
    const result = await saveAuthorSettlement(projectId, chapterId, draft);
    if (!mountedRef.current || scopeKeyRef.current !== targetScope) return;
    setSaving(false);
    if (result.kind === 'ok') {
      setEffective(result.settlement);
      setLatest(result.settlement);
      setEditing(false);
      setNotice('已保存为作者修正结算，将优先作为下一章承接依据。');
      onSettled?.();
      return;
    }
    if (result.kind === 'unauthorized') {
      setErrorMessage('登录状态已失效，无法保存作者修正结算。');
      return;
    }
    setErrorMessage(`保存失败：${result.message}`);
  };

  const isStale = effective?.freshness?.state === 'stale';
  const showLatestNotice = latest && latest.id !== effective?.id && (latest.status === 'pending' || latest.status === 'failed');

  return (
    <section
      aria-label="章节连续性结算"
      data-testid="chapter-settlement-panel"
      className="grid gap-2 rounded-control border border-line bg-inset p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-ui font-semibold text-ink">章节连续性结算</h3>
          {effective ? (
            <>
              <span className="rounded-full border border-line-strong bg-surface px-2 py-0.5 text-meta text-ink-2">
                {settlementStatusLabel(effective.status)}
              </span>
              <span className="rounded-full border border-line bg-surface px-2 py-0.5 text-meta text-ink-3">
                {settlementOriginLabel(effective.origin)}
              </span>
              <span
                className={
                  isStale
                    ? 'rounded-full border border-orange/40 bg-surface px-2 py-0.5 text-meta text-orange'
                    : 'rounded-full border border-line bg-surface px-2 py-0.5 text-meta text-green'
                }
              >
                {FRESHNESS_LABELS[effective.freshness?.state ?? 'fresh'] ?? '状态未知'}
              </span>
            </>
          ) : (
            <span className="text-meta text-ink-3">
              {loadState === 'loading' ? '正在读取…' : '暂无有效结算'}
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-1">
          <Button size="xs" variant="quiet" disabled={running || saving} onClick={() => { void load(); }}>
            刷新结算
          </Button>
          <Button size="xs" variant="secondary" disabled={running || saving} onClick={() => { void handleRun(); }}>
            {running ? '正在生成…' : '生成正文结算'}
          </Button>
          <Button size="xs" variant="quiet" disabled={running || saving} onClick={handleOpenEdit}>
            修正结算
          </Button>
        </div>
      </div>

      {showLatestNotice ? (
        <p
          role={latest.status === 'failed' ? 'alert' : 'status'}
          data-testid="settlement-latest-notice"
          className={`rounded-control border border-line bg-surface px-2.5 py-1.5 text-meta ${latest.status === 'failed' ? 'text-orange' : 'text-ink-2'}`}
        >
          最新记录：{settlementStatusLabel(latest.status)}
          {latest.error_message ? `（${latest.error_message}）` : '（正文已更新，等待重新生成结算观察）'}
        </p>
      ) : null}

      {errorMessage ? (
        <p role="alert" data-testid="settlement-error" className="rounded-control border border-red/40 bg-surface px-2.5 py-1.5 text-meta text-red">
          {errorMessage}
        </p>
      ) : null}
      {notice ? <p role="status" className="text-meta text-green">{notice}</p> : null}

      {!editing && effective ? (
        <div className="grid gap-2 rounded-control border border-line bg-surface p-2.5 text-ui">
          <div className="grid gap-1 sm:grid-cols-3">
            <p className="text-meta text-ink-2">
              <span className="text-ink-3">时间锚：</span>
              {effective.payload.actual_exit_state?.time_anchor || '未记录'}
            </p>
            <p className="text-meta text-ink-2">
              <span className="text-ink-3">地点：</span>
              {effective.payload.actual_exit_state?.location || '未记录'}
            </p>
            <p className="text-meta text-ink-2">
              <span className="text-ink-3">情绪/关系：</span>
              {effective.payload.actual_exit_state?.emotional_state || '未记录'}
            </p>
          </div>
          {effective.payload.actual_exit_state?.hook ? (
            <p className="text-meta text-ink-2">
              <span className="text-ink-3">章末钩子：</span>
              {effective.payload.actual_exit_state.hook}
            </p>
          ) : null}
          {effective.payload.actual_exit_state?.pov_knowledge?.length ? (
            <p className="text-meta text-ink-2">
              <span className="text-ink-3">视角已知：</span>
              {effective.payload.actual_exit_state.pov_knowledge.join('；')}
            </p>
          ) : null}
          {effective.payload.actual_exit_state?.open_threads?.length ? (
            <p className="text-meta text-ink-2">
              <span className="text-ink-3">未决线索：</span>
              {effective.payload.actual_exit_state.open_threads.join('；')}
            </p>
          ) : null}
          {effective.payload.new_facts?.length ? (
            <p className="text-meta text-ink-2">
              <span className="text-ink-3">新确立事实：</span>
              {effective.payload.new_facts.join('；')}
            </p>
          ) : null}
          {effective.payload.deviations?.length ? (
            <p className="text-meta text-orange">
              <span className="text-ink-3">与规划偏差：</span>
              {effective.payload.deviations.join('；')}
            </p>
          ) : null}
          {effective.payload.resolved_threads?.length ? (
            <p className="text-meta text-ink-2">
              <span className="text-ink-3">已解决线索：</span>
              {effective.payload.resolved_threads.join('；')}
            </p>
          ) : null}
        </div>
      ) : null}

      {editing ? (
        <div data-testid="settlement-editor" className="grid gap-2 rounded-control border border-line bg-surface p-2.5">
          <div className="grid gap-2 sm:grid-cols-3">
            <ProjectTextField
              label="实际时间锚"
              value={draft.actual_exit_state.time_anchor ?? ''}
              onChange={(value) =>
                setDraft({ ...draft, actual_exit_state: { ...draft.actual_exit_state, time_anchor: value } })
              }
            />
            <ProjectTextField
              label="实际地点"
              value={draft.actual_exit_state.location ?? ''}
              onChange={(value) =>
                setDraft({ ...draft, actual_exit_state: { ...draft.actual_exit_state, location: value } })
              }
            />
            <ProjectTextField
              label="实际情绪与关系"
              value={draft.actual_exit_state.emotional_state ?? ''}
              onChange={(value) =>
                setDraft({ ...draft, actual_exit_state: { ...draft.actual_exit_state, emotional_state: value } })
              }
            />
          </div>
          <ProjectTextField
            label="实际章末钩子"
            value={draft.actual_exit_state.hook ?? ''}
            onChange={(value) =>
              setDraft({ ...draft, actual_exit_state: { ...draft.actual_exit_state, hook: value } })
            }
          />
          <div className="grid gap-2 sm:grid-cols-2">
            <ProjectTextAreaField
              label="视角已知（每行一条）"
              rows={2}
              value={listToLines(draft.actual_exit_state.pov_knowledge)}
              onChange={(value) =>
                setDraft({
                  ...draft,
                  actual_exit_state: { ...draft.actual_exit_state, pov_knowledge: linesToList(value) },
                })
              }
            />
            <ProjectTextAreaField
              label="未决线索（每行一条）"
              rows={2}
              value={listToLines(draft.actual_exit_state.open_threads)}
              onChange={(value) =>
                setDraft({
                  ...draft,
                  actual_exit_state: { ...draft.actual_exit_state, open_threads: linesToList(value) },
                })
              }
            />
            <ProjectTextAreaField
              label="新确立事实（每行一条）"
              rows={2}
              value={listToLines(draft.new_facts)}
              onChange={(value) => setDraft({ ...draft, new_facts: linesToList(value) })}
            />
            <ProjectTextAreaField
              label="与规划偏差（每行一条）"
              rows={2}
              value={listToLines(draft.deviations)}
              onChange={(value) => setDraft({ ...draft, deviations: linesToList(value) })}
            />
          </div>
          <ProjectTextAreaField
            label="已解决线索（每行一条）"
            rows={2}
            value={listToLines(draft.resolved_threads)}
            onChange={(value) => setDraft({ ...draft, resolved_threads: linesToList(value) })}
          />
          <div className="flex items-center justify-end gap-2">
            <Button size="xs" variant="quiet" disabled={saving} onClick={() => setEditing(false)}>
              取消
            </Button>
            <Button size="xs" variant="accent" disabled={saving} onClick={() => { void handleSave(); }}>
              {saving ? '保存中…' : '保存作者修正结算'}
            </Button>
          </div>
        </div>
      ) : null}

      <p className="text-meta text-ink-3">
        结算是系统观察记录，不会自动改动正典设定、正文或已采用蓝图。
      </p>
    </section>
  );
}
