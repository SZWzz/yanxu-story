import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { EditorView } from '@codemirror/view';

import { MarkdownEditor, forgetEditorState } from './MarkdownEditor';

function press(view: EditorView, key: string, init: Partial<KeyboardEventInit> = {}) {
  fireEvent.keyDown(view.contentDOM, { key, bubbles: true, cancelable: true, ...init });
}

interface Spies {
  onChange: ReturnType<typeof vi.fn>;
  onSelect: ReturnType<typeof vi.fn>;
  onScrollTop: ReturnType<typeof vi.fn>;
  onSave: ReturnType<typeof vi.fn>;
}

function mountEditor(overrides: Partial<Parameters<typeof MarkdownEditor>[0]> = {}) {
  const spies: Spies = {
    onChange: vi.fn(),
    onSelect: vi.fn(),
    onScrollTop: vi.fn(),
    onSave: vi.fn(),
  };
  const props: Parameters<typeof MarkdownEditor>[0] = {
    documentId: 'd1',
    value: '正文',
    scrollTop: 0,
    onChange: spies.onChange,
    onSelect: spies.onSelect,
    onScrollTop: spies.onScrollTop,
    onSave: spies.onSave,
    ...overrides,
  };
  const { rerender, unmount } = render(<MarkdownEditor {...props} />);
  return { spies, view: mountedView(), rerender, unmount };
}

function mountedView() {
  const host = screen.getByLabelText('文档正文').closest<HTMLElement>('.cm-editor');
  const view = host && EditorView.findFromDOM(host);
  if (!view) throw new Error('CodeMirror did not mount behind the labelled content');
  return view;
}

beforeEach(() => {
  forgetEditorState('d1');
  forgetEditorState('d2');
});

describe('MarkdownEditor surface', () => {
  it('mounts one CodeMirror instance that carries the draft', () => {
    const { view } = mountEditor({ value: '第一章正文' });
    expect(view.state.doc.toString()).toBe('第一章正文');
    expect(document.querySelectorAll('.cm-editor')).toHaveLength(1);
  });

  it('reports an edit to the document store instead of owning the text', () => {
    const { spies, view } = mountEditor();
    view.dispatch({ changes: { from: 0, insert: '写' } });
    expect(spies.onChange).toHaveBeenCalledWith('写正文');
  });

  it('continues a Markdown list from the keyboard', () => {
    const { view } = mountEditor({ value: '- 第一条' });
    view.dispatch({ selection: { anchor: view.state.doc.length } });
    press(view, 'Enter');
    expect(view.state.doc.toString()).toBe('- 第一条\n- ');
  });

  it('leaves prose alone: Enter in a paragraph is a plain newline', () => {
    const { view } = mountEditor({ value: '一段正文' });
    view.dispatch({ selection: { anchor: view.state.doc.length } });
    press(view, 'Enter');
    expect(view.state.doc.toString()).toBe('一段正文\n');
  });

  it('does not continue a list that only looks like one inside a code fence', () => {
    const doc = '```\n- 代码里的注释项\n```';
    const { view } = mountEditor({ value: doc });
    const line = view.state.doc.line(2);
    view.dispatch({ selection: { anchor: line.to } });
    press(view, 'Enter');
    // A bare newline: the fenced block is code, not a list the author is writing.
    expect(view.state.doc.toString()).toBe('```\n- 代码里的注释项\n\n```');
  });

  it('undoes with the standard shortcut and reports the earlier text', () => {
    const { spies, view } = mountEditor();
    // Two edits apart from each other: CodeMirror merges adjacent inline edits
    // made inside one grouping window, which would make "one undo" ambiguous.
    view.dispatch({ changes: { from: 0, insert: 'A' } });
    view.dispatch({ changes: { from: view.state.doc.length, insert: 'B' } });
    spies.onChange.mockClear();

    press(view, 'z', { ctrlKey: true });
    expect(view.state.doc.toString()).toBe('A正文');
    expect(spies.onChange).toHaveBeenCalledWith('A正文');

    // CodeMirror's platform table binds redo to Mod-Shift-z on macOS and Mod-y
    // elsewhere; jsdom is not a Mac, so this is the binding this platform gets.
    // browser-tests/editor.spec.ts drives the shortcut on a real browser engine.
    press(view, 'y', { ctrlKey: true });
    expect(view.state.doc.toString()).toBe('A正文B');
  });

  it('saves from the shortcut without typing an "s" into the draft', () => {
    const { spies, view } = mountEditor();
    press(view, 's', { ctrlKey: true });
    expect(spies.onSave).toHaveBeenCalledTimes(1);
    expect(view.state.doc.toString()).toBe('正文');
    expect(spies.onChange).not.toHaveBeenCalled();
  });

  it('reports the selection so the 选段 context follows the caret', () => {
    const { spies, view } = mountEditor({ value: '一二三四五' });
    view.dispatch({ selection: { anchor: 1, head: 4 } });
    expect(spies.onSelect).toHaveBeenCalledWith({ start: 1, end: 4 });
  });

  it('opens on an explicitly requested evidence range and selects the quoted text', () => {
    const handled = vi.fn();
    const { view } = mountEditor({
      value: '她拆开密信内容，然后离开。',
      selectionRequest: { start: 3, end: 7, token: 1 },
      onSelectionRequestHandled: handled,
    });

    expect(view.state.selection.main.from).toBe(3);
    expect(view.state.selection.main.to).toBe(7);
    expect(handled).toHaveBeenCalledOnce();
    expect(handled).toHaveBeenCalledWith(1);
  });

  it('writes back a value that changed outside the editor', () => {
    const { view, rerender } = mountEditor({ value: '本地正文' });
    rerender(<MarkdownEditor documentId="d1" value="Agent 写入的正文" scrollTop={0} onChange={vi.fn()} onSelect={vi.fn()} onScrollTop={vi.fn()} onSave={vi.fn()} />);
    expect(view.state.doc.toString()).toBe('Agent 写入的正文');
  });

  it('keeps the same view and per-document undo stack when the document changes', () => {
    const first = mountEditor({ documentId: 'd1', value: '一' });
    const view = first.view;
    view.dispatch({ changes: { from: 0, insert: 'A' } });
    view.dispatch({ changes: { from: view.state.doc.length, insert: 'B' } });

    first.rerender(
      <MarkdownEditor
        documentId="d2"
        value="二"
        scrollTop={0}
        onChange={vi.fn()}
        onSelect={vi.fn()}
        onScrollTop={vi.fn()}
        onSave={vi.fn()}
      />,
    );
    expect(document.querySelectorAll('.cm-editor')).toHaveLength(1);
    expect(EditorView.findFromDOM(view.dom)).toBe(view);
    expect(view.state.doc.toString()).toBe('二');

    // Back to the first document: its text and its undo history both came back.
    first.rerender(
      <MarkdownEditor
        documentId="d1"
        value="A一B"
        scrollTop={0}
        onChange={vi.fn()}
        onSelect={vi.fn()}
        onScrollTop={vi.fn()}
        onSave={vi.fn()}
      />,
    );
    expect(view.state.doc.toString()).toBe('A一B');
    press(view, 'z', { ctrlKey: true });
    expect(view.state.doc.toString()).toBe('A一');
  });

  it('starts a clean undo stack when a closed document is opened again', () => {
    const first = mountEditor({ value: '一' });
    first.view.dispatch({ changes: { from: 0, insert: 'A' } });
    forgetEditorState('d1');
    first.unmount();

    const again = mountEditor({ value: 'A一' });
    press(again.view, 'z', { ctrlKey: true });
    // Nothing left to undo: a re-opened document must not resurrect the old stack.
    expect(again.view.state.doc.toString()).toBe('A一');
  });
});
