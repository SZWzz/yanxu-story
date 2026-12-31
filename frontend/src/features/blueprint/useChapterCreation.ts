import { useEffect, useRef, useState } from 'react';

import { createStoryChapter } from '../../services/story';
import { fetchDocumentOperation } from '../../services/documents';
import { chapterNotePath, chapterTitleFromInput, newOperationId } from './chapterPreparation';
import { blueprintEditorIdentity, useEditorDrafts } from './editorDrafts';
import { useBlueprintStore } from './state';

/** The passage remains in the book. Only the confirmed, empty chapter receives a working copy. */
function startDraft(projectId: string, scopeKey: string, text: string) {
  const state = useBlueprintStore.getState();
  const target = state.current;
  const identity = blueprintEditorIdentity(projectId, scopeKey);
  const drafts = useEditorDrafts.getState();
  const prior = drafts.read(identity);
  if (state.scopeKey !== scopeKey || target?.project_id !== projectId || target.target_ref.scope_key !== scopeKey
    || target.scope.kind !== 'chapter' || 'chapter:' + target.scope.chapter_id !== scopeKey
    || target.content.kind !== 'chapter' || target.alignment !== 'empty'
    || prior?.dirty || prior?.inFlight || prior?.unknown || prior?.serverDraftId) return false;
  drafts.seed(identity, {
    content: { ...target.content, direction: text },
    baseContent: target.content,
    baseContentHash: target.content_hash,
    baseAdoptedRevisionId: target.adopted_revision_id,
    baseBookRevisionId: target.target_ref.book_revision_id,
  });
  return true;
}

export function useChapterCreation(projectId: string, onCreated: (fromOutline: boolean) => void) {
  const pending = useRef<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [createMessage, setCreateMessage] = useState<string | null>(null);
  useEffect(() => {
    setCreating(false);
    setCreateMessage(null);
    return () => { pending.current = null; };
  }, [projectId]);

  const createChapter = async (rawTitle: string, passage?: string) => {
    if (pending.current) return;
    const initial = useBlueprintStore.getState();
    if (initial.projectId !== projectId) return;
    const title = chapterTitleFromInput(rawTitle);
    const notePath = chapterNotePath(title, initial.chapters.map(row => row.note_path));
    const operation = newOperationId();
    const active = () => pending.current === operation && useBlueprintStore.getState().generation === initial.generation;
    pending.current = operation;
    setCreating(true);
    setCreateMessage(null);
    try {
      const result = await createStoryChapter(projectId, { title, note_path: notePath, operation_id: operation });
      if (!active()) return;
      if (result.kind !== 'ok' && result.kind !== 'unknown-outcome') {
        setCreateMessage(result.kind === 'refused' ? '新建章节被拒绝：' + result.message
          : result.kind === 'unauthorized' ? '需要登录才能新建章节。' : '新建章节失败，可以换一个标题重试。');
        return;
      }

      // Keep the same operation locked during both reads. No retry of the write.
      const receipt = result.kind === 'unknown-outcome' ? await fetchDocumentOperation(projectId, operation) : null;
      if (!active()) return;
      const rows = await initial.loadChapters(projectId, null);
      if (!active()) return;
      if (receipt?.kind === 'ok' && receipt.status === 'failed') {
        setCreateMessage('上一次新建没有建成功，可以换一个标题或路径重试。');
        return;
      }
      if (receipt && (receipt.kind !== 'ok' || receipt.status !== 'applied')) {
        setCreateMessage('暂时无法确认是否创建成功。请先查看已刷新的章节目录，避免重复创建。');
        return;
      }
      const id = result.kind === 'ok'
        ? result.chapter.project_id === projectId && result.chapter.id
        : rows.find(row => row.note_path === notePath && row.title === title)?.chapter_id;
      if (!id) {
        setCreateMessage('已收到建章回执，目录里还没找到对应的章。请刷新目录核对，避免重复创建。');
        return;
      }
      if (useBlueprintStore.getState().currentEpoch !== initial.currentEpoch) {
        setCreateMessage('已新建章节「' + title + '」。' + (passage ? '选段仍在大纲里。' : ''));
        return;
      }
      onCreated(!!passage);
      const scope = 'chapter:' + id;
      await initial.loadCurrent(projectId, scope);
      if (!active() || useBlueprintStore.getState().scopeKey !== scope) return;
      if (passage) {
        setCreateMessage(startDraft(projectId, scope, passage)
          ? '选段已带入本章草稿，正文留空。'
          : '空章已创建。未能安全带入选段，原文仍在全书大纲里。');
      } else {
        setCreateMessage(receipt ? '已确认章节创建成功「' + title + '」，已打开它的蓝图。'
          : '已新建章节「' + title + '」，正文留空。');
      }
    } finally {
      if (pending.current === operation) {
        pending.current = null;
        setCreating(false);
      }
    }
  };
  return { createChapter, creating, createMessage, setCreateMessage };
}
