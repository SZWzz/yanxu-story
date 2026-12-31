import { useEffect, useRef, useState, type ReactNode } from 'react';

import { PlotChoices } from '../plot/PlotChoices';
import { Button } from '../../components/ui/Button';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { errorCodeLabel } from '../../lib/authorLabels';
import { newOperationId } from '../../lib/operationId';
import { readStorageString, removeStorageItem, writeStorageString } from '../../lib/storage';
import {
  adoptBranchSandbox, branchHistory, fetchBranchRound, keepBranch, type BranchRound,
  fetchBlueprintOperation,
  fetchChapterContextManifest,
  fetchLatestBranchSandbox,
  generateBranchSandbox,
} from './services';
import type { BranchGraphRef, BranchSandboxOption, BlueprintProposalFromSourceReceipt, BranchContextManifest, BranchSandboxMode, BranchSandboxResponse } from './types';

function formatFallbackReason(reason: string): string {
  if (!reason) return '';
  if (reason === 'provider_unavailable') return '没有可用的模型，已改用本地模板';
  if (reason === 'author_selected_template') return '你选择了本地模板';
  const code = reason.split(':', 1)[0].trim();
  return `${errorCodeLabel(code)}。本次已改用本地模板`;
}

type BranchSandboxPanelProps = {
  projectId: string;
  chapterId: string;
  sessionId?: string | null;
  initialRound?: string;
  graphRef?: BranchGraphRef;
  sceneContext?: string;
  onPrefillTeam?: (text: string, graphRef?: BranchGraphRef) => void;
  onOpenGraph?: (graphId: string) => void;
  renderComparison?: (sandbox: BranchSandboxResponse, onKeep: (branchId: string) => void,
    renderActions: (branch: BranchSandboxOption) => ReactNode) => ReactNode;
  defaultOpen?: boolean;
  onAdoptedDraft?: () => void;
  onPrefillAgent?: (prompt: string) => void;
  onPrefillTrial?: (prompt: string) => void;
};

export function BranchSandboxPanel(props: BranchSandboxPanelProps) {
  return <ChapterBranches key={JSON.stringify([props.projectId, props.chapterId, props.sessionId, props.graphRef, props.initialRound, props.sceneContext])} {...props} />;
}

function ChapterBranches({
  projectId,
  chapterId,
  defaultOpen = false,
  sceneContext, graphRef, onPrefillTeam, renderComparison, initialRound, sessionId = null, onOpenGraph,
  onAdoptedDraft,
  onPrefillAgent,
  onPrefillTrial,
}: BranchSandboxPanelProps) {
  const [manifest, setManifest] = useState<BranchContextManifest | null>(null);
  const [sandbox, setSandbox] = useState<BranchSandboxResponse | null>(null);
  const [promptHint, setPromptHint] = useState(sceneContext ?? '');
  const [history, setHistory] = useState<BranchRound[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loadingRound, setLoadingRound] = useState(false);
  const [keeping, setKeeping] = useState(false);
  const historyToken = useRef(0);
  const limitExceeded = Array.from(promptHint).length > 500;
  const [alternatives, setAlternatives] = useState('');
  const [chosenMode, setMode] = useState<BranchSandboxMode | null>(null);
  const mode = chosenMode ?? (alternatives.trim() ? 'template' : 'auto');
  const [beatsMode, setBeatsMode] = useState<'append' | 'replace'>('append');
  const [saved, setSaved] = useState<Set<string>>(() => new Set());
  const [generating, setGenerating] = useState(false);
  const [adoptingId, setAdoptingId] = useState<string | null>(null);
  const proposalKey = 'storyide:branch-proposal:' + JSON.stringify([projectId, chapterId]);
  const [pending, setPending] = useState(() => readStorageString(proposalKey));
  const [checking, setChecking] = useState(false);
  const [confirmStaleBranchId, setConfirmStaleBranchId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [available, setAvailable] = useState(false);
  const comparisonStarted = useRef(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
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
        if (!controller.signal.aborted && !comparisonStarted.current && res.kind === 'ok') setManifest(res.value);
      })
      .catch(() => {});
    if (initialRound) {
      void fetchBranchRound(projectId, chapterId, initialRound, controller.signal).then(round => {
        if (controller.signal.aborted || comparisonStarted.current) return;
        if (!round) setNotice('这轮推演暂时无法读取，请到以前的走向中核对。');
        else setSandbox(round);
      });
    } else if (!sceneContext && typeof fetchLatestBranchSandbox === 'function') {
      void fetchLatestBranchSandbox(projectId, chapterId, controller.signal)
        .then((res) => {
          if (!controller.signal.aborted && !comparisonStarted.current && res.kind === 'ok' && res.value.sandbox) {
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
  }, [projectId, chapterId, initialRound, sceneContext]);

  const readHistory = async (next?: string) => {
    const token = ++historyToken.current;
    const page = await branchHistory(projectId, chapterId, next);
    if (!mountedRef.current || token !== historyToken.current) return;
    if (!page) { setNotice('暂时无法读取以前的走向。'); return; }
    setHistory(old => next ? [...(old ?? []), ...page.items] : page.items);
    setCursor(page.next_cursor);
  };
  const openRound = async (id: string) => {
    comparisonStarted.current = true;
    setLoadingRound(true);
    const selected = await fetchBranchRound(projectId, chapterId, id);
    if (!mountedRef.current) return;
    setLoadingRound(false);
    if (!selected) { setNotice('这次推演已不可用，请重新选择。'); return; }
    setNotice(null);
    setHistory(null);
    setSandbox(selected);
    setSaved(new Set());
    setConfirmStaleBranchId(null);
    setBeatsMode('append');
  };
  const toggleKeep = async (id: string) => {
    if (!sandbox || keeping) return;
    setKeeping(true);
    const keep = !sandbox.kept_branch_ids?.includes(id);
    const result = await keepBranch(projectId, chapterId, sandbox.sandbox_id, id, keep);
    if (!mountedRef.current) return;
    setKeeping(false);
    if (result.kind !== 'ok' || result.value.project_id !== projectId || result.value.chapter_id !== chapterId ||
        result.value.sandbox_id !== sandbox.sandbox_id || result.value.kept_branch_ids?.includes(id) !== keep) {
      setNotice('还不能确认保留结果，请重新打开这轮推演核对。');
      return;
    }
    setSandbox(result.value);
    setHistory(null);
    setNotice(keep ? '已留作备选。剧情图没有改动。' : '已取消保留。');
  };

  const runSandbox = async () => {
    let fn: typeof generateBranchSandbox | undefined;
    try {
      fn = generateBranchSandbox;
    } catch {
      fn = undefined;
    }
    if (typeof fn !== 'function' || generating || adoptingId) return;
    const customScenarios = alternatives.split('\n').map(line => line.trim()).filter(Boolean);
    if (customScenarios.length === 1 || customScenarios.length > 3 || customScenarios.some(line => Array.from(line).length > 600)) {
      setNotice('请写两到三种走向，每种不超过 600 字。也可以全部留空。');
      return;
    }
    comparisonStarted.current = true;
    setGenerating(true);
    setNotice(null);
    setConfirmStaleBranchId(null);
    const res = await fn(projectId, chapterId, {
      promptHint: promptHint.trim(),
      mode,
      ...(graphRef ? { graphRef } : {}),
      ...(customScenarios.length ? { customScenarios } : {}),
    });
    if (!mountedRef.current) return;
    setGenerating(false);
    if (res.kind === 'ok') {
      setSandbox(res.value);
      setManifest(res.value.context_manifest);
      setBeatsMode('append');
      setSaved(new Set());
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

  const clearOperation = (operationId: string) => {
    if (readStorageString(proposalKey) === operationId) removeStorageItem(proposalKey);
  };

  const checkProposal = async () => {
    if (!pending || checking) return;
    setChecking(true);
    const result = await fetchBlueprintOperation(projectId, pending);
    if (!mountedRef.current) return;
    setChecking(false);
    const record = result.kind === 'ok' ? result.value : null;
    const receipt = record?.receipt as BlueprintProposalFromSourceReceipt | undefined;
    const source = receipt?.proposal?.source;
    if (record?.project_id === projectId && record.operation_id === pending && record.status === 'applied'
      && record.kind === 'stage_proposal' && receipt?.scope_key === 'chapter:' + chapterId
      && receipt?.proposal?.id && source?.kind === 'branch_sandbox') {
      if (source.id === sandbox?.sandbox_id && source.hash && 'beats_mode' in source) {
        const key = source.hash + ':' + source.beats_mode;
        setSaved(prev => new Set(prev).add(key));
      }
      setNotice('已核对，提案已保存。可到「版本管理 → 提案与盘点」查看。');
      onAdoptedDraft?.();
    } else if (record?.project_id === projectId && record.operation_id === pending && record.status === 'absent') {
      setNotice('已核对，上次没有保存提案。可以重新选择。');
    } else {
      setNotice('暂时无法核对，请稍后再试。');
      return;
    }
    clearOperation(pending);
    setPending(null);
  };

  const adoptBranch = async (branchId: string) => {
    let fn: typeof adoptBranchSandbox | undefined;
    try {
      fn = adoptBranchSandbox;
    } catch {
      fn = undefined;
    }
    if (!sandbox || typeof fn !== 'function' || adoptingId || generating || pending) return;
    setAdoptingId(branchId);
    setConfirmStaleBranchId(null);
    setNotice(null);
    const operationId = newOperationId();
    writeStorageString(proposalKey, operationId);
    const res = await fn(projectId, chapterId, sandbox.sandbox_id, {
      branchId,
      operationId,
      beatsMode,
    });
    if (res.kind !== 'unknown') clearOperation(operationId);
    if (!mountedRef.current) return;
    setAdoptingId(null);
    if (res.kind === 'ok') {
      setSaved(prev => new Set(prev).add(branchId + ':' + beatsMode));
      setSandbox((prev) => (prev ? {
        ...prev,
        adopted_branch_id: branchId,
        ...(res.value.freshness ? { freshness: res.value.freshness } : {}),
      } : prev));
      setNotice('已存为蓝图提案。可到「版本管理 → 提案与盘点」查看，原计划和正文都没改动。');
      onAdoptedDraft?.();
    } else if (res.kind === 'unknown') {
      setPending(operationId);
    } else {
      setNotice('message' in res ? res.message : res.kind === 'unauthorized'
        ? '请登录后再保存蓝图提案。' : '这份推演已不可用，请重新选择。');
    }
  };

  if (!manifest && !available) return null;

  const isStale = Boolean(sandbox && sandbox.freshness?.state !== 'fresh');
  const activeManifest = isStale
    ? (manifest ?? sandbox?.context_manifest ?? null)
    : (sandbox?.context_manifest ?? manifest);
  const unsettledCount = (activeManifest?.overdue_thread_count ?? 0) + (activeManifest?.approaching_thread_count ?? 0);

  const thought = activeManifest?.chapter_direction || activeManifest?.chapter_outline?.at(-1)
    || activeManifest?.chapter_scenes?.at(-1) || activeManifest?.chapter_purpose;
  const hasReferences = activeManifest && (unsettledCount || activeManifest.resource_snapshot_count || activeManifest.cognition_gap_count);
  const hasResults = Boolean(sandbox?.branches.length);
  const busy = loadingRound || keeping || generating || adoptingId !== null || pending !== null;
  const renderActions = (branch: BranchSandboxOption) => {
    if (!sandbox) return null;
    const adopted = saved.has(branch.id + ':' + beatsMode);
    const material = '以下是我选的素材，保留原意。\n「' + [sandbox.prompt_hint, branch.title, branch.summary, branch.suggested_direction]
      .filter(Boolean).join('\n') + '」';
    return <div className="flex flex-wrap gap-1">
      {isStale && confirmStaleBranchId === branch.id ? (
        <div className="flex flex-wrap items-center gap-2 text-meta text-orange" data-testid="stale-adopt-confirm">
          <span>这版依据旧稿，仍要存为提案吗？</span>
          <Button size="xs" variant="secondary" disabled={busy} onClick={() => { void adoptBranch(branch.id); }}>
            确认存为提案
          </Button>
          <Button size="xs" variant="quiet" disabled={busy} onClick={() => setConfirmStaleBranchId(null)}>取消</Button>
        </div>
      ) : (
        <Button
          size="xs"
          variant="quiet"
          disabled={busy || adopted}
          onClick={() => {
            if (isStale) setConfirmStaleBranchId(branch.id);
            else void adoptBranch(branch.id);
          }}
        >
          {adoptingId === branch.id ? '正在保存…'
            : adopted ? '已存为蓝图提案'
              : isStale ? '保留旧版想法' : '存为蓝图提案'}
        </Button>
      )}
      {onPrefillAgent && !isStale ? (
        <Button
          size="xs"
          variant="quiet"
          disabled={busy}
          onClick={() => onPrefillAgent(
            `请按这个走向编排本章剧情图，等我确认后再起草正文。\n${material}`,
          )}
        >
          按此编排整章
        </Button>
      ) : null}
    </div>;
  };
  const Container = defaultOpen ? 'section' : 'details';

  return (
    <Container className="min-w-0 text-ui" data-testid="branch-sandbox-panel">
      {!defaultOpen && <summary className="cursor-pointer font-medium text-ink">分支推演</summary>}
      <div className="grid min-w-0 gap-4 pt-1">
        {thought && !sandbox ? (
          <div className="border-l-2 border-line-strong pl-3">
            <p className="text-meta text-ink-3">本章已有的构思</p>
            <p className="mt-1 line-clamp-4 whitespace-pre-line break-words leading-6 text-ink">{thought}</p>
          </div>
        ) : null}
        <ProjectTextAreaField
          label="你想试试哪种变化？"
          value={promptHint}
          rows={2}
          disabled={busy}
          placeholder="比如，父亲该不该点破，她只是想再坐一会儿？"
          onChange={setPromptHint}
        />
        <details className="text-ink-2">
          <summary className="cursor-pointer">
            我有几种想法{alternatives.trim() ? ' · 将按这些走向比较' : ''}
          </summary>
          <ProjectTextAreaField
            label="每行写一种走向"
            description="写两到三种想法，默认只在本地比较。也可以选择模型推演。"
            className="mt-2"
            value={alternatives}
            rows={3}
            disabled={busy}
            onChange={setAlternatives}
          />
        </details>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <select
            aria-label="推演来源"
            className="min-h-9 rounded-control border border-line bg-surface px-2 text-ui text-ink-2"
            value={mode}
            disabled={busy}
            onChange={(event) => setMode(event.target.value as BranchSandboxMode)}
          >
            <option value="auto">自动（优先模型）</option>
            <option value="model">仅模型推演</option>
            <option value="template">本地模板</option>
          </select>
          <Button size="sm" variant="primary" disabled={busy || limitExceeded} onClick={() => { void runSandbox(); }}>
            {generating ? '推演中…' : '试试不同写法'}
          </Button>
        </div>
        {limitExceeded && <p className="text-orange" role="alert">这次选段超过 500 字，请缩短后再推演。原文仍保留。</p>}
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="quiet" disabled={busy} aria-expanded={!!history}
            onClick={() => history ? setHistory(null) : void readHistory()}>以前的走向</Button>
          {onPrefillTeam && <Button size="sm" variant="quiet" disabled={busy || limitExceeded}
            onClick={() => onPrefillTeam(['请不同助手分别推演本章的不同走向。只比较备选，不改图、蓝图或正文。',
              '以下是我选的素材，保留原意。\n「' + [promptHint, alternatives].filter(Boolean).join('\n') + '」'].join('\n\n'), graphRef)}>
            请不同助手分别推演
          </Button>}
        </div>
        {history && <div className="grid min-w-0 gap-2">
          {!history.length && <p>本章还没有推演记录。</p>}
          {history.map(row => <button type="button" key={row.sandbox_id} disabled={busy}
            onClick={() => void openRound(row.sandbox_id)} className="truncate py-2 text-left text-ink-2 hover:text-accent-ink">
            {row.kept_branch_ids.length ? '已保留 · ' : ''}{row.prompt_hint || row.titles.join(' / ')} · {row.created_at.slice(0, 16)}
          </button>)}
          {cursor && <Button size="sm" variant="quiet" onClick={() => void readHistory(cursor)}>更早的走向</Button>}
        </div>}
        {mode === 'template' ? (
          <p className="text-meta text-ink-3">本地模板提供写作提示，也可以并排看自己的几种想法。不会调用模型。</p>
        ) : null}
        {hasReferences && activeManifest ? (
          <details data-testid="context-manifest-bar" className="text-meta text-ink-3">
            <summary className="cursor-pointer">查看相关设定</summary>
            <ul className="mt-1 space-y-1 pl-4">
              {unsettledCount > 0 && <li>未兑现伏笔 {unsettledCount} 条　{activeManifest.unsettled_threads?.map(t => t.title).join('、')}</li>}
              {activeManifest.resource_snapshot_count > 0 && <li>角色当前资源 {activeManifest.resource_snapshot_count} 项</li>}
              {activeManifest.cognition_gap_count > 0 && <li>在场认知差 {activeManifest.cognition_gap_count} 条</li>}
            </ul>
          </details>
        ) : null}
        {notice ? <p role="status" className="text-ui text-ink-2">{notice}</p> : null}
        {pending && (
          <div className="flex flex-wrap items-center gap-2 text-orange">
            <span role="alert">上次保存提案的结果还不确定，请先核对。</span>
            <Button size="sm" variant="secondary" disabled={checking} onClick={() => { void checkProposal(); }}>
              {checking ? '正在核对…' : '核对保存结果'}
            </Button>
          </div>
        )}
        {isStale ? (
          <div role="alert" data-testid="branch-sandbox-stale-badge" className="text-ui text-orange">
            <span className="font-medium">推演依据有改动，请重新核对</span>
            <p data-testid="branch-sandbox-stale-hint">建议重新推演，再选择分支。</p>
          </div>
        ) : null}
        {sandbox ? (
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border-t border-line-soft pt-4 text-meta text-ink-3" data-testid="branch-sandbox-source-badge">
            <strong className="text-ui text-ink">{sandbox.prompt_hint || '不同的写法'}</strong>
            <span>
              {sandbox.generation_source === 'model'
                ? `模型推演${sandbox.model ? ` · ${sandbox.model}` : ''}`
                : sandbox.generation_source === 'team' ? '独立推演'
                  : sandbox.generation_source === 'manual' ? '自己写的走向' : '本地模板'}
            </span>
            {sandbox.generation_source !== 'model' && sandbox.fallback_reason ? (
              <span data-testid="branch-sandbox-fallback-reason">
                {formatFallbackReason(sandbox.fallback_reason)}
              </span>
            ) : null}
          </div>
        ) : null}
        {hasResults && sandbox ? (
          <>
            <div data-testid="branch-sandbox-options" className="min-w-0">
              {renderComparison ? renderComparison(sandbox, toggleKeep, renderActions) : (
                <PlotChoices projectId={projectId} chapterId={chapterId} sessionId={sessionId} sandbox={sandbox}
                  disabled={busy} onTrial={onPrefillTrial} onKeep={toggleKeep} onOpenGraph={onOpenGraph} renderActions={renderActions} />
              )}
            </div>
            <details className="text-meta text-ink-3">
              <summary className="cursor-pointer">存为提案时{beatsMode === 'replace' ? '替换原有场景' : '保留原有场景'}</summary>
              <select
                aria-label="节拍合并方式"
                className="mt-2 min-h-9 rounded-control border border-line bg-surface px-2 text-ui text-ink"
                value={beatsMode}
                disabled={busy}
                onChange={(event) => setBeatsMode(event.target.value === 'replace' ? 'replace' : 'append')}
              >
                <option value="append">保留原有场景，追加新场景</option>
                <option value="replace">用新场景替换原有场景</option>
              </select>
              <p className="mt-2">提案需单独审阅。采用前不会改动当前蓝图和正文。</p>
            </details>
          </>
        ) : null}
      </div>
    </Container>
  );
}
