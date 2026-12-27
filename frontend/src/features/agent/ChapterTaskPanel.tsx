import { memo, useEffect, useMemo, useRef, useState } from 'react';

import { useAgentStore } from '../../state/agent';
import { useChapterReadVersions } from '../../state/chapterReadVersions';
import { useDocumentsStore } from '../../state/documents';
import type { ModelSummary } from '../../components/ui/PromptBar';
import type { AgentContextPreview } from '../../services/agent';
import {
  fetchChapters,
  fetchEntity,
  fetchStoryChapter,
  type StoryChapterRow,
  type StoryEntityRow,
} from '../../services/story';

type ReferenceState = 'idle' | 'loading' | 'preparing' | 'ready' | 'failed' | 'canceled' | 'unauthorized' | 'refused' | 'stale';
type LoadState = 'idle' | 'loading' | 'ready' | 'failed' | 'unauthorized';
type ChapterDetailState = LoadState | 'not-found' | 'refused';

export interface ChapterTaskPanelProps {
  projectId: string;
  sessionId: string | null;
  chapterId: string | null;
  referencePreview: AgentContextPreview | null;
  referenceState: ReferenceState;
  onRefreshReferences: () => void;
  onOpenDocument: (path: string) => void;
  /** 打开本章蓝图（B13）：面板只负责跳转，真正的编辑/采用在蓝图面。 */
  onOpenBlueprint?: (chapterId: string) => void;
  onSessionCreated: (sessionId: string) => void;
  modelSummary: ModelSummary;
  /** `false` = 调用方自己管开合（Figma 101 的「＋」菜单里那一项），这里只负责画内容。 */
  showToggle?: boolean;
}

type ChapterGoal = { id: string; text: string };

function goalsOf(contract: Record<string, unknown>): ChapterGoal[] {
  const raw = contract.goals;
  if (!Array.isArray(raw)) return [];
  return raw.flatMap((item) => {
    if (!item || typeof item !== 'object') return [];
    const goal = item as Record<string, unknown>;
    return typeof goal.text === 'string' && goal.text.trim()
      ? [{ id: typeof goal.id === 'string' ? goal.id : goal.text, text: goal.text }]
      : [];
  });
}

function referenceMessage(state: ReferenceState): string {
  switch (state) {
    case 'loading': return '正在读取本次参考资料…';
    case 'preparing': return '正在准备本次参考资料…';
    case 'canceled': return '参考资料准备已取消；可以重新准备。';
    case 'unauthorized': return '需要登录才能读取本次参考资料。';
    case 'refused': return '本次参考资料预览被拒绝；请检查章节或上下文状态。';
    case 'failed': return '本次参考资料读取失败；可重新刷新。';
    case 'stale': return '章节或写作上下文已变化；请刷新参考资料后再确认来源。';
    case 'idle': return '尚未预览本次参考资料。';
    case 'ready': return '本次参考资料预览当前有效。';
  }
}

function ChapterTaskPanelView({
  projectId,
  sessionId,
  chapterId,
  referencePreview,
  referenceState,
  onRefreshReferences,
  onOpenDocument,
  onOpenBlueprint,
  onSessionCreated,
  modelSummary,
  showToggle = true,
}: ChapterTaskPanelProps) {
  const [open, setOpen] = useState(false);
  const expanded = showToggle ? open : true;
  const [selectedChapterId, setSelectedChapterId] = useState(chapterId);
  const [chapters, setChapters] = useState<StoryChapterRow[]>([]);
  const [chaptersState, setChaptersState] = useState<LoadState>('idle');
  const [chapterDetail, setChapterDetail] = useState<(StoryChapterRow & { content: string }) | null>(null);
  const [detailState, setDetailState] = useState<ChapterDetailState>('idle');
  const [people, setPeople] = useState<Record<string, StoryEntityRow>>({});
  const [peopleFailed, setPeopleFailed] = useState(false);
  const [creating, setCreating] = useState(false);
  const [createFailed, setCreateFailed] = useState(false);
  const listRequest = useRef(0);
  const createAndOpen = useAgentStore((state) => state.createAndOpen);
  const sessions = useAgentStore((state) => state.sessions);
  const existingChapterSession = useMemo(() => {
    if (!selectedChapterId) return null;
    const matches = sessions.filter((row) => row.chapter_id === selectedChapterId && !row.archived);
    if (matches.length === 0) return null;
    return matches.sort((a, b) => (b.updated_at || '').localeCompare(a.updated_at || ''))[0];
  }, [sessions, selectedChapterId]);
  // 正文保存/候选采用结算后本节失效，面板据此重读正文与 revision。
  const readEpoch = useChapterReadVersions((state) =>
    state.epochFor(selectedChapterId ? { projectId, chapterId: selectedChapterId } : null),
  );

  useEffect(() => {
    setSelectedChapterId(chapterId);
  }, [sessionId, chapterId]);

  useEffect(() => {
    if (!expanded) return;
    const request = ++listRequest.current;
    let active = true;
    setChaptersState('loading');
    void fetchChapters(projectId).then((result) => {
      if (!active || request !== listRequest.current) return;
      if (result.kind !== 'ok') {
        setChaptersState(result.kind === 'unauthorized' ? 'unauthorized' : 'failed');
        return;
      }
      setChapters(result.chapters);
      useChapterReadVersions.getState().registerChapterPaths(
        projectId,
        result.chapters.map((row) => ({ chapterId: row.id, path: row.note_path })),
      );
      setChaptersState('ready');
    });
    return () => {
      active = false;
    };
  }, [expanded, projectId, sessionId]);

  useEffect(() => {
    if (!expanded || !selectedChapterId) {
      setChapterDetail(null);
      setDetailState('idle');
      setPeople({});
      setPeopleFailed(false);
      return;
    }
    let active = true;
    setChapterDetail(null);
    setDetailState('loading');
    setPeople({});
    setPeopleFailed(false);
    void fetchStoryChapter(projectId, selectedChapterId).then(async (result) => {
      if (!active) return;
      if (result.kind !== 'ok') {
        setDetailState(result.kind === 'unauthorized' ? 'unauthorized' : result.kind);
        return;
      }
      setChapterDetail(result.chapter);
      useChapterReadVersions.getState().registerChapterPaths(projectId, [
        { chapterId: result.chapter.id, path: result.chapter.note_path },
      ]);
      setDetailState('ready');
      const ids = [...new Set([
        ...(result.chapter.pov_entity_id ? [result.chapter.pov_entity_id] : []),
        ...result.chapter.participant_entity_ids,
      ])];
      const resolved = await Promise.all(ids.map(async (id) => [id, await fetchEntity(projectId, id)] as const));
      if (!active) return;
      const next: Record<string, StoryEntityRow> = {};
      let failed = false;
      for (const [id, entityResult] of resolved) {
        if (entityResult.kind === 'ok') next[id] = entityResult.entity;
        else failed = true;
      }
      setPeople(next);
      setPeopleFailed(failed);
    });
    return () => {
      active = false;
    };
  }, [expanded, projectId, selectedChapterId, readEpoch]);

  const selectedDetail = chapterDetail?.id === selectedChapterId ? chapterDetail : null;
  const chapterRow = useMemo(
    () => selectedDetail ?? chapters.find((row) => row.id === selectedChapterId) ?? null,
    [selectedDetail, chapters, selectedChapterId],
  );
  const goals = useMemo(() => (selectedDetail ? goalsOf(selectedDetail.contract) : []), [selectedDetail]);
  const localDraft = useDocumentsStore((state) =>
    chapterRow ? state.openDocuments.find((document) => document.path === chapterRow.note_path) ?? null : null,
  );
  const alreadyBound = Boolean(sessionId && chapterId && chapterId === selectedChapterId);
  const canOpenDocument = Boolean(chapterRow?.note_path);
  // 任务绑定的章与面板正在看的章可能不同：两个身份都要显示，预览不得冒充当前章有效。
  const viewingOtherChapter = Boolean(sessionId && chapterId && selectedChapterId && chapterId !== selectedChapterId);
  const boundChapterTitle = chapters.find((row) => row.id === chapterId)?.title ?? chapterId;
  const referenceText = viewingOtherChapter && referenceState === 'ready'
    ? '本次参考资料属于当前任务绑定的章节，不是正在查看的章节；不能当作本章有效来源。'
    : referenceMessage(referenceState);

  async function openOrCreateChapterSession(forceNew = false) {
    if (!selectedChapterId || !chapterRow || creating) return;
    if (!forceNew && alreadyBound) return;
    if (!forceNew && existingChapterSession && existingChapterSession.id !== sessionId) {
      setCreating(true);
      setCreateFailed(false);
      try {
        await useAgentStore.getState().openSession(projectId, existingChapterSession.id);
        onSessionCreated(existingChapterSession.id);
      } finally {
        setCreating(false);
      }
      return;
    }
    setCreating(true);
    setCreateFailed(false);
    const sessionTitle = `写作：${chapterRow.title}`;
    try {
      const createdId = await createAndOpen(projectId, sessionTitle, selectedChapterId);
      if (createdId) onSessionCreated(createdId);
      else setCreateFailed(true);
    } finally {
      setCreating(false);
    }
  }

  function togglePanel() {
    const next = !open;
    setOpen(next);
    if (next && sessionId && chapterId) onRefreshReferences();
  }

  function openChapterDocument() {
    if (chapterRow?.note_path) onOpenDocument(chapterRow.note_path);
  }

  let nextAction = '先选择本项目已有章节；章节正文仍可随时手工编辑。';
  if (chapterRow) {
    if (modelSummary.tone !== 'ok') {
      nextAction = '模型当前不可用；仍可打开文稿手工编辑，配置模型后再提交 Agent 任务。';
    } else if (localDraft?.dirty) {
      nextAction = '继续编辑本地未保存草稿；准备提交 Agent 前先保存文稿。';
    } else if (!selectedDetail?.content.trim()) {
      nextAction = '打开章节文稿开始手工写作，或先为本章创建 Agent 任务。';
    } else {
      nextAction = '可继续手工编辑章节，也可在输入区提交本章 Agent 任务。';
    }
  }

  return (
    <div className="min-w-0">
      {/* 调用方管开合时（Figma 101 的「＋」菜单），这里不再画一颗自己的开关 ——
          两颗开关同名是读屏的重复入口，而且其中一颗会落在输入卡片里，跟设计不符。 */}
      {showToggle ? (
        <button
          type="button"
          aria-expanded={open}
          aria-controls="chapter-task-panel"
          onClick={togglePanel}
          className="rounded-full px-2 py-1 text-left text-ui text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent"
        >
          本章任务{chapterRow ? ` · ${chapterRow.title}` : ''}
        </button>
      ) : null}
      {expanded ? (
        <section
          id="chapter-task-panel"
          tabIndex={-1}
          aria-label="本章任务详情"
          data-testid="chapter-task-panel"
          className="mt-1 flex max-h-64 min-w-0 flex-col gap-2 overflow-y-auto rounded-control border border-line bg-surface p-3 text-ui"
        >
          <div className="flex min-w-0 flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-end">
            <label className="flex min-w-0 flex-1 flex-col items-start gap-1 text-ink-2">
              章节
              <select
                aria-label="选择章节"
                value={selectedChapterId ?? ''}
                disabled={chaptersState !== 'ready'}
                onChange={(event) => setSelectedChapterId(event.target.value || null)}
                className="min-h-11 w-full min-w-0 max-w-full rounded-chip border border-line bg-inset px-2 py-1 text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50 sm:w-auto sm:flex-1"
              >
                <option value="">选择已有章节</option>
                {selectedChapterId && !chapters.some((row) => row.id === selectedChapterId) ? (
                  <option value={selectedChapterId}>{chapterDetail?.title ?? `章节 ${selectedChapterId}`}</option>
                ) : null}
                {chapters.map((row) => <option key={row.id} value={row.id}>{row.title}</option>)}
              </select>
            </label>
            <div className="flex min-w-0 flex-wrap gap-2">
              <button
                type="button"
                disabled={!chapterRow || alreadyBound || creating}
                onClick={() => void openOrCreateChapterSession(false)}
                className="min-h-11 min-w-0 max-w-full flex-1 rounded-control border border-line px-3 py-1.5 text-ink hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50 sm:flex-none"
              >
                {creating ? '正在打开任务…' : alreadyBound ? '当前任务已绑定此章' : sessionId ? '切换到此章任务' : '为此章新建任务'}
              </button>
              {chapterRow && existingChapterSession ? (
                <button
                  type="button"
                  disabled={creating}
                  onClick={() => void openOrCreateChapterSession(true)}
                  className="min-h-11 min-w-0 max-w-full flex-1 rounded-control border border-line px-3 py-1.5 text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50 sm:flex-none"
                >
                  新建本章对话
                </button>
              ) : null}
              <button
                type="button"
                disabled={!canOpenDocument}
                onClick={openChapterDocument}
                className="min-h-11 min-w-0 max-w-full flex-1 rounded-control border border-line px-3 py-1.5 text-ink hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50 sm:flex-none"
              >
                打开章节文稿
              </button>
              {onOpenBlueprint ? (
                <button
                  type="button"
                  disabled={!selectedChapterId}
                  onClick={() => { if (selectedChapterId) onOpenBlueprint(selectedChapterId); }}
                  className="min-h-11 min-w-0 max-w-full flex-1 rounded-control border border-line px-3 py-1.5 text-ink hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50 sm:flex-none"
                >
                  打开本章蓝图
                </button>
              ) : null}
            </div>
          </div>

          {chaptersState === 'loading' ? <p role="status">正在读取项目章节…</p> : null}
          {chaptersState === 'unauthorized' ? <p role="alert">需要登录才能读取项目章节。</p> : null}
          {chaptersState === 'failed' ? <p role="alert">项目章节读取失败；关闭并重新打开面板可重试。</p> : null}
          {chaptersState === 'ready' && chapters.length === 0 ? <p>项目中还没有可绑定的章节。</p> : null}
          {!chapterId && sessionId ? <p className="text-ink-3">当前任务未绑定章节。</p> : null}
          {!sessionId ? <p className="text-ink-3">尚未选择 Agent 任务；章节和文稿仍可手工使用。</p> : null}

          {selectedChapterId && detailState === 'loading' ? <p role="status">正在读取章节记录…</p> : null}
          {detailState === 'unauthorized' ? <p role="alert">需要登录才能读取章节记录。</p> : null}
          {detailState === 'not-found' ? <p role="alert">章节记录已不存在或不可见；可重新读取章节列表。</p> : null}
          {detailState === 'refused' ? <p role="alert">章节记录读取被拒绝；当前文稿入口仍可用。</p> : null}
          {detailState === 'failed' ? <p role="alert">章节记录读取失败；当前文稿入口仍可用。</p> : null}

          {chapterRow ? (
            <div className="flex min-w-0 flex-col gap-2 border-t border-line pt-2">
              {viewingOtherChapter ? (
                <p role="status" className="break-words text-orange">
                  当前任务绑定 {boundChapterTitle}，正在查看 {chapterRow.title}；下方参考资料仍属于绑定的任务章节。
                </p>
              ) : null}
              <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-1">
                <h2 className="min-w-0 break-words font-medium text-ink">{chapterRow.title}</h2>
                <span className="text-ink-3">章节状态：{chapterRow.status}</span>
              </div>
              <section aria-label="章节目标">
                <h3 className="font-medium text-ink-2">章节目标</h3>
            {!selectedDetail ? <p className="text-ink-3">章节合同尚未读取。</p> : goals.length ? (
                  <ul className="list-disc space-y-1 break-words pl-5 text-ink-2">
                    {goals.map((goal) => <li key={goal.id}>{goal.text}</li>)}
                  </ul>
                ) : (
                  <p className="text-ink-3">未设置章节目标；不会由模型代作者补造目标。</p>
                )}
              </section>
              {selectedDetail ? (
                <section aria-label="章节人物">
                  <h3 className="font-medium text-ink-2">人物</h3>
                  <p className="break-words text-ink-2">
                    视角人物：{selectedDetail.pov_entity_id
                      ? people[selectedDetail.pov_entity_id]?.name ?? selectedDetail.pov_entity_id
                      : '未指定'}
                  </p>
                  <p className="break-words text-ink-2">
                    参与人物：{selectedDetail.participant_entity_ids.length
                      ? selectedDetail.participant_entity_ids.map((id) => people[id]?.name ?? id).join('、')
                      : '未指定'}
                  </p>
                  {peopleFailed ? <p role="status" className="text-ink-3">部分人物名称读取失败，显示稳定 ID。</p> : null}
                </section>
              ) : null}
              <section aria-label="章节正文状态">
                <h3 className="font-medium text-ink-2">正文草稿</h3>
                {localDraft?.dirty ? (
                  <p role="status" className="text-orange">正文有未保存修改</p>
                ) : selectedDetail?.content.trim() ? (
                  <p className="text-ink-2">正文已有保存版本</p>
                ) : selectedDetail ? (
                  <p className="text-ink-3">尚无正文</p>
                ) : (
                  <p className="text-ink-3">正文状态尚未读取</p>
                )}
              </section>
              {createFailed ? <p role="alert">章节任务创建失败；原任务与草稿仍保留，可重试。</p> : null}
            </div>
          ) : selectedChapterId && detailState !== 'loading' ? (
            <p className="break-all text-ink-3">章节 ID：{selectedChapterId}</p>
          ) : null}

          <section aria-label="本次参考资料" className="min-w-0 border-t border-line pt-2">
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <h3 className="font-medium text-ink-2">本次参考资料</h3>
              <button
                type="button"
                disabled={!sessionId || referenceState === 'loading' || referenceState === 'preparing'}
                onClick={onRefreshReferences}
                className="min-h-8 rounded-full border border-line px-2 text-ink hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50"
              >
                {referenceState === 'loading' || referenceState === 'preparing' ? '准备中…' : '刷新'}
              </button>
            </div>
            <p role={referenceState === 'failed' || referenceState === 'unauthorized' || referenceState === 'refused' ? 'alert' : 'status'} className="mt-1 text-ink-3">
              {referenceText}
            </p>
            {referenceState === 'ready' && referencePreview ? (
              <>
                <p className="mt-1 text-ink-2">
                  {referencePreview.budget.selected_count} 条进入上下文；{referencePreview.manifest.length} 项来源记录
                </p>
                {referencePreview.manifest.length ? (
                  <ul className="mt-1 flex min-w-0 flex-col border-t border-line">
                    {referencePreview.manifest.slice(0, 20).map((source) => (
                      <li key={source.source_id} className="flex min-w-0 flex-wrap justify-between gap-x-3 gap-y-1 border-t border-line py-1.5">
                        <span className="min-w-0 flex-1 break-words text-ink-2">{source.label || source.source_id}</span>
                        <span className={source.selected ? 'shrink-0 text-green' : 'shrink-0 text-orange'}>
                          {source.selected ? '已纳入' : source.omitted_reason || '未纳入'}
                        </span>
                      </li>
                    ))}
                    {referencePreview.manifest.length > 20 ? (
                      <li className="py-1.5 text-ink-3">其余 {referencePreview.manifest.length - 20} 项在参考资料面板查看。</li>
                    ) : null}
                  </ul>
                ) : <p className="text-ink-3">当前预览没有来源记录。</p>}
                {referencePreview.coverage_gaps.length ? (
                  <p className="mt-1 text-orange">另有 {referencePreview.coverage_gaps.length} 项资料覆盖缺口。</p>
                ) : null}
              </>
            ) : null}
          </section>

          <section aria-label="下一步" className="min-w-0 border-t border-line pt-2">
            <h3 className="font-medium text-ink-2">下一步</h3>
            <p className="break-words text-ink-3">{nextAction}</p>
            <p className="break-words text-ink-3">模型：{modelSummary.label}</p>
          </section>
        </section>
      ) : null}
    </div>
  );
}

export const ChapterTaskPanel = memo(ChapterTaskPanelView);
