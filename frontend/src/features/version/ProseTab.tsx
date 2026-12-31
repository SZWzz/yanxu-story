import { authorErrorDetail } from '../../lib/authorLabels';
import { useCallback, useEffect, useState } from 'react';
import { Page } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { documentWriteBlockers } from '../../domain/documentWriteBlockers';
import { newOperationId } from '../../lib/operationId';
import { localDateTime } from '../../lib/time';
import { fetchDocumentTree, readDocument, saveDocument } from '../../services/documents';
import { fetchChapters, type StoryChapterRow } from '../../services/story';
import { useDocumentsStore } from '../../state/documents';
import { invalidateChapterRead, invalidateChapterReadByPath } from '../../state/chapterReadVersions';
import {
  fetchChapterRevision,
  fetchChapterRevisions,
  type ChapterRevisionDetail,
  type ChapterRevisionRow,
} from '../../services/version';
import { ConfirmRestoreDialog } from './ConfirmRestoreDialog';
import { VersionDiffView } from './VersionDiffView';
import { SPLIT_LAYOUT, SPLIT_LIST } from './versionShared';

export function ProseTab({ projectId }: { projectId: string }) {
  const [chapters, setChapters] = useState<StoryChapterRow[]>([]);
  const [selectedChapter, setSelectedChapter] = useState<string | null>(null);
  const [revisions, setRevisions] = useState<ChapterRevisionRow[]>([]);
  const [selectedRevision, setSelectedRevision] = useState<string | null>(null);
  const [preview, setPreview] = useState<ChapterRevisionDetail | null>(null);
  const [currentContent, setCurrentContent] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<'diff' | 'raw'>('diff');
  const [detail, setDetail] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [restoring, setRestoring] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);

  const loadChapters = useCallback(async () => {
    const result = await fetchChapters(projectId);
    if (result.kind !== 'ok') {
      setDetail(result.kind === 'failed' ? authorErrorDetail(result.detail) : '章节读取失败');
      return;
    }
    setChapters(result.chapters);
    setSelectedChapter((current) => {
      if (current && result.chapters.some((row) => row.id === current)) return current;
      return result.chapters[0]?.id ?? null;
    });
  }, [projectId]);

  useEffect(() => {
    let live = true;
    void fetchChapters(projectId).then((result) => {
      if (!live) return;
      if (result.kind !== 'ok') {
        setDetail(result.kind === 'failed' ? authorErrorDetail(result.detail) : '章节读取失败');
        return;
      }
      setChapters(result.chapters);
      if (result.chapters.length > 0) setSelectedChapter(result.chapters[0].id);
    });
    return () => {
      live = false;
    };
  }, [projectId]);

  const loadRevisions = useCallback(
    async (chapterId: string) => {
      const result = await fetchChapterRevisions(projectId, chapterId);
      if (result.kind !== 'ok') {
        setDetail(result.kind === 'failed' ? authorErrorDetail(result.detail) : '修订读取失败');
        return;
      }
      setRevisions(result.revisions);
      const latest = result.revisions[result.revisions.length - 1];
      if (latest) setSelectedRevision(latest.id);
    },
    [projectId],
  );

  useEffect(() => {
    if (!selectedChapter) return;
    let live = true;
    setRevisions([]);
    setSelectedRevision(null);
    setPreview(null);
    void fetchChapterRevisions(projectId, selectedChapter).then((result) => {
      if (!live) return;
      if (result.kind !== 'ok') {
        setDetail(result.kind === 'failed' ? authorErrorDetail(result.detail) : '修订读取失败');
        return;
      }
      setRevisions(result.revisions);
      const latest = result.revisions[result.revisions.length - 1];
      if (latest) setSelectedRevision(latest.id);
    });
    return () => {
      live = false;
    };
  }, [projectId, selectedChapter]);

  useEffect(() => {
    if (!selectedChapter || !selectedRevision) return;
    let live = true;
    void fetchChapterRevision(projectId, selectedChapter, selectedRevision).then((result) => {
      if (!live) return;
      if (result.kind !== 'ok') {
        setDetail(result.kind === 'failed' ? authorErrorDetail(result.detail) : '这一版读不出来');
        return;
      }
      setPreview(result.revision);
    });
    return () => {
      live = false;
    };
  }, [projectId, selectedChapter, selectedRevision]);

  const chapter = chapters.find((row) => row.id === selectedChapter) ?? null;
  const currentRevisionId = chapter?.current_revision_id ?? '';

  useEffect(() => {
    if (!selectedChapter || !currentRevisionId) {
      setCurrentContent(null);
      return;
    }
    if (selectedRevision === currentRevisionId && preview) {
      setCurrentContent(preview.content);
      return;
    }
    let live = true;
    void fetchChapterRevision(projectId, selectedChapter, currentRevisionId).then((result) => {
      if (!live) return;
      if (result.kind === 'ok') setCurrentContent(result.revision.content);
      else setCurrentContent(null);
    });
    return () => {
      live = false;
    };
  }, [currentRevisionId, preview, projectId, selectedChapter, selectedRevision]);

  const requestRestoreProse = useCallback(() => {
    if (!chapter || !preview) return;
    const blocked = documentWriteBlockers(chapter.note_path, '历史版本');
    if (blocked) {
      setNotice(blocked);
      return;
    }
    setConfirmOpen(true);
  }, [chapter, preview]);

  const restoreProse = useCallback(async () => {
    if (!chapter || !preview) return;
    const blocked = documentWriteBlockers(chapter.note_path, '历史版本');
    if (blocked) {
      setConfirmOpen(false);
      setNotice(blocked);
      return;
    }
    setRestoring(true);
    setNotice(null);
    const tree = await fetchDocumentTree(projectId);
    if (tree.kind !== 'ok') {
      setRestoring(false);
      setConfirmOpen(false);
      setNotice(tree.kind === 'failed' ? authorErrorDetail(tree.detail) : '读不到文稿目录');
      return;
    }
    const document = tree.documents.find((row) => row.path === chapter.note_path);
    if (!document) {
      setRestoring(false);
      setConfirmOpen(false);
      setNotice('这一章对应的文件不在文稿目录里');
      return;
    }
    const current = await readDocument(projectId, document.document_id);
    if (current.kind !== 'ok') {
      setRestoring(false);
      setConfirmOpen(false);
      setNotice(current.kind === 'failed' ? authorErrorDetail(current.detail) : '读不到当前正文');
      return;
    }
    const saved = await saveDocument(projectId, {
      documentId: document.document_id,
      content: preview.content,
      expectedFingerprint: current.fingerprint,
      operationId: newOperationId(),
    });
    setRestoring(false);
    setConfirmOpen(false);
    if (saved.kind !== 'ok') {
      setNotice(saved.kind === 'failed' ? authorErrorDetail(saved.detail) : '恢复没有完成');
      return;
    }
    const docsStore = useDocumentsStore.getState();
    const openMatch = docsStore.openDocuments.find(
      (row) => row.documentId === document.document_id || row.path === chapter.note_path,
    );
    if (openMatch && !openMatch.dirty) {
      docsStore.applyServerVersion(openMatch.documentId, preview.content, saved.fingerprint);
    }
    invalidateChapterRead(projectId, chapter.id);
    invalidateChapterReadByPath(projectId, chapter.note_path);
    setNotice('已恢复这一版正文，并新增一条修订记录。');
    await Promise.all([loadChapters(), loadRevisions(chapter.id)]);
  }, [chapter, preview, projectId, loadChapters, loadRevisions]);

  return (
    <div className={SPLIT_LAYOUT} data-testid="version-prose">
      <div className={SPLIT_LIST}>
        <div role="listbox" aria-label="章节列表" className="min-h-0 flex-1 overflow-auto py-1">
          {detail ? <p className="px-3 py-2 text-ui text-orange">{detail}</p> : null}
          {chapters.map((row, index) => (
            <button
              key={row.id}
              type="button"
              role="option"
              data-testid="version-chapter-row"
              aria-selected={row.id === selectedChapter}
              onClick={() => setSelectedChapter(row.id)}
              className={
                row.id === selectedChapter
                  ? 'flex w-full items-center gap-2 bg-accent-tint px-3 py-1.5 text-left text-ui text-accent-ink'
                  : 'flex w-full items-center gap-2 px-3 py-1.5 text-left text-ui text-ink hover:bg-hover'
              }
            >
              <Page width={12} height={12} aria-hidden="true" className="shrink-0 text-ink-3" />
              <span className="w-5 shrink-0 font-mono text-meta text-ink-3">
                {String(index + 1).padStart(2, '0')}
              </span>
              <span className="truncate">{row.title}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="min-h-0 min-w-0 overflow-auto px-5 py-4">
        {notice ? (
          <p role="status" className="mb-3 text-ui text-ink-2">
            {notice}
          </p>
        ) : null}
        {chapter ? (
          <>
            <h2 className="text-body font-semibold text-ink">{chapter.title}</h2>
            <p className="text-meta text-ink-3">
              当前修订 <span className="font-mono">{currentRevisionId.slice(-8)}</span>
            </p>
            <div role="listbox" aria-label="正文修订历史" className="mt-3 flex flex-col gap-1" data-testid="version-revision-list">
              {[...revisions].reverse().map((row) => {
                const active = row.id === selectedRevision;
                const isCurrent = row.id === currentRevisionId;
                return (
                  <button
                    key={row.id}
                    type="button"
                    role="option"
                    aria-selected={active}
                    onClick={() => setSelectedRevision(row.id)}
                    className={
                      active
                        ? 'grid grid-cols-[1fr_auto] items-center gap-2 rounded-control bg-accent-tint px-2.5 py-1.5 text-left'
                        : 'grid grid-cols-[1fr_auto] items-center gap-2 rounded-control px-2.5 py-1.5 text-left hover:bg-hover'
                    }
                  >
                    <span>
                      <span className="block font-mono text-meta text-ink-3">
                        {localDateTime(row.created_at)}
                      </span>
                      <span className="block text-meta text-ink-2">
                        {row.author} · {row.content_length} 字
                      </span>
                    </span>
                    {isCurrent ? (
                      <span className="rounded-chip bg-accent-tint px-1 text-meta text-accent-ink">
                        当前
                      </span>
                    ) : null}
                  </button>
                );
              })}
            </div>
            {preview ? (
              <div className="mt-3 space-y-2">
                {selectedRevision !== currentRevisionId && currentContent !== null ? (
                  <div className="flex items-center gap-1" role="group" aria-label="修订对比模式">
                    <Button
                      size="xs"
                      variant={viewMode === 'diff' ? 'primary' : 'quiet'}
                      aria-pressed={viewMode === 'diff'}
                      onClick={() => setViewMode('diff')}
                    >
                      与当前对比
                    </Button>
                    <Button
                      size="xs"
                      variant={viewMode === 'raw' ? 'primary' : 'quiet'}
                      aria-pressed={viewMode === 'raw'}
                      onClick={() => setViewMode('raw')}
                    >
                      仅看所选版本
                    </Button>
                  </div>
                ) : null}
                {viewMode === 'diff' && selectedRevision !== currentRevisionId && currentContent !== null ? (
                  <VersionDiffView
                    before={currentContent}
                    after={preview.content}
                    beforeLabel="当前修订"
                    afterLabel={`修订 ${preview.id.slice(-8)}`}
                  />
                ) : (
                  <div className="max-h-56 overflow-auto rounded-card bg-inset px-3 py-2.5 text-ui leading-relaxed text-ink-2">
                    {preview.content.split(/\n{2,}/).filter(Boolean).map((paragraph, index) => (
                      <p key={index} className="mb-2 last:mb-0">
                        {paragraph}
                      </p>
                    ))}
                  </div>
                )}
              </div>
            ) : null}
            <div className="flex flex-wrap items-center gap-3 pt-4">
              <Button
                size="sm"
                variant="secondary"
                disabled={restoring || !preview || selectedRevision === currentRevisionId}
                onClick={requestRestoreProse}
              >
                {restoring ? '正在恢复…' : '恢复整章正文'}
              </Button>
              <span className="text-meta text-ink-3">
                恢复后会新增一条修订记录，当前这一版仍会保留。
              </span>
            </div>
            <ConfirmRestoreDialog
              open={confirmOpen}
              title="确认恢复历史正文"
              targetLabel={
                preview
                  ? `${chapter.title} · ${localDateTime(preview.created_at)}（${preview.id.slice(-8)}）`
                  : chapter.title
              }
              impact="将用所选版本替换本章全部正文，并记录这次恢复。现在的正文仍可在修订历史中找到。"
              confirmLabel="确认恢复正文"
              busy={restoring}
              onCancel={() => setConfirmOpen(false)}
              onConfirm={() => {
                void restoreProse();
              }}
            />
          </>
        ) : (
          <p className="text-ui text-ink-3">还没有章节。</p>
        )}
      </div>
    </div>
  );
}
