import { createContext, useContext, useState, type ReactNode } from 'react';
import { ViewColumns2, Xmark } from 'iconoir-react';

import { useDocumentsStore } from '../state/documents';
import { dockStorageKey } from './dockMemory';
import { cn } from '../lib/utils';

const Comparison = createContext<((id: string) => void) | undefined>(undefined);
export const useCompareDocument = () => useContext(Comparison);

/** A second read-only view, never a second editor or copy of the draft. */
export function DockComparison({ projectId, workspaceRoot, focused, children }: {
  projectId: string; workspaceRoot: string; focused: boolean; children: ReactNode;
}) {
  const [id, setId] = useState('');
  const document = useDocumentsStore(state => id
    ? state.openDocuments.find(doc => doc.documentId === id && doc.projectId === projectId)
    : undefined);
  if (id && !document) setId('');
  const reference = focused ? undefined : document;
  const preference = dockStorageKey(workspaceRoot, projectId) + ':direction';
  const [vertical, setVertical] = useState(() => {
    try { return localStorage.getItem(preference) === 'vertical'; } catch { return false; }
  });
  function toggleDirection() {
    try { localStorage.setItem(preference, vertical ? 'horizontal' : 'vertical'); } catch { /* Session only. */ }
    setVertical(!vertical);
  }
  return (
    <Comparison.Provider value={setId}>
      <div className="@container/pair flex min-h-0 min-w-0 flex-1">
        <div className={cn('flex min-h-0 min-w-0 flex-1 flex-col', !vertical && '@4xl/pair:flex-row')}>
          <div className="flex min-h-0 min-w-0 flex-1 flex-col" style={{ width: reference ? undefined : '100%' }}>{children}</div>
          {reference && (
            <section aria-label="文稿对照" className={cn(
              'flex min-h-0 min-w-0 basis-1/3 flex-col motion-safe:animate-[fade-in_120ms_ease-out] border-t border-line bg-page text-ink',
              !vertical && '@4xl/pair:basis-2/5 @4xl/pair:border-t-0 @4xl/pair:border-l',
            )}>
              <header className="flex h-10 shrink-0 items-center gap-2 border-b border-line-soft bg-surface pr-1 pl-3 text-ui">
                <span title={reference.path} className="min-w-0 flex-1 truncate font-medium">{reference.path.replace(/\.md$/i, '')}</span>
                <span className="shrink-0 text-meta text-ink-3">{reference.dirty ? '未保存 · 只读' : '只读'}</span>
                <button
                  type="button" aria-label="上下对照" aria-pressed={vertical} title={vertical ? '左右对照' : '上下对照'}
                  onClick={toggleDirection}
                  className="hidden size-8 shrink-0 place-items-center rounded-control text-ink-2 hover:bg-hover focus-visible:ring-2 focus-visible:ring-accent @4xl/pair:grid"
                ><ViewColumns2 aria-hidden className={cn('size-4', vertical && 'rotate-90')} /></button>
                <button type="button" aria-label="结束对照" title="结束对照" onClick={() => setId('')}
                  className="grid size-8 shrink-0 place-items-center rounded-control text-ink-2 hover:bg-hover focus-visible:ring-2 focus-visible:ring-accent"
                ><Xmark className="size-4" aria-hidden /></button>
              </header>
              <div key={reference.documentId} role="document" tabIndex={0} aria-label={reference.path}
                className="min-h-0 flex-1 overflow-y-auto px-5 py-4 text-manuscript wrap-anywhere whitespace-pre-wrap focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent">
                {reference.truncated && <p className="mb-2 text-ui text-orange">仅显示已加载的部分文稿</p>}
                {reference.draft || <p className="text-ui text-ink-3">这份文稿还没有正文。</p>}
              </div>
            </section>
          )}
        </div>
      </div>
    </Comparison.Provider>
  );
}
