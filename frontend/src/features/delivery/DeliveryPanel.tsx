import { useEffect } from 'react';

import { NavArrowDown, TextSquare, WarningTriangle } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import { deliveryDownloadHref, type DeliveryIssue } from '../../services/delivery';
import { useDeliveryStore } from '../../state/delivery';
import { updatedLabel } from '../../lib/time';

/**
 * 交付入口 (T18 第 4 步): preflight, the author's own 生成 action, and the list of
 * artifacts the server already produced.
 *
 * The panel never links to a file path: the download route is what re-checks that the
 * artifact belongs to this project and sits inside `<vault>/.storyide/deliveries/`.
 */

const FORMATS = ['markdown', 'html'];

const ISSUE_TEXT: Record<string, string> = {
  no_chapters: '还没有任何章节，交付需要至少一章',
  chapter_not_completed: '有章节还没标成已完成',
  chapter_content_missing: '有章节的正文文件读不到',
};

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
}: {
  projectId: string;
  onOpenDocument?: (path: string) => void;
  /** 预检问题反向定位到问题章蓝图（B13）：交付不新增阻断规则，只是多一条就近入口。 */
  onOpenBlueprint?: (chapterId: string) => void;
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
          ? `预检未通过：${preview.issues.length} 项`
          : '还没有预检结果';

  return (
    <div
      className="@container flex h-full min-h-0 w-full min-w-0 flex-1 flex-col gap-4 overflow-auto rounded-window bg-page-v2 p-3 shadow-figma-workspace md:p-5"
      data-testid="delivery-panel"
      data-theme-frame="theme-v2-canvas"
    >
      <header className="flex min-h-8 shrink-0 flex-wrap items-center gap-3 text-ui">
        <h1 className="text-display font-semibold">交付</h1>
        <label className="sr-only" htmlFor="delivery-format">交付格式</label>
        <span className="relative inline-flex h-8 w-[91px] shrink-0 items-center">
          <select
            id="delivery-format"
            aria-label="交付格式"
            value={format}
            onChange={(event) => {
              setFormat(event.target.value);
              void load(projectId);
            }}
            className="h-8 w-full appearance-none rounded-control bg-field pl-3 pr-7 font-mono text-meta text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {FORMATS.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
          <NavArrowDown className="pointer-events-none absolute right-2.5 size-3 text-ink-2" aria-hidden />
        </span>
        <span
          data-testid="delivery-preflight"
          role="status"
          className={cn(
            'inline-flex min-h-[22px] items-center gap-1.5 rounded-chip px-2 text-meta',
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

      {blocked && preview && issueGroups.size > 0 ? (
        <section aria-label="预检问题" data-testid="delivery-issues" className="shrink-0 rounded-card bg-surface px-4 py-2 text-ui">
          {[...issueGroups.entries()].map(([code, issues]) => (
            <div key={code}>
              <h2 className="text-ui font-medium text-ink">{ISSUE_TEXT[code] ?? code}</h2>
              <ul className="mt-1">
                {issues.map((issue, index) => {
                  const chapter = issue.chapter_id
                    ? preview.chapters?.find((row) => row.id === issue.chapter_id)
                    : undefined;
                  const notePath = issue.note_path ?? chapter?.note_path;
                  const rowLabel = chapter
                    ? `${chapter.title} · ${chapter.note_path}`
                    : notePath ?? (ISSUE_TEXT[issue.code] ?? issue.code);
                  return (
                    <li key={`${issue.code}-${issue.chapter_id ?? index}`} className="flex min-h-8 flex-wrap items-center gap-3">
                      <WarningTriangle className="size-3.5 shrink-0 text-red" aria-hidden />
                      <span className="min-w-0 flex-1 text-ui text-ink">{rowLabel}</span>
                      <div className="flex shrink-0 items-center gap-3">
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
        <ul className="mt-2 flex flex-col gap-1.5">
          {artifacts.length === 0 ? (
            <li className="flex h-14 items-center rounded-control bg-inset px-4 text-ui text-ink-2">还没有生成过交付文件。</li>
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
