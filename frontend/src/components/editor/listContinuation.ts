import { Prec, type EditorState } from '@codemirror/state';
import { keymap, type Command } from '@codemirror/view';

import { nextListLine } from '../../domain/markdown';

/**
 * Markdown-aware Enter and Tab for the editor (main plan §5: 列表续行/缩进).
 *
 * CodeMirror's Markdown grammar parses lists but deliberately does not write
 * them, so continuation is ours. It is a `Prec.high` Enter binding: prose must
 * keep CodeMirror's own newline behaviour and only return `false` from here.
 */

const LIST_LINE = /^\s*(?:[-*+]|\d+[.)])\s/;
const FENCE = /^(```|~~~)/;

/** True when the line sits inside an unclosed ``` or ~~~ fence. */
function insideCodeFence(state: EditorState, lineNumber: number): boolean {
  let open = false;
  for (const text of state.doc.iterLines(1, lineNumber)) {
    if (FENCE.test(text.trimStart())) open = !open;
  }
  return open;
}

export const continueListItem: Command = (view) => {
  if (view.state.readOnly) return false;
  const range = view.state.selection.main;
  if (!range.empty) return false;

  const line = view.state.doc.lineAt(range.head);
  if (line.number > 1 && insideCodeFence(view.state, line.number)) return false;

  const next = nextListLine(line.text);
  if (!next) return false;

  if (next.insert === '') {
    // Ending a list only makes sense from the end of the empty marker.
    if (range.head !== line.to) return false;
    const to = line.to;
    const from = Math.max(line.from, to - next.trim);
    view.dispatch({
      changes: { from, to },
      selection: { anchor: from },
      scrollIntoView: true,
    });
    return true;
  }

  view.dispatch({
    changes: { from: range.head, insert: next.insert },
    selection: { anchor: range.head + next.insert.length },
    scrollIntoView: true,
  });
  return true;
};

/**
 * Tab inside a list item indents the item; outside one the binding returns
 * false so CodeMirror's own indent-unit handling takes over.
 */
export const listContinuationKeymap = Prec.high(
  keymap.of([{ key: 'Enter', run: continueListItem, scope: 'editor' }]),
);

export const listIndentKeymap = keymap.of([
  {
    key: 'Tab',
    run: (view) => {
      const range = view.state.selection.main;
      if (range.from !== range.to) return false;
      const line = view.state.doc.lineAt(range.head);
      if (!LIST_LINE.test(line.text)) return false;
      view.dispatch({
        changes: { from: line.from, insert: '  ' },
        selection: { anchor: range.head + 2 },
        scrollIntoView: true,
      });
      return true;
    },
  },
  {
    key: 'Shift-Tab',
    run: (view) => {
      const range = view.state.selection.main;
      if (range.from !== range.to) return false;
      const line = view.state.doc.lineAt(range.head);
      if (!LIST_LINE.test(line.text) || !line.text.startsWith('  ')) return false;
      view.dispatch({
        changes: { from: line.from, to: line.from + 2 },
        selection: { anchor: Math.max(line.from, range.head - 2) },
        scrollIntoView: true,
      });
      return true;
    },
  },
]);
