import { useState } from 'react';
import type { DockSection, DockView } from './DockedSectionPanel';
import { dockStorageKey, readDockMemory, restorableSections } from './dockMemory';

/** Mount just the active section. The other saved tabs remain addresses until selected. */
function initialPages(key: string) {
  const saved = readDockMemory(key);
  const section = restorableSections.find(item => item === saved.active);
  return {
    key,
    dockStartPage: saved.active === 'start' || !!section && saved.open.includes('start'),
    dockStartOpen: saved.open.includes('start'),
    dockDocumentsOpen: saved.open.length ? saved.open.includes('documents') : null,
    dockPanels: section ? [section] as DockSection[] : [],
    dockView: (section ?? 'documents') as DockView,
  };
}

export function useDockPages(root: string, project: string) {
  const key = dockStorageKey(root, project);
  const [initial, setInitial] = useState(() => initialPages(key));
  const [dockPanels, setDockPanels] = useState(initial.dockPanels);
  const [dockView, setDockView] = useState(initial.dockView);
  const [dockStartPage, setDockStartPage] = useState(initial.dockStartPage);
  const [dockStartOpen, setDockStartOpen] = useState(initial.dockStartOpen);
  const [dockDocumentsOpen, setDockDocumentsOpen] = useState(initial.dockDocumentsOpen);
  // A switch must not render the previous project's panels under the new storage key, even for one frame.
  if (initial.key !== key) {
    const next = initialPages(key);
    setInitial(next);
    setDockPanels(next.dockPanels);
    setDockView(next.dockView);
    setDockStartPage(next.dockStartPage);
    setDockStartOpen(next.dockStartOpen);
    setDockDocumentsOpen(next.dockDocumentsOpen);
  }
  return {
    dockPanels, setDockPanels, dockView, setDockView, dockStartPage, setDockStartPage,
    dockStartOpen, setDockStartOpen, dockDocumentsOpen, setDockDocumentsOpen,
  };
}
