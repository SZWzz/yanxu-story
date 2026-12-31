import { useState } from 'react';
import { Button as HeroButton } from '@heroui/react';

import { useDocumentsStore } from '../../state/documents';
import { DraftDiffViewer } from './DraftDiffViewer';

/**
 * The server moved under the author (T12, main plan §5 外部变化 / §5.1 服务端变化
 * 遇到 dirty draft): keep the local text, show what is on disk, and let the author
 * choose. Scoped strictly to the active document so another tab's conflict never
 * intrudes on the draft currently on screen.
 */
export function RemoteChange({
  documentId,
  onRecheck,
}: {
  /** The document on screen: a notice about another tab belongs to that tab. */
  documentId: string | null;
  onRecheck?: () => void;
}) {
  const conflict = useDocumentsStore((state) =>
    documentId ? state.conflictsById[documentId] ?? null : null,
  );
  const draft = useDocumentsStore((state) =>
    documentId
      ? state.openDocuments.find((document) => document.documentId === documentId)?.draft ?? null
      : null,
  );
  const [comparing, setComparing] = useState(false);
  const saveState = useDocumentsStore((state) => (documentId ? state.saveStates[documentId] : undefined));

  if (!documentId || !conflict || draft === null) {
    if (saveState?.phase === 'blocked') return <BlockedNotice detail={saveState.detail} />;
    return null;
  }

  return (
    <div
      role="alert"
      aria-label="已保存版本已变化"
      className="flex shrink-0 flex-col gap-2 rounded-control border border-orange/40 bg-orange-tint/40 px-3 py-2 text-ui text-ink"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span>
          《{conflict.path}》的已保存版本有改动，可能来自其他编辑器、AI 助手或另一个标签页。你的草稿还在，请比较后再选择。
        </span>
        <span className="ml-auto flex shrink-0 items-center gap-1">
          <HeroButton variant="tertiary" size="sm" onPress={() => setComparing((value) => !value)} aria-expanded={comparing}>
            {comparing ? '收起对比' : '比较两版'}
          </HeroButton>
          <HeroButton
            variant="tertiary"
            size="sm"
            onPress={() => {
              useDocumentsStore.getState().acceptRemoteVersion(documentId);
              setComparing(false);
            }}
          >
            采用已保存版本
          </HeroButton>
          <HeroButton
            variant="primary"
            size="sm"
            onPress={() => {
              // Keeps the local text and clears the version, so the next write is a
              // compare-and-swap against a freshly read one — never a blind overwrite.
              useDocumentsStore.getState().keepLocalVersion(documentId);
              setComparing(false);
              onRecheck?.();
            }}
          >
            保留我的并重新保存
          </HeroButton>
        </span>
      </div>
      {comparing && (
        <DraftDiffViewer
          beforeLabel="你的草稿"
          afterLabel="已保存版本"
          before={draft}
          after={conflict.remote.content}
        />
      )}
    </div>
  );
}

/** The file itself is not where the identity says it is. Distinct from a version conflict. */
function BlockedNotice({ detail }: { detail: string | null }) {
  const wording: Record<string, string> = {
    'remote-missing': '磁盘上已经没有这个文件了（可能被外部删除）。保存前请先在文件树里刷新并确认位置。',
    'remote-trashed': '这个文件已被移入回收区。你的草稿仍在浏览器里，先决定是恢复文件还是另存。',
    'remote-escaped': '这个文件指向项目外的位置。为保护其他文件，已暂停保存。',
    'identity-gone': '找不到原文稿。请检查它是否被移动或删除。',
    'no-version': '还没读到已保存的版本，暂时无法保存。',
  };
  return (
    <p
      role="status"
      className="shrink-0 rounded-control border border-orange/40 bg-orange-tint/40 px-3 py-2 text-ui text-ink"
    >
      {wording[detail ?? ''] ?? '暂时无法确认已保存版本，草稿保留在本机。'}
    </p>
  );
}
