import { useState } from 'react';
import { NavArrowDown, TextSquare } from 'iconoir-react';
import { deliveryDownloadHref, downloadDelivery, type DeliveryArtifact } from '../../services/delivery';
import { useDeliveryStore } from '../../state/delivery';

function artifactTitle(artifact: DeliveryArtifact, projectName?: string): string {
  const name = artifact.title?.trim() || (artifact.fileName && !/^delivery[_-]/i.test(artifact.fileName)
    ? artifact.fileName : projectName?.trim() || '章节交付');
  return artifact.chapterCount > 0 ? `${name} · ${artifact.chapterCount} 章` : name;
}

function deliveryTime(value: string): string {
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return '生成时间未记录';
  const pad = (part: number) => String(part).padStart(2, '0');
  return `${date.getFullYear()}/${pad(date.getMonth() + 1)}/${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function byteSizeLabel(bytes: number | null): string {
  if (bytes === null || bytes < 0) return '大小未记录';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** A delivery's names are frozen in its manifest; today's catalog is never a fallback. */
export function DeliveryHistoryRow({ artifact, projectId, projectName }: {
  artifact: DeliveryArtifact; projectId: string; projectName?: string;
}) {
  const [expanded, setExpanded] = useState(false);
  const setNotice = useDeliveryStore((state) => state.setNotice);
  const title = artifactTitle(artifact, projectName);
  const chapters = artifact.chapterTitles?.length === artifact.chapterCount ? artifact.chapterTitles : null;
  const range = chapters?.length
    ? chapters.length <= 2 ? chapters.join('、') : `${chapters[0]} … ${chapters[chapters.length - 1]}`
    : '章节范围未记录';
  const timestamp = deliveryTime(artifact.createdAt);
  return <li data-testid="delivery-artifact-row" className="grid min-w-0 grid-cols-[auto_minmax(0,1fr)_auto] items-start gap-x-3 gap-y-1 rounded-control bg-inset px-4 py-3 sm:flex sm:gap-4">
    <TextSquare className="mt-1 size-3.5 shrink-0 text-ink-3" aria-hidden />
    <div className="col-start-2 row-start-1 min-w-0 sm:flex-1">
      <p className="break-words text-ui font-medium text-ink">{title}</p>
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
            <dt className="text-ink-2">文件名</dt>
            <dd className="mt-1 break-all font-mono text-ink-3">{artifact.fileName || '文件名未记录'}</dd>
          </dl>
        </div> : null}
      </details>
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
        onClick={(event) => {
          // 保留 href：中键/新标签页仍走原生路径。左键自己走一遍，好把失败说出来。
          if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return;
          event.preventDefault();
          void downloadDelivery(projectId, artifact).then((result) => {
            if (result.kind === 'missing') setNotice('这份交付的文件已经不在磁盘上了，无法下载。');
            else if (result.kind === 'failed') setNotice('下载没有送达，先别当它成功了。');
            else if (result.kind === 'unauthorized') setNotice('登录状态已失效，请重新登录后再下载。');
          });
        }}
        download>下载</a>}
  </li>;
}
