import { useCallback, useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import {
  authorErrorDetail,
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
import { SettlementProposal } from './SettlementProposal';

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
  stale: '正文已修改，回顾待更新',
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
  const [version, notify] = useChapterWorkflowChanges(projectId, 'settlement', chapterId);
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

  const load = useCallback(async () => {
    const targetScope = `${projectId}:${chapterId}`;
    loadAbortRef.current?.abort();
    const controller = new AbortController();
    loadAbortRef.current = controller;
    const effectiveSignal = controller.signal;
    setLoadState('loading');
    setErrorMessage(null);
    let result: Awaited<ReturnType<typeof fetchChapterSettlement>>;
    try {
      result = await fetchChapterSettlement(projectId, chapterId, effectiveSignal);
    } catch (error) {
      if (effectiveSignal.aborted || (error as Error)?.name === 'AbortError') return;
      if (!mountedRef.current || scopeKeyRef.current !== targetScope) return;
      setLoadState('failed');
      setErrorMessage('章末回顾读取失败，请检查服务是否在线。');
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
          ? `章末回顾读取失败：${authorErrorDetail(result.detail)}`
          : '暂时无法查看本章回顾。',
    );
  }, [projectId, chapterId]);

  useEffect(() => {
    void load();
    return () => loadAbortRef.current?.abort();
  }, [load, refreshToken, version]);

  const handleRun = async () => {
    if (running) return;
    const targetScope = scopeKey;
    setRunning(true);
    setErrorMessage(null);
    setNotice(null);
    const result = await runChapterSettlement(projectId, chapterId);
    if (result.kind === 'ok') notify('settlement');
    if (!mountedRef.current || scopeKeyRef.current !== targetScope) return;
    setRunning(false);
    if (result.kind === 'ok') {
      loadAbortRef.current?.abort();
      if (effective?.status === 'author_edited') {
        // A fresh author correction outranks the latest generated observation.
        void load();
      } else {
        setLoadState('ready');
        setEffective(result.settlement);
        setLatest(result.settlement);
      }
      setEditing(false);
      setNotice(effective?.status === 'author_edited'
        ? '已生成回顾。仍有效的作者修订版优先。'
        : '已根据当前正文生成章末回顾。');
      onSettled?.();
      return;
    }
    if (result.kind === 'unauthorized') {
      setErrorMessage('登录状态已失效，无法生成章末回顾。');
      return;
    }
    if (result.settlement) {
      setLatest(result.settlement);
    }
    const label = result.code ? errorCodeLabel(result.code) : '章末回顾生成失败';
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
    if (result.kind === 'ok') notify('settlement');
    if (!mountedRef.current || scopeKeyRef.current !== targetScope) return;
    setSaving(false);
    if (result.kind === 'ok') {
      loadAbortRef.current?.abort();
      setLoadState('ready');
      setEffective(result.settlement);
      setLatest(result.settlement);
      setEditing(false);
      setNotice('已保存你修订的章末回顾。续写下一章时会优先参考这一版。');
      onSettled?.();
      return;
    }
    if (result.kind === 'unauthorized') {
      setErrorMessage('登录状态已失效，无法保存修订后的回顾。');
      return;
    }
    setErrorMessage(`保存失败：${result.message}`);
  };

  const isStale = effective?.freshness?.state === 'stale';
  const showLatestNotice = latest && latest.id !== effective?.id
    && ((!isStale && latest.status === 'pending') || latest.status === 'failed');
  const RecordBody = isStale ? 'details' : 'div';

  return (
    <section
      aria-label="章末回顾"
      data-testid="chapter-settlement-panel"
      className="@container grid min-w-0 grid-cols-1 gap-2 rounded-control border border-line bg-inset p-3 [overflow-wrap:anywhere]"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-ui font-semibold text-ink">章末回顾</h3>
          {effective ? (
            <>
              {!isStale && <span className="text-meta text-ink-2">{settlementStatusLabel(effective.status)}</span>}
              <span className={isStale ? 'text-meta text-orange' : 'text-meta text-green'}>
                {FRESHNESS_LABELS[effective.freshness?.state ?? 'fresh'] ?? '状态未知'}
              </span>
            </>
          ) : (
            <span className="text-meta text-ink-3">
              {loadState === 'loading' ? '正在读取…' : '尚无可用的章末回顾'}
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-1">
          <Button size="xs" variant="quiet" disabled={running || saving} onClick={() => { void load(); }}>
            刷新回顾
          </Button>
          <Button size="xs" variant="secondary" disabled={running || saving} onClick={() => { void handleRun(); }}>
            {running ? '正在生成…' : '生成章末回顾'}
          </Button>
          <Button size="xs" variant="quiet" disabled={running || saving} onClick={handleOpenEdit}>
            修订回顾
          </Button>
        </div>
      </div>

      {showLatestNotice ? (
        <p
          role={latest.status === 'failed' ? 'alert' : 'status'}
          data-testid="settlement-latest-notice"
          className={`rounded-control border border-line bg-surface px-2.5 py-1.5 text-meta ${latest.status === 'failed' ? 'text-orange' : 'text-ink-2'}`}
        >
          {settlementStatusLabel(latest.status)}
          {latest.error_message && `（${latest.error_message}）`}
        </p>
      ) : null}

      {errorMessage ? (
        <p role="alert" data-testid="settlement-error" className="rounded-control border border-red/40 bg-surface px-2.5 py-1.5 text-meta text-red">
          {errorMessage}
        </p>
      ) : null}
      {notice && !isStale ? <p role="status" className="text-meta text-green">{notice}</p> : null}

      {!editing && effective ? (
        <RecordBody className="space-y-2 rounded-control border border-line bg-surface p-2.5 text-ui">
          {isStale && <summary className="cursor-pointer text-meta text-ink-2">
            <span>查看旧版回顾</span> · {settlementOriginLabel(effective.origin)}
          </summary>}
          <div className="grid gap-1 @md:grid-cols-3">
            <p className="text-meta text-ink-2">
              <span className="text-ink-3">时间：</span>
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
              <span className="text-ink-3">视角人物知道的事：</span>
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
              <span className="text-ink-3">新增事实：</span>
              {effective.payload.new_facts.join('；')}
            </p>
          ) : null}
          {effective.payload.deviations?.length ? (
            <p className="text-meta text-orange">
              <span className="text-ink-3">与蓝图的不同之处：</span>
              {effective.payload.deviations.join('；')}
            </p>
          ) : null}
          {effective.payload.resolved_threads?.length ? (
            <p className="text-meta text-ink-2">
              <span className="text-ink-3">已解决线索：</span>
              {effective.payload.resolved_threads.join('；')}
            </p>
          ) : null}
        </RecordBody>
      ) : null}

      {!editing && loadState === 'ready' && effective && !isStale && (
        <SettlementProposal
          key={JSON.stringify([projectId, chapterId, effective.id])}
          projectId={projectId}
          chapterId={chapterId}
          record={effective}
          onStaged={() => notify('proposal')}
          disabled={running || saving}
        />
      )}

      {editing ? (
        <div data-testid="settlement-editor" className="grid gap-2 rounded-control border border-line bg-surface p-2.5">
          <div className="grid grid-cols-1 gap-2 @lg:grid-cols-3">
            <ProjectTextField
              label="章末时间"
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
          <div className="grid grid-cols-1 gap-2 @md:grid-cols-2">
            <ProjectTextAreaField
              label="视角人物知道的事（每行一条）"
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
              label="新增事实（每行一条）"
              rows={2}
              value={listToLines(draft.new_facts)}
              onChange={(value) => setDraft({ ...draft, new_facts: linesToList(value) })}
            />
            <ProjectTextAreaField
              label="与蓝图的不同之处（每行一条）"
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
              {saving ? '保存中…' : '保存修订后的回顾'}
            </Button>
          </div>
        </div>
      ) : null}

      <p className="text-meta text-ink-3">
        章末回顾会整理这一章发生的变化，方便续写。生成或修订回顾都不会自动改动故事设定、正文或已采用的蓝图。
      </p>
    </section>
  );
}
