import {
  lazy, Suspense, useEffect, useId, useLayoutEffect, useRef, useState,
  type ComponentPropsWithoutRef, type KeyboardEvent, type ReactNode, type RefObject,
} from 'react';
import { NavArrowDown, Plus, Square, Xmark } from 'iconoir-react';
import { Button } from './Button';
import { InlineNotice } from './InlineNotice';
import {
  ComposerAutocomplete,
  cursorAfterComposerInput,
  filterComposerAutocompleteItems,
  matchComposerTrigger,
  type ComposerAutocompleteItem,
  type ComposerTriggerMatch,
} from './ComposerAutocomplete';
import { cn } from '../../lib/utils';

/**
 * Adapted from beautiful-ui `components/primitives/PromptBar.tsx` @ ff0f74d.
 *
 * ADAPTATION (main plan §4 row 2 — "受控 composer；数据来自项目与服务端模型设置，
 * 移除 demo sources 和模拟提交"):
 *   - Dropped the `glimm` WebGL canvas and its rainbow "celebrate()" sweep, which in
 *     the original fires when the author picks a paid model. No decorative shader and
 *     no upsell affordance here.
 *   - Dropped `BRANDS`, `SOURCES`, `COMMANDS`, `MODELS`, `FILES`, `DICTATION` and the
 *     `AUTO_STEPS` self-running walkthrough (`demo = true` at :148).
 *   - The original `send()` merely cleared the draft (:395-401). Here submission is
 *     the caller's job and the draft is kept until it is told the turn was accepted.
 */

export interface ComposerContext {
  id: string;
  /** e.g. "第八章" or "选中 3 段" — bounded text supplied by the caller. */
  label: string;
}

export interface ModelSummary {
  label: string;
  /** 完整模型 id（`provider/model`）；窄栏只显示 `label`，悬停与读屏用这一格。 */
  fullLabel?: string;
  tone: 'ok' | 'warn' | 'error' | 'neutral';
  /** 还在读取模型配置时显示骨架，不把「读取中」当成最终状态。 */
  loading?: boolean;
  /** 窄屏用的短标签；完整标签仍保留给宽屏与读屏。 */
  shortLabel?: string;
}

export interface ContextUsage {
  usedTokens: number | null;
  contextWindow: number | null;
  state?: 'dispatched' | 'projected' | 'unknown';
}

/**
 * 模型那一格固定宽度。
 *
 * 它右边靠右对齐（`ml-auto` + `justify-end`），宽度一变整格就往左/右跳：实测从
 * 「模型配置读取中…」（101px）切到「未配置模型」（65px）会横移 36px；配上真实模型名
 * 时位移两百多像素。固定宽度 + 截断之后，文案怎么变都不动。
 */
const MODEL_CELL_WIDTH = 'w-[clamp(7.5rem,20vw,12rem)]';

const CONTEXT_RING_CIRCUMFERENCE = 2 * Math.PI * 8.5;
const PROMPT_HEIGHT_FALLBACK_PX = 160;

function resizePromptTextarea(textarea: HTMLTextAreaElement) {
  textarea.style.height = 'auto';
  const configuredMaxHeight = Number.parseFloat(window.getComputedStyle(textarea).maxHeight);
  const maxHeight = Number.isFinite(configuredMaxHeight) && configuredMaxHeight > 0
    ? configuredMaxHeight
    : PROMPT_HEIGHT_FALLBACK_PX;
  const contentHeight = textarea.scrollHeight;
  textarea.style.height = `${Math.min(contentHeight, maxHeight)}px`;
  textarea.style.overflowY = contentHeight > maxHeight ? 'auto' : 'hidden';
}

/** Shared chat controls. Draft ownership and submission stay with each conversation. */
export function PromptFrame({ children, className, ...props }: ComponentPropsWithoutRef<'div'>) {
  return (
    <div className={cn('composer-pill-ring flex shrink-0 flex-col rounded-window', className)} {...props}>
      <div className="flex flex-col gap-2 rounded-window bg-surface p-2">{children}</div>
    </div>
  );
}

export function PromptTextarea({
  inputRef, onEnter, onKeyDown, onChange, onCompositionStart, onCompositionEnd, ...props
}: ComponentPropsWithoutRef<'textarea'> & {
  inputRef?: RefObject<HTMLTextAreaElement | null>;
  onEnter: () => void;
}) {
  const localRef = useRef<HTMLTextAreaElement>(null);
  const box = inputRef ?? localRef;
  const composing = useRef(false);
  useEffect(() => {
    if (box.current) resizePromptTextarea(box.current);
  }, [box, props.value]);

  return (
    <textarea
      {...props}
      ref={box}
      rows={2}
      className="max-h-40 min-h-[60px] w-full resize-none overflow-y-hidden border-0 bg-transparent px-3 py-2.5 text-body leading-6 text-ink shadow-none placeholder:text-ink-3 focus-visible:outline-none focus-visible:ring-0"
      onChange={event => {
        resizePromptTextarea(event.currentTarget);
        onChange?.(event);
      }}
      onCompositionStart={event => {
        composing.current = true;
        onCompositionStart?.(event);
      }}
      onCompositionEnd={event => {
        composing.current = false;
        onCompositionEnd?.(event);
      }}
      onKeyDown={event => {
        // Let the IME and the parent autocomplete consume Enter first.
        if (event.nativeEvent.isComposing || event.keyCode === 229 || composing.current) return;
        onKeyDown?.(event);
        if (event.defaultPrevented || event.key !== 'Enter' || event.shiftKey) return;
        event.preventDefault();
        onEnter();
      }}
    />
  );
}

export function PromptAction({ stop, ...props }: ComponentPropsWithoutRef<'button'> & { stop?: boolean }) {
  return (
    <Button
      variant={stop ? 'danger' : 'quiet'}
      size="sm"
      className={cn(
        'h-7 rounded-full px-3',
        !stop && 'bg-send text-send-foreground hover:bg-send/90 disabled:bg-hover disabled:text-ink-3',
      )}
      {...props}
    />
  );
}

const SUMMARY_TONE: Record<ModelSummary['tone'], string> = {
  ok: 'text-ink-2',
  warn: 'text-orange',
  error: 'text-red',
  neutral: 'text-ink-3',
};

function ModelSummaryText({ summary }: { summary: ModelSummary }) {
  if (summary.loading) {
    return (
      <span data-testid="model-summary" role="status" aria-labelledby="composer-model-label" className="min-w-0 flex-1">
        <span aria-hidden className="block h-2.5 w-24 animate-pulse rounded-chip bg-hover motion-reduce:animate-none" />
        <span className="sr-only">{summary.label}</span>
      </span>
    );
  }
  return (
    <span
      data-testid="model-summary"
      role="status"
      aria-labelledby="composer-model-label"
      className={cn('min-w-0 flex-1 truncate text-left font-medium', SUMMARY_TONE[summary.tone])}
    >
      {summary.shortLabel ? (
        <>
          <span className="sm:hidden">{summary.shortLabel}</span>
          <span className="hidden sm:inline">{summary.label}</span>
        </>
      ) : summary.label}
    </span>
  );
}

const LazyModelPickerPopover = lazy(() => import('./ModelPickerPopover'));

export interface PromptBarProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: (value: string) => void;
  /** The current running turn; when present the send button becomes its stop control. */
  onStop?: () => void;
  /** Optional interrupt-and-send when the author types a new directive while running. */
  onStopAndSend?: () => void;
  stopLabel?: string;
  stopping?: boolean;
  onDropFiles?: (files: File[]) => void;
  contexts: readonly ComposerContext[];
  onRemoveContext: (id: string) => void;
  autocompleteItems?: readonly ComposerAutocompleteItem[];
  mentionAutocompleteItems?: readonly ComposerAutocompleteItem[];
  slashAutocompleteItems?: readonly ComposerAutocompleteItem[];
  /** Optional predicate to keep `/` open for async skill/chapter loads or docs past the display cap. */
  extraSlashMatch?: (query: string) => boolean;
  autocompleteLoading?: boolean;
  autocompleteError?: string;
  onAutocompleteQueryChange?: (trigger: '/' | '@' | null, query: string) => void;
  onAutocompleteSelect?: (trigger: '/' | '@', item: ComposerAutocompleteItem) => void;
  onAttach?: () => void;
  attachDisabled?: boolean;
  /** An attached file can itself be the request when the draft is empty. */
  canSubmitWithoutText?: boolean;
  /** Optional caller-owned control before the document import action. */
  leading?: ReactNode;
  /** 显示在上传文档动作旁的常驻控制项（例如授权模式）。 */
  controls?: ReactNode;
  /** 输入框底部的插件插槽内容（例如额度读数）；没有插件贡献时不渲染。 */
  footer?: ReactNode;
  /** 服务端配置中的当前模型名；模型目录通过服务端已保存的连接配置读取。 */
  modelSummary: ModelSummary;
  /** 当前模型上下文估算；刚完成压缩且尚无新请求用量时显示空环。 */
  contextUsage?: ContextUsage | null;
  /** 点击上下文用量环时打开上下文压缩/查看弹窗。 */
  onOpenCompression?: () => void;
  onOpenSettings: () => void;
  /** 打开模型目录；只有 Composer 已读取到当前模型时才启用。 */
  onOpenModelPicker?: (trigger: HTMLButtonElement) => void;
  onCloseModelPicker?: () => void;
  modelPickerContent?: ReactNode;
  modelPickerOpen?: boolean;
  /** 文稿侧预填（B13）：>0 时把光标移进输入框；递增的 token，所以可重复聚焦。 */
  focusToken?: number;
  /** `null` with `disabledReason` renders the "模型未配置" guidance, not a fake send. */
  disabled?: boolean;
  disabledReason?: string | null;
  submitting?: boolean;
  /** A transport-lost request is retried with its saved idempotency snapshot. */
  retryPending?: boolean;
  /** Server-reported failure, shown inline so a failed turn is not silent. */
  error?: string | null;
  placeholder?: string;
}

export function PromptBar({
  value,
  onChange,
  onSubmit,
  onStop,
  onStopAndSend,
  stopLabel = '中止',
  stopping = false,
  onDropFiles,
  contexts,
  onRemoveContext,
  autocompleteItems = [],
  mentionAutocompleteItems,
  slashAutocompleteItems,
  extraSlashMatch,
  autocompleteLoading = false,
  autocompleteError,
  onAutocompleteQueryChange,
  onAutocompleteSelect,
  onAttach,
  attachDisabled = false,
  canSubmitWithoutText = false,
  leading,
  controls,
  footer,
  modelSummary,
  contextUsage = null,
  onOpenCompression,
  onOpenSettings,
  onOpenModelPicker,
  onCloseModelPicker,
  modelPickerContent,
  modelPickerOpen = false,
  disabled = false,
  disabledReason = null,
  submitting = false,
  retryPending = false,
  error = null,
  placeholder = '想写什么，或想改哪一段？输入 @ 引用资料，/ 选择写作任务或目标',
  focusToken = 0,
}: PromptBarProps) {
  const [draggingFiles, setDraggingFiles] = useState(false);
  const canSend = !disabled && !submitting && !onStop && (
    retryPending || value.trim().length > 0 || canSubmitWithoutText
  );
  const contextRatio = contextUsage && typeof contextUsage.usedTokens === 'number'
    && Number.isFinite(contextUsage.usedTokens) && contextUsage.usedTokens >= 0
    && typeof contextUsage.contextWindow === 'number' && Number.isFinite(contextUsage.contextWindow)
    && contextUsage.contextWindow > 0
    ? Math.max(0, Math.min(1, contextUsage.usedTokens / contextUsage.contextWindow))
    : null;
  const contextPercent = contextRatio === null ? null : Math.round(contextRatio * 100);
  const usedTokensLabel = typeof contextUsage?.usedTokens === 'number' && Number.isFinite(contextUsage.usedTokens)
    ? contextUsage.usedTokens.toLocaleString('zh-CN')
    : null;
  const contextUsageLabel = contextRatio !== null
    ? `上下文使用 ${contextPercent}%（${usedTokensLabel} / ${contextUsage?.contextWindow?.toLocaleString('zh-CN')} tokens）`
    : usedTokensLabel !== null
      ? `上下文使用 ${usedTokensLabel} tokens · 上下文容量未知`
      : typeof contextUsage?.contextWindow === 'number' && contextUsage.contextWindow > 0
        ? `当前上下文用量暂不可用 · 容量 ${contextUsage.contextWindow.toLocaleString('zh-CN')} tokens`
        : '上下文容量未知';
  const contextUsageTooltipId = useId();
  /**
   * 文稿侧的预填（B13）：字进来之后光标要跟过去，否则作者得先自己找到输入区。
   * 用递增的 token 而不是布尔值，所以连点同一个动作也能再聚焦一次。
   */
  const boxRef = useRef<HTMLTextAreaElement>(null);
  const modelPickerSlotRef = useRef<HTMLSpanElement>(null);
  const modelPickerWasOpenRef = useRef(false);
  const composingRef = useRef(false);
  const cursorRef = useRef(value.length);
  const inputRevisionRef = useRef(0);
  const caretFrameRef = useRef<number | null>(null);

  useEffect(() => () => {
    if (caretFrameRef.current !== null) {
      cancelAnimationFrame(caretFrameRef.current);
      caretFrameRef.current = null;
    }
  }, []);
  const [triggerMatch, setTriggerMatch] = useState<ComposerTriggerMatch | null>(() =>
    matchComposerTrigger(value, value.length, false, slashAutocompleteItems, extraSlashMatch),
  );
  const [activeIndex, setActiveIndex] = useState(0);
  const autocompleteId = 'composer-autocomplete';
  const visibleAutocompleteItems = triggerMatch?.trigger === '/'
    ? slashAutocompleteItems ?? autocompleteItems
    : triggerMatch?.trigger === '@'
      ? mentionAutocompleteItems ?? autocompleteItems
      : autocompleteItems;
  const filteredItems = triggerMatch
    ? filterComposerAutocompleteItems(visibleAutocompleteItems, triggerMatch.query, triggerMatch.trigger)
    : [];
  const firstEnabledIndex = filteredItems.findIndex((item) => !item.disabled);
  const resolvedActiveIndex = filteredItems[activeIndex] && !filteredItems[activeIndex].disabled
    ? activeIndex
    : firstEnabledIndex;

  const modelPickerPopoverOpen = modelPickerOpen && Boolean(modelPickerContent);

  useLayoutEffect(() => {
    if (modelPickerWasOpenRef.current && !modelPickerOpen) {
      window.requestAnimationFrame(() => {
        modelPickerSlotRef.current
          ?.querySelector<HTMLButtonElement>('[data-model-picker-fallback]')
          ?.focus({ preventScroll: true });
      });
    }
    modelPickerWasOpenRef.current = modelPickerOpen;
  }, [modelPickerOpen]);

  useEffect(() => {
    setActiveIndex(firstEnabledIndex);
  }, [triggerMatch?.trigger, triggerMatch?.query, visibleAutocompleteItems, firstEnabledIndex]);

  useEffect(() => {
    onAutocompleteQueryChange?.(triggerMatch?.trigger ?? null, triggerMatch?.query ?? '');
  }, [onAutocompleteQueryChange, triggerMatch?.query, triggerMatch?.trigger]);

  function refreshTriggerFromInput(input: HTMLTextAreaElement) {
    cursorRef.current = input.selectionStart;
    inputRevisionRef.current += 1;
    setTriggerMatch(matchComposerTrigger(
      input.value, cursorRef.current, composingRef.current, slashAutocompleteItems, extraSlashMatch,
    ));
  }

  // Close the slash palette if async loading settled with no matching items.
  useEffect(() => {
    if (triggerMatch?.trigger !== '/') return;
    const rechecked = matchComposerTrigger(
      value, cursorRef.current, composingRef.current, slashAutocompleteItems, extraSlashMatch,
    );
    if (!rechecked) setTriggerMatch(null);
  }, [slashAutocompleteItems, extraSlashMatch, triggerMatch?.trigger, value]);

  function chooseAutocompleteItem(item: ComposerAutocompleteItem) {
    if (!triggerMatch) return;
    const displayToken = item.displayToken?.trim();
    const replacement = displayToken ? `${displayToken} ` : '';
    const nextValue = value.slice(0, triggerMatch.start) + replacement + value.slice(triggerMatch.end);
    const nextCursor = triggerMatch.start + replacement.length;
    const inputRevision = inputRevisionRef.current;
    cursorRef.current = nextCursor;
    setTriggerMatch(null);
    onChange(nextValue);
    onAutocompleteSelect?.(triggerMatch.trigger, item);
    if (caretFrameRef.current !== null) cancelAnimationFrame(caretFrameRef.current);
    caretFrameRef.current = requestAnimationFrame(() => {
      caretFrameRef.current = null;
      const input = boxRef.current;
      // A new edit can arrive before this caret restoration runs (for example,
      // selecting a slash command and immediately typing an @ reference).
      // Do not let the old selection move the author's newer cursor.
      if (!input || inputRevisionRef.current !== inputRevision || input.value !== nextValue) return;
      // Never collapse an active range selection (such as select-all before
      // replacing the draft): inserting text afterward would duplicate the token.
      if (input.selectionStart !== input.selectionEnd) return;
      const composer = input.closest('[data-testid="composer"]');
      const active = document.activeElement;
      // Commands may open an authoring dialog. Its focus now belongs to the
      // author; a delayed autocomplete caret must not take it back.
      if (active && active !== document.body && !composer?.contains(active)) return;
      const dialogOpen = [...document.querySelectorAll('[role="dialog"], [role="alertdialog"], dialog[open]')]
        .some(dialog => !composer?.contains(dialog)
          && !dialog.closest('[hidden], [inert], [aria-hidden="true"]')
          && getComputedStyle(dialog).display !== 'none'
          && getComputedStyle(dialog).visibility !== 'hidden');
      if (dialogOpen) return;
      input.focus();
      input.setSelectionRange(nextCursor, nextCursor);
    });
  }
  useEffect(() => {
    if (focusToken > 0) boxRef.current?.focus();
  }, [focusToken]);

  function submit() {
    if (!canSend) return;
    onSubmit(value.trim());
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (triggerMatch) {
      if (event.key === 'Escape') {
        event.preventDefault();
        setTriggerMatch(null);
        return;
      }
      const enabled = filteredItems
        .map((item, index) => ({ item, index }))
        .filter(({ item }) => !item.disabled && !(autocompleteLoading || autocompleteError));
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (enabled.length === 0) return;
        const current = enabled.findIndex(({ index }) => index === resolvedActiveIndex);
        const step = event.key === 'ArrowDown' ? 1 : -1;
        const next = enabled[(current + step + enabled.length) % enabled.length];
        setActiveIndex(next.index);
        return;
      }
      if (event.key === 'Home' || event.key === 'End') {
        event.preventDefault();
        if (enabled.length === 0) return;
        const next = event.key === 'Home' ? enabled[0] : enabled[enabled.length - 1];
        setActiveIndex(next.index);
        return;
      }
      if ((event.key === 'Enter' || event.key === 'Tab') && !event.shiftKey) {
        event.preventDefault();
        if (enabled.length === 0) return;
        const active = enabled.find(({ index }) => index === resolvedActiveIndex) ?? enabled[0];
        chooseAutocompleteItem(active.item);
        return;
      }
    }
  }

  return (
    <>
    <PromptFrame
      className={draggingFiles ? 'ring-2 ring-accent' : undefined}
      data-testid="composer"
      onDragOver={(event) => {
        if (!onDropFiles || attachDisabled) return;
        if (!event.dataTransfer?.types?.includes('Files')) return;
        event.preventDefault();
        setDraggingFiles(true);
      }}
      onDragLeave={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
          setDraggingFiles(false);
        }
      }}
      onDrop={(event) => {
        if (!onDropFiles || attachDisabled) return;
        const files = [...(event.dataTransfer?.files ?? [])];
        setDraggingFiles(false);
        if (!files.length) return;
        event.preventDefault();
        onDropFiles(files);
      }}
    >
      {draggingFiles ? (
        <p role="status" className="flex items-center gap-2 rounded-control border border-dashed border-accent bg-accent-tint/60 px-3 py-2 text-ui font-medium text-accent-ink">
          松开即可导入 .md 文档到资料库，或添加技能包（.zip）
        </p>
      ) : null}
      {contexts.length > 0 && (
        <ul className="flex flex-wrap gap-2" aria-label="本次使用的资料与选项">
          {contexts.map((context) => (
            <li key={context.id}>
              <span className="inline-flex items-center gap-1 rounded-chip border border-line-soft bg-inset py-0.5 pr-1 pl-2 text-ui text-ink-2">
                {context.label}
                <button
                  type="button"
                  onClick={() => onRemoveContext(context.id)}
                  aria-label={`移除引用或选项 ${context.label}`}
                  className="size-4 rounded-full hover:bg-hover-2 hover:text-ink"
                >
                  <Xmark className="size-3" aria-hidden />
                </button>
              </span>
            </li>
          ))}
        </ul>
      )}

      <div className="relative min-w-0">
        <PromptTextarea
        inputRef={boxRef}
        onEnter={submit}
        value={value}
        onChange={(event) => {
          if (caretFrameRef.current !== null) {
            cancelAnimationFrame(caretFrameRef.current);
            caretFrameRef.current = null;
          }
          const nextValue = event.target.value;
          const nextCursor = cursorAfterComposerInput(value, nextValue, event.target.selectionStart);
          cursorRef.current = nextCursor;
          inputRevisionRef.current += 1;
          onChange(nextValue);
          setTriggerMatch(matchComposerTrigger(
            nextValue, nextCursor, composingRef.current, slashAutocompleteItems, extraSlashMatch,
          ));
        }}
        onSelect={(event) => refreshTriggerFromInput(event.currentTarget)}
        onKeyUp={(event) => refreshTriggerFromInput(event.currentTarget)}
        onCompositionStart={() => {
          composingRef.current = true;
          setTriggerMatch(null);
        }}
        onCompositionEnd={(event) => {
          composingRef.current = false;
          refreshTriggerFromInput(event.currentTarget);
        }}
        onKeyDown={onKeyDown}
        readOnly={submitting || retryPending}
        placeholder={placeholder}
        aria-label="创作要求"
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? 'composer-error' : undefined}
        aria-expanded={triggerMatch ? true : undefined}
        aria-haspopup="listbox"
        aria-controls={triggerMatch ? `${autocompleteId}-listbox` : undefined}
        aria-activedescendant={
          triggerMatch && resolvedActiveIndex >= 0 && filteredItems[resolvedActiveIndex]
            ? `${autocompleteId}-option-${resolvedActiveIndex}`
            : undefined
        }
        aria-autocomplete="list"
      />
        {triggerMatch ? (
          <div className="absolute bottom-[calc(100%+0.5rem)] left-0 z-40 w-full max-w-[28rem]">
            <ComposerAutocomplete
              id={autocompleteId}
              trigger={triggerMatch.trigger}
              query={triggerMatch.query}
              items={visibleAutocompleteItems}
              activeIndex={resolvedActiveIndex}
              onActiveIndexChange={setActiveIndex}
              onSelect={chooseAutocompleteItem}
              loading={autocompleteLoading}
              error={autocompleteError}
            />
          </div>
        ) : null}
      </div>

      {error && (
        <InlineNotice id="composer-error" tone="error" role="alert" compact className="mx-1">
          {error}
        </InlineNotice>
      )}
      {retryPending ? (
        <InlineNotice tone="warning" role="status" compact className="mx-1">
          还不确定消息是否送达，已保留你的输入和引用。重试时会先核对这条消息，避免重复发送。
        </InlineNotice>
      ) : null}
      {disabledReason && (
        <InlineNotice tone="neutral" role="status" compact className="mx-1">
          {disabledReason}
        </InlineNotice>
      )}

      {/* 控制行：宽的时候是一行；窄到放不下就折成两行（Figma 203 的
          「控制行 · 一次说清」＋「控制行 · 第二行（模型与发送）」）。
          两组各自不拆开 —— 拆到一半会留下一个孤立的下拉或一颗孤立的发送键。 */}
      <div className="flex min-w-0 max-w-full flex-wrap items-center gap-x-2 gap-y-2 px-1">
        <div className="flex min-w-0 items-center gap-2">
            {leading}
            {onAttach && (
              <Button
                variant="quiet"
                size="xs"
                className="size-7 rounded-full border border-line-soft bg-inset/60 p-0 hover:border-line hover:bg-hover"
                onClick={onAttach}
                disabled={attachDisabled}
                aria-label="添加附件"
                title="上传文档 (.md) 或技能包 (.zip)"
              >
              <Plus className="size-4" aria-hidden />
            </Button>
          )}
          {controls}
        </div>

        <span className="sr-only" id="composer-model-label">
          模型
        </span>
        <div className="ml-auto flex min-w-0 max-w-full flex-wrap items-center justify-end gap-2">
        {/* 模型那一格是**一个控件**：值写在它身上，按下去打开模型设置。
            以前“值”与“按钮”是两格，输入区于是多出一格永远重复的“模型设置”。 */}
        <span className="group/context-ring relative mr-1 inline-grid size-7 shrink-0 place-items-center rounded-full transition-colors hover:bg-hover">
            <button
              type="button"
              onClick={onOpenCompression}
              aria-label="查看用量与整理对话"
              aria-describedby={contextUsageTooltipId}
              className="grid size-7 place-items-center rounded-full outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <span
                role="progressbar"
                aria-label="上下文使用"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={contextPercent ?? undefined}
                aria-valuetext={contextUsageLabel}
                className="grid place-items-center"
              >
              <svg className="size-5 -rotate-90" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <circle
                  cx="12"
                  cy="12"
                  r="8.5"
                  strokeWidth="2.5"
                  stroke="var(--line-strong)"
                  strokeDasharray={contextRatio === null ? '2.5 2.5' : undefined}
                />
                <circle
                  cx="12"
                  cy="12"
                  r="8.5"
                  strokeWidth="2.5"
                  strokeLinecap="round"
                  strokeDasharray={CONTEXT_RING_CIRCUMFERENCE}
                  strokeDashoffset={CONTEXT_RING_CIRCUMFERENCE * (1 - (contextRatio ?? 0))}
                  opacity={contextRatio !== null && contextRatio > 0 ? 1 : 0}
                  className={cn(
                    'stroke-current transition-[stroke-dashoffset,opacity] duration-200 motion-reduce:transition-none',
                    contextRatio !== null && contextRatio >= 0.85
                      ? 'text-red'
                      : contextRatio !== null && contextRatio > 0.6
                        ? 'text-orange'
                        : 'text-accent',
                  )}
                />
              </svg>
              </span>
            </button>
            <span
              id={contextUsageTooltipId}
              role="tooltip"
              className="pointer-events-none absolute right-0 bottom-full z-50 mb-2 flex w-max max-w-[min(80vw,20rem)] flex-col gap-1 rounded-card bg-surface px-3 py-2 text-meta leading-snug text-ink opacity-0 shadow-raised transition-opacity duration-150 group-hover/context-ring:opacity-100 group-focus-within/context-ring:opacity-100"
            >
              <span className="flex items-center justify-between gap-3">
                <span className="font-medium text-ink">对话与资料用量</span>
                {contextPercent !== null ? (
                  <span
                    className={cn(
                      'font-mono font-semibold tabular-nums',
                      contextRatio !== null && contextRatio >= 0.85
                        ? 'text-red'
                        : contextRatio !== null && contextRatio > 0.6
                          ? 'text-orange'
                          : 'text-accent-ink',
                    )}
                  >
                    {contextPercent}%
                  </span>
                ) : null}
              </span>
              {contextRatio !== null ? (
                <span className="block h-1 w-full overflow-hidden rounded-full bg-inset" aria-hidden="true">
                  <span
                    className={cn(
                      'block h-full rounded-full transition-[width] duration-200',
                      contextRatio >= 0.85
                        ? 'bg-red'
                        : contextRatio > 0.6
                          ? 'bg-orange'
                          : 'bg-accent',
                    )}
                    style={{ width: `${Math.max(4, contextPercent ?? 0)}%` }}
                  />
                </span>
              ) : null}
              <span className="whitespace-pre-line text-ink-2 tabular-nums">{contextUsageLabel}</span>
              <span>模型一次能读的内容有限。对话过长时，可以整理成摘要，原消息仍可查看。</span>
            </span>
        </span>
        {onOpenModelPicker ? (
          <span ref={modelPickerSlotRef} className="relative inline-flex shrink-0">
            <Button
              variant="quiet"
              size="xs"
              data-model-picker-fallback
              onClick={(event) => onOpenModelPicker(event.currentTarget)}
              aria-haspopup="dialog"
              aria-expanded={modelPickerOpen}
              aria-hidden={modelPickerPopoverOpen || undefined}
              inert={modelPickerPopoverOpen || undefined}
              tabIndex={modelPickerPopoverOpen ? -1 : undefined}
              aria-label={`选择模型，当前模型 ${modelSummary.fullLabel ?? modelSummary.label}`}
              title={modelSummary.fullLabel ?? modelSummary.label}
              className={cn(
                MODEL_CELL_WIDTH,
                'h-7 justify-between gap-2 rounded-full border border-line-soft bg-inset/60 px-2.5 hover:border-line hover:bg-hover',
                modelPickerPopoverOpen && 'invisible pointer-events-none',
              )}
            >
              <span className="flex min-w-0 flex-1 items-center gap-2">
                <span
                  aria-hidden="true"
                  className={cn('size-1.5 shrink-0 rounded-full', {
                    'bg-accent': modelSummary.tone === 'ok',
                    'bg-orange': modelSummary.tone === 'warn',
                    'bg-red': modelSummary.tone === 'error',
                    'bg-ink-3': modelSummary.tone === 'neutral',
                  })}
                />
                <ModelSummaryText summary={modelSummary} />
              </span>
              <NavArrowDown className="size-3.5 shrink-0 text-ink-3" aria-hidden />
            </Button>
            {modelPickerPopoverOpen ? (
              <Suspense fallback={<span role="status" className="sr-only">正在打开模型选择器…</span>}>
                <LazyModelPickerPopover
                  modelSummary={modelSummary}
                  onClose={onCloseModelPicker ?? (() => undefined)}
                >
                  {modelPickerContent}
                </LazyModelPickerPopover>
              </Suspense>
            ) : null}
          </span>
        ) : (
          <Button
            variant="quiet"
            size="xs"
            onClick={onOpenSettings}
            aria-label="打开模型设置"
            className={cn(
              MODEL_CELL_WIDTH,
              'h-7 justify-between gap-2 rounded-full border border-line-soft bg-inset/60 px-2.5 hover:border-line hover:bg-hover',
            )}
          >
            <span className="flex min-w-0 flex-1 items-center gap-2">
              <span
                aria-hidden="true"
                className={cn('size-1.5 shrink-0 rounded-full', {
                  'bg-accent': modelSummary.tone === 'ok',
                  'bg-orange': modelSummary.tone === 'warn',
                  'bg-red': modelSummary.tone === 'error',
                  'bg-ink-3': modelSummary.tone === 'neutral',
                })}
              />
              <ModelSummaryText summary={modelSummary} />
            </span>
            <NavArrowDown className="size-3.5 shrink-0 text-ink-3" aria-hidden />
          </Button>
        )}

          {onStop && onStopAndSend && value.trim().length > 0 ? (
            <Button
              variant="secondary"
              size="sm"
              className="h-7 rounded-full"
              onClick={onStopAndSend}
              disabled={stopping || disabled}
            >
              中止并改发
            </Button>
          ) : null}
          <PromptAction
            stop={Boolean(onStop)}
            onClick={onStop ?? submit}
            disabled={onStop ? stopping : !canSend}
            aria-label={onStop
              ? stopping
                ? '正在中止当前请求'
                : '中止当前请求'
              : undefined}
            aria-busy={submitting || stopping}
          >
            {onStop ? (
              <>
                <Square className="size-3" aria-hidden />
                {stopping ? '中止中' : stopLabel}
              </>
            ) : submitting ? '提交中' : retryPending ? '核对后重试' : '发送'}
          </PromptAction>
        </div>
      </div>
    </PromptFrame>
    {footer ? <div className="flex min-w-0 shrink-0 flex-wrap items-center gap-2 px-1 empty:hidden" data-testid="composer-footer">{footer}</div> : null}
    </>
  );
}
