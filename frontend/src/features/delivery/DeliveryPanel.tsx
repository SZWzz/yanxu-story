import { useEffect } from 'react';

import { TextSquare, WarningTriangle } from 'iconoir-react';

import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import { deliveryDownloadHref, type DeliveryIssue } from '../../services/delivery';
import { useDeliveryStore } from '../../state/delivery';
import { updatedLabel } from '../../lib/time';
import { ChapterStatusAction } from '../chapters/ChapterStatusAction';

/**
 * 交付入口 (T18 第 4 步): preflight, the author's own 生成 action, and the list of
 * artifacts the server already produced.
 *
 * The panel never links to a file path: the download route is what re-checks that the
 * artifact belongs to this project and sits inside `<vault>/.storyide/deliveries/`.
 */

const FORMATS = ['markdown', 'html'];

const ISSUE_TITLE: Record<string, string> = {
  no_chapters: '还没有可交付的章节',
  chapter_not_completed: '有章节还没标成已完成',
  chapter_content_missing: '有章节的正文无法读取',
  stale_result: '有生成结果需要核对',
  blocking_finding: '有审阅问题需要处理',
};

const CHAPTER_STATUS_TEXT: Record<string, string> = {
  planned: '待写作',
  drafting: '写作中',
  completed: '已完成',
};

function preflightIssueCount(issues: DeliveryIssue[]): number {
  return issues.length;
}

function issueGroupTitle(code: string, issues: DeliveryIssue[]): string {
  const title = ISSUE_TITLE[code] ?? '有一项预检问题需要处理';
  return issues.length > 1 ? `${title} · ${issues.length}` : title;
}

function issueDetail(issue: DeliveryIssue, chapter?: { title: string; status: string }): string {
  if (chapter) {
    const status = CHAPTER_STATUS_TEXT[issue.status ?? chapter.status];
    return status ? `${chapter.title} · 当前状态：${status}` : chapter.title;
  }
  if (issue.message?.trim()) return issue.message;
  if (issue.note_path) return issue.note_path;
  if (issue.code === 'no_chapters') return '还没有任何章节，请先创建章节再生成交付文件。';
  if (issue.code === 'stale_result') return '请回到相关章节核对生成结果后，再重新检查。';
  if (issue.code === 'chapter_content_missing') return '检查对应章节文稿是否存在并且可以读取。';
  if (issue.code === 'blocking_finding') return '请处理章节审阅中的阻断问题，再重新检查。';
  return '请检查相关内容，处理后重新检查交付条件。';
}

/** `41 KB`：作者看的是"这份有多大"，不是"有多少字节"。 */
function byteSizeLabel(bytes: number | null): string {
  if (bytes === null) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function DeliveryPanel({
  projectId,
  onOpenDocument,
  onOpenBlueprint,
  onOpenTask,
}: {
  projectId: string;
  onOpenDocument?: (path: string) => void;
  /** 预检问题反向定位到问题章蓝图（B13）：交付不新增阻断规则，只是多一条就近入口。 */
  onOpenBlueprint?: (chapterId: string) => void;
  /** 回到任务对话查看和处理待审提案。 */
  onOpenTask?: () => void;
}) {
  const preview = useDeliveryStore((state) => state.preview);
  const artifacts = useDeliveryStore((state) => state.artifacts);
  const format = useDeliveryStore((state) => state.format);
  const loading = useDeliveryStore((state) => state.loading);
  const creating = useDeliveryStore((state) => state.creating);
  const detail = useDeliveryStore((state) => state.detail);
  const notice = useDeliveryStore((state) => state.notice);
  const load = useDeliveryStore((state) => state.load);
  const setFormat = useDeliveryStore((state) => state.setFormat);
  const create = useDeliveryStore((state) => state.create);
  const forgetProject = useDeliveryStore((state) => state.forgetProject);

  useEffect(() => {
    void load(projectId);
    return () => forgetProject(projectId);
  }, [projectId, load, forgetProject]);

  const blocked = preview !== null && preview !== undefined && preview.status !== 'ready';
  const pendingProposalWarning = preview?.warnings?.find((warning) => warning.code === 'pending_proposals');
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

  return (
    <div
      className="@container flex h-full min-h-0 w-full min-w-0 flex-1 flex-col gap-4 overflow-auto rounded-window bg-page-v2 p-3 shadow-figma-workspace md:p-5"
      data-testid="delivery-panel"
      data-theme-frame="theme-v2-canvas"
    >
      <header className="flex min-h-8 shrink-0 flex-wrap items-center gap-3 text-ui">
        <h1 className="text-display font-semibold">交付</h1>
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
          className="w-[91px] shrink-0"
          labelClassName="sr-only"
          triggerClassName="h-8! rounded-control! border-0! bg-field! pl-3! pr-2! font-mono! text-meta! text-ink!"
        />
        <span
          data-testid="delivery-preflight"
          role="status"
          className={cn(
            'inline-flex min-h-[22px] items-center gap-2 rounded-chip px-2 text-meta',
            blocked ? 'bg-red-tint text-red' : preview?.status === 'ready' ? 'bg-green-tint text-green' : 'bg-inset text-ink-2',
          )}
        >
          <span aria-hidden className={cn('size-1.5 rounded-full', blocked ? 'bg-red' : preview?.status === 'ready' ? 'bg-green' : 'bg-ink-3')} />
          {verdictText}
        </span>
        <Button
          className="ml-auto h-8 rounded-control! px-3.5"
          size="sm"
          variant="accent"
          onClick={() => void create()}
          disabled={preview?.status !== 'ready' || creating}
        >
          生成交付文件
        </Button>
      </header>

      {detail ? <p role="alert" className="shrink-0 text-ui text-orange">读不到交付面：{detail}</p> : null}
      {notice ? <p role="status" data-testid="delivery-notice" className="shrink-0 text-ui text-ink-2">{notice}</p> : null}

      {pendingProposalWarning ? (
        <section
          aria-label="交付提醒"
          data-testid="delivery-warnings"
          className="flex shrink-0 flex-wrap items-center gap-3 rounded-card bg-inset px-4 py-2.5 text-meta text-ink-2"
        >
          <span className="min-w-0 flex-1">
            还有 {Math.max(0, Math.floor(pendingProposalWarning.count ?? 1))} 条故事提案待审阅；不影响本次章节交付。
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

      {blocked && preview && issueGroups.size > 0 ? (
        <section aria-label="预检问题" data-testid="delivery-issues" className="shrink-0 rounded-card bg-surface px-4 py-3 text-ui">
          <div className="mb-2 flex flex-wrap items-center gap-3">
            <div className="min-w-0 flex-1">
              <h2 className="font-medium text-ink">处理以下问题后即可生成交付文件</h2>
              <p className="mt-1 text-meta text-ink-2">共 {preflightIssueCount(preview.issues)} 项待处理</p>
            </div>
            <Button
              size="xs"
              variant="quiet"
              className="h-7 rounded-chip! px-2 text-ui text-ink-2"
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
                  return (
                    <li key={`${issue.code}-${issue.chapter_id ?? index}`} className="flex min-h-8 flex-wrap items-start gap-3 py-2 @xl:items-center">
                      <WarningTriangle className="size-3.5 shrink-0 text-red" aria-hidden />
                      <span className="min-w-0 flex-1 basis-[calc(100%-2rem)] break-words text-ui text-ink @xl:basis-0">{issueDetail(issue, chapter)}</span>
                      <div className="flex max-w-full flex-wrap items-center gap-2 @xl:ml-auto">
                        {issue.code === 'chapter_not_completed' && issue.chapter_id ? <ChapterStatusAction projectId={projectId} chapterId={issue.chapter_id} status={issue.status ?? chapter?.status ?? 'planned'} onChanged={() => load(projectId)} /> : null}
                        {notePath && onOpenDocument ? (
                          <Button
                            size="xs"
                            variant="quiet"
                            className="h-6 rounded-chip! px-1.5 text-ui text-ink-2"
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
                            className="h-6 rounded-chip! px-1.5 text-ui text-ink-2"
                            aria-label={`打开问题章蓝图 ${chapter?.title ?? issue.chapter_id}`}
                            onClick={() => onOpenBlueprint(issue.chapter_id as string)}
                          >
                            打开问题章蓝图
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

      <section aria-label="已生成的交付文件" className={cn('min-w-0 shrink-0', blocked && preview?.issues.length ? 'mt-2' : '')}>
        <h2 className="text-ui font-medium text-ink">已生成的交付文件</h2>
        <ul className="mt-2 flex flex-col gap-2">
          {artifacts.length === 0 ? (
            <li className="flex min-h-14 items-center rounded-control bg-inset px-4 py-3 text-ui text-ink-2">
              {blocked
                ? '处理上方问题后即可生成交付文件，生成的文件会显示在这里。'
                : preview?.status === 'ready'
                  ? '预检已通过。点击“生成交付文件”后，文件会显示在这里。'
                  : '还没有生成过交付文件。'}
            </li>
          ) : null}
          {artifacts.map((artifact) => (
            <li
              key={artifact.id}
              data-testid="delivery-artifact-row"
              className="flex min-h-8 min-w-0 items-center gap-3 rounded-control bg-inset px-4"
            >
              <TextSquare className="size-3.5 shrink-0 text-ink-3" aria-hidden />
              <span className="min-w-0 flex-1 truncate text-ui text-ink" title={artifact.fileName || artifact.id}>
                {artifact.fileName || `${artifact.id}.${artifact.format}`}
              </span>
              <span className="shrink-0 text-meta text-ink-3">{artifact.format}</span>
              <span className="shrink-0 font-mono text-meta text-ink-3">{byteSizeLabel(artifact.byteSize)}</span>
              <span className="ml-auto shrink-0 font-mono text-meta text-ink-3">{updatedLabel(artifact.createdAt)}</span>
              <a
                className="shrink-0 text-ui text-accent-ink underline"
                href={deliveryDownloadHref(projectId, artifact.id)}
                download
              >
                下载
              </a>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
