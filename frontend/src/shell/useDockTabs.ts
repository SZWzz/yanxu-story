import { useEffect, useRef, useState } from 'react';
import { useDocumentsStore, type DocumentDraft } from '../state/documents';
import { hasDirtyActiveSection } from '../features/story/material-editing/materialEditCoordinator';
import { editorDraftDirty, useEditorDrafts } from '../features/blueprint/editorDrafts';
import { WORKSPACE_SECTION_LABELS } from '../domain/workspace';
import type { DockSection, DockView } from './DockedSectionPanel';
import { useCompareDocument } from './DockComparison';
import {
  canRemember, dockStorageKey, fileKey, forgetTabs, isFile, moveTab, readDockMemory,
  syncTabs, writeDockMemory, type TabHistory, type TabKey,
} from './dockMemory';

export interface DockTabOptions {
  projectId: string;
  workspaceRoot?: string;
  documents: DocumentDraft[];
  entries: Record<string, { title: string }>;
  active?: DocumentDraft;
  showStartPage: boolean;
  startTabOpen: boolean;
  documentsTabOpen: boolean;
  dockPanels: readonly DockSection[];
  dockView: DockView;
  onSelectDockView?: (view: DockView) => void;
  onSelectDocumentsTab?: () => void;
  onShowStartPage?: () => void;
  onCloseDocumentsTab: () => void;
  onCloseDockPanel?: (section: DockSection) => void;
  onOpenSection?: (section: DockSection) => void;
  onOpenDocumentsWorkspace?: () => void;
  dockSectionLabelOf?: (section: DockSection) => string;
  onClose: (id: string) => void;
}

export const tabLabel = (key: DockSection) => {
  if (key === 'context') return '本章';
  if (key === 'version') return '版本管理';
  return WORKSPACE_SECTION_LABELS[key] ?? key;
};

export function pendingDocumentDecision(store: ReturnType<typeof useDocumentsStore.getState>, id: string) {
  const phase = store.saveStates[id]?.phase;
  return !!(store.recoveryPrompt?.documentId === id || store.conflictsById[id] || store.syncHolds[id]
    || phase === 'saving' || phase === 'retrying' || phase === 'unknown' || phase === 'conflict');
}

export function useDockTabs(options: DockTabOptions) {
  const {
    projectId, workspaceRoot, documents, active, entries, showStartPage, startTabOpen, documentsTabOpen,
    dockPanels, dockView, onSelectDockView, onSelectDocumentsTab, onShowStartPage, onCloseDocumentsTab,
    onCloseDockPanel, onOpenSection, onOpenDocumentsWorkspace, dockSectionLabelOf, onClose,
  } = options;
  const compare = useCompareDocument();
  const storage = workspaceRoot && dockStorageKey(workspaceRoot, projectId);
  const selected: TabKey = dockView !== 'documents' ? dockView
    : showStartPage ? 'start' : active ? fileKey(active.path) : 'documents';
  const live: TabKey[] = [];
  if (startTabOpen || showStartPage) live.push('start');
  if (documentsTabOpen || selected === 'documents') live.push('documents');
  live.push(...documents.map(doc => fileKey(doc.path)), ...dockPanels);
  const [previous, set] = useState<TabHistory>(() => ({
    ...readDockMemory(storage), live: [], trail: [], cursor: -1,
  }));
  // Only restore the last active document. Explicit navigation and recovery take precedence.
  const [resume] = useState(() => {
    const store = useDocumentsStore.getState();
    if (active || store.openRequest || store.recoveryPrompt) return;
    const key = previous.active;
    if (key && isFile(key) && selected === 'documents') return key;
    if (key === 'context' && selected === 'context') return previous.recent.find(item => isFile(item) && previous.open.includes(item));
  });
  const resumed = useRef(false);
  useEffect(() => {
    const store = useDocumentsStore.getState();
    if (!resume || resumed.current) return;
    resumed.current = true;
    if (!store.openRequest && !store.activeDocumentId && !store.recoveryPrompt) {
      store.requestOpenPath(resume.slice(5), undefined, projectId);
    }
  }, [resume, projectId]);

  // The host is keyed by vault + project. Reconcile on navigation, never on each editor change.
  const changed = previous.active !== selected || live.length !== previous.live.length ||
    live.some((key, i) => key !== previous.live[i]);
  const state = changed ? syncTabs(previous, live, selected) : previous;
  if (changed) set(state);
  useEffect(() => writeDockMemory(storage, state), [storage, state]);

  const byKey = new Map(documents.map(doc => [fileKey(doc.path), doc]));
  const describe = (key: TabKey) => {
    if (key === 'start') return { key, label: '开始' };
    if (key === 'documents') return { key, label: '文稿' };
    if (!isFile(key)) return { key, label: dockSectionLabelOf?.(key) ?? tabLabel(key) };
    const path = key.slice(5);
    return { key, path, label: entries[path]?.title || path.split('/').pop()?.replace(/\.md$/i, '') || path };
  };

  const select = (key: TabKey) => {
    if (key === 'start') onShowStartPage?.();
    else if (key === 'documents') {
      if (onSelectDocumentsTab) onSelectDocumentsTab();
      else if (onOpenDocumentsWorkspace) onOpenDocumentsWorkspace();
      else onSelectDockView?.('documents');
    } else if (isFile(key)) {
      const doc = byKey.get(key);
      if (doc) {
        onSelectDockView?.('documents');
        useDocumentsStore.getState().setActive(doc.documentId);
      } else {
        // Restore through the same listing, missing-file and recovery checks as a tree click.
        onOpenDocumentsWorkspace?.();
        useDocumentsStore.getState().requestOpenPath(key.slice(5), undefined, projectId);
      }
    } else if (dockPanels.includes(key)) onSelectDockView?.(key);
    else if (canRemember(key)) onOpenSection?.(key);
  };

  const close = (key: TabKey) => {
    if (state.pinned.includes(key) || key === 'start') return;
    if (!live.includes(key)) { set(current => forgetTabs(current, [key])); return; }
    if (key === 'documents') onCloseDocumentsTab();
    else if (!isFile(key)) onCloseDockPanel?.(key);
    else {
      const doc = byKey.get(key);
      if (doc) onClose(doc.documentId);
    }
  };

  const closeOthers = (keep: TabKey) => {
    const store = useDocumentsStore.getState();
    const dirtyBlueprint = Object.values(useEditorDrafts.getState().buffers)
      .some(buffer => buffer.identity.projectId === projectId && editorDraftDirty(buffer));
    for (const key of state.open) {
      // Bulk close never chooses how to settle an edit, a conflict or a session-bound review.
      if (key === keep || !canRemember(key) || (key === 'blueprint' && dirtyBlueprint)) continue;
      if (!isFile(key) && hasDirtyActiveSection()) continue;
      const doc = byKey.get(key);
      if (doc && (doc.dirty || pendingDocumentDecision(store, doc.documentId))) continue;
      if (key === 'documents' && !onSelectDocumentsTab) continue;
      close(key);
    }
    if (keep !== selected) select(keep);
  };

  const visit = (cursor: number) => {
    const key = state.trail[cursor];
    if (!key) return;
    set(current => ({ ...current, cursor }));
    select(key);
  };
  const move = (from: TabKey, to: TabKey) => set(current => moveTab(current, from, to));
  const togglePin = (key: TabKey) => set(current => {
    const pinned = current.pinned.includes(key)
      ? current.pinned.filter(item => item !== key) : [...current.pinned, key];
    const open = [...current.open].sort((a, b) => Number(pinned.includes(b)) - Number(pinned.includes(a)));
    return { ...current, pinned, open };
  });
  const tabs = state.open.map((key, index) => {
    const doc = byKey.get(key);
    const pinned = state.pinned.includes(key);
    const moveBy = (offset: number) => {
      const next = state.open[index + offset];
      return next && state.pinned.includes(next) === pinned ? () => move(key, next) : undefined;
    };
    return {
      ...describe(key), pinned, selected: key === selected, dirty: doc?.dirty,
      select: () => select(key),
      close: pinned || key === 'start' ? undefined : () => close(key),
      togglePin: canRemember(key) ? () => togglePin(key) : undefined,
      closeOthers: () => closeOthers(key),
      left: moveBy(-1), right: moveBy(1),
      compare: compare && doc?.projectId === projectId ? () => {
        compare(doc.documentId);
        if (selected === key) {
          const other = documents.find(item => item.documentId !== doc.documentId);
          if (other) select(fileKey(other.path));
          else onOpenSection?.('context');
        }
      } : undefined,
    };
  });
  return {
    tabs, selected, select, move,
    forgetMissing: (path: string) => set(current => {
      const key = fileKey(path);
      if (current.live.includes(key)) return current;
      const next = forgetTabs(current, [key]);
      return { ...next, closed: next.closed.filter(item => item !== key), recent: next.recent.filter(item => item !== key) };
    }),
    recent: state.recent.map(describe),
    openRecent: (key: string) => { if (canRemember(key) && state.recent.includes(key)) select(key); },
    back: state.cursor > 0 ? () => visit(state.cursor - 1) : undefined,
    forward: state.cursor < state.trail.length - 1 ? () => visit(state.cursor + 1) : undefined,
    reopen: state.closed.length ? () => select(state.closed[0]) : undefined,
  };
}

export type DockTabs = ReturnType<typeof useDockTabs>;
export type DockTabItem = DockTabs['tabs'][number];
