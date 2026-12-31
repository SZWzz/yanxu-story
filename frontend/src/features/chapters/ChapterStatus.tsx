import { storyChapterStatusLabel } from '../story/storyLabels';

const tone: Record<string, string> = {
  completed: 'bg-green', drafting: 'bg-accent', review: 'bg-orange',
};

/** The author's writing status is independent of saving, review and blueprint alignment. */
export function ChapterStatus({ status }: { status: string }) {
  return <span aria-label="章节状态" title="章节写作状态" className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap text-meta font-normal text-ink-2">
    <span aria-hidden className={'size-1.5 rounded-full ' + (tone[status] ?? 'bg-ink-3')} />
    {storyChapterStatusLabel(status)}
  </span>;
}
