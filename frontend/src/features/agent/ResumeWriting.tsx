import { useEffect, useState } from 'react';
import { ChatBubble, Compass, Page } from 'iconoir-react';
import { Button } from '../../components/ui/Button';
import { fetchChapters, type StoryChapterRow } from '../../services/story';
import { useAgentStore } from '../../state/agent';
import { useDocumentsStore } from '../../state/documents';

type Recent = { projectId: string; phase: 'loading' | 'failed' | 'ready'; chapter: StoryChapterRow | null };

/** A return path only: the document owner still decides how to open/recover a draft. */
export function ResumeWriting({ projectId, onOpenDocument, onOpenBlueprint, onSelectTask }: {
  projectId: string;
  onOpenDocument: (path: string) => void;
  onOpenBlueprint: () => void;
  onSelectTask?: (id: string) => void;
}) {
  const active = useDocumentsStore(state => state.openDocuments.find(document => document.documentId === state.activeDocumentId && document.projectId === projectId));
  const sessions = useAgentStore(state => state.sessions);
  const sessionsProjectId = useAgentStore(state => state.projectId);
  const priority = { waiting: 0, unknown: 1, failed: 2, running: 3, queued: 3 };
  const task = sessionsProjectId === projectId ? [...sessions]
    .filter(row => row.project_id === projectId && !row.archived)
    .sort((a, b) => (a.attention ? priority[a.attention] : 4) - (b.attention ? priority[b.attention] : 4)
      || b.updated_at.localeCompare(a.updated_at))[0] : null;
  const taskHint = task?.attention === 'waiting' ? '任务待你处理'
    : task?.attention === 'unknown' ? '任务结果待核对'
    : task?.attention === 'failed' ? '任务需要重试'
    : task?.attention === 'queued' ? '任务排队中'
    : task?.attention === 'running' ? '任务仍在进行' : '最近任务';
  const [retry, setRetry] = useState(0);
  const [recent, setRecent] = useState<Recent>({ projectId, phase: 'loading', chapter: null });
  useEffect(() => {
    let current = true;
    setRecent({ projectId, phase: 'loading', chapter: null });
    void fetchChapters(projectId).then(result => {
      if (!current) return;
      const chapters = result.kind === 'ok' ? result.chapters.filter(row =>
        row.project_id === projectId && row.status !== 'archived' && row.content_available !== false && row.note_path?.trim(),
      ) : [];
      const chapter = [...chapters].sort((a, b) => {
        const time = (value: string) => Number.isFinite(Date.parse(value)) ? Date.parse(value) : 0;
        return time(b.updated_at) - time(a.updated_at) || a.id.localeCompare(b.id);
      })[0] ?? null;
      setRecent({ projectId, phase: result.kind === 'ok' ? 'ready' : 'failed', chapter });
    }).catch(() => { if (current) setRecent({ projectId, phase: 'failed', chapter: null }); });
    return () => { current = false; };
  }, [projectId, retry]);
  const chapter = recent.projectId === projectId ? recent.chapter : null;
  const path = active?.path ?? chapter?.note_path;
  const title = active?.path.split('/').pop() ?? chapter?.title ?? path;
  const unreadNotice = recent.projectId === projectId && recent.phase === 'failed' ? (
      <div className="flex flex-wrap items-center gap-2 text-meta text-ink-2" role="status">
        最近章节暂未读到
        <Button size="sm" variant="quiet" onClick={() => setRetry(value => value + 1)} aria-label="重试读取最近章节">重试</Button>
      </div>
    ) : null;
  if (!path && !(task && onSelectTask)) return unreadNotice;
  return (
    <div className="grid min-w-0 gap-3 sm:grid-cols-2">
      {path ? (
        <section aria-label="接着写" className="flex min-w-0 items-center rounded-card border border-line bg-surface transition-[transform,border-color,background-color] duration-150 hover:border-line-strong hover:bg-inset motion-safe:hover:-translate-y-0.5 motion-reduce:transition-none">
          <Button
            variant="quiet"
            className="h-auto min-h-16 min-w-0 flex-1 justify-start gap-3 px-3 py-2 text-left"
            aria-label={`继续写作：${title}`}
            onClick={() => onOpenDocument(path)}
          >
            <Page className="size-4 shrink-0 text-accent-ink" aria-hidden />
            <span className="flex min-w-0 flex-1 flex-col gap-1">
              <span className="text-meta font-normal text-ink-2">继续写作{active?.dirty ? ' · 有未保存修改' : ''}</span>
              <span className="truncate text-ui font-medium text-ink" title={path}>{title}</span>
            </span>
          </Button>
          <Button variant="quiet" className="mr-1 size-11 shrink-0 p-0" aria-label="查看蓝图" title="查看蓝图" onClick={onOpenBlueprint}>
            <Compass className="size-4" aria-hidden />
          </Button>
        </section>
      ) : unreadNotice}
      {task && onSelectTask ? (
        <section aria-label="返回任务" className="min-w-0 rounded-card border border-line bg-surface transition-[transform,border-color,background-color] duration-150 hover:border-line-strong hover:bg-inset motion-safe:hover:-translate-y-0.5 motion-reduce:transition-none">
          <Button
            variant="quiet"
            className="h-auto min-h-16 w-full min-w-0 justify-start gap-3 px-3 py-2 text-left"
            aria-label={`返回任务：${task.title.trim() || '未命名任务'}`}
            onClick={() => onSelectTask(task.id)}
          >
            <ChatBubble className="size-4 shrink-0 text-ink-2" aria-hidden />
            <span className="flex min-w-0 flex-1 flex-col gap-1">
              <span className="text-meta font-normal text-ink-2">{taskHint === '最近任务' ? '返回最近任务' : taskHint}</span>
              <span className="truncate text-ui font-medium text-ink" title={task.title}>{task.title.trim() || '未命名任务'}</span>
            </span>
            <span aria-hidden className="shrink-0 text-ink-3">→</span>
          </Button>
        </section>
      ) : null}
    </div>
  );
}
