import { useEffect, useState } from 'react';
import { NavArrowRight } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { useAgentStore } from '../../state/agent';
import { BlueprintAgentActions } from './BlueprintAgentActions';
import { BlueprintEditor } from './BlueprintEditor';
import { BlueprintHistory } from './BlueprintHistory';
import { BlueprintProposalReview } from './BlueprintProposalReview';
import { ChapterWorkflowPanel } from './ChapterWorkflowPanel';
import { ChapterReviewBody } from '../agent/ChapterReviewReport';
import { WorkflowSourceSelection } from './WorkflowSourceSelection';
import { blueprintEditorIdentity, editorDraftDirty, useEditorDrafts } from './editorDrafts';
import { chapterNotePath, chapterTitleFromInput, newOperationId } from './chapterPreparation';
import { fetchDocumentOperation } from '../../services/documents';
import { createStoryChapter } from '../../services/story';
import { useBlueprintStore } from './state';
import {
  chapterIdOfScope,
  isBookScope,
  type BlueprintAlignment,
  type BlueprintChapterSummary,
  type ChapterBlueprintContent,
  type BookBlueprintContent,
  type BlueprintContent,
} from './types';

/**
 * 蓝图工作区（B06）。
 *
 * 这一版只交付**读取**：全书蓝图恒在（空项目也是空态，而不是「没有这个页面」）、真实章节
 * 目录、每条的真实 alignment、以及加载/失败/需要登录/不存在四种可见状态。手工编辑、AI 提案
 * 和采用历史是 B07；**不在这里画假按钮** —— 没有后端对应接口的按钮等于告诉作者「已经接线」。
 */

const ALIGNMENT_WORDS: Record<BlueprintAlignment, string> = {
  empty: '尚未开始',
  adopted: '已采用',
  'external-change': '其他入口已改动，采用关系需重新比较',
  legacy: '旧章规划（未采用）',
};

function alignmentClass(alignment: BlueprintAlignment): string {
  if (alignment === 'adopted') return 'text-green';
  if (alignment === 'external-change') return 'text-orange';
  return 'text-ink-3';
}

function BookFields({ content }: { content: BookBlueprintContent }) {
  const rows: { label: string; value: string }[] = [
    { label: '创作前提', value: content.premise },
    { label: '主题', value: content.themes },
    { label: '故事梗概', value: content.synopsis },
    { label: '整体结构', value: content.structure },
    { label: '风格要求', value: content.style_requirements },
    { label: '作者备注', value: content.author_notes },
  ];
  return (
    <>
      <dl className="mt-3 grid gap-2 sm:grid-cols-2" data-testid="book-blueprint-fields">
        {rows.map((row) => (
          <div key={row.label} className="rounded-control border border-line p-2">
            <dt className="text-ui font-medium text-ink-2">{row.label}</dt>
            <dd className="mt-1 break-words text-ui text-ink">{row.value || '未填写'}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-2 text-ui text-ink-3">
        资料引用 {content.references.length} 条 · 故事线规划 {content.thread_plans.length} 条 · 章节备注{' '}
        {content.chapter_notes.length} 条
      </p>
    </>
  );
}

function ChapterFields({ content }: { content: ChapterBlueprintContent }) {
  return (
    <div className="mt-3 grid gap-2" data-testid="chapter-blueprint-fields">
      <section className="rounded-control border border-line p-2">
        <h3 className="text-ui font-medium text-ink-2">本章目标</h3>
        {content.goals.length ? (
          <ul className="mt-1 list-disc space-y-1 break-words pl-5 text-ui text-ink">
            {content.goals.map((goal) => <li key={goal.id}>{goal.text}</li>)}
          </ul>
        ) : (
          <p className="mt-1 text-ui text-ink-3">未设置目标；不会由模型代作者补造。</p>
        )}
      </section>
      <section className="rounded-control border border-line p-2">
        <h3 className="text-ui font-medium text-ink-2">走向说明</h3>
        <p className="mt-1 break-words text-ui text-ink">{content.direction || '未填写'}</p>
      </section>
      <section className="rounded-control border border-line p-2">
        <h3 className="text-ui font-medium text-ink-2">提纲 / 情节节拍</h3>
        {content.outline.length ? (
          <ol className="mt-1 list-decimal space-y-1 break-words pl-5 text-ui text-ink">
            {content.outline.map((beat) => <li key={beat.id}>{beat.text}</li>)}
          </ol>
        ) : (
          <p className="mt-1 text-ui text-ink-3">未填写</p>
        )}
      </section>
      <section className="rounded-control border border-line p-2">
        <h3 className="text-ui font-medium text-ink-2">冲突与情绪要求</h3>
        <p className="mt-1 break-words text-ui text-ink">{content.conflict_and_emotion || '未填写'}</p>
      </section>
      <p className="text-ui text-ink-3">
        视角人物 {content.pov_entity_id ?? '未指定'} · 出场人物 {content.participant_entity_ids.length} 人 · 资料引用{' '}
        {content.references.length} 条 · 故事线规划 {content.thread_plans.length} 条
      </p>
    </div>
  );
}

function ContentFields({ content }: { content: BlueprintContent }) {
  return content.kind === 'book'
    ? <BookFields content={content} />
    : <ChapterFields content={content} />;
}

function ChapterRow({
  chapter,
  onOpen,
  onOpenDocument,
}: {
  chapter: BlueprintChapterSummary;
  onOpen: () => void;
  onOpenDocument: (path: string) => void;
}) {
  return (
    <li className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 border-t border-line py-2 first:border-t-0">
      <button
        type="button"
        className="min-h-8 min-w-0 flex-1 truncate rounded-control px-2 text-left text-ui text-ink hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        onClick={onOpen}
      >
        {chapter.title}
      </button>
      <span className={`shrink-0 text-ui ${alignmentClass(chapter.alignment)}`}>
        {ALIGNMENT_WORDS[chapter.alignment]}
      </span>
      <Button
        size="xs"
        variant="quiet"
        disabled={!chapter.note_path}
        onClick={() => { if (chapter.note_path) onOpenDocument(chapter.note_path); }}
      >
        打开正文
      </Button>
    </li>
  );
}

export function BlueprintWorkspace({
  projectId,
  sessionId = null,
  onOpenDocument,
  onOpenStory,
}: {
  projectId: string;
  /** 当前 Agent 会话；没有会话时仍可手工编辑蓝图，只是不能预填请求。 */
  sessionId?: string | null;
  onOpenDocument: (path: string) => void;
  /** 引用与故事线跳到**既有**管理面（故事资料/图谱），蓝图不另起一套。 */
  onOpenStory?: (section: 'story' | 'graph') => void;
}) {
  const composerDraft = useAgentStore((state) => (sessionId ? state.drafts[sessionId] ?? '' : ''));
  const authorSource = useAgentStore((state) => state.authorWorkflowSource);
  const authorSourceKey = authorSource
    ? `${String(authorSource.kind ?? '')}:${String(
      authorSource.candidate_id ?? authorSource.run_id ?? authorSource.blueprint_revision_id ?? '',
    )}`
    : null;
  const scopeKey = useBlueprintStore((state) => state.scopeKey);
  const current = useBlueprintStore((state) => state.current);
  const currentStatus = useBlueprintStore((state) => state.currentStatus);
  const currentDetail = useBlueprintStore((state) => state.currentDetail);
  const chapters = useBlueprintStore((state) => state.chapters);
  const chaptersStatus = useBlueprintStore((state) => state.chaptersStatus);
  const chaptersDetail = useBlueprintStore((state) => state.chaptersDetail);
  const nextCursor = useBlueprintStore((state) => state.nextCursor);
  const loadCurrent = useBlueprintStore((state) => state.loadCurrent);
  const loadChapters = useBlueprintStore((state) => state.loadChapters);
  const [draftTitle, setDraftTitle] = useState('');
  const [createMessage, setCreateMessage] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  // 项目切换：默认回到全书蓝图并重读目录。**同一项目内**再进入（例如从任务面板
  // 深链到某一章）时，不把作者已经选定的作用域覆盖回全书。
  useEffect(() => {
    const state = useBlueprintStore.getState();
    if (state.projectId !== projectId) {
      void loadCurrent(projectId, 'book');
      void loadChapters(projectId, null);
      return;
    }
    void loadCurrent(projectId, state.scopeKey);
  }, [projectId, loadChapters, loadCurrent]);

  const heading = isBookScope(scopeKey) ? '全书蓝图' : '章节蓝图';
  const chapterId = chapterIdOfScope(scopeKey);

  /**
   * 新建章节（B07）：复用现有章创建服务（ChapterDocumentAdapter/DocumentService），带
   * operation_id，默认空章 planned。结果未知时**不重发**：先刷新章节目录看它是否已经建好。
   */
  const createChapter = async () => {
    const title = chapterTitleFromInput(draftTitle);
    const notePath = chapterNotePath(title, chapters.map((row) => row.note_path));
    const operationId = newOperationId();
    setCreating(true);
    setCreateMessage(null);
    const result = await createStoryChapter(projectId, {
      title,
      note_path: notePath,
      operation_id: operationId,
    });
    setCreating(false);
    if (result.kind === 'ok') {
      setDraftTitle('');
      await loadChapters(projectId, null);
      // 一次就拿到真实 chapter_id，并直接打开它的蓝图（不弹第二套「计划章节」身份）。
      await loadCurrent(projectId, `chapter:${result.chapter.id}`);
      setCreateMessage(`已新建章节「${result.chapter.title}」（${result.chapter.note_path}）并打开本章蓝图；它是空章，目标可留空。`);
      return;
    }
    if (result.kind === 'unknown-outcome') {
      // 结果未知先查**原 operation 的回执**（只读）：不再 POST 一次，也不凭猜测说建没建。
      const receipt = await fetchDocumentOperation(projectId, operationId);
      // 目录用这次读到的**返回值**：并发读取会跳过迟到的 set，不能等 store 落地再猜。
      const rows = await loadChapters(projectId, null);
      if (receipt.kind === 'ok' && receipt.status === 'applied') {
        // 回执说已经落下了：按**发出去的那条 note_path** 在真实目录里认回这一章。
        const created = rows.find((row) => row.note_path === notePath);
        if (created) {
          setDraftTitle('');
          await loadCurrent(projectId, created.scope_key);
          setCreateMessage(`新建回执显示已经建好「${created.title}」（${created.note_path}）；已打开它的蓝图，不要重复创建。`);
          return;
        }
        setCreateMessage('新建回执显示已经建好，但目录里还没读到它；重新读取目录后再打开，不要重复创建。');
        return;
      }
      if (receipt.kind === 'ok' && receipt.status === 'failed') {
        setCreateMessage(
          `上一次新建没有建成功${receipt.errorCode ? `（${receipt.errorCode}）` : ''}；可以换一个标题或路径重试。`,
        );
        return;
      }
      setCreateMessage('新建结果未知；已重新读取章节目录与操作回执，请确认是否已经建好，不要重复创建。');
      return;
    }
    setCreateMessage(result.kind === 'refused'
      ? `新建章节被拒绝：${result.message}`
      : result.kind === 'unauthorized'
        ? '需要登录才能新建章节。'
        : '新建章节失败；可以换一个标题重试。');
  };

  const copyProposalToEdit = async (content: BlueprintContent): Promise<string | null> => {
    if (!current) return '蓝图尚未读取完成；稍后再试。';
    const identity = blueprintEditorIdentity(projectId, scopeKey);
    const drafts = useEditorDrafts.getState();
    const existing = drafts.read(identity);
    if (existing && editorDraftDirty(existing)) {
      return '本地还有未保存的蓝图修改；先保存或放弃，再把提案复制成手工副本。';
    }
    drafts.seed(identity, {
      content,
      baseContentHash: current.content_hash,
      baseAdoptedRevisionId: current.adopted_revision_id,
    }, { replace: true });
    return null;
  };

  return (
    <section aria-label="蓝图" className="flex min-w-0 flex-col gap-3 rounded-window bg-surface p-3 shadow-card" data-testid="blueprint-workspace">
      <header className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 className="text-title font-semibold text-ink">{heading}</h2>
        {current ? (
          <span className={`text-ui ${alignmentClass(current.alignment)}`}>
            {ALIGNMENT_WORDS[current.alignment]}
          </span>
        ) : null}
        <span className="text-ui text-ink-3">
          {isBookScope(scopeKey) ? '项目级规划，随项目切换' : `章节 ${chapterId}`}
        </span>
      </header>

      {currentStatus === 'loading' ? (
        <p role="status" className="text-ui text-ink-3">正在读取蓝图…</p>
      ) : null}
      {currentStatus === 'failed' ? (
        <div role="alert" className="rounded-control bg-inset p-2 text-ui text-red">
          <p>蓝图读取失败：{currentDetail}</p>
          <Button className="mt-2" size="sm" variant="quiet" onClick={() => { void loadCurrent(projectId, scopeKey); }}>
            重新读取蓝图
          </Button>
        </div>
      ) : null}
      {currentStatus === 'unauthorized' ? (
        <p role="alert" className="rounded-control bg-inset p-2 text-ui text-ink-2">{currentDetail}</p>
      ) : null}
      {currentStatus === 'not-found' ? (
        <p role="alert" className="rounded-control bg-inset p-2 text-ui text-ink-2">{currentDetail}</p>
      ) : null}

      {current ? (
        <>
          {currentStatus === 'empty' ? (
            <p className="text-ui text-ink-3">
              {isBookScope(scopeKey)
                ? '这个项目还没有写过全书蓝图；下面是空态，不是错误。'
                : '本章还没有规划；旧章的既有目标会原样显示。'}
            </p>
          ) : null}
          <ContentFields content={current.content} />
          {current.diagnostics.length ? (
            <ul role="status" aria-label="蓝图诊断" className="rounded-control bg-inset p-2 text-ui text-orange">
              {current.diagnostics.map((item) => (
                <li key={`${item.code}:${item.index ?? ''}`}>{item.detail ?? item.code}</li>
              ))}
            </ul>
          ) : null}
          <BlueprintEditor
            projectId={projectId}
            current={current}
            chapters={chapters.map((row) => ({ id: row.chapter_id, title: row.title }))}
            onOpenStory={onOpenStory}
            onRefresh={() => { void loadCurrent(projectId, scopeKey); }}
          />
          {/* 流程机器（提案 / 采用 / 历史）收进一个分组：规范 §6.3 要的是"内容在前"。
              这里先做**分组淡化**而不是折叠 —— 折叠会让 `blueprint-*-recovery` 三支浏览器
              spec 点不到组内控件，那要同批改 spec，另立一项。 */}
          {/* 流程机器默认收起（规范 §6.3）：状态条只说事实，展开才是提案 / 采用 / 历史。
              诊断留在外面 —— 它是当前内容的警告，属于"有事要说"，不该被折叠藏起来。 */}
          <details className="group rounded-card bg-inset">
            <summary
              aria-label="版本与提案"
              className="flex cursor-pointer list-none items-center gap-2 rounded-card px-3 py-2 text-ui text-ink-3 hover:bg-hover"
            >
              <span className="font-mono text-meta">
                规划版本 {current.content_hash.slice(0, 12)} ·{' '}
                {current.adopted_revision_id
                  ? `采用版本 ${current.adopted_revision_id}`
                  : '尚未采用任何版本'}
                {current.chapter_revision_id ? ` · 正文版本 ${current.chapter_revision_id}` : ''}
              </span>
              <span className="flex-1" />
              <span className="shrink-0 text-ink-2">版本与提案</span>
              <NavArrowRight aria-hidden className="size-3 shrink-0 transition-transform group-open:rotate-90" />
            </summary>
            <div className="flex min-w-0 flex-col gap-3 p-2">
          <BlueprintAgentActions
            scopeKey={scopeKey}
            sessionId={sessionId}
            currentDraft={composerDraft}
            onPrefill={(text) => {
              if (sessionId) useAgentStore.getState().setDraft(sessionId, text);
            }}
          />
          <BlueprintProposalReview
            projectId={projectId}
            scopeKey={scopeKey}
            current={current}
            onCopyToEdit={copyProposalToEdit}
            onRefresh={() => { void loadCurrent(projectId, scopeKey); }}
          />
          <BlueprintHistory
            projectId={projectId}
            scopeKey={scopeKey}
            current={current}
            onRefresh={() => { void loadCurrent(projectId, scopeKey); }}
          />
          </div>
          </details>
          {chapterId ? (
            <WorkflowSourceSelection
              projectId={projectId}
              chapterId={chapterId}
              adoptedRevisionId={current.adopted_revision_id}
              blueprintHash={current.content_hash}
              bookRevisionId={current.target_ref.book_revision_id}
              bookHash={current.target_ref.book_hash}
              baseRevisionId={current.chapter_revision_id}
              currentDraft={composerDraft}
              selectedKey={authorSourceKey}
              onSelect={(source) => { useAgentStore.getState().setAuthorWorkflowSource(source); }}
              onPrefill={(text) => {
                if (sessionId) useAgentStore.getState().setDraft(sessionId, text);
              }}
            />
          ) : null}
          {chapterId ? (
            <ChapterWorkflowPanel projectId={projectId} chapterId={chapterId} />
          ) : null}
          {chapterId ? (
            // B07：审稿可读主体是**共享 body**，蓝图面与旧对话入口同一份取数/状态/CAS。
            <ChapterReviewBody projectId={projectId} chapterId={chapterId} refreshKey={scopeKey} />
          ) : null}
        </>
      ) : null}

      <section aria-label="章节目录" className="rounded-control border border-line p-2">
        <h3 className="text-ui font-semibold text-ink">章节目录</h3>
        <div className="mt-1 flex flex-wrap items-end gap-2">
          <label className="flex min-w-0 flex-1 flex-col gap-1 text-meta text-ink-3">
            新建章节标题
            <input
              type="text"
              aria-label="新建章节标题"
              className="h-9 min-w-0 rounded-control border border-dashed border-line-strong bg-surface px-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              value={draftTitle}
              onChange={(event) => setDraftTitle(event.currentTarget.value)}
            />
          </label>
          <Button size="sm" variant="accent" disabled={creating} onClick={() => { void createChapter(); }}>
            {creating ? '正在新建…' : '新建章节并打开蓝图'}
          </Button>
        </div>
        {createMessage ? <p role="status" className="mt-1 text-ui text-ink-2">{createMessage}</p> : null}
        {chaptersStatus === 'loading' ? <p role="status" className="mt-1 text-ui text-ink-3">正在读取章节…</p> : null}
        {chaptersStatus === 'failed' ? (
          <div role="alert" className="mt-1 text-ui text-red">
            <p>章节目录读取失败：{chaptersDetail}</p>
            <Button className="mt-1" size="sm" variant="quiet" onClick={() => { void loadChapters(projectId, null); }}>
              重新读取章节目录
            </Button>
          </div>
        ) : null}
        {chaptersStatus === 'unauthorized' || chaptersStatus === 'not-found' ? (
          <p role="alert" className="mt-1 text-ui text-ink-2">{chaptersDetail}</p>
        ) : null}
        {chaptersDetail && chaptersStatus === 'loading' ? (
          <p role="status" className="mt-1 text-ui text-orange">{chaptersDetail}</p>
        ) : null}
        {chaptersStatus === 'empty' ? (
          <p className="mt-1 text-ui text-ink-3">项目中还没有章节；全书蓝图仍可编辑与采用。</p>
        ) : null}
        {chapters.length ? (
          <ul className="mt-1">
            {chapters.map((chapter) => (
              <ChapterRow
                key={chapter.chapter_id}
                chapter={chapter}
                onOpen={() => { void loadCurrent(projectId, chapter.scope_key); }}
                onOpenDocument={onOpenDocument}
              />
            ))}
          </ul>
        ) : null}
        {nextCursor ? (
          <Button
            className="mt-2"
            size="sm"
            variant="quiet"
            onClick={() => { void loadChapters(projectId, nextCursor); }}
          >
            加载更多章节
          </Button>
        ) : null}
      </section>
    </section>
  );
}
