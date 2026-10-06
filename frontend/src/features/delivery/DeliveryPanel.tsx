import { useEffect } from 'react';

import { TextSquare, WarningTriangle } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import { deliveryDownloadHref } from '../../services/delivery';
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
  const verdictText =
    loading && !preview
      ? '预检中'
      : preview?.status === 'ready'
        ? `可以交付：${preview.chapterCount} 章`
        : preview
          ? `预检未通过：${preview.issues.length} 项`
          : '还没有预检结果';

  return (
    // Figma 205：整面是**一张卡**（标题＋格式菜单＋预检结论＋生成按钮在卡头，
    // 问题块与产物列表在卡里），不是"一行控件 + 一个列表"。
    <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-auto bg-frame-page p-3" data-testid="delivery-panel">
      <section className="min-h-0 rounded-window bg-surface p-3 text-ui shadow-card">
        <header className="flex flex-wrap items-center gap-x-2 gap-y-2">
          <h1 className="text-display font-semibold">交付</h1>
          <label className="sr-only" htmlFor="delivery-format">
            交付格式
          </label>
          <select
            id="delivery-format"
            aria-label="交付格式"
            value={format}
            onChange={(event) => {
              setFormat(event.target.value);
              void load(projectId);
            }}
            className="h-7 rounded-full bg-field px-2.5 text-ui text-ink-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {FORMATS.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
          <span
            data-testid="delivery-preflight"
            role="status"
            className={cn('text-ui', blocked ? 'text-red' : preview?.status === 'ready' ? 'text-green' : 'text-ink-2')}
          >
            {verdictText}
          </span>
          <Button
            className="ml-auto"
            size="sm"
            onClick={() => void create()}
            disabled={preview?.status !== 'ready' || creating}
          >
            生成交付文件
          </Button>
        </header>

        {detail ? (
          <p role="alert" className="mt-3 text-ui text-orange">
            读不到交付面：{detail}
          </p>
        ) : null}
        {notice ? (
          <p role="status" data-testid="delivery-notice" className="mt-3 text-ui text-ink-2">
            {notice}
          </p>
        ) : null}

        {/* 预检问题：一条一行，每条都能跳到对应的那一章。
            底色**不铺红**（设计规范 §1.5 / 规则 08）：二十来条铺满一块 red-tint 时，
            红变成了背景色，反而看不出哪一条是哪一条。红只留给每行那个警示图标。 */}
        {blocked && preview ? (
          <ul className="mt-3 space-y-1 rounded-card bg-inset p-3 text-ui" data-testid="delivery-issues">
            {preview.issues.map((issue, index) => {
              const chapter = issue.chapter_id
                ? preview.chapters?.find((row) => row.id === issue.chapter_id)
                : undefined;
              const notePath = issue.note_path ?? chapter?.note_path;
              return (
                <li key={`${issue.code}-${issue.chapter_id ?? index}`} className="flex flex-wrap items-center gap-2">
                  <WarningTriangle className="size-3.5 shrink-0 text-red" aria-hidden />
                  <span className="min-w-0 flex-1">
                    {ISSUE_TEXT[issue.code] ?? issue.code}
                    {chapter ? `（${chapter.title} · ${chapter.note_path}）` : issue.note_path ? `（${issue.note_path}）` : ''}
                  </span>
                  {notePath && onOpenDocument ? (
                    <Button
                      size="xs"
                      variant="quiet"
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
                      aria-label={`打开问题章蓝图 ${chapter?.title ?? issue.chapter_id}`}
                      onClick={() => onOpenBlueprint(issue.chapter_id as string)}
                    >
                      打开问题章蓝图
                    </Button>
                  ) : null}
                </li>
              );
            })}
          </ul>
        ) : null}

        <section aria-label="已生成的交付文件" className="mt-3">
          <h2 className="text-ui text-ink-2">已生成的交付文件</h2>
          <ul>
          {artifacts.length === 0 ? <li className="py-2 text-ui text-ink-3">还没有生成过交付文件。</li> : null}
          {artifacts.map((artifact) => (
            <li
              key={artifact.id}
              data-testid="delivery-artifact-row"
              className="flex items-center gap-2 border-b border-line py-2"
            >
              <TextSquare className="size-3.5 shrink-0 text-ink-3" aria-hidden />
              <span className="min-w-0 flex-1 truncate" title={artifact.fileName || artifact.id}>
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
      </section>
    </div>
  );
}
