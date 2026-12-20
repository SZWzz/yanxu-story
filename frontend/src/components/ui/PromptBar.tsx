import { lazy, Suspense, useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { NavArrowDown, Plus, Square, Xmark } from 'iconoir-react';
import { Button } from './Button';
import {
  ComposerAutocomplete,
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

const CONTEXT_RING_CIRCUMFERENCE = 2 * Math.PI * 8;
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

const SUMMARY_TONE: Record<ModelSummary['tone'], string> = {
  ok: 'text-ink-2',
  warn: 'text-orange',
  error: 'text-red',
  neutral: 'text-ink-3',
};

const LazyModelPickerPopover = lazy(() => import('./ModelPickerPopover'));

export interface PromptBarProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: (value: string) => void;
  /** The current running turn; when present the send button becomes its stop control. */
  onStop?: () => void;
  stopLabel?: string;
  stopping?: boolean;
  contexts: readonly ComposerContext[];
  onRemoveContext: (id: string) => void;
  autocompleteItems?: readonly ComposerAutocompleteItem[];
  mentionAutocompleteItems?: readonly ComposerAutocompleteItem[];
  slashAutocompleteItems?: readonly ComposerAutocompleteItem[];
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
  stopLabel = '中止',
  stopping = false,
  contexts,
  onRemoveContext,
  autocompleteItems = [],
  mentionAutocompleteItems,
  slashAutocompleteItems,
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
  placeholder = '说明这一次想推进什么',
  focusToken = 0,
}: PromptBarProps) {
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
  const [triggerMatch, setTriggerMatch] = useState<ComposerTriggerMatch | null>(() =>
    matchComposerTrigger(value, value.length, false, slashAutocompleteItems),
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
    if (boxRef.current) resizePromptTextarea(boxRef.current);
  }, [value]);

  useEffect(() => {
    setActiveIndex(0);
  }, [triggerMatch?.trigger, triggerMatch?.query, visibleAutocompleteItems]);

  useEffect(() => {
    onAutocompleteQueryChange?.(triggerMatch?.trigger ?? null, triggerMatch?.query ?? '');
  }, [onAutocompleteQueryChange, triggerMatch?.query, triggerMatch?.trigger]);

  function refreshTriggerFromInput(input: HTMLTextAreaElement) {
    cursorRef.current = input.selectionStart;
    inputRevisionRef.current += 1;
    setTriggerMatch(matchComposerTrigger(
      input.value, cursorRef.current, composingRef.current, slashAutocompleteItems,
    ));
  }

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
    requestAnimationFrame(() => {
      const input = boxRef.current;
      // A new edit can arrive before this caret restoration runs (for example,
      // selecting a slash command and immediately typing an @ reference).
      // Do not let the old selection move the author's newer cursor.
      if (!input || inputRevisionRef.current !== inputRevision || input.value !== nextValue) return;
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
    // IME guard: Enter during CJK composition picks a candidate, it must not send.
    if (event.nativeEvent.isComposing || event.keyCode === 229 || composingRef.current) return;
    if (triggerMatch) {
      if (event.key === 'Escape') {
        event.preventDefault();
        setTriggerMatch(null);
        return;
      }
      const enabled = filteredItems
        .map((item, index) => ({ item, index }))
        .filter(({ item }) => !item.disabled &&
          (!(autocompleteLoading || autocompleteError) || item.group === '高级参考范围'));
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (enabled.length === 0) return;
        const current = enabled.findIndex(({ index }) => index === activeIndex);
        const step = event.key === 'ArrowDown' ? 1 : -1;
        const next = enabled[(current + step + enabled.length) % enabled.length];
        setActiveIndex(next.index);
        return;
      }
      if (event.key === 'Enter' && !event.shiftKey) {
        event.preventDefault();
        if (enabled.length === 0) return;
        const active = enabled.find(({ index }) => index === activeIndex) ?? enabled[0];
        chooseAutocompleteItem(active.item);
        return;
      }
    }
    if (event.key !== 'Enter' || event.shiftKey) return;
    event.preventDefault();
    submit();
  }

  return (
    <>
    <div className="flex shrink-0 flex-col gap-2 rounded-window bg-surface p-2.5 shadow-card" data-testid="composer">
      {contexts.length > 0 && (
        <ul className="flex flex-wrap gap-2" aria-label="本次请求的上下文">
          {contexts.map((context) => (
            <li key={context.id}>
              <span className="inline-flex items-center gap-1 rounded-chip bg-inset py-0.5 pr-1 pl-2 text-ui text-ink-2">
                {context.label}
                <button
                  type="button"
                  onClick={() => onRemoveContext(context.id)}
                  aria-label={`移除上下文 ${context.label}`}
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
        <textarea
        ref={boxRef}
        value={value}
        onChange={(event) => {
          resizePromptTextarea(event.currentTarget);
          cursorRef.current = event.target.selectionStart;
          inputRevisionRef.current += 1;
          onChange(event.target.value);
          setTriggerMatch(matchComposerTrigger(
            event.target.value, event.target.selectionStart, composingRef.current, slashAutocompleteItems,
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
        rows={2}
        aria-label="创作要求"
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? 'composer-error' : undefined}
        aria-expanded={triggerMatch ? true : undefined}
        aria-haspopup="listbox"
        aria-controls={triggerMatch ? `${autocompleteId}-listbox` : undefined}
        aria-activedescendant={
          triggerMatch && filteredItems[activeIndex] && !filteredItems[activeIndex].disabled
            ? `${autocompleteId}-option-${activeIndex}`
            : undefined
        }
        aria-autocomplete="list"
        className="max-h-40 min-h-[60px] w-full resize-none overflow-y-hidden border-0 bg-transparent px-3 py-2.5 text-body leading-6 text-ink shadow-none placeholder:text-ink-3 focus-visible:outline-none focus-visible:ring-0"
      />
        {triggerMatch ? (
          <div className="absolute bottom-[calc(100%+0.5rem)] left-0 z-40 w-full max-w-[28rem]">
            <ComposerAutocomplete
              id={autocompleteId}
              trigger={triggerMatch.trigger}
              query={triggerMatch.query}
              items={visibleAutocompleteItems}
              activeIndex={activeIndex}
              onActiveIndexChange={setActiveIndex}
              onSelect={chooseAutocompleteItem}
              loading={autocompleteLoading}
              error={autocompleteError}
            />
          </div>
        ) : null}
      </div>

      {error && (
        <p id="composer-error" role="alert" className="px-1 text-ui text-red">
          {error}
        </p>
      )}
      {retryPending ? (
        <p role="status" className="px-1 text-ui text-orange">
          提交结果尚未核实，原始输入与上下文已保留；重试会核对同一请求，不会新建不同内容的请求。
        </p>
      ) : null}
      {disabledReason && (
        <p role="status" className="px-1 text-ui text-ink-2">
          {disabledReason}
        </p>
      )}

      {/* 控制行：宽的时候是一行；窄到放不下就折成两行（Figma 203 的
          「控制行 · 一次说清」＋「控制行 · 第二行（模型与发送）」）。
          两组各自不拆开 —— 拆到一半会留下一个孤立的下拉或一颗孤立的发送键。 */}
      <div className="flex min-w-0 max-w-full flex-wrap items-center gap-x-2 gap-y-2 px-1">
        <div className="flex min-w-0 items-center gap-2">
            {leading}
            {onAttach && (
              <Button variant="quiet" size="xs" className="size-7 rounded-full p-0" onClick={onAttach} disabled={attachDisabled} aria-label="添加附件">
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
        <span className="group/context-ring relative mr-1 inline-grid size-6 shrink-0 place-items-center">
            <span
              role="progressbar"
              aria-label="上下文使用"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={contextPercent ?? undefined}
              aria-valuetext={contextUsageLabel}
              aria-describedby={contextUsageTooltipId}
              tabIndex={0}
              className="grid size-6 place-items-center rounded-full outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <svg className="size-6 -rotate-90" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <circle
                  cx="12"
                  cy="12"
                  r="8"
                  strokeWidth="4"
                  stroke="var(--line-strong)"
                />
                <circle
                  cx="12"
                  cy="12"
                  r="8"
                  strokeWidth="7"
                  strokeLinecap="round"
                  strokeDasharray={CONTEXT_RING_CIRCUMFERENCE}
                  strokeDashoffset={CONTEXT_RING_CIRCUMFERENCE * (1 - (contextRatio ?? 0))}
                  className={cn(
                    'stroke-current transition-[stroke-dashoffset] duration-200 motion-reduce:transition-none',
                    contextRatio !== null && contextRatio > 0.6 ? 'text-orange' : 'text-accent',
                  )}
                />
              </svg>
            </span>
            <span
              id={contextUsageTooltipId}
              role="tooltip"
              className="pointer-events-none absolute bottom-full left-1/2 z-50 mb-2 w-max max-w-[min(80vw,24rem)] -translate-x-1/2 whitespace-pre-line rounded-control bg-ink px-2.5 py-1.5 text-[11px] leading-snug text-surface opacity-0 shadow-raised transition-opacity duration-150 group-hover/context-ring:opacity-100 group-focus-within/context-ring:opacity-100"
            >
              {contextUsageLabel}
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
              className={cn(MODEL_CELL_WIDTH, 'justify-between', modelPickerPopoverOpen && 'invisible pointer-events-none')}
            >
              <span
                data-testid="model-summary"
                role="status"
                aria-labelledby="composer-model-label"
                className={cn('min-w-0 flex-1 truncate text-left', SUMMARY_TONE[modelSummary.tone])}
              >
                {modelSummary.label}
              </span>
              <NavArrowDown className="size-4 shrink-0" aria-hidden />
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
            className={cn(MODEL_CELL_WIDTH, 'justify-between')}
          >
            <span
              data-testid="model-summary"
              role="status"
              aria-labelledby="composer-model-label"
              className={cn('min-w-0 flex-1 truncate text-left', SUMMARY_TONE[modelSummary.tone])}
            >
              {modelSummary.label}
            </span>
            <NavArrowDown className="size-4 shrink-0" aria-hidden />
          </Button>
        )}

          <Button
          variant={onStop ? 'danger' : 'accent'}
            size="sm"
            className="h-7 rounded-full"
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
          ) : submitting ? '提交中' : retryPending ? '核对并重试原请求' : '发送'}
          </Button>
        </div>
      </div>
    </div>
    {footer ? <div className="flex min-w-0 shrink-0 flex-wrap items-center gap-2 px-1 empty:hidden" data-testid="composer-footer">{footer}</div> : null}
    </>
  );
}
