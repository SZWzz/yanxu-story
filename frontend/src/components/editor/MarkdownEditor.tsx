import { useEffect, useRef } from 'react';
import { EditorSelection, EditorState, type Extension } from '@codemirror/state';
import { EditorView, keymap } from '@codemirror/view';
import { defaultKeymap, history, historyKeymap, indentWithTab } from '@codemirror/commands';
import { markdown, markdownLanguage } from '@codemirror/lang-markdown';
import { syntaxHighlighting, defaultHighlightStyle } from '@codemirror/language';
import { openSearchPanel, search, searchKeymap } from '@codemirror/search';

import { listContinuationKeymap, listIndentKeymap } from './listContinuation';

/**
 * The single CodeMirror 6 surface for Markdown drafts (main plan §8: CodeMirror 6
 * 负责唯一编辑器).
 *
 * Two rules shape this file:
 *
 * 1. The view is created once and never rebuilt when the author switches
 *    documents — `view.setState` swaps the state instead, which is what keeps the
 *    streaming/preview work in later tasks from remounting the editor.
 * 2. One `EditorState` per document lives in `editorStates`, because undo history
 *    is per document (§5 文档标签: 切换不丢各文档草稿和撤销历史).
 *
 * The store (`state/documents`) stays the owner of the text; this component only
 * reports edits, and writes an external value back in when it differs.
 */

export interface MarkdownEditorProps {
  documentId: string;
  value: string;
  scrollTop: number;
  onChange: (value: string) => void;
  onSelect: (selection: { start: number; end: number }) => void;
  onScrollTop: (scrollTop: number) => void;
  onSave: () => void;
  selectionRequest?: { start: number; end: number; token: number } | null;
  onSelectionRequestHandled?: (token: number) => void;
}

const editorStates = new Map<string, EditorState>();

/** A closed document must not carry its undo stack into a later re-open. */
export function forgetEditorState(documentId: string) {
  editorStates.delete(documentId);
}

export function hasEditorState(documentId: string) {
  return editorStates.has(documentId);
}

const editorTheme = EditorView.theme({
  '&': { height: '100%', backgroundColor: 'transparent', color: 'inherit' },
  '&.cm-focused': { outline: 'none' },
  '.cm-scroller': {
    overflow: 'auto',
    fontFamily: 'var(--font-mono)',
    lineHeight: '1.75',
  },
  '.cm-content': { padding: '10px 12px', caretColor: 'var(--color-orange)' },
  '.cm-gutters': { display: 'none' },
  '.cm-activeLine': { backgroundColor: 'transparent' },
  '.cm-selectionBackground, &.cm-focused .cm-selectionBackground': {
    backgroundColor: 'var(--color-accent-tint)',
  },
  '.cm-search': {
    backgroundColor: 'var(--color-surface)',
    border: '1px solid var(--color-line)',
    borderRadius: 'var(--radius-control)',
  },
});

function buildExtensions(handlers: { current: MarkdownEditorProps }): Extension[] {
  return [
    history(),
    search(),
    markdown({ base: markdownLanguage }),
    syntaxHighlighting(defaultHighlightStyle, { fallback: true }),
    EditorView.lineWrapping,
    editorTheme,
    listContinuationKeymap,
    listIndentKeymap,
    keymap.of([indentWithTab]),
    keymap.of([
      {
        key: 'Mod-s',
        preventDefault: true,
        run: () => {
          handlers.current.onSave();
          return true;
        },
      },
      { key: 'Mod-f', run: openSearchPanel, preventDefault: true },
    ]),
    keymap.of([...defaultKeymap, ...historyKeymap, ...searchKeymap]),
    EditorView.updateListener.of((update) => {
      const sink = handlers.current;
      // The cached state is the document's undo stack: keep it current on every
      // transaction, or switching tabs and back would drop the history.
      if (update.transactions.length) {
        editorStates.set(sink.documentId, update.state);
      }
      // During an IME composition the DOM holds pinyin that is not the author's
      // text yet; reporting it would flap the dirty flag and the recovery draft.
      if (update.docChanged && !update.view.composing) sink.onChange(update.state.doc.toString());
      if (update.selectionSet) {
        const range = update.state.selection.main;
        sink.onSelect({ start: range.from, end: range.to });
      }
    }),
    EditorView.domEventHandlers({
      scroll: (_event, view) => handlers.current.onScrollTop(view.scrollDOM.scrollTop),
    }),
    EditorView.contentAttributes.of({
      'aria-label': '文档正文',
      'aria-multiline': 'true',
      spellcheck: 'true',
    }),
  ];
}

export function MarkdownEditor(props: MarkdownEditorProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const viewRef = useRef<EditorView | null>(null);
  const handlers = useRef(props);
  handlers.current = props;

  // One view for the lifetime of the dock, so switching documents is a state swap.
  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const view = new EditorView({
      state: stateFor(handlers.current, handlers),
      parent: host,
    });
    viewRef.current = view;
    return () => {
      view.destroy();
      viewRef.current = null;
    };
  }, []);

  const { documentId } = props;
  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    const state = stateFor(handlers.current, handlers);
    if (state !== view.state) {
      view.setState(state);
      view.scrollDOM.scrollTop = handlers.current.scrollTop;
    }
    // scrollTop is intentionally left out: restoring the viewport is this effect's
    // job only when the document actually changes.
  }, [documentId]);

  // External writes (an Agent result applied, a server version accepted) come in
  // through the store; a local edit is already in the doc, so this is a no-op.
  const { value } = props;
  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    const current = view.state.doc.toString();
    if (current === value) return;
    view.dispatch({
      changes: { from: 0, to: current.length, insert: value },
      userEvent: 'external',
    });
  }, [value]);

  const { selectionRequest } = props;
  useEffect(() => {
    const view = viewRef.current;
    if (!view || !selectionRequest) return;
    const { start, end, token } = selectionRequest;
    if (start < 0 || end <= start || end > view.state.doc.length) {
      handlers.current.onSelectionRequestHandled?.(token);
      return;
    }
    const selection = EditorSelection.range(start, end);
    view.dispatch({
      selection,
      effects: EditorView.scrollIntoView(selection, { y: 'center' }),
    });
    view.focus();
    handlers.current.onSelectionRequestHandled?.(token);
  }, [documentId, selectionRequest?.token]);

  return <div ref={hostRef} id="document-editor" className="min-h-0 flex-1 overflow-hidden" />;
}

function stateFor(props: MarkdownEditorProps, handlers: { current: MarkdownEditorProps }) {
  const cached = editorStates.get(props.documentId);
  if (cached) return cached;
  const state = EditorState.create({ doc: props.value, extensions: buildExtensions(handlers) });
  editorStates.set(props.documentId, state);
  return state;
}
