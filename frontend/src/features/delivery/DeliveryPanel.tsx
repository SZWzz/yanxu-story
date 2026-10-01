import { useEffect } from 'react';

import { Button } from '../../components/ui/Button';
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
}: {
  projectId: string;
  onOpenDocument?: (path: string) => void;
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

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-auto text-[13px]" data-testid="delivery-panel">
      <div className="flex items-center gap-2 text-[12px]">
        <label className="flex items-center gap-1">
          格式
          <select
            aria-label="交付格式"
            value={format}
            onChange={(event) => {
              setFormat(event.target.value);
              void load(projectId);
            }}
          >
            {FORMATS.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        </label>
        <span data-testid="delivery-preflight" className="text-ink-2">
          {loading && !preview
            ? '预检中'
            : preview?.status === 'ready'
              ? `可以交付：${preview.chapterCount} 章`
              : preview
                ? `预检未通过：${preview.issues.length} 项`
                : '还没有预检结果'}
        </span>
        <Button
          size="sm"
          className="ml-auto"
          onClick={() => void create()}
          disabled={preview?.status !== 'ready' || creating}
        >
          生成交付文件
        </Button>
      </div>

      {detail ? (
        <p role="alert" className="text-orange">
          读不到交付面：{detail}
        </p>
      ) : null}
      {notice ? (
        <p role="status" data-testid="delivery-notice" className="text-ink-2">
          {notice}
        </p>
      ) : null}

      {preview && preview.status !== 'ready' ? (
        <ul className="rounded border border-line bg-inset p-2 text-[12px]" data-testid="delivery-issues">
          {preview.issues.map((issue, index) => {
            const chapter = issue.chapter_id
              ? preview.chapters?.find((row) => row.id === issue.chapter_id)
              : undefined;
            const notePath = issue.note_path ?? chapter?.note_path;
            return (
              <li key={`${issue.code}-${issue.chapter_id ?? index}`} className="flex flex-wrap items-center justify-between gap-2 py-1">
                <span>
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
              </li>
            );
          })}
        </ul>
      ) : null}

      <section aria-label="已生成的交付文件" className="min-h-0 flex-1">
        <h2 className="text-[12px] font-semibold text-ink-2">已生成的交付文件</h2>
        <ul>
          {artifacts.length === 0 ? <li className="py-2 text-ink-3">还没有生成过交付文件。</li> : null}
          {artifacts.map((artifact) => (
            <li
              key={artifact.id}
              data-testid="delivery-artifact-row"
              className="flex items-center gap-2 border-b border-line py-1.5"
            >
              {/* Figma 205 的一行是：文件名 · 格式 · 大小 · 时间 · 下载。
                  以前这里摆的是 `artifact.id` 与章节数 —— 那是服务端的主键，作者认不出来。 */}
              <span className="min-w-0 flex-1 truncate font-medium" title={artifact.fileName || artifact.id}>
                {artifact.fileName || `${artifact.id}.${artifact.format}`}
              </span>
              <span className="shrink-0 text-ink-3">{artifact.format}</span>
              <span className="shrink-0 text-ink-3">{byteSizeLabel(artifact.byteSize)}</span>
              <span className="shrink-0 text-ink-3">{updatedLabel(artifact.createdAt)}</span>
              <a
                className="ml-auto shrink-0 underline"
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
