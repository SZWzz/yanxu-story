import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useRef, useState } from 'react';

import { WarningTriangle } from 'iconoir-react';

import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { Button } from '../../components/ui/Button';
import { useDismissibleMenu } from '../../lib/useDismissibleMenu';
import { cn } from '../../lib/utils';
import {
  deliveryCoverPreviewUrl,
  fetchWordCount,
  listDeliveryCovers,
  uploadDeliveryCover,
  type DeliveryCoverOption,
  type DeliveryIssue,
  type WordCountReport,
} from '../../services/delivery';
import { fetchChapters, type StoryChapterRow } from '../../services/story';
import { storyChapterStatusLabel } from '../story/storyLabels';
import { DeliveryHistoryRow } from './DeliveryHistoryRow';
import { useDeliveryStore } from '../../state/delivery';
import { ChapterStatusAction } from '../chapters/ChapterStatusAction';
import { AuditReport } from '../chapters/AuditReport';
import { useChapterActions } from '../chapters/ChapterActions';

/**
 * 交付入口 (T18 第 4 步): preflight, the author's own 生成 action, and the list of
 * artifacts the server already produced.
 *
 * The panel never links to a file path: the download route is what re-checks that the
 * artifact belongs to this project and sits inside `<vault>/.storyide/deliveries/`.
 */

// 2026-11-24 创作者缺失功能 1：投稿/给编辑要 epub 与 docx；txt 兼容网文平台。
const FORMATS = ['markdown', 'html', 'txt', 'epub', 'docx'];

const ISSUE_TITLE: Record<string, string> = {
  no_chapters: '还没有可交付的章节',
  chapter_not_completed: '有章节还没标成已完成',
  chapter_content_missing: '有章节的正文无法读取',
  stale_result: '有生成结果需要核对',
  blocking_finding: '有审阅问题需要处理',
};

function preflightIssueCount(issues: DeliveryIssue[]): number {
  return issues.length;
}

function issueGroupTitle(code: string, issues: DeliveryIssue[]): string {
  const title = ISSUE_TITLE[code] ?? '有一项预检问题需要处理';
  return issues.length > 1 ? `${title} · ${issues.length}` : title;
}

function issueDetail(issue: DeliveryIssue, chapter?: { title: string; status: string }): string {
  if (issue.code === 'blocking_finding' || issue.code === 'stale_result') {
    const scope = issue.scope === 'unknown' ? '范围未确认，请核对来源'
      : issue.scope === 'book' ? '涉及全书' : (issue.chapter_ids?.length ?? 0) > 1 ? '涉及多章' : '';
    const fallback = issue.status === 'outcome_unknown' ? '生成结果待确认'
      : issue.code === 'stale_result' ? '请核对已过期的生成结果' : '请先处理审稿中标为必须解决的问题';
    return [chapter?.title || issue.chapter_title, scope, issue.message?.trim() || fallback].filter(Boolean).join(' · ');
  }
  if (chapter) {
    const status = storyChapterStatusLabel(issue.status ?? chapter.status);
    return status ? `${chapter.title} · 当前状态：${status}` : chapter.title;
  }
  if (issue.message?.trim()) return issue.message;
  if (issue.note_path) return issue.note_path;
  if (issue.code === 'no_chapters') return '还没有任何章节，请先创建章节再生成交付文件。';
  if (issue.code === 'chapter_content_missing') return '检查对应章节文稿是否存在并且可以读取。';
  return '请检查相关内容，处理后重新检查交付条件。';
}

function issueKeyFor(issue: DeliveryIssue, index: number) {
  return issue.code + '-' + (issue.finding_id || issue.run_id || issue.candidate_id || issue.chapter_id || index);
}

/** `41 KB`：作者看的是"这份有多大"，不是"有多少字节"。 */
export function DeliveryPanel({
  projectId,
  projectName,
  onOpenDocument,
  onOpenBlueprint,
  onOpenBlueprintBook,
  onOpenTask,
  docked = false,
}: {
  projectId: string;
  projectName?: string;
  onOpenDocument?: (path: string) => void;
  /** 预检问题反向定位到问题章蓝图（B13）：交付不新增阻断规则，只是多一条就近入口。 */
  onOpenBlueprint?: (chapterId: string) => void;
  /**
   * `no_chapters` 时的就近入口：把作者送到全书蓝图，那里才有「新建章节」。
   * 没有它，预检只说"请先创建章节"，面板上却没有地方可去（2026-11-22 审计 P2-1）。
   */
  onOpenBlueprintBook?: () => void;
  /** 回到任务对话查看和处理待审提案。 */
  onOpenTask?: () => void;
  /** 停靠在右侧 Dock 时隐藏页面自己的标题，避免与 Dock 标签重复。 */
  docked?: boolean;
}) {
  const actions = useChapterActions();
  const openBookTask = actions?.projectId === projectId ? actions.openBookTask : undefined;
  const preview = useDeliveryStore((state) => state.preview);
  const artifacts = useDeliveryStore((state) => state.artifacts);
  const format = useDeliveryStore((state) => state.format);
  const allowDrafts = useDeliveryStore((state) => state.allowDrafts);
  const loading = useDeliveryStore((state) => state.loading);
  const creating = useDeliveryStore((state) => state.creating);
  const detail = useDeliveryStore((state) => state.detail);
  const notice = useDeliveryStore((state) => state.notice);
  const load = useDeliveryStore((state) => state.load);
  const setFormat = useDeliveryStore((state) => state.setFormat);
  const setAllowDrafts = useDeliveryStore((state) => state.setAllowDrafts);
  const selectedChapterIds = useDeliveryStore((state) => state.selectedChapterIds);
  const setSelectedChapterIds = useDeliveryStore((state) => state.setSelectedChapterIds);
  const publicationMetadata = useDeliveryStore((state) => state.publicationMetadata);
  const setPublicationMetadata = useDeliveryStore((state) => state.setPublicationMetadata);
  const create = useDeliveryStore((state) => state.create);
  const forgetProject = useDeliveryStore((state) => state.forgetProject);
  const focusTarget = useDeliveryStore((state) => state.focusTarget);
  const clearFocusTarget = useDeliveryStore((state) => state.clearFocusTarget);
  const [focusedIssueKey, setFocusedIssueKey] = useState<string | null>(null);
  const [focusNotice, setFocusNotice] = useState<string | null>(null);

  // 选章导出（2026-12-08）：投稿/给编辑常常只要一卷或一章，不该被迫导整本。
  const [chapters, setChapters] = useState<StoryChapterRow[]>([]);
  useEffect(() => {
    let cancelled = false;
    void fetchChapters(projectId).then((result) => {
      if (!cancelled && result.kind === 'ok') setChapters(result.chapters);
    });
    return () => { cancelled = true; };
  }, [projectId]);

  // 全书字数（2026-11-24 创作者缺失功能 2）：长篇作者靠它决定今天写不写。
  const [wordCount, setWordCount] = useState<WordCountReport | null>(null);
  // P0-1：读失败以前什么都不做 —— 那一格静默消失，作者以为功能没做。
  const [wordCountError, setWordCountError] = useState('');
  const [covers, setCovers] = useState<DeliveryCoverOption[]>([]);
  const [coverPreviewError, setCoverPreviewError] = useState(false);
  const [uploadingCover, setUploadingCover] = useState(false);
  const [coverUploadError, setCoverUploadError] = useState('');
  const coverFileInputRef = useRef<HTMLInputElement | null>(null);
  const [scopeMenuOpen, setScopeMenuOpen] = useState(false);
  const scopeMenuRef = useRef<HTMLDivElement | null>(null);
  const scopeTriggerRef = useRef<HTMLButtonElement | null>(null);
  useDismissibleMenu(scopeMenuOpen, () => setScopeMenuOpen(false), scopeMenuRef, scopeTriggerRef);

  useEffect(() => {
    let live = true;
    void listDeliveryCovers(projectId).then((res) => {
      if (live && res.kind === 'ok') setCovers(res.covers);
    }).catch(() => {});
    return () => { live = false; };
  }, [projectId]);

  const refreshCovers = () => {
    void listDeliveryCovers(projectId).then((res) => {
      if (res.kind === 'ok') setCovers(res.covers);
    }).catch(() => {});
  };

  const handleCoverUpload = async (file: File) => {
    setUploadingCover(true);
    setCoverUploadError('');
    const result = await uploadDeliveryCover(projectId, file);
    setUploadingCover(false);
    if (result.kind !== 'ok') {
      setCoverUploadError(
        result.kind === 'unauthorized'
          ? '登录状态已失效，请重新登录后上传。'
          : result.kind === 'refused'
            ? result.message
            : `上传封面失败：${authorErrorDetail(result.detail)}`,
      );
      return;
    }
    setCovers((prev) =>
      prev.some((item) => item.path === result.cover.path) ? prev : [...prev, result.cover],
    );
    setPublicationMetadata({ coverPath: result.cover.path });
    setCoverPreviewError(false);
    refreshCovers();
  };

  useEffect(() => {
    setCoverPreviewError(false);
  }, [publicationMetadata.coverPath, projectId]);

  useEffect(() => {
    void load(projectId);
    return () => forgetProject(projectId);
  }, [projectId, load, forgetProject]);

  useEffect(() => {
    let cancelled = false;
    setWordCountError('');
    void fetchWordCount(projectId).then((result) => {
      if (cancelled) return;
      if (result.kind === 'ok') setWordCount(result.report);
      else if (result.kind === 'failed') setWordCountError(authorErrorDetail(result.detail));
      else if (result.kind === 'unauthorized') setWordCountError('登录状态已失效');
    });
    return () => { cancelled = true; };
  }, [projectId]);

  const selectedWords = wordCount
    ? selectedChapterIds.length > 0
      ? wordCount.chapters
          .filter((chapter) => selectedChapterIds.includes(chapter.chapter_id))
          .reduce((sum, chapter) => sum + chapter.words, 0)
      : wordCount.total.words
    : null;
  const blocked = preview !== null && preview !== undefined && preview.status !== 'ready';
  const pendingProposalWarning = preview?.warnings?.find((warning) => warning.code === 'pending_proposals');
  const outside = preview?.warnings?.filter(row => row.outside_selection) ?? [];
  const issueGroups = new Map<string, DeliveryIssue[]>();
  if (blocked && preview) {
    for (const issue of preview.issues) {
      const group = issueGroups.get(issue.code) ?? [];
      group.push(issue);
      issueGroups.set(issue.code, group);
    }
  }
  const verdictText =
    loading && !preview
      ? '预检中'
      : preview?.status === 'ready'
        ? `可以交付：${preview.chapterCount} 章`
        : preview
          ? `预检未通过：${preflightIssueCount(preview.issues)} 项`
          : '还没有预检结果';

  useEffect(() => {
    if (!focusTarget || focusTarget.projectId !== projectId || loading || !preview) return;
    const { chapterId, issue } = focusTarget;
    const issues = preview.issues ?? [];
    let match: DeliveryIssue | undefined;
    if (chapterId && issue) {
      match = issues.find((row) => (row.chapter_id === chapterId || row.chapter_ids?.includes(chapterId)) && row.code === issue);
    }
    if (!match && chapterId) {
      match = issues.find((row) => row.chapter_id === chapterId);
    }
    if (!match && issue) {
      match = issues.find((row) => row.code === issue);
    }
    if (match) {
      const index = issues.indexOf(match);
      const key = issueKeyFor(match, index);
      setFocusedIssueKey(key);
      setFocusNotice(null);
      const scroll = () => {
        document
          .querySelector<HTMLElement>(`[data-delivery-issue-key="${key}"]`)
          ?.scrollIntoView?.({ block: 'nearest' });
      };
      if (typeof window !== 'undefined' && typeof window.requestAnimationFrame === 'function') {
        window.requestAnimationFrame(scroll);
      } else {
        scroll();
      }
    } else {
      setFocusedIssueKey(null);
      setFocusNotice(
        preview.status === 'ready'
          ? '对应交付问题已解决，当前可以生成交付文件。'
          : '当前预检中未找到对应问题条目。',
      );
    }
    clearFocusTarget();
  }, [clearFocusTarget, focusTarget, loading, preview, projectId]);

  return (
    <div
      className={cn('@container flex h-full min-h-0 w-full min-w-0 flex-1 flex-col gap-4 overflow-auto bg-surface', docked ? 'p-3' : 'p-3 @2xl:p-6')}
      data-testid="delivery-panel"
      data-theme-frame="theme-v2-canvas"
    >
      <header className={cn('flex shrink-0 flex-wrap items-center gap-3 border-b border-line-soft pb-3 text-ui', docked ? 'min-h-10' : 'min-h-12')}>
        {!docked ? <h1 className="text-display font-semibold tracking-tight">交付</h1> : null}
        <ProjectSelect
          id="delivery-format"
          label="交付格式"
          ariaLabel="交付格式"
          value={format}
          options={FORMATS.map((item) => ({ id: item, label: item }))}
          onChange={(next) => {
            if (next === null) return;
            setFormat(next);
            void load(projectId);
          }}
          className="w-[116px] shrink-0"
          labelClassName="sr-only"
          triggerClassName="h-8! rounded-control! border-0! bg-field! pl-3! pr-2! font-mono! text-meta! text-ink!"
        />
        {chapters.length > 1 ? (
          <div className="relative shrink-0" data-testid="delivery-chapter-scope">
            <button
              ref={scopeTriggerRef}
              type="button"
              aria-expanded={scopeMenuOpen}
              onClick={() => setScopeMenuOpen((open) => !open)}
              className="cursor-pointer rounded-control bg-field px-2 py-1 text-meta text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              {selectedChapterIds.length === 0
                ? `全部 ${chapters.length} 章`
                : `已选 ${selectedChapterIds.length} 章`}
            </button>
            {scopeMenuOpen ? (
              <div
                ref={scopeMenuRef}
                role="menu"
                className="absolute left-0 top-full z-20 mt-1 max-h-64 w-64 overflow-auto rounded-card border border-line bg-surface p-2 shadow-overlay"
              >
                <label className="flex items-center gap-2 px-1 py-1 text-meta text-ink-2">
                  <input
                    type="checkbox"
                    checked={selectedChapterIds.length === 0}
                    onChange={() => {
                      setSelectedChapterIds([]);
                      void load(projectId);
                    }}
                  />
                  全部章节
                </label>
                {chapters.map((chapter) => {
                  const checked = selectedChapterIds.includes(chapter.id);
                  return (
                    <label key={chapter.id} className="flex items-center gap-2 px-1 py-1 text-meta text-ink-2">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => {
                          const next = checked
                            ? selectedChapterIds.filter((id) => id !== chapter.id)
                            : [...selectedChapterIds, chapter.id];
                          setSelectedChapterIds(next);
                          void load(projectId);
                        }}
                      />
                      <span className="truncate">{chapter.title || chapter.note_path}</span>
                    </label>
                  );
                })}
              </div>
            ) : null}
          </div>
        ) : null}
        <label className="inline-flex shrink-0 cursor-pointer items-center gap-2 rounded-control bg-field px-2 py-1 text-meta text-ink-2 @max-md:order-1">
          <input
            type="checkbox"
            checked={allowDrafts}
            onChange={(event) => {
              setAllowDrafts(event.target.checked);
              void load(projectId);
            }}
          />
          <span>包含未完结草稿</span>
        </label>
        <span
          data-testid="delivery-preflight"
          role="status"
          className={cn(
            'inline-flex min-h-[22px] items-center gap-2 rounded-chip px-2 text-meta @max-md:order-1 @max-md:ml-auto',
            blocked ? 'bg-red-tint text-red' : preview?.status === 'ready' ? 'bg-green-tint text-green' : 'bg-inset text-ink-2',
          )}
        >
          <span aria-hidden className={cn('size-1.5 rounded-full', blocked ? 'bg-red' : preview?.status === 'ready' ? 'bg-green' : 'bg-ink-3')} />
          {verdictText}
        </span>
        {selectedWords !== null && wordCount ? (
          <span data-testid="delivery-word-count" className="font-mono numeric text-meta text-ink-3 @max-md:ml-auto">
            {selectedChapterIds.length > 0 ? '所选' : '全书'} {selectedWords.toLocaleString('zh-CN')} 字
            {selectedChapterIds.length === 0 && wordCount.target?.words
              ? ` / 目标 ${wordCount.target.words.toLocaleString('zh-CN')} 字（${Math.round((wordCount.total.words / wordCount.target.words) * 100)}%）`
              : ''}
          </span>
        ) : wordCountError ? (
          // 读不到就说读不到：以前这一格静默消失，作者以为功能没做（P0-1）。
          <span data-testid="delivery-word-count-error" role="status" className="text-meta text-orange">
            字数读不到：{wordCountError}
          </span>
        ) : null}
        <div className="ml-auto flex w-full flex-wrap items-center gap-2 @max-md:order-2 @md:w-auto">
          {openBookTask && <Button size="sm" variant="quiet" className="whitespace-nowrap" onClick={() => openBookTask({
            title: '复盘全书', readOnly: true,
            text: '请只读复盘全书，按目录顺序核对人物与时间线、章节衔接、伏笔回收和结局。列出需要优先处理的问题、对应章节及原文依据。说明实际读过和未能核对的范围。不要写入正文、创建提案或生成交付文件。',
          })}>请助手复盘全书</Button>}
          <Button
            data-testid="delivery-generate"
            className="ml-auto h-8 rounded-control! px-3.5 whitespace-nowrap"
            size="sm"
            variant="accent"
            onClick={() => void create()}
            disabled={preview?.status !== 'ready' || creating}
          >
            生成交付文件
          </Button>
        </div>
      </header>

      {detail ? <div className="flex shrink-0 flex-wrap items-center gap-3 text-ui">
        <p role="alert" className="min-w-0 break-words text-orange">无法读取交付信息：{authorErrorDetail(detail)}</p>
        <Button size="sm" variant="quiet" disabled={loading} onClick={() => void load(projectId)}>重新加载交付信息</Button>
      </div> : null}
      {notice ? <p role="status" data-testid="delivery-notice" className="shrink-0 text-ui text-ink-2">{notice}</p> : null}

      <details
        className={cn(
          'shrink-0 rounded-card border bg-inset px-3 py-2 text-meta',
          format === 'epub' || format === 'docx' ? 'border-accent' : 'border-line',
        )}
        data-testid="delivery-publication-metadata"
      >
        <summary className="cursor-pointer font-medium text-ink-2">
          出版信息与封面（EPUB / DOCX）
          {format === 'epub' || format === 'docx' ? <span className="ml-2 text-accent">当前格式生效</span> : null}
        </summary>
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          <label className="grid gap-1 text-meta text-ink-2">
            <span>书名（留空用项目名）</span>
            <input
              aria-label="出版书名"
              className="min-h-8 rounded-control border border-line-strong bg-surface px-2 text-ui text-ink"
              value={publicationMetadata.title ?? ''}
              placeholder={projectName || '未命名小说'}
              onChange={(event) => setPublicationMetadata({ title: event.target.value })}
            />
          </label>
          <label className="grid gap-1 text-meta text-ink-2">
            <span>作者</span>
            <input
              aria-label="出版作者"
              className="min-h-8 rounded-control border border-line-strong bg-surface px-2 text-ui text-ink"
              value={publicationMetadata.author ?? ''}
              placeholder="作者署名"
              onChange={(event) => setPublicationMetadata({ author: event.target.value })}
            />
          </label>
          <label className="grid gap-1 text-meta text-ink-2 sm:col-span-2">
            <span>简介</span>
            <textarea
              aria-label="出版简介"
              rows={2}
              className="w-full resize-y rounded-control border border-line-strong bg-surface px-2 py-1.5 text-ui text-ink"
              value={publicationMetadata.description ?? ''}
              placeholder="显示在 EPUB 书籍信息和 DOCX 扉页上…"
              onChange={(event) => setPublicationMetadata({ description: event.target.value })}
            />
          </label>
          <div className="grid gap-2 sm:col-span-2">
            <div className="flex flex-wrap items-center gap-2">
              <label className="grid min-w-0 flex-1 gap-1 text-meta text-ink-2">
                <span>封面图（项目内 PNG / JPEG / WebP，≤ 5 MiB）</span>
                <input
                  aria-label="出版封面路径"
                  className="min-h-8 rounded-control border border-line-strong bg-surface px-2 text-ui text-ink"
                  value={publicationMetadata.coverPath ?? ''}
                  placeholder="例如：assets/cover.png"
                  onChange={(event) => setPublicationMetadata({ coverPath: event.target.value })}
                />
              </label>
              <label className="grid gap-1 text-meta text-ink-2">
                <span>从项目图片选择</span>
                <select
                  aria-label="选择项目封面图片"
                  className="min-h-8 rounded-control border border-line-strong bg-surface px-2 text-ui text-ink"
                  value={covers.some((item) => item.path === publicationMetadata.coverPath) ? (publicationMetadata.coverPath ?? '') : ''}
                  onChange={(event) => setPublicationMetadata({ coverPath: event.target.value })}
                >
                  <option value="">{covers.length ? '请选择图片…' : '暂无可用图片'}</option>
                  {covers.map((item) => (
                    <option key={item.path} value={item.path}>
                      {item.path}
                    </option>
                  ))}
                </select>
              </label>
              <div className="flex items-end gap-2 self-end">
                <input
                  ref={coverFileInputRef}
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  className="sr-only"
                  aria-label="上传封面图片文件"
                  onChange={(event) => {
                    const file = event.target.files?.[0];
                    event.target.value = '';
                    if (file) void handleCoverUpload(file);
                  }}
                />
                <Button
                  size="xs"
                  variant="secondary"
                  disabled={uploadingCover}
                  onClick={() => coverFileInputRef.current?.click()}
                >
                  {uploadingCover ? '上传中…' : '上传封面…'}
                </Button>
                <Button size="xs" variant="quiet" onClick={refreshCovers}>刷新图片</Button>
                {publicationMetadata.coverPath ? (
                  <Button size="xs" variant="quiet" onClick={() => setPublicationMetadata({ coverPath: '' })}>清除</Button>
                ) : null}
              </div>
            </div>
            {coverUploadError ? (
              <p role="alert" className="text-meta text-red">{coverUploadError}</p>
            ) : null}
            {publicationMetadata.coverPath?.trim() ? (
              <div className="flex items-center gap-3">
                {coverPreviewError ? (
                  <p role="status" className="text-meta text-orange">无法预览该封面图，请确认路径存在且为有效的 PNG / JPEG / WebP。</p>
                ) : (
                  <img
                    src={deliveryCoverPreviewUrl(projectId, publicationMetadata.coverPath.trim())}
                    alt="导出封面预览"
                    className="h-20 w-14 rounded-control border border-line object-cover"
                    onError={() => setCoverPreviewError(true)}
                  />
                )}
                <span className="truncate font-mono text-meta text-ink-3">{publicationMetadata.coverPath.trim()}</span>
              </div>
            ) : null}
          </div>
        </div>
      </details>

      {pendingProposalWarning ? (
        <section
          aria-label="交付提醒"
          data-testid="delivery-warnings"
          className="flex shrink-0 flex-wrap items-center gap-3 rounded-card bg-inset px-4 py-2.5 text-meta text-ink-2"
        >
          <span className="min-w-0 flex-1">
            还有 <span className="font-mono numeric">{Math.max(0, Math.floor(pendingProposalWarning.count ?? 1))}</span> 条故事提案待审阅；不影响本次章节交付。
          </span>
          {onOpenTask ? (
            <Button
              size="xs"
              variant="quiet"
              className="h-6 rounded-chip! px-1.5 text-ui text-ink-2"
              onClick={onOpenTask}
            >
              回到任务对话处理提案
            </Button>
          ) : null}
        </section>
      ) : null}

      {outside.length > 0 && <section aria-label="范围外提醒"
        className="w-full max-w-[960px] shrink-0 rounded-card bg-inset px-4 py-3 text-ui text-ink-2">
        <h2 className="font-medium">未选章节有 {outside.length} 项提醒，不影响本次交付</h2>
        <ul className="mt-1 max-h-56 overflow-auto">
          {outside.map((issue, index) => <li key={projectId + issueKeyFor(issue, index)}
            className="flex flex-wrap items-center gap-2 py-1">
            <span className="min-w-0 flex-1 break-words">{issueDetail(issue)}</span>
            <AuditReport projectId={projectId} issue={issue} />
            {issue.chapter_id && onOpenBlueprint && <Button size="xs" variant="quiet"
              onClick={() => onOpenBlueprint(issue.chapter_id!)}>打开问题章蓝图</Button>}
          </li>)}
        </ul>
      </section>}

      {focusNotice ? (
        <section
          role="status"
          data-testid="delivery-focus-notice"
          className="flex shrink-0 flex-wrap items-center gap-3 rounded-card bg-inset px-4 py-2.5 text-meta text-ink-2"
        >
          <span className="min-w-0 flex-1">{focusNotice}</span>
          <Button
            size="xs"
            variant="quiet"
            className="h-6 rounded-chip! px-1.5 text-ui text-ink-2"
            onClick={() => setFocusNotice(null)}
          >
            关闭提示
          </Button>
        </section>
      ) : null}

      {blocked && preview && issueGroups.size > 0 ? (
        <section aria-label="预检问题" data-testid="delivery-issues" className="w-full max-w-[960px] shrink-0 rounded-card border border-line bg-surface px-4 py-3 text-ui">
          <div className="mb-2 grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1">
            <h2 className="col-span-full font-medium text-balance text-ink @sm:col-span-1">处理以下问题后即可生成交付文件</h2>
            <p className="text-meta text-ink-2 @sm:row-start-2">共 <span className="font-mono numeric">{preflightIssueCount(preview.issues)}</span> 项待处理</p>
            <Button
              size="xs"
              variant="quiet"
              className="h-7 justify-self-end rounded-chip! px-2 text-ui whitespace-nowrap text-ink-2 @sm:col-start-2 @sm:row-span-2 @sm:row-start-1"
              onClick={() => void load(projectId)}
              disabled={loading}
            >
              {loading ? '正在检查…' : '重新检查'}
            </Button>
          </div>
          {[...issueGroups.entries()].map(([code, issues]) => (
            <div key={code} className="border-t border-line py-2 first:border-t-0 first:pt-0 last:pb-0">
              <h3 className="text-ui font-medium text-ink">{issueGroupTitle(code, issues)}</h3>
              <ul className="mt-1 space-y-1">
                {issues.map((issue, index) => {
                  const chapter = issue.chapter_id
                    ? preview.chapters?.find((row) => row.id === issue.chapter_id)
                    : undefined;
                  const notePath = issue.note_path ?? chapter?.note_path;
                  const issueKey = issueKeyFor(issue, index);
                  return (
                    <li
                      key={projectId + issueKey}
                      data-delivery-issue-key={issueKey}
                      data-delivery-issue-code={issue.code}
                      data-delivery-chapter-id={issue.chapter_id ?? ''}
                      className={cn(
                        'flex min-h-8 flex-wrap items-start gap-3 py-2 @xl:items-center',
                        focusedIssueKey === issueKey && 'rounded-control bg-accent-tint/50 px-2 ring-2 ring-accent',
                      )}
                    >
                      <WarningTriangle className="size-3.5 shrink-0 text-red" aria-hidden />
                      <span className="min-w-0 flex-1 basis-[calc(100%-2rem)] break-words text-ui text-ink @xl:basis-0">{issueDetail(issue, chapter)}</span>
                      <AuditReport projectId={projectId} issue={issue} />
                      <div className="flex max-w-full flex-wrap items-center gap-1 @sm:gap-2 @xl:ml-auto">
                        {issue.code === 'chapter_not_completed' && issue.chapter_id ? <ChapterStatusAction projectId={projectId} chapterId={issue.chapter_id} status={issue.status ?? chapter?.status ?? 'planned'} onChanged={() => load(projectId)} /> : null}
                        {notePath && onOpenDocument ? (
                          <Button
                            size="xs"
                            variant="quiet"
                            className="h-6 rounded-chip! px-1 text-meta whitespace-nowrap text-ink-2 @sm:px-1.5 @sm:text-ui"
                            aria-label={`打开对应文稿 ${chapter?.title ?? notePath}`}
                            onClick={() => onOpenDocument(notePath)}
                          >
                            打开对应文稿
                          </Button>
                        ) : null}
                        {issue.chapter_id && onOpenBlueprint ? (
                          <Button
                            size="xs"
                            variant="quiet"
                            className="h-6 rounded-chip! px-1 text-meta whitespace-nowrap text-ink-2 @sm:px-1.5 @sm:text-ui"
                            aria-label={`打开问题章蓝图 ${chapter?.title ?? issue.chapter_id}`}
                            onClick={() => onOpenBlueprint(issue.chapter_id as string)}
                          >
                            打开问题章蓝图
                          </Button>
                        ) : null}
                        {issue.code === 'no_chapters' && onOpenBlueprintBook ? (
                          <Button
                            size="xs"
                            variant="quiet"
                            className="h-6 rounded-chip! px-1.5 text-ui text-ink-2"
                            onClick={onOpenBlueprintBook}
                          >
                            去建章节
                          </Button>
                        ) : null}
                        {issue.code === 'pending_proposals' && onOpenTask ? (
                          <Button
                            size="xs"
                            variant="quiet"
                            className="h-6 rounded-chip! px-1.5 text-ui text-ink-2"
                            onClick={onOpenTask}
                          >
                            回到任务对话处理提案
                          </Button>
                        ) : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </section>
      ) : null}

      <section aria-label="交付预览" data-testid="delivery-preview" className="w-full max-w-[960px] min-w-0 shrink-0 rounded-card border border-line bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-ui font-medium text-ink">交付预览</h2>
          <span className="font-mono text-meta text-ink-3">
            {format} · {preview?.chapterCount ?? 0} 章
            {selectedWords !== null ? ` · ${selectedWords.toLocaleString('zh-CN')} 字` : ''}
          </span>
        </div>
        {preview?.chapters?.length ? (
          <ol className="mt-2 flex flex-col gap-1 text-ui text-ink-2">
            {preview.chapters.slice(0, 8).map((chapter, index) => (
              <li key={chapter.id} className="flex items-center gap-2">
                <span className="w-6 shrink-0 font-mono text-meta text-ink-3">{String(index + 1).padStart(2, '0')}</span>
                <span className="min-w-0 flex-1 truncate">{chapter.title || chapter.note_path}</span>
              </li>
            ))}
            {preview.chapters.length > 8 ? (
              <li className="text-meta text-ink-3">还有 {preview.chapters.length - 8} 章…</li>
            ) : null}
          </ol>
        ) : (
          <p className="mt-2 text-ui text-ink-3">
            {preview
              ? (blocked ? '完成上方预检并添加章节后，此处展示章节交付顺序。' : '还没有可交付的章节。')
              : '正在读取交付预览…'}
          </p>
        )}
      </section>

      <section aria-label="已生成的交付文件" className={cn('w-full max-w-[960px] min-w-0 shrink-0 rounded-card border border-line bg-surface p-4', blocked && preview?.issues.length ? 'mt-2' : '')}>
        <h2 className="text-ui font-medium text-ink">已生成的交付文件</h2>
        <ul className="mt-2 flex flex-col gap-2">
          {artifacts.length === 0 ? (
            <li className="flex min-h-14 flex-wrap items-center gap-3 rounded-control bg-inset px-4 py-3 text-ui text-ink-2">
              <span className="min-w-0 flex-1">
                {blocked
                  ? '先处理上面的问题，再生成交付文件。'
                  : preview?.status === 'ready'
                    ? '还没有生成过交付文件。点击右上角「生成交付文件」开始。'
                    : '还没有生成过交付文件。'}
              </span>
              {preview?.status === 'ready' && !blocked ? (
                <Button
                  data-testid="delivery-generate-empty"
                  className="h-8 shrink-0 rounded-control! px-3.5"
                  size="sm"
                  variant="accent"
                  onClick={() => void create()}
                  disabled={creating}
                >
                  生成交付文件
                </Button>
              ) : null}
            </li>
          ) : null}
          {artifacts.map(artifact => <DeliveryHistoryRow key={artifact.id} artifact={artifact} projectId={projectId} projectName={projectName} />)}
        </ul>
      </section>
    </div>
  );
}
