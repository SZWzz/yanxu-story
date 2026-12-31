import { useEffect, useRef, useState } from 'react';
import { Annotation, ChangeSet, Compartment, EditorSelection, EditorState, Transaction, type Extension } from '@codemirror/state';
import { EditorView, highlightActiveLine, highlightActiveLineGutter, lineNumbers, keymap } from '@codemirror/view';
import { defaultKeymap, history, historyKeymap, indentWithTab } from '@codemirror/commands';
import { closeBrackets, closeBracketsKeymap } from '@codemirror/autocomplete';
import { markdown, markdownLanguage } from '@codemirror/lang-markdown';
import { HighlightStyle, syntaxHighlighting } from '@codemirror/language';
import { tags } from '@lezer/highlight';
import { openSearchPanel, search, searchKeymap } from '@codemirror/search';

import type { DocumentEdit, EditorEditRequest } from '../../state/documents';
import { getEditorState, rememberEditorState } from './editorStateCache';
import { listContinuationKeymap, listIndentKeymap } from './listContinuation';
import { markdownFormattingKeymap, runMarkdownFormatAction, type MarkdownFormatAction } from './markdownFormatting';
import { headingDecorations } from './editorDecorations';

export { forgetEditorState, hasEditorState } from './editorStateCache';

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
  readingPreferences?: import('../../state/writingPreferences').WritingPreferences;
  documentId: string;
  /** Display preference; reconfigured in the existing editor state. */
  showLineNumbers?: boolean;
  /** When true (e.g. >2MB truncated document), locks editing to prevent data loss. */
  readOnly?: boolean;
  value: string;
  scrollTop: number;
  /**
   * Every buffer change, with the transaction that caused it. The store needs the real
   * ChangeSet and both sides of the text to keep the `sent → draft` chain provable
   * (Plan B Task 5 Step 3); a bare string is not enough to merge a server promotion.
   */
  onChange: (value: string, edit: DocumentEdit) => void;
  onSelect: (selection: { start: number; end: number }) => void;
  onQuoteSelection?: (range: { start: number; end: number }) => void;
  onRewriteSelection?: (range: { start: number; end: number }) => void;
  onScrollTop: (scrollTop: number) => void;
  onSave: () => void;
  selectionRequest?: { start: number; end: number; line?: number; token: number } | null;
  onSelectionRequestHandled?: (token: number) => void;
  formatRequest?: { action: MarkdownFormatAction; token: number } | null;
  onFormatRequestHandled?: (token: number) => void;
  /**
   * A settled promotion's minimal change. Applied only when the buffer still equals
   * `beforeText`; confirmed silently when it already equals `afterText`; anything else is
   * reported as a conflict rather than forced through (Plan B Task 7 Step 1).
   *
   * Required and nullable on purpose: every editor mount is wired to this channel, and
   * `null` is the honest "nothing to apply right now". An optional prop would let a call
   * site forget the channel entirely, which is exactly how a promotion gets dropped.
   */
  editRequest: EditorEditRequest | null;
  onEditRequestHandled?: (token: number, outcome: 'applied' | 'already' | 'conflict') => void;
}

/**
 * Marks a transaction this component made on the author's behalf (an Agent result, an
 * accepted server version, a whole-document write-back). The store must see it as
 * "no provable local chain": mapping a server ChangeSet through it would be a guess.
 */
export const externalDocumentReplacement = Annotation.define<boolean>();

/**
 * Marks the machine's own promotion. It is not the author's edit, so it must not be
 * reported as one (that would compose a fake local chain) and must not enter the undo
 * history (Ctrl+Z must not un-insert a marker).
 */
export const storySyncPromotion = Annotation.define<boolean>();

/**
 * 语法主题记号表（Figma 附录 B · 014）。
 *
 * 一条规则：**标记一律后退，正文是唯一的主角**。accent 只给两样东西 ——
 * 链接，以及当前行的行号标；列表标记、引用标记、`**`、`#`、机器注释全部退到 ink-3。
 * 之前这里用的是 CodeMirror 的 `defaultHighlightStyle`：标记与正文一样亮，
 * 而 `<!-- storyide:chapter -->` 这种机器标记和小说正文抢同一层级。
 */
const storyideHighlightStyle = HighlightStyle.define([
  {
    tag: [tags.heading1, tags.heading2, tags.heading3, tags.heading4, tags.heading5, tags.heading6],
    // 字号不变（保住 28px 行网格），只加粗：标题不是"更大"，是"更清楚"。
    fontWeight: '600',
    color: 'var(--color-ink)',
  },
  { tag: tags.strong, fontWeight: '600', color: 'var(--color-ink)' },
  { tag: tags.emphasis, fontStyle: 'italic' },
  { tag: [tags.link, tags.url], color: 'var(--color-accent-ink)', textDecoration: 'underline' },
  {
    tag: tags.monospace,
    fontFamily: 'var(--font-mono)',
    color: 'var(--color-ink)',
    backgroundColor: 'var(--color-inset)',
    borderRadius: '3px',
    padding: '0 2px',
  },
  // 引用正文比正文淡一档；引用标记与其它标记一起退到最淡。
  { tag: tags.quote, color: 'var(--color-ink-2)' },
  // 标记（`#`、`**`、列表点）一律常规字重：标题那一行会整体变粗，标记跟着粗就更像源码。
  { tag: [tags.processingInstruction, tags.comment], color: 'var(--color-ink-3)', fontWeight: '400' },
]);

const editorTheme = EditorView.theme({
  '&': { height: '100%', backgroundColor: 'transparent', color: 'inherit' },
  '&.cm-focused': { outline: 'none' },
  '.cm-scroller': {
    overflow: 'auto',
    fontFamily: 'var(--font-sans)',
    justifyContent: 'center',
    // 手稿是**单独一档**行高（设计规范 §2.1）：连写几小时的那个面，行距比对话更松。
    // 正文使用中文界面字体与16px字号；等宽字仅留给代码与读数。
    fontSize: 'var(--manuscript-size, inherit)',
    lineHeight: 'var(--manuscript-leading, 1.9)',
  },
  '.cm-content': { flex: '1 0 0%', minWidth: '0', maxWidth: 'var(--reading-max)', padding: '24px clamp(16px, 3cqi, 40px) 48px', caretColor: 'var(--color-accent)' },
  // 行号栏 36px（设计 102/103）：正文从第 37px 起，正文行宽因此才是量过的那个数。
  '.cm-gutters': {
    display: 'block',
    minWidth: '36px',
    border: 'none',
    backgroundColor: 'transparent',
    color: 'var(--color-ink-3)',
  },
  '.cm-lineNumbers .cm-gutterElement': { padding: '0 8px 0 8px', minWidth: '36px' },
  // 当前行：行号提亮 + 加粗，左侧 2px accent 标；行本身不换底色（设计里没有底色）。
  '.cm-activeLineGutter': {
    color: 'var(--color-ink)',
    fontWeight: '600',
    backgroundColor: 'transparent',
    boxShadow: 'inset 2px 0 0 var(--color-accent)',
  },
  '.cm-activeLine': { backgroundColor: 'transparent' },
  '.cm-selectionBackground, &.cm-focused .cm-selectionBackground': {
    backgroundColor: 'var(--color-accent-tint)',
  },
  // 标题层级：字号不变（保住行网格），靠字重与上间距分层。
  '.cm-heading-1': { paddingTop: '18px', fontWeight: '700' },
  '.cm-heading-2': { paddingTop: '14px', fontWeight: '600' },
  '.cm-heading-3, .cm-heading-4, .cm-heading-5, .cm-heading-6': { paddingTop: '10px', fontWeight: '600' },
  // 这几个 class 打在编辑器根节点上，选择器必须用 `&` 起头：CodeMirror 的
  // StyleModule 会把主题自己的 class 前缀到整条选择器前面，写成 `.cm-x .cm-line`
  // 会变成"根节点的后代"，而 class 恰恰就在根节点上，永远匹配不到（实测过）。
  '&.cm-indent-first-line .cm-prose-line': { textIndent: '2em' },
  '&.cm-gap-small .cm-line': { paddingBottom: '0.35em' },
  '&.cm-gap-large .cm-line': { paddingBottom: '0.8em' },
  // 聚焦段落：光标所在行之外整体退后，但仍读得见（不是隐藏）。
  '&.cm-focus-paragraph .cm-line': { opacity: '0.42', transition: 'opacity 120ms ease-out' },
  '&.cm-focus-paragraph .cm-line.cm-activeLine': { opacity: '1' },
  '&.cm-focus-paragraph .cm-line:hover': { opacity: '0.9' },
  // 打字机模式：文末留出半屏滚动余量，确保最后一行也能保持居中。
  '&.cm-typewriter .cm-content': { paddingBottom: '50vh' },
  // 查找替换面板：CodeMirror 默认是一张灰底表单，中文替换时按钮太窄、文字太挤。
  '.cm-panels': {
    backgroundColor: 'var(--color-surface)',
    color: 'var(--color-ink)',
    borderTop: '1px solid var(--color-line)',
  },
  '.cm-panels.cm-panels-top': { borderBottom: '1px solid var(--color-line)', borderTop: 'none' },
  '.cm-search': {
    display: 'flex',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: '6px',
    padding: '8px 10px',
    backgroundColor: 'var(--color-surface)',
    border: 'none',
    borderRadius: '0',
    fontFamily: 'var(--font-sans)',
    fontSize: 'var(--text-ui)',
  },
  '.cm-search label': {
    display: 'inline-flex',
    alignItems: 'center',
    gap: '4px',
    color: 'var(--color-ink-2)',
    fontSize: 'var(--text-meta)',
    whiteSpace: 'nowrap',
  },
  '.cm-search label input[type="checkbox"]': { width: '14px', height: '14px', minWidth: '14px', margin: '0', accentColor: 'var(--color-accent)' },
  '.cm-search input.cm-textfield, .cm-search .cm-textfield': {
    height: '28px',
    minWidth: '140px',
    maxWidth: '220px',
    flex: '0 1 220px',
    padding: '0 8px',
    border: '1px solid var(--color-line-strong)',
    borderRadius: 'var(--radius-control)',
    background: 'var(--color-field)',
    color: 'var(--color-ink)',
    outline: 'none',
  },
  '.cm-search input.cm-textfield:focus, .cm-search .cm-textfield:focus': { boxShadow: '0 0 0 2px var(--color-accent)' },
  '.cm-search br': { display: 'none' },
  '.cm-search button[name="close"]': {
    marginLeft: 'auto',
    border: 'none',
    background: 'transparent',
    fontSize: '16px',
    lineHeight: '1',
    padding: '0 6px',
  },
  '.cm-search button, .cm-search .cm-button': {
    height: '28px',
    padding: '0 10px',
    border: '1px solid var(--color-line-strong)',
    borderRadius: 'var(--radius-control)',
    background: 'var(--color-surface)',
    color: 'var(--color-ink)',
    fontSize: 'var(--text-ui)',
    cursor: 'pointer',
  },
  '.cm-search button:hover, .cm-search .cm-button:hover': { background: 'var(--color-hover)' },
  '.cm-search .cm-button[name="replace"], .cm-search .cm-button[name="replaceAll"]': {
    background: 'var(--color-accent)',
    color: 'var(--color-accent-foreground)',
    borderColor: 'var(--color-accent)',
  },
  '.cm-search .cm-panel-close': { color: 'var(--color-ink-2)' },
});

const lineNumbersConfig = new Compartment();
const callbackConfig = new Compartment();
const presentationConfig = new Compartment();
const contentAttrsConfig = new Compartment();
const readOnlyConfig = new Compartment();

interface SelectionBubbleState {
  top: number;
  left: number;
  start: number;
  end: number;
  placement: 'above' | 'below';
}

interface EditorSyncState {
  lastEmittedDoc: string;
  composingChanged: boolean;
  isLiveView: (view: EditorView) => boolean;
  updateBubble: (view: EditorView) => void;
  hideBubble: () => void;
}

function computeSelectionBubble(
  view: EditorView,
  host: HTMLElement | null,
  enabled: boolean,
): SelectionBubbleState | null {
  if (!enabled || view.composing) return null;
  const range = view.state.selection.main;
  if (range.from >= range.to) return null;
  const fallback: SelectionBubbleState = {
    top: 8,
    left: 16,
    start: range.from,
    end: range.to,
    placement: 'below',
  };
  if (!host) return fallback;
  try {
    const startCoords = view.coordsAtPos(range.from);
    const endCoords = view.coordsAtPos(range.to);
    if (!startCoords || !endCoords) return fallback;
    const hostRect = host.getBoundingClientRect();
    const bubbleWidth = 176;
    const bubbleHeight = 36;
    const gap = 8;
    const pad = 8;
    const aboveSpace = startCoords.top - hostRect.top;
    const placement: 'above' | 'below' = aboveSpace >= bubbleHeight + gap ? 'above' : 'below';
    const rawTop = placement === 'above'
      ? startCoords.top - hostRect.top - bubbleHeight - gap
      : endCoords.bottom - hostRect.top + gap;
    const anchorX = startCoords.top === endCoords.top
      ? (startCoords.left + endCoords.right) / 2
      : startCoords.left + bubbleWidth / 2;
    const rawLeft = anchorX - hostRect.left - bubbleWidth / 2;
    const maxLeft = Math.max(pad, hostRect.width - bubbleWidth - pad);
    return {
      top: Math.max(pad, rawTop),
      left: Math.min(maxLeft, Math.max(pad, rawLeft)),
      start: range.from,
      end: range.to,
      placement,
    };
  } catch {
    return fallback;
  }
}

/** 阅读/写作偏好里影响整块画布的几项，映射成编辑器根节点上的 class。 */
function presentationExtensions(preferences: MarkdownEditorProps['readingPreferences']): Extension {
  const classes: string[] = [];
  if (preferences?.indentFirstLine) classes.push('cm-indent-first-line');
  if (preferences?.paragraphGap === 'small') classes.push('cm-gap-small');
  if (preferences?.paragraphGap === 'large') classes.push('cm-gap-large');
  if (preferences?.focusParagraph) classes.push('cm-focus-paragraph');
  if (preferences?.typewriter) classes.push('cm-typewriter');
  return EditorView.editorAttributes.of(classes.length ? { class: classes.join(' ') } : {});
}

function contentAttributesExtension(preferences: MarkdownEditorProps['readingPreferences']): Extension {
  return EditorView.contentAttributes.of({
    'aria-label': '文档正文',
    'aria-multiline': 'true',
    spellcheck: String(Boolean(preferences?.spellcheck)),
  });
}

function buildExtensions(handlers: { current: MarkdownEditorProps }, sync: EditorSyncState): Extension[] {
  return [
    history(),
    // 查找面板的按钮与标签来自 phrases 表；不翻译的话中文界面里会冒出一整块英文。
    EditorState.phrases.of({
      Find: '查找',
      Replace: '替换',
      next: '下一个',
      previous: '上一个',
      all: '全部选中',
      'match case': '区分大小写',
      regexp: '正则',
      'by word': '全词',
      replace: '替换',
      'replace all': '全部替换',
      close: '关闭',
      'current match': '当前匹配',
      'Go to line': '跳到行',
      go: '跳转',
      'on line': '所在行',
    } as unknown as Record<string, string>),
    search(),
    highlightActiveLine(),
    markdown({ base: markdownLanguage }),
    lineNumbersConfig.of(handlers.current.showLineNumbers ? [lineNumbers(), highlightActiveLineGutter()] : []),
    presentationConfig.of(presentationExtensions(handlers.current.readingPreferences)),
    contentAttrsConfig.of(contentAttributesExtension(handlers.current.readingPreferences)),
    readOnlyConfig.of(EditorState.readOnly.of(Boolean(handlers.current.readOnly))),
    headingDecorations,
    // 中文标点配对：编辑器默认只认 ()[]{} 与英文引号，作者每开一句「都要自己收尾。
    // 这一版 closeBrackets() 不收参数，括号表走语言数据（`closeBrackets` 这一项）。
    EditorState.languageData.of(() => [{
      closeBrackets: {
        brackets: ['(', '[', '{', '“', '‘', '「', '『', '（', '【', '《'],
        before: ')]}:;>”’」』）】》',
      },
    }]),
    closeBrackets(),
    syntaxHighlighting(storyideHighlightStyle, { fallback: true }),
    EditorView.lineWrapping,
    editorTheme,
    listContinuationKeymap,
    listIndentKeymap,
    markdownFormattingKeymap,
    keymap.of([indentWithTab]),
    callbackConfig.of(buildCallbacks(handlers, sync)),
  ];
}

/**
 * 打字机模式：光标所在行保持在视口约 42% 处。
 *
 * 不这样做时，写到屏幕底部眼睛就得往下追、写完一句还要手动滚 —— 长篇手写最累的
 * 就是这个动作。只在光标移动时调整，且差值小于 8px 不动，避免每敲一个字都滚一下。
 */
function keepCaretCentered(view: EditorView) {
  try {
    const head = view.state.selection.main.head;
    const coords = view.coordsAtPos(head);
    if (!coords) return;
    const scroller = view.scrollDOM;
    const box = scroller.getBoundingClientRect();
    const target = box.top + box.height * 0.42;
    const delta = coords.top - target;
    if (Math.abs(delta) > 8) scroller.scrollTop += delta;
  } catch {
    // 布局还没就绪（隐藏的工作面、首帧）时什么都不做，下一次光标移动会补上。
  }
}

function buildCallbacks(handlers: { current: MarkdownEditorProps }, sync: EditorSyncState): Extension[] {
  return [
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
      {
        key: 'Mod-l',
        run: (view) => {
          const range = view.state.selection.main;
          if (range.from === range.to || !handlers.current.onQuoteSelection) return false;
          handlers.current.onQuoteSelection({ start: range.from, end: range.to });
          sync.hideBubble();
          return true;
        },
      },
    ]),
    keymap.of([...closeBracketsKeymap, ...defaultKeymap, ...historyKeymap, ...searchKeymap]),
    EditorView.updateListener.of((update) => {
      const sink = handlers.current;
      // The cached state is the document's undo stack: keep it current on every
      // transaction, or switching tabs and back would drop the history.
      if (update.transactions.length) {
        rememberEditorState(sink.documentId, update.state);
      }
      // During an IME composition the DOM holds pinyin that is not the author's
      // text yet; reporting it would flap the dirty flag and the recovery draft.
      const machineWrite = update.transactions.some(
        (transaction) => transaction.annotation(storySyncPromotion) === true,
      );
      if (update.docChanged) {
        if (machineWrite) {
          sync.lastEmittedDoc = update.state.doc.toString();
          sync.composingChanged = false;
        } else if (update.view.composing) {
          sync.composingChanged = true;
        } else {
          const afterText = update.state.doc.toString();
          sync.composingChanged = false;
          sync.lastEmittedDoc = afterText;
          sink.onChange(afterText, {
            changes: update.changes,
            beforeText: update.startState.doc.toString(),
            afterText,
            programmatic: update.transactions.some(
              (transaction) =>
                transaction.annotation(externalDocumentReplacement) === true
                || transaction.isUserEvent('external'),
            ),
          });
        }
      }
      if (update.selectionSet) {
        const range = update.state.selection.main;
        sink.onSelect({ start: range.from, end: range.to });
        if (sink.readingPreferences?.typewriter && !update.view.composing) {
          keepCaretCentered(update.view);
        }
      }
      if (update.selectionSet || update.docChanged) {
        sync.updateBubble(update.view);
      }
    }),
    EditorView.domEventHandlers({
      scroll: (_event, view) => {
        handlers.current.onScrollTop(view.scrollDOM.scrollTop);
        sync.updateBubble(view);
      },
      compositionend: (_event, view) => {
        queueMicrotask(() => {
          if (!sync.isLiveView(view)) return;
          const afterText = view.state.doc.toString();
          const beforeText = sync.lastEmittedDoc;
          const hadPending = sync.composingChanged;
          sync.composingChanged = false;
          if (!hadPending && afterText === beforeText) return;
          if (afterText !== beforeText) {
            sync.lastEmittedDoc = afterText;
            const changes = ChangeSet.of(
              [{ from: 0, to: beforeText.length, insert: afterText }],
              beforeText.length,
            );
            handlers.current.onChange(afterText, {
              changes,
              beforeText,
              afterText,
              programmatic: false,
            });
          }
          if (handlers.current.readingPreferences?.typewriter) {
            keepCaretCentered(view);
          }
        });
      },
    }),
  ];
}

export function MarkdownEditor(props: MarkdownEditorProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const viewRef = useRef<EditorView | null>(null);
  const handlers = useRef(props);
  handlers.current = props;
  const [bubble, setBubble] = useState<SelectionBubbleState | null>(null);
  const syncRef = useRef<EditorSyncState | null>(null);
  if (!syncRef.current) {
    syncRef.current = {
      lastEmittedDoc: props.value,
      composingChanged: false,
      isLiveView: (view) => viewRef.current === view,
      updateBubble: () => {},
      hideBubble: () => {},
    };
  }
  syncRef.current.updateBubble = (view: EditorView) => {
    const enabled = Boolean(handlers.current.onQuoteSelection || handlers.current.onRewriteSelection);
    const next = computeSelectionBubble(view, hostRef.current, enabled);
    setBubble((prev) => {
      if (prev === null && next === null) return prev;
      if (
        prev && next &&
        prev.top === next.top &&
        prev.left === next.left &&
        prev.start === next.start &&
        prev.end === next.end &&
        prev.placement === next.placement
      ) {
        return prev;
      }
      return next;
    });
  };
  syncRef.current.hideBubble = () => setBubble((prev) => (prev === null ? prev : null));
  const { documentId, onQuoteSelection, onRewriteSelection } = props;
  useEffect(() => {
    setBubble(null);
  }, [documentId]);
  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    view.dispatch({
      effects: [
        presentationConfig.reconfigure(presentationExtensions(props.readingPreferences)),
        contentAttrsConfig.reconfigure(contentAttributesExtension(props.readingPreferences)),
      ],
    });
    view.requestMeasure();
  }, [props.readingPreferences]);

  // One view for the lifetime of the dock, so switching documents is a state swap.
  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const view = new EditorView({
      state: stateFor(handlers.current, handlers, syncRef.current!),
      parent: host,
    });
    syncRef.current!.lastEmittedDoc = view.state.doc.toString();
    syncRef.current!.composingChanged = false;
    viewRef.current = view;
    return () => {
      view.destroy();
      viewRef.current = null;
    };
  }, []);

  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    const state = stateFor(handlers.current, handlers, syncRef.current!);
    if (state !== view.state) {
      view.setState(state);
      view.scrollDOM.scrollTop = handlers.current.scrollTop;
    }
    syncRef.current!.lastEmittedDoc = view.state.doc.toString();
    syncRef.current!.composingChanged = false;
    // scrollTop is intentionally left out: restoring the viewport is this effect's
    // job only when the document actually changes.
  }, [documentId]);

  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    view.dispatch({ effects: lineNumbersConfig.reconfigure(props.showLineNumbers ? [lineNumbers(), highlightActiveLineGutter()] : []) });
  }, [documentId, props.showLineNumbers]);

  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    view.dispatch({ effects: readOnlyConfig.reconfigure(EditorState.readOnly.of(Boolean(props.readOnly))) });
  }, [documentId, props.readOnly]);

  // A settled promotion goes in **before** the external-value effect below, so the
  // minimal change wins: the value effect then sees the document already equal to `value`
  // and does nothing. The other order would replace the whole document and destroy the
  // author's cursor, selection and undo stack for one inserted marker line.
  // Each channel is keyed by document and token. Read the payload from the
  // latest props so recreating a request object cannot replay a command.
  useEffect(() => {
    const view = viewRef.current;
    const { editRequest } = handlers.current;
    if (!view || !editRequest) return;
    const current = view.state.doc.toString();
    if (current === editRequest.afterText) {
      handlers.current.onEditRequestHandled?.(editRequest.token, 'already');
      return;
    }
    if (current !== editRequest.beforeText) {
      // The buffer matches neither side. Forcing the change here would drop an insertion
      // (or the author's edit) silently, so it is handed back as a visible conflict.
      handlers.current.onEditRequestHandled?.(editRequest.token, 'conflict');
      return;
    }
    view.dispatch({
      changes: editRequest.changes,
      annotations: [storySyncPromotion.of(true), Transaction.addToHistory.of(false)],
    });
    handlers.current.onEditRequestHandled?.(editRequest.token, 'applied');
  }, [documentId, props.editRequest?.token]);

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
      annotations: [externalDocumentReplacement.of(true)],
      userEvent: 'external',
    });
    syncRef.current!.lastEmittedDoc = value;
    syncRef.current!.composingChanged = false;
  }, [value]);

  useEffect(() => {
    const view = viewRef.current;
    const { selectionRequest } = handlers.current;
    if (!view || !selectionRequest) return;
    if (selectionRequest.line !== undefined) {
      const clamped = Math.max(1, Math.min(Math.floor(selectionRequest.line), view.state.doc.lines));
      const target = view.state.doc.line(clamped);
      const selection = EditorSelection.cursor(target.from);
      view.dispatch({
        selection,
        effects: EditorView.scrollIntoView(selection, { y: 'center' }),
      });
      view.focus();
      handlers.current.onSelectionRequestHandled?.(selectionRequest.token);
      return;
    }
    const { start, end, token } = selectionRequest;
    if (start < 0 || end < start || end > view.state.doc.length) {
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
  }, [documentId, props.selectionRequest?.token]);

  useEffect(() => {
    const view = viewRef.current;
    const { formatRequest } = handlers.current;
    if (!view || !formatRequest) return;
    runMarkdownFormatAction(view, formatRequest.action);
    view.focus();
    handlers.current.onFormatRequestHandled?.(formatRequest.token);
  }, [documentId, props.formatRequest?.token]);

  return (
    <div className="relative flex min-h-0 flex-1 flex-col overflow-hidden">
      <div ref={hostRef} id="document-editor" className="min-h-0 flex-1 overflow-hidden text-manuscript" />
      {bubble && (onQuoteSelection || onRewriteSelection) ? (
        <div
          role="toolbar"
          aria-label="选区快捷操作"
          data-testid="editor-selection-bubble"
          data-placement={bubble.placement}
          style={{ top: `${bubble.top}px`, left: `${bubble.left}px` }}
          onMouseDown={(event) => event.preventDefault()}
          className="absolute z-30 flex items-center gap-1 rounded-full border border-line bg-surface p-1 shadow-overlay"
        >
          {onQuoteSelection ? (
            <button
              type="button"
              data-testid="bubble-quote-selection"
              onClick={() => {
                onQuoteSelection({ start: bubble.start, end: bubble.end });
                setBubble(null);
              }}
              className="rounded-full bg-accent-tint px-2.5 py-1 text-meta font-medium text-accent-ink transition-colors hover:bg-hover"
            >
              引用到对话
            </button>
          ) : null}
          {onRewriteSelection ? (
            <button
              type="button"
              data-testid="bubble-rewrite-selection"
              onClick={() => {
                onRewriteSelection({ start: bubble.start, end: bubble.end });
                setBubble(null);
              }}
              className="rounded-full px-2.5 py-1 text-meta text-ink-2 transition-colors hover:bg-hover hover:text-ink"
            >
              局部重写
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function stateFor(props: MarkdownEditorProps, handlers: { current: MarkdownEditorProps }, sync: EditorSyncState) {
  const cached = getEditorState(props.documentId);
  if (cached) {
    // Cached history and selection belong to the document; callbacks belong to the live view.
    const rebound = cached.update({
      effects: [
        callbackConfig.reconfigure(buildCallbacks(handlers, sync)),
        presentationConfig.reconfigure(presentationExtensions(props.readingPreferences)),
        contentAttrsConfig.reconfigure(contentAttributesExtension(props.readingPreferences)),
        readOnlyConfig.reconfigure(EditorState.readOnly.of(Boolean(props.readOnly))),
      ],
    }).state;
    rememberEditorState(props.documentId, rebound);
    return rebound;
  }
  const state = EditorState.create({ doc: props.value, extensions: buildExtensions(handlers, sync) });
  rememberEditorState(props.documentId, state);
  return state;
}
