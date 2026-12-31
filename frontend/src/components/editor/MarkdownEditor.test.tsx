import { beforeEach, describe, expect, it, vi, type Mock } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { EditorView } from '@codemirror/view';
import { undo, isolateHistory } from '@codemirror/commands';
import { ChangeSet, Text } from '@codemirror/state';

import { MarkdownEditor, forgetEditorState } from './MarkdownEditor';

function press(view: EditorView, key: string, init: Partial<KeyboardEventInit> = {}) {
  fireEvent.keyDown(view.contentDOM, { key, bubbles: true, cancelable: true, ...init });
}

// 每个间谍按它要顶替的**那一个**回调签名定型：`ReturnType<typeof vi.fn>` 是
// `Mock<Procedure | Constructable>`，赋给 `(scrollTop: number) => void` 这类具体签名时 tsc 会报
// TS2322（本轮 HR07 实测：前端 typecheck 因此有 4 条错误、`npm run build` 直接不跑 vite，
// 浏览器门也因 dist 过期拒绝启动）。这里只收紧类型，不改任何断言。
type EditorProps = Parameters<typeof MarkdownEditor>[0];
interface Spies {
  onChange: Mock<NonNullable<EditorProps['onChange']>>;
  onSelect: Mock<NonNullable<EditorProps['onSelect']>>;
  onScrollTop: Mock<NonNullable<EditorProps['onScrollTop']>>;
  onSave: Mock<NonNullable<EditorProps['onSave']>>;
}

function mountEditor(overrides: Partial<Parameters<typeof MarkdownEditor>[0]> = {}) {
  const spies: Spies = {
    onChange: vi.fn(),
    onSelect: vi.fn(),
    onScrollTop: vi.fn(),
    onSave: vi.fn(),
  };
  const props: EditorProps = {
    documentId: 'd1',
    value: '正文',
    scrollTop: 0,
    onChange: spies.onChange,
    onSelect: spies.onSelect,
    onScrollTop: spies.onScrollTop,
    onSave: spies.onSave,
    // Every mount is wired to the promotion channel; null means "nothing to apply".
    editRequest: null,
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
  it('rebinds callbacks when cached documents return in a new editor view without losing undo', () => {
    const oldSink = vi.fn();
    const old = mountEditor({ onChange: oldSink });
    old.view.dispatch({ changes: { from: 0, insert: '先写' } });
    old.rerender(<MarkdownEditor documentId="d2" value="第二篇" scrollTop={0} onChange={oldSink} onSave={vi.fn()} onSelect={vi.fn()} onScrollTop={vi.fn()} editRequest={null} />);
    old.unmount();
    oldSink.mockClear();
    const currentSink = vi.fn();
    const current = mountEditor({ documentId: 'd1', value: '先写正文', onChange: currentSink });
    current.view.dispatch({ changes: { from: 0, insert: '回来' }, annotations: isolateHistory.of('full') });
    expect(currentSink).toHaveBeenCalledWith('回来先写正文', expect.anything());
    expect(oldSink).not.toHaveBeenCalled();
    expect(undo(current.view)).toBe(true);
    expect(current.view.state.doc.toString()).toBe('先写正文');
    expect(undo(current.view)).toBe(true);
    expect(current.view.state.doc.toString()).toBe('正文');
  });

  it('toggles optional line numbers without rebuilding the view or losing undo and selection', () => {
    const onChange = vi.fn(), onSelect = vi.fn(), onScrollTop = vi.fn(), onSave = vi.fn();
    const props: EditorProps = { documentId: 'd1', value: '原文', scrollTop: 0, onChange, onSelect, onScrollTop, onSave, editRequest: null };
    const { rerender } = render(<MarkdownEditor {...props} />);
    const view = mountedView();
    expect(document.querySelector('.cm-lineNumbers')).toBeNull();
    view.dispatch({ changes: { from: 2, insert: '续写' }, selection: { anchor: 3 } });
    rerender(<MarkdownEditor {...props} value="原文续写" showLineNumbers />);
    expect(mountedView()).toBe(view);
    expect(document.querySelector('.cm-lineNumbers')).toBeTruthy();
    expect(view.state.selection.main.anchor).toBe(3);
    rerender(<MarkdownEditor {...props} value="原文续写" showLineNumbers={false} />);
    expect(document.querySelector('.cm-lineNumbers')).toBeNull();
    expect(undo(view)).toBe(true);
    expect(view.state.doc.toString()).toBe('原文');
  });

  it('mounts one CodeMirror instance that carries the draft', () => {
    const { view } = mountEditor({ value: '第一章正文' });
    expect(view.state.doc.toString()).toBe('第一章正文');
    expect(document.querySelectorAll('.cm-editor')).toHaveLength(1);
  });

  it('reports an edit to the document store instead of owning the text', () => {
    const { spies, view } = mountEditor();
    view.dispatch({ changes: { from: 0, insert: '写' } });
    expect(spies.onChange).toHaveBeenCalledWith('写正文', expect.objectContaining({
      beforeText: '正文',
      afterText: '写正文',
      programmatic: false,
    }));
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
    expect(spies.onChange).toHaveBeenCalledWith('A正文', expect.objectContaining({
      beforeText: 'A正文B',
      afterText: 'A正文',
    }));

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

  it('does not replay an edit, selection or format when the parent recreates a request with the same token', () => {
    const { view, spies, rerender } = mountEditor({ value: '旧文' });
    const edit = vi.fn();
    const select = vi.fn();
    const format = vi.fn();
    const requests = (selectionToken: number) => (
      <MarkdownEditor
        {...spies} documentId="d1" value="正文" scrollTop={0}
        editRequest={{
          documentId: 'd1', token: 1, beforeText: '旧文', afterText: '正文',
          changes: ChangeSet.of({ from: 0, to: 2, insert: '正文' }, 2),
        }}
        selectionRequest={{ token: selectionToken, start: 0, end: 2 }}
        formatRequest={{ token: 1, action: 'bold' }}
        onEditRequestHandled={edit} onSelectionRequestHandled={select} onFormatRequestHandled={format}
      />
    );
    rerender(requests(1));
    expect(edit).toHaveBeenCalledWith(1, 'applied');
    expect(view.state.doc.toString()).toBe('**正文**');
    view.dispatch({ selection: { anchor: 4 } });
    rerender(requests(1));
    expect(view.state.selection.main.from).toBe(4);
    expect(select).toHaveBeenCalledOnce();
    rerender(requests(2));
    expect(select.mock.calls).toEqual([[1], [2]]);
    expect(view.state.selection.main.from).toBe(0);
    expect(edit).toHaveBeenCalledOnce();
    expect(format).toHaveBeenCalledOnce();
    expect(view.state.doc.toString()).toBe('**正文**');
  });

  it('writes back a value that changed outside the editor', () => {
    const { view, rerender } = mountEditor({ value: '本地正文' });
    rerender(<MarkdownEditor documentId="d1" value="Agent 写入的正文" scrollTop={0} onChange={vi.fn()} onSelect={vi.fn()} onScrollTop={vi.fn()} onSave={vi.fn()} editRequest={null} />);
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
        editRequest={null}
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
        editRequest={null}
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

/**
 * Plan B Task 5 Step 3：编辑器必须上报**真实事务**，而不是只报一个新字符串。
 *
 * 保存回执要合并回缓冲区，唯一的依据就是这条链（`update.changes` + 事务两侧的正文）。
 * 只要能证明 `sentContent → draft`，promotion 的最小变更就能变换过来；证明不了
 * （程序化整篇替换）就必须明确标成不可自动合并，绝不用文本相似度猜回原段落。
 */
describe('editor transaction reporting', () => {
  it('reports the real ChangeSet with both sides of the text', () => {
    const { spies, view } = mountEditor({ value: '正文' });
    view.dispatch({ changes: { from: 0, insert: '写' } });

    const edit = spies.onChange.mock.calls.at(-1)![1];
    expect(edit).toBeDefined();
    if (!edit) throw new Error('The editor did not report the change transaction');
    expect(edit.beforeText).toBe('正文');
    expect(edit.afterText).toBe('写正文');
    expect(edit.programmatic).toBe(false);
    // The chain has to be real CodeMirror changes: the merge maps the server ChangeSet
    // through exactly this object.
    expect(edit.changes.apply(Text.of('正文'.split('\n'))).toString()).toBe('写正文');
  });

  it('reports an undo as an ordinary transaction, not as a programmatic replacement', () => {
    const { spies, view } = mountEditor();
    view.dispatch({ changes: { from: 0, insert: 'A' } });
    view.dispatch({ changes: { from: view.state.doc.length, insert: 'B' } });
    spies.onChange.mockClear();

    press(view, 'z', { ctrlKey: true });

    const edit = spies.onChange.mock.calls.at(-1)?.[1];
    if (!edit) throw new Error('Undo did not report the change transaction');
    expect(edit.afterText).toBe('A正文');
    expect(edit.programmatic).toBe(false);
    expect(edit.changes.apply(Text.of('A正文B'.split('\n'))).toString()).toBe('A正文');
  });

  it('marks a whole-document replacement from outside the editor as programmatic', () => {
    const onChange = vi.fn();
    const { view, rerender } = mountEditor({ value: '本地正文', onChange });
    const props = {
      documentId: 'd1',
      scrollTop: 0,
      onChange,
      onSelect: vi.fn(),
      onScrollTop: vi.fn(),
      onSave: vi.fn(),
      editRequest: null,
    };
    rerender(<MarkdownEditor {...props} value="Agent 写入的正文" />);

    expect(view.state.doc.toString()).toBe('Agent 写入的正文');
    const edit = onChange.mock.calls.at(-1)![1];
    expect(edit?.programmatic).toBe(true);
    expect(edit?.afterText).toBe('Agent 写入的正文');
  });
});

/**
 * Plan B Task 7 Step 1（本任务的接线部分）：结算后的 promotion 必须以**最小变更**落进
 * 编辑器，并且不冒充作者自己的编辑。
 *
 * 三个断言分别钉三件事：变更真的应用了；它没有构造一条假的本地编辑链；它不在作者的
 * undo 栈里（Ctrl+Z 不该"撤销机器补的 marker"，更不该把作者的正文一起撤掉）。
 */
describe('promotion edit request', () => {
  const BEFORE = '# 人物设定\n\n## 人物\n\n### 甲\n- 类型：character\n';
  const INSERT = '<!-- storyide:entity:ent_a -->\n';
  const AFTER = BEFORE.replace('### 甲', `${INSERT}### 甲`);

  function mountWithRequest(handled = vi.fn()) {
    const onChange = vi.fn();
    const props = {
      documentId: 'd1',
      scrollTop: 0,
      onChange,
      onSelect: vi.fn(),
      onScrollTop: vi.fn(),
      onSave: vi.fn(),
    };
    const mounted = mountEditor({ value: BEFORE, onChange });
    mounted.rerender(
      <MarkdownEditor
        {...props}
        value={AFTER}
        editRequest={{
          documentId: 'd1',
          token: 7,
          beforeText: BEFORE,
          afterText: AFTER,
          changes: ChangeSet.of({ from: BEFORE.indexOf('### 甲'), insert: INSERT }, BEFORE.length),
        }}
        onEditRequestHandled={handled}
      />,
    );
    return { ...mounted, onChange, handled };
  }

  it('applies the promotion as a minimal change and reports it applied', () => {
    const { view, handled } = mountWithRequest();

    expect(view.state.doc.toString()).toBe(AFTER);
    expect(handled).toHaveBeenCalledWith(7, 'applied');
    // The document is shorter than a whole-document replacement would imply, and only the
    // one line moved: the author's text is byte-identical apart from the marker.
    expect(view.state.doc.toString().replace(INSERT, '')).toBe(BEFORE);
  });

  it('does not report the machine’s own change as an author edit', () => {
    const { onChange } = mountWithRequest();

    // A promotion is not typing. Reporting it would compose a fake local chain and the
    // next merge would be computed against a snapshot that never existed on the server.
    expect(onChange).not.toHaveBeenCalled();
  });

  it('does not put the promotion into the author’s undo history', () => {
    const { view } = mountWithRequest();
    view.dispatch({ selection: { anchor: view.state.doc.length } });

    press(view, 'z', { ctrlKey: true });

    // Nothing the author did is undone and the marker is not "un-inserted": the promotion
    // is not an undoable author action.
    expect(view.state.doc.toString()).toBe(AFTER);
  });

  it('confirms instead of re-applying when the buffer already holds the promoted text', () => {
    const handled = vi.fn();
    const onChange = vi.fn();
    const { view, rerender } = mountEditor({ value: AFTER, onChange });
    rerender(
      <MarkdownEditor
        documentId="d1"
        value={AFTER}
        scrollTop={0}
        onChange={onChange}
        onSelect={vi.fn()}
        onScrollTop={vi.fn()}
        onSave={vi.fn()}
        editRequest={{
          documentId: 'd1',
          token: 8,
          beforeText: BEFORE,
          afterText: AFTER,
          changes: ChangeSet.of({ from: BEFORE.indexOf('### 甲'), insert: INSERT }, BEFORE.length),
        }}
        onEditRequestHandled={handled}
      />,
    );

    expect(view.state.doc.toString()).toBe(AFTER);
    expect(handled).toHaveBeenCalledWith(8, 'already');
    expect(onChange).not.toHaveBeenCalled();
  });

  it('reports a conflict when the buffer matches neither side of the request', () => {
    const handled = vi.fn();
    const onChange = vi.fn();
    const { view, rerender } = mountEditor({ value: '作者已经改了别的', onChange });
    view.dispatch({ changes: { from: view.state.doc.length, insert: 'X' } });
    rerender(
      <MarkdownEditor
        documentId="d1"
        value="作者已经改了别的X"
        scrollTop={0}
        onChange={onChange}
        onSelect={vi.fn()}
        onScrollTop={vi.fn()}
        onSave={vi.fn()}
        editRequest={{
          documentId: 'd1',
          token: 9,
          beforeText: BEFORE,
          afterText: AFTER,
          changes: ChangeSet.of({ from: BEFORE.indexOf('### 甲'), insert: INSERT }, BEFORE.length),
        }}
        onEditRequestHandled={handled}
      />,
    );

    // Neither "not yet applied" nor "already applied": the insertion is not silently
    // dropped, it is handed back as a visible conflict with the author's text intact.
    expect(view.state.doc.toString()).toBe('作者已经改了别的X');
    expect(handled).toHaveBeenCalledWith(9, 'conflict');
  });
});

describe('中文写作的输入与排版', () => {
  it('输入「会自动补上」', async () => {
    const { insertBracket } = await import('@codemirror/autocomplete');
    const { view } = mountEditor({ value: '' });
    view.dispatch({ selection: { anchor: 0 } });

    // 走 closeBrackets 自己的入口：它按语言数据里的括号表决定补什么。
    const transaction = insertBracket(view.state, '「');
    expect(transaction).not.toBeNull();
    view.dispatch(transaction!);
    expect(view.state.doc.toString()).toBe('「」');
  });

  it('标题行带上层级 class，正文行标成 cm-prose-line', async () => {
    const { view } = mountEditor({ value: '# 第一章\n正文一段。\n## 一节' });
    await new Promise((resolve) => setTimeout(resolve, 0));
    const lines = Array.from(view.contentDOM.querySelectorAll('.cm-line'));
    expect(lines[0].className).toContain('cm-heading-1');
    expect(lines[1].className).toContain('cm-prose-line');
    expect(lines[2].className).toContain('cm-heading-2');
  });

  it('开了首行缩进与段间距时，编辑器根节点带上对应 class', () => {
    const { view } = mountEditor({
      value: '正文',
      readingPreferences: {
        fontSize: 16, lineHeight: 1.9, width: 768,
        indentFirstLine: true, paragraphGap: 'large', typewriter: true, focusParagraph: true,
        spellcheck: false, showFormatToolbar: false,
      },
    });
    expect(view.dom.className).toContain('cm-indent-first-line');
    expect(view.dom.className).toContain('cm-gap-large');
    expect(view.dom.className).toContain('cm-focus-paragraph');
  });

  it('大纲跳转传入 start === end 的单点光标请求时也会移动光标', () => {
    const handled = vi.fn();
    const { view } = mountEditor({
      value: '# 第一章\n正文\n## 小节',
      selectionRequest: { start: 8, end: 8, token: 1 },
      onSelectionRequestHandled: handled,
    });
    expect(view.state.selection.main.head).toBe(8);
    expect(view.state.selection.main.anchor).toBe(8);
    expect(handled).toHaveBeenCalledWith(1);
  });

  it('中文 IME 上屏后（compositionend 无额外 docChanged）同步已提交文本到 onChange', async () => {
    const { spies, view } = mountEditor({ value: '你好' });
    const composingGetter = vi.spyOn(view, 'composing', 'get').mockReturnValue(true);
    view.dispatch({ changes: { from: 2, insert: '世界' } });
    expect(spies.onChange).not.toHaveBeenCalled();

    composingGetter.mockReturnValue(false);
    fireEvent.compositionEnd(view.contentDOM);
    await Promise.resolve();

    expect(spies.onChange).toHaveBeenCalledTimes(1);
    expect(spies.onChange).toHaveBeenCalledWith('你好世界', expect.objectContaining({
      beforeText: '你好',
      afterText: '你好世界',
      programmatic: false,
    }));
    composingGetter.mockRestore();
  });

  it('readOnly=true 时编辑器处于只读状态', () => {
    const { view } = mountEditor({ value: '超长截断文稿', readOnly: true });
    expect(view.state.readOnly).toBe(true);
  });

  it('开启聚焦段落时挂载 highlightActiveLine，当前行带 cm-activeLine', () => {
    const { view } = mountEditor({
      value: '第一行\n第二行\n第三行',
      readingPreferences: {
        fontSize: 16, lineHeight: 1.9, width: 768,
        indentFirstLine: false, paragraphGap: 'none', typewriter: false, focusParagraph: true,
        spellcheck: false, showFormatToolbar: false,
      },
    });
    expect(view.dom.className).toContain('cm-focus-paragraph');
    const line2 = view.state.doc.line(2);
    view.dispatch({ selection: { anchor: line2.from } });
    const lines = Array.from(view.contentDOM.querySelectorAll('.cm-line'));
    expect(lines[1].className).toContain('cm-activeLine');
  });

  it('开启打字机模式时根节点带 cm-typewriter class，提供文末留白', () => {
    const { view } = mountEditor({
      value: '文末一行',
      readingPreferences: {
        fontSize: 16, lineHeight: 1.9, width: 768,
        indentFirstLine: false, paragraphGap: 'none', typewriter: true, focusParagraph: false,
        spellcheck: false, showFormatToolbar: false,
      },
    });
    expect(view.dom.className).toContain('cm-typewriter');
  });

  it('切换回缓存的 EditorState 时同步最新排版偏好', () => {
    const basePrefs = {
      fontSize: 16, lineHeight: 1.9, width: 768,
      indentFirstLine: false, paragraphGap: 'none' as const, typewriter: false, focusParagraph: false,
      spellcheck: false, showFormatToolbar: false,
    };
    const nextPrefs = {
      ...basePrefs,
      indentFirstLine: true,
      paragraphGap: 'large' as const,
      typewriter: true,
      focusParagraph: true,
    };
    const { view, rerender } = mountEditor({ documentId: 'd1', value: '甲', readingPreferences: basePrefs });
    rerender(
      <MarkdownEditor
        documentId="d2"
        value="乙"
        scrollTop={0}
        readingPreferences={nextPrefs}
        onChange={vi.fn()}
        onSelect={vi.fn()}
        onScrollTop={vi.fn()}
        onSave={vi.fn()}
        editRequest={null}
      />,
    );
    rerender(
      <MarkdownEditor
        documentId="d1"
        value="甲"
        scrollTop={0}
        readingPreferences={nextPrefs}
        onChange={vi.fn()}
        onSelect={vi.fn()}
        onScrollTop={vi.fn()}
        onSave={vi.fn()}
        editRequest={null}
      />,
    );
    expect(view.dom.className).toContain('cm-indent-first-line');
    expect(view.dom.className).toContain('cm-gap-large');
    expect(view.dom.className).toContain('cm-typewriter');
    expect(view.dom.className).toContain('cm-focus-paragraph');
  });

  it('selectionRequest 带 line 时跳至目标行首并回调已处理', () => {
    const handled = vi.fn();
    const { view } = mountEditor({
      value: '第一行\n第二行\n第三行',
      selectionRequest: { start: 0, end: 0, line: 3, token: 42 },
      onSelectionRequestHandled: handled,
    });
    expect(view.state.selection.main.head).toBe(view.state.doc.line(3).from);
    expect(handled).toHaveBeenCalledWith(42);
  });

  it('Markdown 快捷键支持加粗、斜体、引用与标题循环，并尊重 readOnly (W3B-T1)', () => {
    const { view, unmount } = mountEditor({ value: '主角出场' });
    view.dispatch({ selection: { anchor: 0, head: 2 } });

    const mod = navigator.platform.includes('Mac') ? { metaKey: true } : { ctrlKey: true };
    fireEvent.keyDown(view.contentDOM, { key: 'b', ...mod });
    expect(view.state.doc.toString()).toBe('**主角**出场');
    fireEvent.keyDown(view.contentDOM, { key: 'b', ...mod });
    expect(view.state.doc.toString()).toBe('主角出场');

    fireEvent.keyDown(view.contentDOM, { key: 'i', ...mod });
    expect(view.state.doc.toString()).toBe('*主角*出场');
    fireEvent.keyDown(view.contentDOM, { key: 'i', ...mod });
    expect(view.state.doc.toString()).toBe('主角出场');

    fireEvent.keyDown(view.contentDOM, { key: 'Q', shiftKey: true, ...mod });
    expect(view.state.doc.toString()).toBe('> 主角出场');
    fireEvent.keyDown(view.contentDOM, { key: 'Q', shiftKey: true, ...mod });
    expect(view.state.doc.toString()).toBe('主角出场');

    fireEvent.keyDown(view.contentDOM, { key: 'H', shiftKey: true, ...mod });
    expect(view.state.doc.toString()).toBe('# 主角出场');
    fireEvent.keyDown(view.contentDOM, { key: 'H', shiftKey: true, ...mod });
    expect(view.state.doc.toString()).toBe('## 主角出场');

    unmount();
    const ro = mountEditor({ documentId: 'ro-doc', value: '只读内容', readOnly: true });
    ro.view.dispatch({ selection: { anchor: 0, head: 2 } });
    fireEvent.keyDown(ro.view.contentDOM, { key: 'b', ...mod });
    expect(ro.view.state.doc.toString()).toBe('只读内容');
  });

  it('spellcheck 属性默认关闭并随 readingPreferences.spellcheck 动态更新 (W3B-T1)', () => {
    const basePrefs = {
      fontSize: 16, lineHeight: 1.9, width: 768,
      indentFirstLine: false, paragraphGap: 'none' as const, typewriter: false, focusParagraph: false,
      spellcheck: false, showFormatToolbar: false,
    };
    const { view, rerender } = mountEditor({ documentId: 'sp-doc', value: '林九', readingPreferences: basePrefs });
    expect(view.contentDOM.getAttribute('spellcheck')).toBe('false');

    rerender(
      <MarkdownEditor
        documentId="sp-doc"
        value="林九"
        scrollTop={0}
        readingPreferences={{ ...basePrefs, spellcheck: true }}
        onChange={vi.fn()}
        onSelect={vi.fn()}
        onScrollTop={vi.fn()}
        onSave={vi.fn()}
        editRequest={null}
      />,
    );
    expect(view.contentDOM.getAttribute('spellcheck')).toBe('true');
  });

  it('shows a floating selection bubble for non-empty ranges, hides on collapse, and supports Mod-l', () => {
    const onQuoteSelection = vi.fn();
    const onRewriteSelection = vi.fn();
    const { view } = mountEditor({
      documentId: 'd1',
      value: '风从江面吹来，灯塔亮起。',
      onQuoteSelection,
      onRewriteSelection,
    });

    expect(screen.queryByTestId('editor-selection-bubble')).toBeNull();

    act(() => view.dispatch({ selection: { anchor: 0, head: 6 } }));
    expect(screen.getByTestId('editor-selection-bubble')).toBeTruthy();

    fireEvent.click(screen.getByTestId('bubble-quote-selection'));
    expect(onQuoteSelection).toHaveBeenCalledWith({ start: 0, end: 6 });
    expect(screen.queryByTestId('editor-selection-bubble')).toBeNull();

    act(() => view.dispatch({ selection: { anchor: 7, head: 11 } }));
    fireEvent.click(screen.getByTestId('bubble-rewrite-selection'));
    expect(onRewriteSelection).toHaveBeenCalledWith({ start: 7, end: 11 });
    expect(screen.queryByTestId('editor-selection-bubble')).toBeNull();

    act(() => view.dispatch({ selection: { anchor: 0, head: 4 } }));
    expect(screen.getByTestId('editor-selection-bubble')).toBeTruthy();
    act(() => view.dispatch({ selection: { anchor: 2 } }));
    expect(screen.queryByTestId('editor-selection-bubble')).toBeNull();

    act(() => view.dispatch({ selection: { anchor: 0, head: 3 } }));
    press(view, 'l', { ctrlKey: true });
    expect(onQuoteSelection).toHaveBeenCalledWith({ start: 0, end: 3 });
    expect(screen.queryByTestId('editor-selection-bubble')).toBeNull();
  });
});
