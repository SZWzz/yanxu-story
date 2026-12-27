import { Prec } from '@codemirror/state';
import { keymap, type Command, type EditorView } from '@codemirror/view';

/**
 * Lightweight Markdown formatting commands shared by keyboard shortcuts and
 * `MarkdownFormatToolbar`. Every command respects `view.state.readOnly`.
 */
export type MarkdownFormatAction = 'bold' | 'italic' | 'heading' | 'quote' | 'list';

function isWrappedWith(view: EditorView, from: number, to: number, marker: string): 'inside' | 'outside' | false {
  const doc = view.state.doc;
  const len = marker.length;
  const selected = doc.sliceString(from, to);

  const checkSingleStar = (beforeStart: number, afterEnd: number) => {
    const beforeChar = beforeStart >= 0 ? doc.sliceString(beforeStart, beforeStart + 1) : '';
    const afterChar = afterEnd < doc.length ? doc.sliceString(afterEnd, afterEnd + 1) : '';
    return beforeChar !== '*' && afterChar !== '*';
  };

  if (selected.length >= len * 2 && selected.startsWith(marker) && selected.endsWith(marker)) {
    if (marker !== '*') return 'inside';
    const inner = selected.slice(1, -1);
    const looksDouble = selected.startsWith('**') && selected.endsWith('**') && !inner.startsWith('*');
    if (!looksDouble || selected === '**') return 'inside';
  }

  if (from >= len && to + len <= doc.length) {
    const before = doc.sliceString(from - len, from);
    const after = doc.sliceString(to, to + len);
    if (before === marker && after === marker) {
      if (marker !== '*') return 'outside';
      if (checkSingleStar(from - 2, to + 1)) return 'outside';
    }
  }
  return false;
}

function toggleWrap(marker: string): Command {
  const len = marker.length;
  return (view) => {
    if (view.state.readOnly) return false;
    const { from, to, empty } = view.state.selection.main;
    const wrapped = isWrappedWith(view, from, to, marker);

    if (wrapped === 'outside') {
      view.dispatch({
        changes: [
          { from: from - len, to: from, insert: '' },
          { from: to, to: to + len, insert: '' },
        ],
        selection: { anchor: from - len, head: to - len },
        scrollIntoView: true,
      });
      return true;
    }

    if (wrapped === 'inside') {
      const inner = view.state.doc.sliceString(from + len, to - len);
      view.dispatch({
        changes: { from, to, insert: inner },
        selection: { anchor: from, head: from + inner.length },
        scrollIntoView: true,
      });
      return true;
    }

    if (empty) {
      view.dispatch({
        changes: { from, to, insert: `${marker}${marker}` },
        selection: { anchor: from + len },
        scrollIntoView: true,
      });
      return true;
    }

    const selected = view.state.doc.sliceString(from, to);
    view.dispatch({
      changes: { from, to, insert: `${marker}${selected}${marker}` },
      selection: { anchor: from + len, head: to + len },
      scrollIntoView: true,
    });
    return true;
  };
}

function toggleLinePrefix(prefix: string): Command {
  return (view) => {
    if (view.state.readOnly) return false;
    const { from, to } = view.state.selection.main;
    const startLine = view.state.doc.lineAt(from);
    const endLine = view.state.doc.lineAt(to);
    const lines = [];
    for (let n = startLine.number; n <= endLine.number; n += 1) {
      lines.push(view.state.doc.line(n));
    }
    const allPrefixed = lines.every((line) => line.text.startsWith(prefix));
    const changes = lines.map((line) =>
      allPrefixed
        ? { from: line.from, to: line.from + prefix.length, insert: '' }
        : { from: line.from, to: line.from, insert: prefix },
    );
    const firstDelta = allPrefixed ? -prefix.length : prefix.length;
    const totalDelta = firstDelta * lines.length;
    const nextAnchor = Math.max(startLine.from, from + firstDelta);
    const nextHead = from === to ? nextAnchor : Math.max(nextAnchor, to + totalDelta);
    view.dispatch({
      changes,
      selection: { anchor: nextAnchor, head: nextHead },
      scrollIntoView: true,
    });
    return true;
  };
}

export const toggleBold: Command = toggleWrap('**');
export const toggleItalic: Command = toggleWrap('*');
export const toggleBlockquote: Command = toggleLinePrefix('> ');
export const toggleBulletList: Command = toggleLinePrefix('- ');

export const cycleHeading: Command = (view) => {
  if (view.state.readOnly) return false;
  const { from, to } = view.state.selection.main;
  const line = view.state.doc.lineAt(from);
  const match = /^(#{1,3}) /.exec(line.text);
  const currentPrefix = match ? match[0] : '';
  const nextPrefix =
    currentPrefix === ''
      ? '# '
      : currentPrefix === '# '
        ? '## '
        : currentPrefix === '## '
          ? '### '
          : '';
  const delta = nextPrefix.length - currentPrefix.length;
  view.dispatch({
    changes: { from: line.from, to: line.from + currentPrefix.length, insert: nextPrefix },
    selection: {
      anchor: Math.max(line.from, from + delta),
      head: Math.max(line.from, to + delta),
    },
    scrollIntoView: true,
  });
  return true;
};

export function runMarkdownFormatAction(view: EditorView, action: MarkdownFormatAction): boolean {
  switch (action) {
    case 'bold':
      return toggleBold(view);
    case 'italic':
      return toggleItalic(view);
    case 'heading':
      return cycleHeading(view);
    case 'quote':
      return toggleBlockquote(view);
    case 'list':
      return toggleBulletList(view);
  }
}

export const markdownFormattingKeymap = Prec.high(
  keymap.of([
    { key: 'Mod-b', run: toggleBold, preventDefault: true },
    { key: 'Mod-i', run: toggleItalic, preventDefault: true },
    { key: 'Mod-Shift-q', run: toggleBlockquote, preventDefault: true },
    { key: 'Mod-Shift-Q', run: toggleBlockquote, preventDefault: true },
    { key: 'Mod-Shift-h', run: cycleHeading, preventDefault: true },
    { key: 'Mod-Shift-H', run: cycleHeading, preventDefault: true },
  ]),
);
