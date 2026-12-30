import { useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { errorCodeLabel } from '../../lib/authorLabels';
import { newOperationId } from '../../lib/operationId';
import { cn } from '../../lib/utils';
import {
  adoptBranchSandbox,
  fetchChapterContextManifest,
  fetchLatestBranchSandbox,
  generateBranchSandbox,
} from './services';
import type { BranchContextManifest, BranchSandboxMode, BranchSandboxResponse } from './types';

function formatFallbackReason(reason: string): string {
  if (!reason) return '';
  if (reason === 'provider_unavailable') return '未配置可用模型，已回退至本地结构模板';
  if (reason === 'author_selected_template') return '作者主动选择本地结构模板';
  const colonIdx = reason.indexOf(':');
  if (colonIdx > 0) {
    const prefix = reason.slice(0, colonIdx).trim();
    const rest = reason.slice(colonIdx + 1).trim();
    const label = errorCodeLabel(prefix);
    if (label !== prefix) {
      return `${label}${rest ? `（${rest}）` : ''}，已回退至本地结构模板`;
    }
  }
  const mapped = errorCodeLabel(reason);
  if (mapped !== reason) {
    return `${mapped}，已回退至本地结构模板`;
  }
  return `模型调用未完成（${reason}），已回退至本地结构模板`;
}

export function BranchSandboxPanel({
  projectId,
  chapterId,
  defaultOpen = false,
  onAdoptedDraft,
  onPrefillAgent,
}: {
  projectId: string;
  chapterId: string;
  defaultOpen?: boolean;
  onAdoptedDraft?: () => void;
  onPrefillAgent?: (prompt: string) => void;
}) {
  const [manifest, setManifest] = useState<BranchContextManifest | null>(null);
  const [sandbox, setSandbox] = useState<BranchSandboxResponse | null>(null);
  const [promptHint, setPromptHint] = useState('');
  const [mode, setMode] = useState<BranchSandboxMode>('auto');
  const [beatsMode, setBeatsMode] = useState<'append' | 'replace'>('append');
  const [generating, setGenerating] = useState(false);
  const [adoptingId, setAdoptingId] = useState<string | null>(null);
  const [confirmStaleBranchId, setConfirmStaleBranchId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [available, setAvailable] = useState(false);
  const scopeKey = `${projectId}:${chapterId}`;
  const scopeKeyRef = useRef(scopeKey);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    scopeKeyRef.current = scopeKey;
    setManifest(null);
    setSandbox(null);
    setNotice(null);
    setGenerating(false);
    setAdoptingId(null);
    setConfirmStaleBranchId(null);
    let loader: typeof fetchChapterContextManifest | undefined;
    try {
      loader = fetchChapterContextManifest;
    } catch {
      loader = undefined;
    }
    if (typeof loader !== 'function') {
      setAvailable(false);
      return;
    }
    setAvailable(true);
    const controller = new AbortController();
    void loader(projectId, chapterId, '', controller.signal)
      .then((res) => {
        if (!controller.signal.aborted && res.kind === 'ok') setManifest(res.value);
      })
      .catch(() => {});
    if (typeof fetchLatestBranchSandbox === 'function') {
      void fetchLatestBranchSandbox(projectId, chapterId, controller.signal)
        .then((res) => {
          if (!controller.signal.aborted && res.kind === 'ok' && res.value.sandbox) {
            setSandbox(res.value.sandbox);
            if (
              res.value.sandbox.context_manifest
              && res.value.sandbox.freshness?.state !== 'stale'
            ) {
              setManifest((prev) => prev ?? res.value.sandbox!.context_manifest);
            }
          }
        })
        .catch(() => {});
    }
    return () => controller.abort();
  }, [projectId, chapterId, scopeKey]);

  const runSandbox = async () => {
    let fn: typeof generateBranchSandbox | undefined;
    try {
      fn = generateBranchSandbox;
    } catch {
      fn = undefined;
    }
    if (typeof fn !== 'function' || generating) return;
    const targetScope = scopeKey;
    setGenerating(true);
    setNotice(null);
    setConfirmStaleBranchId(null);
    const res = await fn(projectId, chapterId, {
      promptHint: promptHint.trim(),
      mode,
    });
    if (!mountedRef.current || scopeKeyRef.current !== targetScope) return;
    setGenerating(false);
    if (res.kind === 'ok') {
      setSandbox(res.value);
      setManifest(res.value.context_manifest);
    } else {
      setNotice(
        res.kind === 'refused'
          ? `平行推演失败：${res.message}`
          : res.kind === 'unauthorized'
            ? '需要登录后才能进行平行推演。'
            : '平行推演暂不可用。',
      );
    }
  };

  const adoptBranch = async (branchId: string) => {
    let fn: typeof adoptBranchSandbox | undefined;
    try {
      fn = adoptBranchSandbox;
    } catch {
      fn = undefined;
    }
    if (!sandbox || typeof fn !== 'function' || adoptingId) return;
    const targetScope = scopeKey;
    setAdoptingId(branchId);
    setConfirmStaleBranchId(null);
    setNotice(null);
    const res = await fn(projectId, chapterId, sandbox.sandbox_id, {
      branchId,
      operationId: newOperationId(),
      beatsMode,
    });
    if (!mountedRef.current || scopeKeyRef.current !== targetScope) return;
    setAdoptingId(null);
    if (res.kind === 'ok') {
      setSandbox((prev) => (prev ? {
        ...prev,
        adopted_branch_id: branchId,
        ...(res.value.freshness ? { freshness: res.value.freshness } : {}),
      } : prev));
      setNotice(`已选定分支生成待审蓝图提案（${res.value.draft.draft_id}）；可前往「版本管理 → 提案收件箱」审阅并采用，正典未直接改写。`);
      onAdoptedDraft?.();
    } else {
      setNotice(res.kind === 'refused' ? `生成蓝图草案失败：${res.message}` : '生成蓝图草案未完成，请核对后重试。');
    }
  };

  if (!manifest && !available) return null;

  const isStale = sandbox?.freshness?.state === 'stale';
  const activeManifest = isStale
    ? (manifest ?? sandbox?.context_manifest ?? null)
    : (sandbox?.context_manifest ?? manifest);
  const unsettledCount = (activeManifest?.overdue_thread_count ?? 0) + (activeManifest?.approaching_thread_count ?? 0);

  return (
    <details
      open={defaultOpen || undefined}
      className="rounded-card border border-line bg-inset p-3"
      data-testid="branch-sandbox-panel"
    >
      <summary className="flex cursor-pointer flex-wrap items-center gap-2 text-ui font-semibold text-ink">
        <span>剧情分支沙盒（What-If 推演）</span>
        <span className="rounded-full border border-line bg-surface px-2 py-0.5 text-meta font-normal text-accent">
          基于本章蓝图生成提案
        </span>
        {activeManifest ? (
          <span className="ml-auto text-meta font-normal text-ink-3">
            未兑现伏笔 {unsettledCount} · 资源快照 {activeManifest.resource_snapshot_count} · 认知差 {activeManifest.cognition_gap_count} ·{' '}
            {activeManifest.style_scene_label} {activeManifest.style_estimated_tokens} tok
          </span>
        ) : null}
      </summary>

      <div className="mt-3 grid gap-3">
        {activeManifest ? (
          <div className="flex flex-wrap items-center gap-2 rounded-control border border-line bg-surface p-2 text-meta" data-testid="context-manifest-bar">
            <strong className="mr-1 text-ink-2">本轮写前装配证据（Context Manifest）：</strong>
            <span className="rounded-full border border-line bg-inset px-2 py-0.5 text-orange">
              未兑现伏笔 {unsettledCount} 条
            </span>
            <span className="rounded-full border border-line bg-inset px-2 py-0.5 text-green">
              角色资源快照 {activeManifest.resource_snapshot_count} 项
            </span>
            <span className="rounded-full border border-line bg-inset px-2 py-0.5 text-accent">
              在场认知差 {activeManifest.cognition_gap_count} 条
            </span>
            <span className="rounded-full border border-line bg-inset px-2 py-0.5 text-ink-2">
              {activeManifest.style_scene_label}子集 {activeManifest.style_estimated_tokens} tok
            </span>
          </div>
        ) : null}

        <div className="flex flex-wrap items-end gap-2">
          <ProjectTextField
            label="本轮推演冲突焦点（选填）"
            ariaLabel="本轮推演冲突焦点"
            className="min-w-0 flex-1"
            value={promptHint}
            disabled={generating}
            placeholder="例如：茶棚试探后是否亮出印信"
            onChange={setPromptHint}
          />
          <label className="grid gap-1 text-meta text-ink-2">
            <span>推演来源</span>
            <select
              aria-label="推演来源"
              className="min-h-9 rounded-control border border-line-strong bg-surface px-2 text-ui text-ink"
              value={mode}
              disabled={generating}
              onChange={(event) => setMode(event.target.value as BranchSandboxMode)}
            >
              <option value="auto">自动（优先模型）</option>
              <option value="model">仅模型推演</option>
              <option value="template">本地结构模板</option>
            </select>
          </label>
          <label className="grid gap-1 text-meta text-ink-2">
            <span>节拍合并方式</span>
            <select
              aria-label="节拍合并方式"
              className="min-h-9 rounded-control border border-line-strong bg-surface px-2 text-ui text-ink"
              value={beatsMode}
              disabled={generating || adoptingId !== null}
              onChange={(event) => setBeatsMode(event.target.value === 'replace' ? 'replace' : 'append')}
            >
              <option value="append">追加到已有节拍</option>
              <option value="replace">替换已有节拍</option>
            </select>
          </label>
          <Button
            size="sm"
            variant="secondary"
            disabled={generating}
            onClick={() => { void runSandbox(); }}
          >
            {generating ? '推演中…' : '生成平行分支对比'}
          </Button>
        </div>

        {notice ? <p role="status" className="text-meta text-ink-2">{notice}</p> : null}

        {sandbox && sandbox.freshness?.state === 'stale' ? (
          <div
            role="alert"
            data-testid="branch-sandbox-stale-badge"
            className="flex flex-wrap items-center gap-2 rounded-control border border-orange/40 bg-surface px-2.5 py-1.5 text-meta text-orange"
          >
            <span className="font-medium">正典已更新，此推演已过期</span>
            <span data-testid="branch-sandbox-stale-hint" className="text-meta text-ink-2">
              请重新推演后再采用分支。
            </span>
          </div>
        ) : null}

        {sandbox ? (
          <div className="flex flex-wrap items-center gap-2 text-meta" data-testid="branch-sandbox-source-badge">
            <span
              className={cn(
                'rounded-full border border-line px-2 py-0.5 font-medium',
                sandbox.generation_source === 'model' ? 'bg-accent-tint text-accent' : 'bg-surface text-ink-2',
              )}
            >
              {sandbox.generation_source === 'model'
                ? `模型推演${sandbox.model ? ` · ${sandbox.model}` : ''}`
                : '离线结构模板'}
            </span>
            {sandbox.generation_source !== 'model' && sandbox.fallback_reason ? (
              <span className="text-ink-3" data-testid="branch-sandbox-fallback-reason">
                {formatFallbackReason(sandbox.fallback_reason)}
              </span>
            ) : null}
          </div>
        ) : null}

        {sandbox && sandbox.branches.length > 0 ? (
          <div className="grid gap-2 md:grid-cols-2" data-testid="branch-sandbox-options">
            {sandbox.branches.map((branch) => {
              const recommended = branch.status_tag === 'recommended';
              const adopted = sandbox.adopted_branch_id === branch.id;
              return (
                <article
                  key={branch.id}
                  className={cn(
                    'flex flex-col gap-2 rounded-control border bg-surface p-3 text-meta',
                    recommended ? 'border-accent' : 'border-line',
                  )}
                >
                  <div className="flex items-start justify-between gap-2">
                    <h5 className="text-ui font-semibold text-ink">{branch.title}</h5>
                    <span
                      className={cn(
                        'shrink-0 rounded-full px-2 py-0.5 font-medium',
                        recommended ? 'bg-accent-tint text-accent' : 'bg-inset text-orange',
                      )}
                    >
                      {recommended ? '推荐' : '高冲突'}
                    </span>
                  </div>
                  <p className="text-ink-2">{branch.summary}</p>
                  <div>
                    <p className="font-medium text-ink">后续连锁影响：</p>
                    <ul className="mt-1 list-disc space-y-1 pl-4 text-ink-2">
                      {branch.downstream_impact.map((line, i) => <li key={i}>{line}</li>)}
                    </ul>
                  </div>
                  <div>
                    <p className="font-medium text-ink">一致性校验：</p>
                    <ul className="mt-1 list-disc space-y-1 pl-4 text-ink-2">
                      {branch.consistency_risks.map((line, i) => <li key={i}>{line}</li>)}
                    </ul>
                  </div>
                  <div className="mt-auto flex flex-wrap gap-2">
                    {isStale && confirmStaleBranchId === branch.id ? (
                      <div className="flex w-full flex-wrap items-center gap-2 rounded-control border border-orange/40 bg-inset px-2 py-1.5" data-testid="stale-adopt-confirm">
                        <span className="text-meta text-orange">此推演基于旧版正典，仍要采用吗？</span>
                        <Button
                          size="xs"
                          variant="danger"
                          disabled={adoptingId !== null}
                          onClick={() => { void adoptBranch(branch.id); }}
                        >
                          {adoptingId === branch.id ? '生成草案中…' : '确认仍要采用'}
                        </Button>
                        <Button
                          size="xs"
                          variant="quiet"
                          disabled={adoptingId !== null}
                          onClick={() => setConfirmStaleBranchId(null)}
                        >
                          取消
                        </Button>
                      </div>
                    ) : (
                      <Button
                        size="xs"
                        className="flex-1"
                        variant={recommended ? 'primary' : 'secondary'}
                        disabled={adoptingId !== null}
                        onClick={() => {
                          if (isStale) {
                            setConfirmStaleBranchId(branch.id);
                            return;
                          }
                          void adoptBranch(branch.id);
                        }}
                      >
                        {adopted
                          ? '已生成蓝图草案'
                          : adoptingId === branch.id
                            ? '生成草案中…'
                            : isStale
                              ? '推演已过期，仍要采用'
                              : '选定此分支生成蓝图草案'}
                      </Button>
                    )}
                    {onPrefillAgent ? (
                      <Button
                        size="xs"
                        variant="quiet"
                        onClick={() => {
                          onPrefillAgent(
                            `围绕推演分支「${branch.title}」（${branch.suggested_direction || branch.summary}）起草本章并注意：${branch.consistency_risks.join('；') || '遵守当前人物资源与认知边界'}`,
                          );
                        }}
                      >
                        带入对话起草
                      </Button>
                    ) : null}
                  </div>
                </article>
              );
            })}
          </div>
        ) : null}
      </div>
    </details>
  );
}
