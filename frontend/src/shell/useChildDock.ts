import { useLayoutEffect, useRef } from 'react';
import { useChildInspectorStore } from '../state/childInspector';
import { useDraftReviewStore } from '../state/draftReview';
import { useLayoutStore } from '../state/layout';
import { isConversationPanel, type ConversationPanel, type DockSection, type DockView } from './DockedSectionPanel';

interface PanelState {
  selected: { projectId: string; sessionId: string } | null;
  active: boolean;
}

/** 协作助手和正文对照跟随当前会话。切回其他标签时保留选择，关闭后返回上一个面板。 */
export function useChildDock(
  projectId: string, sessionId: string | null, showDock: boolean,
  view: DockView, panels: DockSection[], setView: (view: DockView) => void,
) {
  const inSession = ({ selected }: PanelState) => selected?.projectId === projectId && selected.sessionId === sessionId;
  const hasChild = useChildInspectorStore(inSession);
  const hasDraft = useDraftReviewStore(inSession);
  const history = useRef<DockView[]>([]);

  useLayoutEffect(() => {
    const open = { child: hasChild, draft: hasDraft };
    if (!isConversationPanel(view)) {
      history.current = showDock ? [view] : [];
    } else {
      const previous = history.current.filter(tab =>
        tab !== view && (isConversationPanel(tab) ? open[tab] : tab === 'documents' || panels.includes(tab)));
      if (!open[view]) {
        const back = previous.at(-1);
        setView(back ?? 'documents');
        if (!back) useLayoutStore.getState().closeDock();
      }
      history.current = showDock ? [...previous, view] : [];
    }
    const childActive = hasChild && showDock && view === 'child';
    const draftActive = hasDraft && showDock && view === 'draft';
    if (useChildInspectorStore.getState().active !== childActive) useChildInspectorStore.setState({ active: childActive });
    if (useDraftReviewStore.getState().active !== draftActive) useDraftReviewStore.setState({ active: draftActive });
  }, [view, panels, setView, hasChild, hasDraft, showDock]);

  useLayoutEffect(() => {
    // Only explicit opens should bring the tab forward. A reply arriving in the
    // background updates the conversation without interrupting the editor.
    const onOpen = (section: ConversationPanel) => (state: PanelState, before: PanelState) => {
      const target = state.selected;
      if (!state.active || target === before.selected || target?.projectId !== projectId || target.sessionId !== sessionId) return;
      setView(section);
      const layout = useLayoutStore.getState();
      layout.openDock();
      // Keep the requested pane if the resize observer switches to single-pane just after this click.
      layout.showDocumentPane();
    };
    const stopChild = useChildInspectorStore.subscribe(onOpen('child'));
    const stopDraft = useDraftReviewStore.subscribe(onOpen('draft'));
    return () => {
      stopChild();
      stopDraft();
      useChildInspectorStore.getState().closeChild();
      useDraftReviewStore.getState().closeDraft();
    };
  }, [projectId, sessionId, setView]);

  const sections = [...panels];
  if (hasChild) sections.push('child');
  if (hasDraft) sections.push('draft');
  return sections;
}
