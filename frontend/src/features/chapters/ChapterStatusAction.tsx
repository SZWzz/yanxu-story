import { useEffect, useRef, useState } from 'react';
import { AlertDialog } from '@heroui/react';
import { Button } from '../../components/ui/Button';
import { invalidateChapters, fetchStoryChapter, type StoryChapterRow } from '../../services/story';
import { changeChapterStatus, readChapterStatusOperation, type ChapterStatusRequest } from '../../services/chapterStatus';
import { useDocumentsStore } from '../../state/documents';
import { invalidateChapterRead } from '../../state/chapterReadVersions';
import './chapter-status.css';

type Props = { projectId: string; chapterId: string; status: string; onChanged?: () => void | Promise<unknown> };
export function ChapterStatusAction(props: Props) {
  return <StatusAction key={`${props.projectId}:${props.chapterId}`} {...props} />;
}
function StatusAction({ projectId, chapterId, status, onChanged }: Props) {
  const key = `yanxu.chapter-status:${projectId}:${chapterId}`;
  const [pending, setPending] = useState<ChapterStatusRequest | null>(() => {
    try { return JSON.parse(sessionStorage.getItem(key) || 'null'); } catch { return null; }
  });
  const [open, setOpen] = useState(false);
  const [chapter, setChapter] = useState<(StoryChapterRow & { content: string }) | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  const mounted = useRef(true);
  const inFlight = useRef(false);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  // Saving can settle while this dialog is open; recheck at the actual confirmation.
  const documents = useDocumentsStore((state) => state.openDocuments);
  const saveStates = useDocumentsStore((state) => state.saveStates);
  const syncHolds = useDocumentsStore((state) => state.syncHolds);
  const localBlock = chapter ? documents.some((doc) => doc.path === chapter.note_path && (
    doc.dirty || (saveStates[doc.documentId]?.phase && saveStates[doc.documentId].phase !== 'idle') || syncHolds[doc.documentId]
  )) : false;
  const remember = (value: ChapterStatusRequest | null) => {
    setPending(value);
    try { if (value) sessionStorage.setItem(key, JSON.stringify(value)); else sessionStorage.removeItem(key); } catch { /* current mount retains the operation */ }
  };
  const done = () => {
    remember(null); setOpen(false); setProblem('');
    invalidateChapters();
    invalidateChapterRead(projectId, chapterId);
    void onChanged?.();
  };
  const prepare = async () => {
    setOpen(true); setProblem(''); setChapter(null);
    if (pending) return;
    setBusy(true);
    const result = await fetchStoryChapter(projectId, chapterId);
    if (!mounted.current) return;
    setBusy(false);
    if (result.kind !== 'ok' || result.chapter.id !== chapterId || (result.chapter.project_id && result.chapter.project_id !== projectId)) {
      setProblem('当前保存版本读不到，请关闭后重新打开章节核对。');
    } else if (result.chapter.status !== status) {
      setProblem('章节状态已变化，请关闭后重新查看。');
      invalidateChapters();
      invalidateChapterRead(projectId, chapterId);
      void onChanged?.();
    } else setChapter(result.chapter);
  };
  const submit = async (retry?: ChapterStatusRequest) => {
    if (inFlight.current || (!retry && (!chapter || localBlock))) return;
    const input = retry ?? {
      status: status === 'completed' ? 'drafting' as const : 'completed' as const,
      expected_revision_id: chapter!.current_revision_id, expected_updated_at: chapter!.updated_at,
      expected_content_hash: chapter!.content_hash, operation_id: `chapter-status-${crypto.randomUUID()}`,
    };
    inFlight.current = true; remember(input); setBusy(true); setProblem('');
    const result = await changeChapterStatus(projectId, chapterId, input);
    inFlight.current = false;
    if (!mounted.current) return;
    setBusy(false);
    if (result.kind === 'ok') done();
    else if (result.kind === 'refused') { remember(null); setChapter(null); setProblem(result.message); }
    else setProblem('状态变更结果尚未确认，请先核对操作结果。');
  };
  const reconcile = async () => {
    if (!pending || inFlight.current) return;
    setBusy(true);
    const result = await readChapterStatusOperation(projectId, chapterId, pending.operation_id);
    if (!mounted.current) return;
    setBusy(false);
    if (result.kind === 'ok') done();
    else setProblem('暂时无法确认章节是否已标为完成。可以稍后核对，或重试上一次操作。');
  };
  if (status === 'archived') return null;
  const completing = pending ? pending.status === 'completed' : status !== 'completed';
  return <>
    <Button size="xs" variant="secondary" onClick={() => void prepare()}>{status === 'completed' ? '恢复写作' : '确认本章完成'}</Button>
    <AlertDialog.Backdrop isOpen={open} onOpenChange={(next) => { if (!busy) setOpen(next); }} isDismissable={!busy} isKeyboardDismissDisabled={busy} className="fixed inset-0 z-50 bg-scrim p-4">
      <AlertDialog.Container size="sm" className="w-full max-w-lg">
        <AlertDialog.Dialog aria-label={completing ? '确认章节完成' : '恢复章节写作'} className="max-h-[85vh] w-full overflow-auto rounded-card border border-line bg-surface p-4 text-ink shadow-overlay">
          <AlertDialog.Header><AlertDialog.Heading className="text-title font-semibold">{completing ? '确认本章已经写完？' : '将本章恢复为写作中？'}</AlertDialog.Heading></AlertDialog.Header>
          <AlertDialog.Body>
            <p className="mt-3 text-ui text-ink-2">{completing ? '只确认当前保存版本已完成，正文保持原样。确认后可回到交付页重新检查。' : '正文保持原样，本章将重新进入写作中，暂不满足交付条件。'}</p>
            {busy ? <p role="status" className="mt-3 text-ui">正在核对章节…</p> : null}
            {chapter ? <><p className="mt-3 break-words text-ui font-medium">{chapter.title}</p><p className="mt-1 font-mono text-meta text-ink-3">保存版本 {chapter.current_revision_id.slice(-12)}</p><pre className="mt-3 max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-control bg-inset p-3 text-ui text-ink-2">{chapter.content.slice(0,1200)}{chapter.content.length > 1200 ? '\n…（保存正文节选）' : ''}</pre></> : null}
            {localBlock ? <p role="alert" className="mt-3 text-ui text-orange">正文有未保存修改或保存结果尚未确认，请先处理正文后再确认章节状态。</p> : null}
            {pending && !busy ? <p role="status" className="mt-3 text-ui text-ink-2">这次状态操作尚待核对，不会自动发送新的操作。</p> : null}
            {problem ? <p role="alert" className="mt-3 text-ui text-orange">{problem}</p> : null}
          </AlertDialog.Body>
          <AlertDialog.Footer className="mt-4 flex flex-wrap justify-end gap-2">
            <Button size="sm" variant="quiet" disabled={busy} onClick={() => setOpen(false)}>关闭</Button>
            {pending ? <><Button size="sm" disabled={busy} onClick={() => void reconcile()}>核对操作结果</Button>{problem.startsWith('尚未查到') ? <Button size="sm" variant="quiet" disabled={busy} onClick={() => void submit(pending)}>使用原操作重试</Button> : null}</> : chapter && !localBlock ? <Button size="sm" disabled={busy} onClick={() => void submit()}>{completing ? '确认完成' : '确认恢复写作'}</Button> : null}
          </AlertDialog.Footer>
        </AlertDialog.Dialog>
      </AlertDialog.Container>
    </AlertDialog.Backdrop>
  </>;
}
