import { useState } from 'react';
import { NavArrowDown, TextSquare } from 'iconoir-react';
import { Button } from '../../components/ui/Button';
import { deliveryDownloadHref, downloadDelivery, type DeliveryArtifact } from '../../services/delivery';
import { useDeliveryStore } from '../../state/delivery';

function artifactTitle(artifact: DeliveryArtifact, projectName?: string): string {
  const name = artifact.title?.trim() || (artifact.fileName && !/^delivery[_-]/i.test(artifact.fileName)
    ? artifact.fileName : projectName?.trim() || '章节交付');
  return artifact.chapterCount > 0 ? `${name} · ${artifact.chapterCount} 章` : name;
}

function deliveryTime(value: string): string {
  const date = new Date(value);
  if (!value || !Number.isFinite(date.getTime())) return '生成时间未记录';
  const pad = (part: number) => String(part).padStart(2, '0');
  return `${date.getFullYear()}/${pad(date.getMonth() + 1)}/${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function byteSizeLabel(bytes: number | null): string {
  if (bytes === null || bytes < 0) return '大小未记录';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

const STALE_REASONS: Record<string, string> = {
  chapter_set_changed: '章节范围有变动',
  chapter_revision_changed: '章节版本有变动',
  chapter_order_changed: '章节顺序有变动',
  source_changed: '来源有变动',
};

/** 交付详情里那句"为什么算过期"；服务器没给原因时不编一个。 */
function staleReason(freshness: DeliveryArtifact['freshness']): string | null {
  if (freshness?.state !== 'stale') return null;
  return (freshness.reason && STALE_REASONS[freshness.reason]) || '内容可能已过期';
}

function chapterOrdinal(title: string): string {
  const match = /第\s*[0-9零一二两三四五六七八九十百]+\s*章/u.exec(title);
  return match ? match[0].replace(/\s+/gu, '') : '';
}

function safeFilePart(value: string): string {
  return value.replace(/[\\/:*?"<>|\u0000-\u001f]/gu, '').replace(/\s+/gu, ' ').trim();
}

/**
 * 下载时给作者的文件名（2026-12-13 评审 P1）。
 *
 * 内部产物叫 `delivery_<uuid>.md`，那是磁盘上的存储名；作者在下载文件夹里看到它
 * 只会以为是垃圾。这里用作品名 + 章节范围 + 生成日期，磁盘内容不变。
 */
export function deliveryDownloadName(
  artifact: DeliveryArtifact,
  fallbackTitle?: string,
  chapterTitles?: string[] | null,
): string {
  const base = safeFilePart(artifact.title?.trim() || fallbackTitle?.trim() || '章节交付') || '章节交付';
  const ordinals = (chapterTitles ?? []).map(chapterOrdinal);
  const range =
    ordinals.length > 0 && ordinals.every(Boolean)
      ? ordinals.length === 1
        ? ordinals[0]
        : `${ordinals[0]}至${ordinals[ordinals.length - 1]}`
      : artifact.chapterCount > 0
        ? `${artifact.chapterCount}章`
        : '';
  const stamp = /^\d{4}-\d{2}-\d{2}/u.test(artifact.createdAt)
    ? artifact.createdAt.slice(0, 10).replace(/-/gu, '')
    : '';
  const extension = artifact.format === 'markdown' ? 'md' : artifact.format || 'txt';
  return `${[base, range, stamp].filter(Boolean).join('-')}.${extension}`;
}

/** A delivery's names are frozen in its manifest; today's catalog is never a fallback. */
export function DeliveryHistoryRow({ artifact, projectId, projectName }: {
  artifact: DeliveryArtifact; projectId: string; projectName?: string;
}) {
  const [expanded, setExpanded] = useState(false);
  const [confirmStale, setConfirmStale] = useState(false);
  const setNotice = useDeliveryStore((state) => state.setNotice);
  const title = artifactTitle(artifact, projectName);
  const chapters = artifact.chapterTitles?.length === artifact.chapterCount ? artifact.chapterTitles : null;
  const range = chapters?.length
    ? chapters.length <= 2 ? chapters.join('、') : `${chapters[0]} … ${chapters[chapters.length - 1]}`
    : '章节范围未记录';
  const timestamp = deliveryTime(artifact.createdAt);
  const downloadName = deliveryDownloadName(artifact, projectName, chapters);
  const stale = staleReason(artifact.freshness);

  const runDownload = () => {
    void downloadDelivery(projectId, artifact, downloadName).then((result) => {
      if (result.kind === 'missing') setNotice('这份交付的文件已经不在磁盘上了，无法下载。');
      else if (result.kind === 'failed') setNotice('下载没有送达，先别当它成功了。');
      else if (result.kind === 'unauthorized') setNotice('登录状态已失效，请重新登录后再下载。');
    });
  };

  return <li data-testid="delivery-artifact-row" className="grid min-w-0 grid-cols-[auto_minmax(0,1fr)_auto] items-start gap-x-3 gap-y-1 rounded-control bg-inset px-3 py-2 sm:flex sm:gap-4">
    <TextSquare className="mt-1 size-3.5 shrink-0 text-ink-3" aria-hidden />
    <div className="col-start-2 row-start-1 min-w-0 sm:flex-1">
      <p className="flex flex-wrap items-center gap-2 break-words text-ui font-medium text-ink">
        <span>{title}</span>
        {stale ? (
          <span
            data-testid="delivery-stale"
            className="rounded-chip bg-orange-tint px-1.5 py-0.5 text-meta font-normal text-orange"
            title={stale}
          >
            已过期
          </span>
        ) : null}
      </p>
      <p className="mt-1 line-clamp-2 break-words text-ui text-ink-2 [overflow-wrap:anywhere]">{range}</p>
      <details className="group/delivery mt-1" onToggle={event => setExpanded(event.currentTarget.open)}>
        <summary className="flex min-h-8 pointer-coarse:min-h-11 cursor-pointer list-none items-center gap-1 rounded-control text-meta text-ink-2 hover:text-ink focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent [&::-webkit-details-marker]:hidden">
          交付详情<NavArrowDown aria-hidden className="size-3.5 transition-transform group-open/delivery:rotate-180 motion-reduce:transition-none" />
        </summary>
        {expanded ? <div className="flex min-w-0 flex-col gap-3 border-t border-line-soft pt-2">
          {chapters?.length ? <ol aria-label="本次交付包含的章节" tabIndex={0} className="max-h-48 list-decimal space-y-1 overflow-y-auto pl-5 text-ui text-ink-2">
            {chapters.map((chapter, index) => <li key={index} className="break-words [overflow-wrap:anywhere]">{chapter}</li>)}
          </ol> : null}
          <dl className="min-w-0 text-meta">
            <dt className="text-ink-2">下载文件名</dt>
            <dd className="mt-1 break-words text-ink-3" title={artifact.fileName || undefined}>
              {downloadName}
            </dd>
          </dl>
          {artifact.chapterOrderAdjusted ? (
            <p className="text-meta text-ink-3">
              文件内章序与上方目录不同：这份旧交付按生成时的选择顺序写入，重新生成可修正。
            </p>
          ) : null}
        </div> : null}
      </details>
      {confirmStale ? (
        <div
          role="alert"
          className="mt-2 rounded-control border border-line bg-orange-tint px-2.5 py-2 text-meta text-ink-2"
        >
          <p>这份交付生成后{stale}，现在下载的可能是旧稿。</p>
          <div className="mt-2 flex items-center gap-2">
            <Button
              size="xs"
              variant="accent"
              onClick={() => {
                setConfirmStale(false);
                runDownload();
              }}
            >
              仍要下载
            </Button>
            <Button size="xs" variant="quiet" onClick={() => setConfirmStale(false)}>
              取消
            </Button>
          </div>
        </div>
      ) : null}
    </div>
    <div className="col-start-2 row-start-2 flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-meta text-ink-3 sm:shrink-0 sm:flex-col sm:items-end">
      <time dateTime={artifact.createdAt || undefined} className="font-mono">{timestamp}</time>
      <span>{artifact.format} · <span className="font-mono">{byteSizeLabel(artifact.byteSize)}</span></span>
    </div>
    {artifact.hasFile === false
      // 文件已不在磁盘上：给一句话，不给一个点了没反应的死链（P0-2）。
      ? <span className="col-start-3 row-span-2 row-start-1 inline-flex min-h-11 shrink-0 items-center text-meta text-ink-3 sm:min-h-8">
        文件已不在磁盘上
      </span>
      : <a className="col-start-3 row-span-2 row-start-1 inline-flex min-h-11 shrink-0 items-center text-ui text-accent-ink underline sm:min-h-8"
        aria-label={`下载 ${title} · ${range} · ${timestamp}`}
        href={deliveryDownloadHref(projectId, artifact.id)}
        download={downloadName}
        onClick={(event) => {
          // 保留 href：中键/新标签页仍走原生路径。左键自己走一遍，好把失败说出来。
          if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return;
          event.preventDefault();
          if (stale) {
            setConfirmStale(true);
            return;
          }
          runDownload();
        }}
      >下载</a>}
  </li>;
}
