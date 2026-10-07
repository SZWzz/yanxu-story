import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { MoreHoriz, Page, Trash } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { fetchDocumentOperation, newOperationId, trashPath } from '../../services/documents';
import { recoveryStore } from '../../services/recovery';
import { useDocumentsStore } from '../../state/documents';
import { blueprintEditorIdentity, editorDraftDirty, editorRecoveryDocumentId, useEditorDrafts } from './editorDrafts';
import type { BlueprintChapterSummary } from './types';

const pendingDeletes = new Map<string, string>();
const pendingKey = (projectId: string, chapterId: string, path: string) => `storyide.blueprint-trash.v1:${projectId}:${chapterId}:${path}`;
function pendingOperation(key: string): string | null {
  try { return sessionStorage.getItem(key) ?? pendingDeletes.get(key) ?? null; } catch { return pendingDeletes.get(key) ?? null; }
}
function rememberOperation(key: string, value: string | null) {
  if (value) pendingDeletes.set(key, value); else pendingDeletes.delete(key);
  try { if (value) sessionStorage.setItem(key, value); else sessionStorage.removeItem(key); } catch { /* 本机会话内仍保留待核对操作号。 */ }
}

export function BlueprintChapterActions({ chapter, onOpenDocument, onDelete }: {
  chapter: BlueprintChapterSummary;
  onOpenDocument: (path: string) => void;
  onDelete: (opener: HTMLButtonElement | null) => void;
}) {
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState({ left: 0, top: 0 });
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const menuId = useId();
  const close = (returnFocus = false) => { setOpen(false); if (returnFocus) trigger.current?.focus(); };

  useLayoutEffect(() => {
    if (!open || !trigger.current) return;
    const rect = trigger.current.getBoundingClientRect();
    setPosition({ left: Math.max(8, Math.min(rect.right - 192, window.innerWidth - 200)), top: rect.bottom + 88 < window.innerHeight ? rect.bottom + 4 : Math.max(8, rect.top - 84) });
    menu.current?.querySelector<HTMLButtonElement>('[role="menuitem"]')?.focus();
    const outside = (event: PointerEvent) => { if (!trigger.current?.contains(event.target as Node) && !menu.current?.contains(event.target as Node)) setOpen(false); };
    const dismiss = () => setOpen(false);
    document.addEventListener('pointerdown', outside);
    window.addEventListener('scroll', dismiss, true);
    window.addEventListener('resize', dismiss);
    return () => { document.removeEventListener('pointerdown', outside); window.removeEventListener('scroll', dismiss, true); window.removeEventListener('resize', dismiss); };
  }, [open]);

  return <>
    <button ref={trigger} type="button" aria-label={`${chapter.title}的更多操作`} aria-haspopup="menu" aria-expanded={open} aria-controls={open ? menuId : undefined}
      className="grid size-8 shrink-0 place-items-center rounded-control text-ink-3 hover:bg-hover-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      onClick={() => setOpen((value) => !value)}><MoreHoriz aria-hidden className="size-4" /></button>
    {open ? createPortal(<div ref={menu} id={menuId} role="menu" aria-label={`${chapter.title}的更多操作`} style={position}
      className="fixed z-50 w-48 rounded-control border border-line bg-surface p-1 shadow-overlay"
      onKeyDown={(event) => {
        if (event.key === 'Escape') { event.preventDefault(); close(true); return; }
        if (event.key === 'Tab') { close(); return; }
        const items = Array.from(menu.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not(:disabled)') ?? []);
        const index = items.indexOf(document.activeElement as HTMLButtonElement);
        if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key) && items.length) {
          event.preventDefault();
          const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
          items[next]?.focus();
        }
      }}>
      <button type="button" role="menuitem" disabled={!chapter.note_path} className="flex h-9 w-full items-center gap-2 rounded-control px-2 text-ui text-ink-2 hover:bg-hover focus:bg-hover focus:outline-none disabled:opacity-50" onClick={() => { close(true); onOpenDocument(chapter.note_path); }}><Page aria-hidden className="size-4" />打开正文</button>
      <button type="button" role="menuitem" disabled={!chapter.note_path} className="flex h-9 w-full items-center gap-2 rounded-control px-2 text-ui text-red hover:bg-red-tint focus:bg-red-tint focus:outline-none disabled:opacity-50" onClick={() => { close(); onDelete(trigger.current); }}><Trash aria-hidden className="size-4" />删除章节</button>
    </div>, document.body) : null}
  </>;
}

function localBlock(projectId: string, chapter: BlueprintChapterSummary): string | null {
  const blueprint = useEditorDrafts.getState().read(blueprintEditorIdentity(projectId, chapter.scope_key));
  if (blueprint && (editorDraftDirty(blueprint) || blueprint.inFlight || blueprint.unknown)) return '本章蓝图有未保存修改或操作尚未确认，请先保存、核对或放弃修改。';
  const documents = useDocumentsStore.getState();
  for (const document of documents.openDocuments.filter((row) => row.path === chapter.note_path)) {
    const phase = documents.saveStates[document.documentId]?.phase;
    if (document.dirty || (phase && phase !== 'idle') || documents.syncHolds[document.documentId]) return '本章正文有未保存修改或操作尚未确认，请先处理文稿再删除。';
  }
  return null;
}

export function BlueprintChapterDeleteDialog({ projectId, chapter, onClose, onDeleted }: {
  projectId: string; chapter: BlueprintChapterSummary; onClose: () => void; onDeleted: () => Promise<void>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const operationKey = pendingKey(projectId, chapter.chapter_id, chapter.note_path);
  const operation = useRef<string | null>(pendingOperation(operationKey));
  const busy = useRef(false);
  const titleId = useId();
  const [phase, setPhase] = useState<'ready' | 'working' | 'unknown'>(operation.current ? 'unknown' : 'ready');
  const [recovery, setRecovery] = useState<'checking' | 'ready' | 'failed'>('checking');
  const [recoveryBlock, setRecoveryBlock] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  // 删除确认打开后，自动保存与操作回执仍可能到达，阻塞条件跟随现有 owner。
  useEditorDrafts((state) => state.buffers);
  useDocumentsStore((state) => state.openDocuments);
  useDocumentsStore((state) => state.saveStates);
  useDocumentsStore((state) => state.syncHolds);
  const blocked = localBlock(projectId, chapter) ?? recoveryBlock;
  const closeModal = () => {
    const node = dialog.current;
    if (node?.open) { if (typeof node.close === 'function') node.close(); else node.removeAttribute('open'); }
  };
  const cancelDeletion = () => { closeModal(); onClose(); };

  const checkRecovery = async (): Promise<string | null> => {
    const records = await recoveryStore.list(projectId);
    const blueprint = useEditorDrafts.getState().read(blueprintEditorIdentity(projectId, chapter.scope_key));
    const documents = useDocumentsStore.getState().openDocuments;
    const hasSavedLocal = records.some((record) => record.kind === 'blueprint'
      ? !blueprint && record.documentId === editorRecoveryDocumentId(blueprintEditorIdentity(projectId, chapter.scope_key))
      : record.path === chapter.note_path && !documents.some((document) => document.documentId === record.documentId && !document.dirty));
    return hasSavedLocal ? '本章还有本地未保存稿，请打开蓝图或正文，先保存或放弃修改。' : null;
  };

  useEffect(() => {
    const node = dialog.current;
    if (node && !node.open) { if (typeof node.showModal === 'function') node.showModal(); else node.setAttribute('open', ''); }
    node?.querySelector<HTMLButtonElement>('button')?.focus();
    let active = true;
    void checkRecovery().then((reason) => { if (active) { setRecoveryBlock(reason); setRecovery('ready'); } }).catch(() => { if (active) setRecovery('failed'); });
    return () => { active = false; };
    // 此组件以 project/chapter 为 key，打开时只核对一次，提交前再核对。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const remove = async () => {
    if (busy.current || phase === 'unknown' || blocked || recovery !== 'ready') return;
    busy.current = true;
    setPhase('working'); setMessage(null);
    try {
      const reason = localBlock(projectId, chapter) ?? await checkRecovery();
      if (reason) { setRecoveryBlock(reason); setPhase('ready'); return; }
      operation.current ??= newOperationId();
      rememberOperation(operationKey, operation.current);
      const result = await trashPath(projectId, chapter.note_path, operation.current);
      if (result.kind === 'applied') { rememberOperation(operationKey, null); closeModal(); await onDeleted(); return; }
      if (result.kind === 'unknown' || (result.kind === 'failed' && result.detail === 'network')) {
        setPhase('unknown'); setMessage('删除结果尚未确认，请核对这次操作；不会重复提交。'); return;
      }
      operation.current = null;
      rememberOperation(operationKey, null);
      setPhase('ready');
      setMessage(result.kind === 'unauthorized' ? '需要登录才能删除章节。' : result.kind === 'needs-confirmation' ? '目标路径已变为目录，已停止删除；请在文稿中核对。' : `删除未完成：${result.detail}`);
    } catch {
      // 本地核对失败发生在提交之前，已发送操作则只能核对回执。
      if (operation.current) { setPhase('unknown'); setMessage('删除结果尚未确认，请核对这次操作；不会重复提交。'); }
      else { setRecovery('failed'); setPhase('ready'); }
    } finally { busy.current = false; }
  };

  const reconcile = async () => {
    if (busy.current || !operation.current) return;
    busy.current = true;
    try {
      const result = await fetchDocumentOperation(projectId, operation.current);
      if (result.kind === 'ok' && result.status === 'applied') { rememberOperation(operationKey, null); closeModal(); await onDeleted(); return; }
      if (result.kind === 'ok' && result.status === 'failed') { operation.current = null; rememberOperation(operationKey, null); setPhase('ready'); setMessage('核对确认删除未完成，可以重新尝试。'); return; }
      setMessage('这次删除尚未确认，请稍后再核对；不会重复提交。');
    } catch {
      setMessage('这次删除尚未确认，请稍后再核对；不会重复提交。');
    } finally { busy.current = false; }
  };

  return <dialog ref={dialog} aria-labelledby={titleId} aria-modal="true" className="fixed inset-0 z-50 m-auto w-[calc(100%_-_32px)] max-w-sm rounded-card border border-line bg-surface p-4 text-ink shadow-overlay backdrop:bg-ink/30"
    onCancel={(event) => { event.preventDefault(); if (phase !== 'working') cancelDeletion(); }}>
    <h2 id={titleId} className="text-title font-semibold">删除章节？</h2>
    <p className="mt-3 break-words text-ui text-ink-2">「{chapter.title}」的正文将移入本项目的文稿回收区，章节将从蓝图目录隐藏。蓝图和修订历史保留，恢复正文后可重新打开。</p>
    <p className="mt-2 break-all font-mono text-meta text-ink-3">{chapter.note_path}</p>
    {recovery === 'checking' ? <p role="status" className="mt-3 text-ui text-ink-3">正在核对本地草稿…</p> : null}
    {recovery === 'failed' ? <p role="alert" className="mt-3 text-ui text-orange">本地草稿未能核对，暂不能删除；关闭后重试。</p> : null}
    {blocked ? <p role="alert" className="mt-3 text-ui text-orange">{blocked}</p> : null}
    {message ? <p role="status" className="mt-3 text-ui text-orange">{message}</p> : null}
    {phase === 'unknown' && !message ? <p role="status" className="mt-3 text-ui text-orange">上次删除结果尚未确认，请先核对操作结果。</p> : null}
    <div className="mt-4 flex flex-wrap justify-end gap-2">
      <Button size="sm" variant="quiet" disabled={phase === 'working'} onClick={cancelDeletion}>取消</Button>
      {phase === 'unknown' ? <Button size="sm" onClick={() => { void reconcile(); }}>核对操作结果</Button> : <Button size="sm" variant="danger" disabled={phase === 'working' || recovery !== 'ready' || Boolean(blocked)} onClick={() => { void remove(); }}>{phase === 'working' ? '正在删除…' : '确认删除章节'}</Button>}
    </div>
  </dialog>;
}
