import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Plus } from 'iconoir-react';

import { PromptBar, type ModelSummary } from '../../components/ui/PromptBar';
import { Button } from '../../components/ui/Button';
import { ChapterTaskPanel } from './ChapterTaskPanel';
import { selectionContext, useDocumentsStore } from '../../state/documents';
import { useAgentStore, type AgentContextSelection } from '../../state/agent';
import { useSettingsStore } from '../../state/settings';
import { cn } from '../../lib/utils';
import {
  previewAgentContext,
  type AgentContextPreview,
  type AgentWorkflow,
  type AuthorizationMode,
} from '../../services/agent';
import {
  fetchStoryPositions,
  type StoryPositionRow,
} from '../../services/story';
import type { ModelSettings, SettingsStatus } from '../../state/settings';

type ReferencePreviewState = {
  key: string;
  status: 'loading' | 'ready' | 'failed' | 'unauthorized' | 'refused';
  preview?: AgentContextPreview;
  detail?: string;
};

/**
 * 「读到了但没配」「还没读到」「读失败了」「要登录」是四件不同的事，必须说四句话。
 *
 * 这一格原本是 `models={[]}` 一个字面量 —— 于是无论服务端配没配，界面都写「未配置模型」。
 * F01 实测到最坏的一种：桩 provider 已经写进服务端配置且写入成功，屏幕上仍然是那句假话。
 * 判据按服务端真形状来（空 vault 实测 `status:"offline"`、`model:""`），不靠"有没有数组"。
 */
export function modelSummaryOf(status: SettingsStatus, settings: ModelSettings | null): ModelSummary {
  if (status === 'unauthorized') return { label: '需要登录才能读取模型配置', tone: 'warn' };
  if (status === 'failed') return { label: '读取模型配置失败，可在设置里重试', tone: 'error' };
  if (status !== 'ready' || settings === null) return { label: '模型配置读取中…', tone: 'neutral' };
  if (settings.status === 'offline' || settings.model.trim() === '') return { label: '未配置模型', tone: 'warn' };
  return { label: `${settings.provider} · ${settings.model}`, tone: 'ok' };
}

/**
 * The composer (T14): what the author types, which task it is for, which session it goes
 * to, and under which authorization mode. Both switches are real values on the wire —
 * the mode decides whether a tool write needs approval, and the task decides what kind of
 * artifact the run is allowed to produce and where it may be applied.
 */
const MODES: ReadonlyArray<{ id: AuthorizationMode; label: string; hint: string }> = [
  { id: 'ask', label: '逐项确认', hint: '每一次写文件都要你批准' },
  { id: 'auto', label: '自动执行', hint: '低风险动作自动执行，高风险仍要批准' },
  { id: 'full', label: '完全授权', hint: 'Agent 可直接写入项目文件（仍可取消）' },
];

/** 控制行里的菜单：26px 高、单层输入面、当前值直接可读（Figma 101 的 76×26 / r8）。 */
const MENU_CLASS =
  // 9ch：Figma 201 在 386px 宽的阅读列里把这一行放得下（76px 的两个菜单）。
  // 再宽一点就会折行 —— 折行本身是 203 的行为，不是 201 的。
  'h-[26px] max-w-[10ch] rounded-[8px] bg-field px-1.5 text-[12px] text-ink shadow-inset-field';

const NOOP_OPEN_DOCUMENT = (_path: string) => {};
const NOOP_SESSION_CREATED = (_sessionId: string) => {};

/**
 * The three tasks this version delivers, plus the plain answer they displaces
 * (main plan §「本版交付三类真实任务」). Choosing one is not cosmetics: it decides what
 * kind of artifact the run produces and therefore where the author may apply it, so the
 * hint text is the promise the composer makes before sending.
 */
const WORKFLOWS: ReadonlyArray<{
  id: AgentWorkflow;
  label: string;
  hint: string;
  needsSelection?: boolean;
}> = [
  { id: '', label: '普通回答', hint: '不绑定目标；成果可以读、精修，或改绑到一份文档后整篇写入' },
  {
    id: 'continue_chapter',
    label: '续写本章',
    hint: '接着任务绑定的章节往后写；应用只追加，不替换已有正文',
  },
  {
    id: 'rewrite_selection',
    label: '局部重写',
    hint: '只替换你引用的那一段；先在文稿里选中一段',
    needsSelection: true,
  },
  {
    id: 'continuity_check',
    label: '连续性检查',
    hint: '对照设定、事实与伏笔列出冲突条目和建议；报告不能「应用」到文件上',
  },
];

export function Composer({
  projectId,
  sessionId,
  onOpenSettings,
  onOpenDocument,
  onOpenBlueprint,
  onSessionCreated,
  browsedChapterId = null,
  onSelectTask,
}: {
  projectId: string;
  sessionId: string | null;
  /** 摘要只读；要改模型就得去设置那一格（那里改的是安装级全局，见 G2）。 */
  onOpenSettings: () => void;
  onOpenDocument?: (path: string) => void;
  /** 打开本章蓝图（B13）：由 shell 切到蓝图面并带上这一章的作用域。 */
  onOpenBlueprint?: (chapterId: string) => void;
  onSessionCreated?: (sessionId: string) => void;
  /**
   * 作者此刻在蓝图面看的那一章（B10）：与这条任务绑定的章不同时，先把选择摆出来，
   * 不把要求惄惄发给另一章。
   */
  browsedChapterId?: string | null;
  /** 切到另一条任务（不一致时「切到本章任务」用的就是它）。 */
  onSelectTask?: (sessionId: string) => void;
}) {
  const draft = useAgentStore((state) => (sessionId ? state.drafts[sessionId] ?? '' : ''));
  const settingsStatus = useSettingsStore((state) => state.status);
  const settings = useSettingsStore((state) => state.settings);
  const chapterModelSummary = useMemo(() => modelSummaryOf(settingsStatus, settings), [settingsStatus, settings]);
  const setDraft = useAgentStore((state) => state.setDraft);
  const taskBinding = useAgentStore((state) => state.taskBinding);
  const setTaskBinding = useAgentStore((state) => state.setTaskBinding);
  const submit = useAgentStore((state) => state.submit);
  const setMode = useAgentStore((state) => state.setMode);
  const status = useAgentStore((state) => state.status);
  const detail = useAgentStore((state) => state.detail);
  const pendingSubmission = useAgentStore((state) => (sessionId ? state.pending[sessionId] ?? null : null));
  const submitting = useAgentStore((state) => (sessionId ? state.submitting[sessionId] ?? false : false));
  const retryPending = pendingSubmission !== null && !submitting;
  const session = useAgentStore((state) => state.sessions.find((row) => row.id === sessionId) ?? null);
  const sessions = useAgentStore((state) => state.sessions);
  const createAndOpen = useAgentStore((state) => state.createAndOpen);
  /**
   * 任务章与浏览章不一致（B10）：任务绑定的是哪一章由服务端给出（`chapter_id`），
   * 浏览的是哪一章由蓝图作用域给出。两者不同就不静默发送 —— 先让作者明确表态。
   */
  const boundChapterId = session?.chapter_id ?? null;
  const chapterMismatch = Boolean(boundChapterId && browsedChapterId && boundChapterId !== browsedChapterId);
  const sessionForBrowsedChapter = chapterMismatch
    ? sessions.find((row) => row.chapter_id === browsedChapterId && !row.archived) ?? null
    : null;

  const activeDocumentId = useDocumentsStore((state) => state.activeDocumentId);
  const documents = useDocumentsStore((state) => state.openDocuments);
  // Recomputed whenever the open set changes, so the quoted range cannot drift away
  // from the document the author is looking at.
  const selection = useMemo(
    () => (activeDocumentId ? selectionContext(activeDocumentId) : null),
    [activeDocumentId, documents],
  );

  const workflow = useAgentStore((state) => state.workflow);
  const setWorkflow = useAgentStore((state) => state.setWorkflow);
  const [workflowNotice, setWorkflowNotice] = useState<string | null>(null);
  /**
   * 会话 id 落地之前打的字先寄存在这里，落地那一刻搬进这一条会话的草稿。
   * 没有这一格，`onChange` 里的 `if (sessionId)` 会把作者刚敲的字丢掉 ——
   * 框里看得见，发送键却永远灰着。
   */
  const [unboundDraft, setUnboundDraft] = useState('');
  useEffect(() => {
    if (!sessionId || unboundDraft === '') return;
    setDraft(sessionId, unboundDraft);
    setUnboundDraft('');
  }, [sessionId, unboundDraft, setDraft]);
  /**
   * 文稿侧的「讨论本章」「审阅已保存正文」只把一句话送到草稿槽（B13）：落到当前这条
   * 会话的草稿，或（还没有会话时）落到未绑定草稿等会话落地。不替作者发送。
   */
  const composerRequest = useAgentStore((state) => state.composerRequest);
  const [prefillToken, setPrefillToken] = useState(0);
  useEffect(() => {
    if (!composerRequest) return;
    if (sessionId) setDraft(sessionId, composerRequest.text);
    else setUnboundDraft(composerRequest.text);
    setPrefillToken(composerRequest.token);
  }, [composerRequest, sessionId, setDraft]);
  const [referenceOpen, setReferenceOpen] = useState(false);
  /** 输入区那一行只留一个「＋」入口：本次参考资料与本章任务都从它展开（Figma 101）。 */
  const [moreOpen, setMoreOpen] = useState(false);
  const [chapterOpen, setChapterOpen] = useState(false);
  const [fixedSourceIds, setFixedSourceIds] = useState<string[]>([]);
  const [excludedSourceIds, setExcludedSourceIds] = useState<string[]>([]);
  const [storyPositionId, setStoryPositionId] = useState('');
  const [readerPositionId, setReaderPositionId] = useState('');
  const [storyPositions, setStoryPositions] = useState<StoryPositionRow[]>([]);
  const [positionsStatus, setPositionsStatus] = useState<'idle' | 'loading' | 'ready' | 'failed' | 'unauthorized'>('idle');
  const [referencePreview, setReferencePreview] = useState<ReferencePreviewState | null>(null);
  const [referenceNotice, setReferenceNotice] = useState<string | null>(null);
  const referenceRequest = useRef(0);
  const latestReferenceRefresh = useRef<(() => Promise<void>) | null>(null);
  useEffect(() => {
    setFixedSourceIds([]);
    setExcludedSourceIds([]);
    setStoryPositionId('');
    setReaderPositionId('');
    setStoryPositions([]);
    setPositionsStatus('idle');
    setReferencePreview(null);
    setReferenceOpen(false);
    referenceRequest.current += 1;
  }, [projectId, sessionId]);
  useEffect(() => {
    setTaskBinding(null);
  }, [projectId, sessionId, setTaskBinding]);

  const contextScene: AgentContextSelection['scene'] =
    workflow === 'continuity_check' ? 'continuity_review' : 'chapter_generation';
  const contextQuery = (sessionId ? draft : unboundDraft).trim();
  const contextKeyFor = (
    fixed: string[],
    excluded: string[],
    positionId = storyPositionId,
    readerPosition = readerPositionId,
  ) =>
    JSON.stringify({
      projectId,
      sessionId,
      chapterId: session?.chapter_id ?? '',
      scene: contextScene,
      query: contextQuery,
      storyPositionId: positionId,
      readerPositionId: readerPosition,
      selection: selection
        ? {
            documentId: selection.documentId,
            path: selection.path,
            fingerprint: selection.fingerprint,
            dirty: selection.dirty,
            start: selection.start,
            end: selection.end,
            text: selection.text,
          }
        : null,
      fixed,
      excluded,
    });
  const contextFor = (
    fixed: string[],
    excluded: string[],
    positionId = storyPositionId,
    readerPosition = readerPositionId,
  ): Record<string, unknown> => ({
    scene: contextScene,
    query: contextQuery,
    scope: 'pov',
    source_ids: fixed,
    excluded_source_ids: excluded,
    ...(positionId ? { story_position_id: positionId } : {}),
    ...(readerPosition ? { reader_position_id: readerPosition } : {}),
    ...(selection
      ? {
          selection: {
            document_id: selection.documentId,
            path: selection.path,
            fingerprint: selection.fingerprint,
            dirty: selection.dirty,
            start: selection.start,
            end: selection.end,
            text: selection.text,
          },
        }
      : {}),
  });
  const referenceKey = contextKeyFor(fixedSourceIds, excludedSourceIds);
  const currentReference = referencePreview?.key === referenceKey ? referencePreview : null;
  const staleReference = referencePreview !== null && currentReference === null;
  const chapterReferenceState = staleReference
    ? 'stale'
    : currentReference?.status ?? 'idle';
  const chapterReferencePreview =
    currentReference?.status === 'ready' ? currentReference.preview ?? null : null;

  async function refreshReference(
    fixed = fixedSourceIds,
    excluded = excludedSourceIds,
    positionId = storyPositionId,
    readerPosition = readerPositionId,
  ) {
    if (!sessionId) return;
    const key = contextKeyFor(fixed, excluded, positionId, readerPosition);
    const request = ++referenceRequest.current;
    setReferencePreview({ key, status: 'loading' });
    const result = await previewAgentContext(projectId, sessionId, contextFor(fixed, excluded, positionId, readerPosition));
    if (request !== referenceRequest.current) return;
    if (result.kind === 'ok') {
      setReferenceNotice(null);
      setReferencePreview({ key, status: 'ready', preview: result.preview });
    } else {
      const status = result.kind === 'unauthorized' ? 'unauthorized' : result.kind === 'refused' ? 'refused' : 'failed';
      const detail =
        result.kind === 'failed'
          ? result.detail
          : result.kind === 'refused'
            ? result.message
            : result.kind === 'not-found'
              ? '当前项目或章节不存在'
              : undefined;
      setReferencePreview({
        key,
        status,
        detail,
      });
    }
  }

  latestReferenceRefresh.current = refreshReference;
  const refreshChapterReferences = useCallback(() => {
    const refresh = latestReferenceRefresh.current;
    if (refresh) void refresh();
  }, []);

  function toggleReferencePanel() {
    const next = !referenceOpen;
    setReferenceOpen(next);
    if (next) void refreshReference();
    else referenceRequest.current += 1;
  }

  function toggleFixedSource(sourceId: string) {
    const fixed = fixedSourceIds.includes(sourceId)
      ? fixedSourceIds.filter((item) => item !== sourceId)
      : [...fixedSourceIds, sourceId];
    const excluded = excludedSourceIds.filter((item) => item !== sourceId);
    setFixedSourceIds(fixed);
    setExcludedSourceIds(excluded);
    void refreshReference(fixed, excluded);
  }

  function toggleExcludedSource(sourceId: string) {
    const excluded = excludedSourceIds.includes(sourceId)
      ? excludedSourceIds.filter((item) => item !== sourceId)
      : [...excludedSourceIds, sourceId];
    const fixed = fixedSourceIds.filter((item) => item !== sourceId);
    setExcludedSourceIds(excluded);
    setFixedSourceIds(fixed);
    void refreshReference(fixed, excluded);
  }

  useEffect(() => {
    if (!referenceOpen) return;
    let active = true;
    setPositionsStatus('loading');
    void fetchStoryPositions(projectId).then((result) => {
      if (!active) return;
      if (result.kind !== 'ok') {
        setPositionsStatus(result.kind === 'unauthorized' ? 'unauthorized' : 'failed');
        return;
      }
      const rows = result.positions;
      setStoryPositions(rows);
      setPositionsStatus('ready');
      const linked = rows.filter((row) => row.chapter_id === session?.chapter_id);
      if (!storyPositionId && linked.length === 1) {
        setStoryPositionId(linked[0].id);
        void refreshReference(fixedSourceIds, excludedSourceIds, linked[0].id, readerPositionId);
      }
    });
    return () => {
      active = false;
    };
  }, [referenceOpen, projectId, session?.chapter_id]);

  const unavailableWorkflows = useMemo(
    () => WORKFLOWS.filter((item) => item.needsSelection && !selection).map((item) => item.id),
    [selection],
  );
  useEffect(() => {
    // 引用被取消后这次任务的前提就没了：说清楚并退回普通回答，不留一个做不到的选择。
    if (!unavailableWorkflows.includes(workflow)) return;
    setWorkflow('');
    setWorkflowNotice('已退回「普通回答」：局部重写需要先选中一段文字。');
  }, [unavailableWorkflows, workflow, setWorkflow]);
  const workflowHint = WORKFLOWS.find((item) => item.id === workflow)?.hint ?? '';

  const blocked =
    sessionId === null
      ? '先选择或新建一个任务，再提交。'
      : status === 'unauthorized'
        ? '需要登录后才能提交。'
        : status === 'loading'
          ? '任务列表读取中…'
          : status === 'failed'
            ? '任务列表读取失败，重试后才能提交。'
            : null;

  const hint = MODES.find((mode) => mode.id === (session?.authorization_mode ?? 'ask'))?.hint ?? '';
  const mode = session?.authorization_mode ?? 'ask';

  async function send() {
    if (!sessionId) return;
    // A transport failure leaves the immutable request snapshot for idempotent retry.
    // Do not rebuild its context from the current UI: the first request may have landed.
    if (useAgentStore.getState().pending[sessionId]) {
      await submit(projectId, sessionId);
      return;
    }
    const key = contextKeyFor(fixedSourceIds, excludedSourceIds);
    const existingPreview =
      referencePreview?.key === key && referencePreview.status === 'ready' ? referencePreview.preview : undefined;
    const request = ++referenceRequest.current;
    const fresh = await previewAgentContext(
      projectId,
      sessionId,
      contextFor(fixedSourceIds, excludedSourceIds),
    );
    if (request !== referenceRequest.current) return;
    if (fresh.kind !== 'ok') {
      const status = fresh.kind === 'unauthorized' ? 'unauthorized' : fresh.kind === 'refused' ? 'refused' : 'failed';
      const detail =
        fresh.kind === 'failed'
          ? fresh.detail
          : fresh.kind === 'refused'
            ? fresh.message
            : fresh.kind === 'not-found'
              ? '当前项目或章节不存在'
              : undefined;
      setReferenceOpen(true);
      setReferencePreview({ key, status, detail });
      return;
    }
    setReferencePreview({ key, status: 'ready', preview: fresh.preview });
    if (
      existingPreview &&
      (existingPreview.preparation_id !== fresh.preview.preparation_id ||
        existingPreview.fingerprint !== fresh.preview.fingerprint)
    ) {
      setReferenceOpen(true);
      setReferenceNotice('参考资料在预览后发生了变化；请检查更新后的清单，再次发送。');
      return;
    }
    const outcome = await submit(projectId, sessionId, selection, {
      scene: contextScene,
      sourceIds: fixedSourceIds,
      excludedSourceIds,
      ...(storyPositionId ? { storyPositionId } : {}),
      ...(readerPositionId ? { readerPositionId } : {}),
      contextPreparationId: fresh.preview.preparation_id,
      contextFingerprint: fresh.preview.fingerprint,
    });
    if (outcome === 'context-stale') {
      setReferenceOpen(true);
      setReferenceNotice('参考资料在发送校验时发生了变化；已刷新预览，请检查后再次发送。');
      void refreshReference().then(() => {
        setReferenceNotice('参考资料在发送校验时发生了变化；已刷新预览，请检查后再次发送。');
      });
    }
  }

  return (
    <div className="flex shrink-0 flex-col gap-2">
      {chapterMismatch ? (
        <div
          role="status"
          data-testid="chapter-mismatch-notice"
          className="flex flex-wrap items-center gap-2 rounded-control bg-inset px-3 py-2 text-[12px] text-ink-2"
        >
          <span>这条任务绑定的是另一章，而你在看本章的蓝图：选一条再发，别把要求交给错的章。</span>
          {sessionForBrowsedChapter ? (
            <Button
              size="xs"
              variant="quiet"
              onClick={() => onSelectTask?.(sessionForBrowsedChapter.id)}
            >
              切到本章任务
            </Button>
          ) : null}
          <Button
            size="xs"
            variant="quiet"
            onClick={() => {
              if (!browsedChapterId) return;
              void createAndOpen(projectId, '未命名任务', browsedChapterId).then((created) => {
                if (created) onSessionCreated?.(created);
              });
            }}
          >
            新建本章会话
          </Button>
        </div>
      ) : null}
      {chapterOpen ? (
        <ChapterTaskPanel
          projectId={projectId}
          sessionId={sessionId}
          chapterId={session?.chapter_id ?? null}
          referencePreview={chapterReferencePreview}
          referenceState={chapterReferenceState}
          onRefreshReferences={refreshChapterReferences}
          onOpenDocument={onOpenDocument ?? NOOP_OPEN_DOCUMENT}
          onOpenBlueprint={onOpenBlueprint}
          onSessionCreated={onSessionCreated ?? NOOP_SESSION_CREATED}
          modelSummary={chapterModelSummary}
          showToggle={false}
        />
      ) : null}
      {taskBinding ? (
        <div role="status" aria-label="批次执行目标" className="flex flex-wrap items-center gap-2 rounded-control bg-accent-tint px-3 py-2 text-[12px] text-ink">
          <span>本条消息将登记到批次目标：{taskBinding.label}</span>
          <button
            type="button"
            className="rounded-full px-2 py-1 text-accent-ink hover:bg-hover"
            onClick={() => setTaskBinding(null)}
          >
            取消目标绑定
          </button>
        </div>
      ) : null}
      {selection ? (
        <p className="flex flex-wrap items-center gap-2 text-[11px] text-ink-3">
          <span className="rounded-chip bg-inset px-2 py-0.5">
            选段：{selection.path} 第 {selection.start + 1}–{selection.end} 字
          </span>
          <span className="max-w-[46ch] truncate">
            “{selection.text.slice(0, 40)}
            {selection.text.length > 40 ? '…' : ''}”
          </span>
          {selection.dirty ? <span className="text-orange">草稿未保存</span> : null}
          <span>随消息一起发送，Agent 只会读到这一段的引用</span>
        </p>
      ) : null}

      <div className="flex min-w-0 flex-col gap-1">
        {/* 入口在下面控制行的「＋」里；面板开着的时候就画在输入卡片上方。 */}
        {referenceOpen ? (
          <section
            id="composer-reference-panel"
            aria-label="本次参考资料详情"
            data-testid="context-reference-panel"
            className="flex max-h-56 min-w-0 flex-col gap-2 overflow-y-auto rounded-lg border border-line bg-surface p-2 text-[12px]"
          >
            <p className="text-ink-3">
              预览、发送和模型实际读取使用同一份材料版本。发送前若来源发生变化，会先更新清单并要求重新发送。
            </p>
            <label className="flex flex-wrap items-center gap-2 text-ink-2">
              故事时点（关系阶段与事件范围）
              <select
                aria-label="故事时点"
                value={storyPositionId}
                disabled={retryPending || positionsStatus !== 'ready'}
                onChange={(event) => {
                  const positionId = event.target.value;
                  setStoryPositionId(positionId);
                  void refreshReference(fixedSourceIds, excludedSourceIds, positionId);
                }}
                className="min-w-0 max-w-full rounded border border-line bg-inset px-2 py-1 text-ink disabled:opacity-50"
              >
                <option value="">未指定（不按故事时点筛阶段）</option>
                {storyPositions.map((position) => (
                  <option key={position.id} value={position.id}>
                    {position.ordinal === null ? position.label : `${position.ordinal} · ${position.label}`}
                  </option>
                ))}
              </select>
            </label>
            {positionsStatus === 'loading' ? <p role="status">正在读取故事时点…</p> : null}
            {positionsStatus === 'unauthorized' ? <p role="alert">需要登录才能读取故事时点。</p> : null}
            {positionsStatus === 'failed' ? <p role="alert">故事时点读取失败；可关闭并重新打开本面板重试。</p> : null}
            <label className="flex flex-wrap items-center gap-2 text-ink-2">
              读者披露位置（与故事发生时点分开）
              <select
                aria-label="读者披露位置"
                value={readerPositionId}
                disabled={retryPending || positionsStatus !== 'ready'}
                onChange={(event) => {
                  const positionId = event.target.value;
                  setReaderPositionId(positionId);
                  void refreshReference(fixedSourceIds, excludedSourceIds, storyPositionId, positionId);
                }}
                className="min-w-0 max-w-full rounded border border-line bg-inset px-2 py-1 text-ink disabled:opacity-50"
              >
                <option value="">未指定（沿用故事时点）</option>
                {storyPositions.map((position) => (
                  <option key={position.id} value={position.id}>
                    {position.ordinal === null ? position.label : `${position.ordinal} · ${position.label}`}
                  </option>
                ))}
              </select>
            </label>
            {staleReference ? (
              <p role="status" className="text-orange">任务要求、章节或选段已变化；旧预览已隐藏，请刷新查看当前范围。</p>
            ) : null}
            {referenceNotice ? <p role="status" className="text-orange">{referenceNotice}</p> : null}
            {currentReference?.status === 'loading' ? <p role="status">正在读取参考资料…</p> : null}
            {currentReference?.status === 'unauthorized' ? <p role="alert">需要登录才能查看参考资料。</p> : null}
            {currentReference?.status === 'refused' || currentReference?.status === 'failed' ? (
              <p role="alert">参考资料读取失败：{currentReference.detail || '请重试'}</p>
            ) : null}
            <button
              type="button"
              disabled={retryPending || sessionId === null || currentReference?.status === 'loading'}
              onClick={() => void refreshReference()}
              className="self-start rounded-full border border-line px-2.5 py-1 text-ink hover:bg-hover disabled:opacity-50"
            >
              {currentReference?.status === 'loading' ? '读取中…' : '刷新预览'}
            </button>
            {currentReference?.status === 'ready' && currentReference.preview ? (
              <>
                {/* 三段照 Figma 217 排：会进入的 / 被排除的 / 预算。
                    排除项只带类型、id 与理由 —— 判定理由不能写成内容摘要，
                    所以被排除那一栏**不画 excerpt**。 */}
                <section aria-label="会进入的" data-testid="reference-included">
                  <h4 className="font-medium text-ink-2">
                    会进入的 · {currentReference.preview.budget.selected_count} 条 ·{' '}
                    {currentReference.preview.budget.used_chars} 字
                  </h4>
                  <ul className="mt-1 space-y-1">
                    {currentReference.preview.manifest.filter((row) => row.selected).map((row) => {
                      const pinned = fixedSourceIds.includes(row.source_id);
                      const excluded = excludedSourceIds.includes(row.source_id);
                      const label = row.label || row.source_id;
                      return (
                        <li key={row.source_id} className="rounded-control border border-line p-2">
                          <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                            <strong className="max-w-full break-words font-medium text-ink">{label}</strong>
                            <span className="text-ink-3">{row.type}</span>
                            {pinned ? <span className="text-accent-ink">已固定</span> : null}
                          </div>
                          {row.path ? <span className="block break-all text-ink-3">{row.path}</span> : null}
                          {row.excerpt ? (
                            <p className="mt-1 whitespace-pre-wrap break-words text-ink-2">{row.excerpt}</p>
                          ) : null}
                          <div className="mt-1 flex flex-wrap gap-2">
                            <button
                              type="button"
                              aria-label={`${pinned ? '取消固定来源' : '固定来源'} ${label}`}
                              disabled={retryPending || currentReference.status === 'loading'}
                              onClick={() => toggleFixedSource(row.source_id)}
                              className="rounded-full border border-line px-2 py-0.5 text-ink-2 hover:bg-hover disabled:opacity-50"
                            >
                              {pinned ? '取消固定' : '固定来源'}
                            </button>
                            <button
                              type="button"
                              aria-label={`${excluded ? '取消排除来源' : '排除来源'} ${label}`}
                              disabled={retryPending || currentReference.status === 'loading'}
                              onClick={() => toggleExcludedSource(row.source_id)}
                              className="rounded-full border border-line px-2 py-0.5 text-ink-2 hover:bg-hover disabled:opacity-50"
                            >
                              {excluded ? '取消排除' : '排除来源'}
                            </button>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                  {currentReference.preview.manifest.some((row) => row.selected) ? null : (
                    <p className="mt-1 text-ink-3">这一次没有被纳入的材料。</p>
                  )}
                </section>

                <section aria-label="被排除的" data-testid="reference-excluded">
                  <h4 className="font-medium text-ink-2">
                    被排除的 · {currentReference.preview.manifest.filter((row) => !row.selected).length} 条
                  </h4>
                  <ul className="mt-1 space-y-1">
                    {currentReference.preview.manifest.filter((row) => !row.selected).map((row) => (
                      <li key={row.source_id} className="flex min-w-0 flex-col">
                        <span className="flex min-w-0 flex-wrap items-center gap-x-2">
                          <strong className="max-w-full break-words font-medium text-ink">{row.label || row.source_id}</strong>
                          <span className="text-ink-3">{row.type}</span>
                        </span>
                        <code className="break-all text-[10px] text-ink-3">{row.source_id}</code>
                        <span className="break-words text-orange">{row.omitted_reason || '未纳入'}</span>
                      </li>
                    ))}
                  </ul>
                  {currentReference.preview.manifest.some((row) => !row.selected) ? null : (
                    <p className="mt-1 text-ink-3">没有材料被排除。</p>
                  )}
                  <p className="mt-1 text-[11px] text-ink-3">排除项只带类型、id 与理由，不带正文。</p>
                </section>

                <section aria-label="预算" data-testid="reference-budget">
                  <h4 className="font-medium text-ink-2">预算</h4>
                  <p className="mt-1 text-ink-2">
                    {currentReference.preview.budget.used_chars} / {currentReference.preview.budget.max_chars} 字 ·{' '}
                    缺口 {currentReference.preview.coverage_gaps.length} 处 · 拒绝引用{' '}
                    {currentReference.preview.pins.refused.length} 条
                  </p>
                  {currentReference.preview.coverage_gaps.length ? (
                    <ul className="mt-1 list-disc space-y-0.5 pl-5 text-ink-2">
                      {currentReference.preview.coverage_gaps.map((gap, index) => (
                        <li key={`${gap.kind}-${index}`}>
                          <span className="font-medium">{gap.kind}</span>：{gap.detail}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-1 text-ink-3">后端没有报告覆盖缺口。</p>
                  )}
                  {currentReference.preview.pins.refused.length > 0 ? (
                    <p role="status" className="mt-1 text-orange">
                      {currentReference.preview.pins.refused.length} 条固定来源未被接受：
                      {currentReference.preview.pins.refused.map((item) => `${item.source_id}（${item.reason}）`).join('、')}
                    </p>
                  ) : null}
                </section>
              </>
            ) : null}
          </section>
        ) : null}
      </div>

      {/* 控制行只剩下一次说清楚的那几个控件（Figma 101/102）：＋ 菜单 / 任务类型 / 授权模式 /
          模型 / 字数 / 发送。解释只在选了“会改变结果的那一档”时出现。 */}
      <div className="flex flex-wrap items-center gap-2">
        {workflow !== '' ? (
          <span data-testid="workflow-hint" className="text-[11px] text-ink-3">
            {workflowHint}
          </span>
        ) : null}
        {mode !== 'ask' ? (
          <span data-testid="mode-hint" className={cn('text-[11px]', mode === 'full' ? 'text-orange' : 'text-ink-3')}>
            {hint}
          </span>
        ) : null}
      </div>

      {workflowNotice ? (
        <p role="alert" className="text-orange">
          {workflowNotice}
        </p>
      ) : null}

      <PromptBar
        leading={
          <div className="relative">
            <button
              type="button"
              aria-label="添加参考或章节任务"
              aria-expanded={moreOpen}
              aria-haspopup="menu"
              disabled={retryPending}
              onClick={() => setMoreOpen((open) => !open)}
              className="grid size-[26px] place-items-center rounded-full bg-field text-ink-2 hover:text-ink disabled:opacity-50"
            >
              <Plus className="size-3.5" aria-hidden />
            </button>
            {moreOpen ? (
              <div
                role="menu"
                aria-label="参考与章节"
                className="absolute bottom-8 left-0 z-30 w-48 rounded-lg border border-line bg-surface p-1 shadow-overlay"
              >
                <button
                  type="button"
                  role="menuitem"
                  aria-expanded={referenceOpen}
                  aria-controls="composer-reference-panel"
                  onClick={() => {
                    toggleReferencePanel();
                    setMoreOpen(false);
                  }}
                  className="flex w-full items-center gap-2 rounded-control px-2 py-1.5 text-left text-[12px] text-ink-2 hover:bg-hover hover:text-ink"
                >
                  本次参考资料
                  {currentReference?.status === 'ready' && currentReference.preview
                    ? ` · ${currentReference.preview.budget.selected_count} 条入包`
                    : ''}
                </button>
                <button
                  type="button"
                  role="menuitem"
                  aria-expanded={chapterOpen}
                  onClick={() => {
                    setChapterOpen((open) => !open);
                    setMoreOpen(false);
                  }}
                  className="flex w-full items-center gap-2 rounded-control px-2 py-1.5 text-left text-[12px] text-ink-2 hover:bg-hover hover:text-ink"
                >
                  本章任务
                </button>
              </div>
            ) : null}
          </div>
        }
        controls={
          <>
            <select
              aria-label="任务类型"
              value={workflow}
              disabled={retryPending}
              onChange={(event) => {
                const next = event.target.value as AgentWorkflow;
                // 选不上的那一档不许被选中：真实浏览器不会给出这个值，但 store 可以被任何东西驱动，
                // 这里再挡一次，免得「没有引用也能选局部重写」从别的路径进来。
                if (unavailableWorkflows.includes(next)) return;
                setWorkflow(next);
                setWorkflowNotice(null);
              }}
              className={cn(MENU_CLASS)}
            >
              {WORKFLOWS.map((item) => (
                <option
                  key={item.id || 'plain'}
                  value={item.id}
                  disabled={item.needsSelection !== undefined && unavailableWorkflows.includes(item.id)}
                >
                  {item.label}
                </option>
              ))}
            </select>
            <select
              aria-label="授权模式"
              value={session?.authorization_mode ?? 'ask'}
              disabled={retryPending || session === null}
              onChange={(event) => {
                if (sessionId) void setMode(projectId, sessionId, event.target.value as AuthorizationMode);
              }}
              className={cn(MENU_CLASS, session === null && 'opacity-50')}
            >
              {MODES.map((mode) => (
                <option key={mode.id} value={mode.id}>
                  {mode.label}
                </option>
              ))}
            </select>
          </>
        }
        value={sessionId ? draft : unboundDraft}
        onChange={(value) => {
          if (sessionId) setDraft(sessionId, value);
          else setUnboundDraft(value);
        }}
        onSubmit={send}
        contexts={selection ? [{ id: selection.documentId, label: selection.path }] : []}
        onRemoveContext={() => useDocumentsStore.getState().setSelection(activeDocumentId ?? '', null)}
        modelSummary={modelSummaryOf(settingsStatus, settings)}
        onOpenSettings={onOpenSettings}
        disabled={blocked !== null}
        disabledReason={blocked}
        submitting={submitting}
        retryPending={retryPending}
        focusToken={prefillToken}
        error={blocked === null && detail !== '' ? detail : null}
      />
    </div>
  );
}
