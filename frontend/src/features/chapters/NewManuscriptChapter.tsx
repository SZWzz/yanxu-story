import { useLayoutEffect, useRef, useState } from 'react';
import { Modal } from '@heroui/react';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { Button } from '../../components/ui/Button';
import { fetchDocumentOperation } from '../../services/documents';
import { createStoryChapter, fetchChapters, invalidateChapters, type StoryChapterRow } from '../../services/story';
import { chapterNotePath, chapterTitleFromInput, newOperationId } from '../blueprint/chapterPreparation';

interface Intent {
  operation_id: string;
  title: string;
  note_path: string;
}

export function NewManuscriptChapter({ projectId, onCreated, onClose }: {
  projectId: string;
  onCreated: (path: string) => void;
  onClose: () => void;
}) {
  const [title, setTitle] = useState('');
  const [pending, setPending] = useState<Intent | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const inFlight = useRef(false);
  useLayoutEffect(() => () => { inFlight.current = false; }, [projectId]);

  function matches(row: StoryChapterRow, intent: Intent) {
    return row.project_id === projectId && row.id && row.status !== 'archived'
      && row.note_path === intent.note_path && row.title === intent.title;
  }

  async function verify(intent: Intent) {
    // An interrupted response may have committed the write. Only read its
    // receipt and the current directory until the host resolves the outcome.
    const receipt = await fetchDocumentOperation(projectId, intent.operation_id);
    if (!inFlight.current) return;
    if (receipt.kind === 'ok' && receipt.status === 'failed') {
      setPending(null);
      setError('这次未建成章节，可以修改标题后重试。');
      return;
    }
    if (receipt.kind !== 'ok' || receipt.status !== 'applied') {
      setError('暂时无法确认是否已建章。请稍后核对，避免重复创建。');
      return;
    }
    invalidateChapters(projectId);
    const list = await fetchChapters(projectId);
    if (!inFlight.current) return;
    if (list.kind === 'ok' && list.chapters.some(row => matches(row, intent))) {
      onCreated(intent.note_path);
    } else {
      setError('已收到成功回执，目录里还没找到对应章节。请稍后核对。');
    }
  }

  async function submit() {
    if (inFlight.current || !title.trim()) return;
    inFlight.current = true;
    setBusy(true);
    setError('');
    try {
      if (pending) {
        await verify(pending);
        return;
      }
      const list = await fetchChapters(projectId);
      if (!inFlight.current) return;
      if (list.kind !== 'ok' || list.chapters.some(row => row.project_id !== projectId)) {
        setError(list.kind === 'unauthorized' ? '请登录后再新建章节。' : '暂时无法读取本书目录，请重试。');
        return;
      }
      const name = chapterTitleFromInput(title);
      const intent = {
        title: name,
        note_path: chapterNotePath(name, list.chapters.map(row => row.note_path)),
        operation_id: newOperationId(),
      };
      const result = await createStoryChapter(projectId, { ...intent, status: 'drafting', content: '' });
      if (!inFlight.current) return;
      if (result.kind === 'ok' && matches(result.chapter, intent)) {
        onCreated(intent.note_path);
      } else if (result.kind === 'unknown-outcome' || result.kind === 'ok') {
        setPending(intent);
        await verify(intent);
      } else {
        setError(result.kind === 'refused' ? result.message : result.kind === 'unauthorized'
          ? '请登录后再新建章节。' : '未能新建章节，请检查标题后重试。');
      }
    } finally {
      if (inFlight.current) {
        inFlight.current = false;
        setBusy(false);
      }
    }
  }

  return (
    <Modal.Backdrop isOpen isDismissable={!busy} isKeyboardDismissDisabled={busy}
      onOpenChange={open => { if (!open && !inFlight.current) onClose(); }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4">
      <Modal.Container placement="center" scroll="inside" size="sm" className="w-full max-w-sm p-0">
        <Modal.Dialog aria-label="新建章节"
          className="max-h-[88dvh] w-full overflow-y-auto rounded-window bg-surface p-5 text-ink shadow-overlay outline-none">
          <Modal.Heading className="mb-4 text-title font-semibold">新建章节</Modal.Heading>
          <form className="flex flex-col gap-4" onSubmit={event => { event.preventDefault(); void submit(); }}>
            <ProjectTextField autoFocus label="章节标题" value={title} maxLength={120}
              disabled={busy || !!pending} placeholder="例如，第一章 雨停以后"
              description="新章会加入本书目录，正文留空。"
              onChange={value => { setTitle(value); setError(''); }}
              onKeyDown={event => {
                if (event.key === 'Enter' && event.nativeEvent.isComposing) event.preventDefault();
              }} />
            {error && <p role="alert" className="text-ui text-red">{error}</p>}
            <div className="flex flex-wrap justify-end gap-2">
              <Button size="md" variant="quiet" className="min-h-11 sm:min-h-9" disabled={busy}
                onClick={onClose}>{pending ? '关闭' : '取消'}</Button>
              <Button size="md" variant="accent" className="min-h-11 sm:min-h-9" type="submit"
                disabled={busy || !title.trim()}>
                {busy ? '处理中…' : pending ? '核对创建结果' : '建立并开始写作'}
              </Button>
            </div>
          </form>
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}
