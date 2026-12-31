import { memo, useEffect, useMemo, useRef, useState } from 'react';

import { Xmark } from 'iconoir-react';
import { textStats } from '../../domain/markdown';
import { ChapterStatus } from '../chapters/ChapterStatus';
import { Button } from '../../components/ui/Button';
import { useAgentStore } from '../../state/agent';
import { ChapterNext } from '../chapters/ChapterNext';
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
  onClose?: () => void;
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
    case 'refused': return '无法预览参考资料，请检查所选章节和资料。';
    case 'failed': return '本次参考资料读取失败；可重新刷新。';
    case 'stale': return '章节或相关资料有变化，请刷新参考资料后再确认来源。';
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
  onClose,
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
    ? '这些参考资料来自任务所选的另一章，无法用于当前章节。'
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
      nextAction = '模型当前不可用。你仍可打开文稿写作，设置好模型后再让 AI 助手帮忙。';
    } else if (localDraft?.dirty) {
      nextAction = '草稿还没保存。可以继续写，发给 AI 助手前请先保存文稿。';
    } else if (!selectedDetail?.content.trim()) {
      nextAction = '打开文稿开始写作，或为本章新建对话，让 AI 助手帮忙。';
    } else {
      nextAction = '';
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
          className="mt-1 flex max-h-[min(22rem,40dvh)] min-w-0 flex-col gap-2 overflow-y-auto rounded-control border border-line bg-surface p-3 text-ui"
        >
          <div className="flex min-w-0 shrink-0 items-center gap-2">
            {chapterRow && <h2 className="sr-only">{chapterRow.title}</h2>}
            <select
              aria-label="选择章节"
              value={selectedChapterId ?? ''}
              disabled={chaptersState !== 'ready'}
              onChange={(event) => setSelectedChapterId(event.target.value || null)}
              className="h-8 w-full min-w-0 flex-1 truncate rounded-control border border-line bg-field px-2 text-ui font-medium text-ink pointer-coarse:min-h-11 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50"
            >
              <option value="">选择已有章节</option>
              {selectedChapterId && !chapters.some((row) => row.id === selectedChapterId) ? (
                <option value={selectedChapterId}>{chapterDetail?.title ?? `章节 ${selectedChapterId}`}</option>
              ) : null}
              {chapters.map((row) => <option key={row.id} value={row.id}>{row.title}</option>)}
            </select>
            {chapterRow && <ChapterStatus status={chapterRow.status} />}
            {onClose && <Button aria-label="关闭章节面板" size="xs" variant="quiet" onClick={onClose}
              className="shrink-0 px-1 text-ink-2"><Xmark aria-hidden className="size-4" /></Button>}
          </div>
          <div className="flex min-w-0 shrink-0 flex-wrap items-center gap-1">
            {!alreadyBound && <Button size="xs" variant="secondary" disabled={!chapterRow || creating}
              onClick={() => void openOrCreateChapterSession(false)}>
              {creating ? '正在打开任务…' : sessionId ? '切换到此章任务' : '为此章新建任务'}
            </Button>}
            <Button size="xs" variant="quiet" disabled={!canOpenDocument} aria-label="打开章节文稿" onClick={openChapterDocument}>
              打开正文
            </Button>
            {onOpenBlueprint && <Button size="xs" variant="quiet" disabled={!selectedChapterId} aria-label="打开本章蓝图"
              onClick={() => { if (selectedChapterId) onOpenBlueprint(selectedChapterId); }}>本章蓝图</Button>}
            {chapterRow && existingChapterSession && <Button size="xs" variant="quiet" disabled={creating}
              onClick={() => void openOrCreateChapterSession(true)}>新建本章对话</Button>}
          </div>

          {chaptersState === 'loading' ? <p role="status">正在读取项目章节…</p> : null}
          {chaptersState === 'unauthorized' ? <p role="alert">需要登录才能读取项目章节。</p> : null}
          {chaptersState === 'failed' ? <p role="alert">项目章节读取失败；关闭并重新打开面板可重试。</p> : null}
          {chaptersState === 'ready' && chapters.length === 0 ? <p>项目中还没有可选章节。</p> : null}
          {!chapterId && sessionId ? <p className="text-ink-3">当前任务尚未选择章节。</p> : null}
          {!sessionId ? <p className="text-ink-3">还没有选择对话。你可以随时打开章节和文稿写作。</p> : null}

          {selectedChapterId && detailState === 'loading' ? <p role="status">正在读取章节记录…</p> : null}
          {detailState === 'unauthorized' ? <p role="alert">需要登录才能读取章节记录。</p> : null}
          {detailState === 'not-found' ? <p role="alert">章节记录已不存在或不可见；可重新读取章节列表。</p> : null}
          {detailState === 'refused' ? <p role="alert">章节记录读取被拒绝；当前文稿入口仍可用。</p> : null}
          {detailState === 'failed' ? <p role="alert">章节记录读取失败；当前文稿入口仍可用。</p> : null}

          {chapterRow ? (
            <div className="flex min-w-0 shrink-0 flex-col gap-2 border-t border-line pt-2">
              {viewingOtherChapter ? (
                <p role="status" className="break-words text-orange">
                  你正在查看「{chapterRow.title}」。下方资料对应的是任务所选的「{boundChapterTitle}」。
                </p>
              ) : null}
              <section aria-label="章节正文状态" className="text-meta">
                {localDraft?.dirty ? (
                  <p role="status" className="text-orange">正文有未保存修改</p>
                ) : selectedDetail?.content.trim() ? (
                  <p className="flex flex-wrap items-center justify-between gap-1 text-ink-2">
                    <span>正文已有保存版本</span>
                    <span className="tabular-nums">{textStats(selectedDetail.content).characters} 字</span>
                  </p>
                ) : selectedDetail ? (
                  <p className="text-ink-3">尚无正文</p>
                ) : (
                  <p className="text-ink-3">正文状态尚未读取</p>
                )}
              </section>
              <ChapterNext projectId={projectId} chapterId={chapterRow.id} title={chapterRow.title}
                revisionId={chapterRow.current_revision_id} onDraftFocused={showToggle ? () => setOpen(false) : onClose} />
              <details className="min-w-0 border-t border-line pt-2">
                <summary className="cursor-pointer text-ink-2">章节目标与人物{goals.length ? ' · ' + goals.length + ' 项目标' : ''}</summary>
                <section aria-label="章节目标" className="mt-2">
                  {!selectedDetail ? <p className="text-ink-3">暂未读到章节目标。</p> : goals.length ? (
                    <ul className="list-disc space-y-1 break-words pl-5 text-ink-2">
                      {goals.map((goal) => <li key={goal.id}>{goal.text}</li>)}
                    </ul>
                  ) : (
                    <p className="text-ink-3">未设置章节目标。你可以在本章蓝图中填写。</p>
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
                    {peopleFailed ? <p role="status" className="text-ink-3">部分人物姓名暂时无法显示，已用编号代替。</p> : null}
                  </section>
                ) : null}
              </details>
              {createFailed ? <p role="alert">章节任务创建失败；原任务与草稿仍保留，可重试。</p> : null}
            </div>
          ) : selectedChapterId && detailState !== 'loading' ? (
            <p className="break-all text-ink-3">章节编号：{selectedChapterId}</p>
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
                  {referencePreview.budget.selected_count} 条将供助手参考，共有 {referencePreview.manifest.length} 项来源记录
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
                  <p className="mt-1 text-orange">另有 {referencePreview.coverage_gaps.length} 项资料待补充。</p>
                ) : null}
              </>
            ) : null}
          </section>

          {nextAction && <section aria-label="下一步" className="min-w-0 border-t border-line pt-2">
            <h3 className="font-medium text-ink-2">下一步</h3>
            <p className="break-words text-ink-3">{nextAction}</p>
            <p className="break-words text-ink-3">模型：{modelSummary.label}</p>
          </section>}
        </section>
      ) : null}
    </div>
  );
}

export const ChapterTaskPanel = memo(ChapterTaskPanelView);
