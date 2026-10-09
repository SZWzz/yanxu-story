import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { NavArrowDown, Plus, Xmark } from 'iconoir-react';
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
  tone: 'ok' | 'warn' | 'error' | 'neutral';
}

export interface ContextUsage {
  usedTokens: number;
  contextWindow: number;
}

const CONTEXT_RING_CIRCUMFERENCE = 2 * Math.PI * 8;

const SUMMARY_TONE: Record<ModelSummary['tone'], string> = {
  ok: 'text-ink-2',
  warn: 'text-orange',
  error: 'text-red',
  neutral: 'text-ink-3',
};

export interface PromptBarProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: (value: string) => void;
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
  /** Optional caller-owned control before the document import action. */
  leading?: ReactNode;
  /** 显示在上传文档动作旁的常驻控制项（例如授权模式）。 */
  controls?: ReactNode;
  /** 服务端配置中的当前模型名；模型目录通过服务端已保存的连接配置读取。 */
  modelSummary: ModelSummary;
  /** 最近一次已知模型请求的上下文占用；未知时仍显示空环。 */
  contextUsage?: ContextUsage | null;
  onOpenSettings: () => void;
  /** 打开模型目录；只有 Composer 已读取到当前模型时才启用。 */
  onOpenModelPicker?: (trigger: HTMLButtonElement) => void;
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
  leading,
  controls,
  modelSummary,
  contextUsage = null,
  onOpenSettings,
  onOpenModelPicker,
  modelPickerOpen = false,
  disabled = false,
  disabledReason = null,
  submitting = false,
  retryPending = false,
  error = null,
  placeholder = '说明这一章你想要什么',
  focusToken = 0,
}: PromptBarProps) {
  const canSend = !disabled && !submitting && (retryPending || value.trim().length > 0);
  const contextRatio = contextUsage && Number.isFinite(contextUsage.usedTokens)
    && contextUsage.usedTokens >= 0 && Number.isFinite(contextUsage.contextWindow)
    && contextUsage.contextWindow > 0
    ? Math.max(0, Math.min(1, contextUsage.usedTokens / contextUsage.contextWindow))
    : null;
  const contextPercent = contextRatio === null ? null : Math.round(contextRatio * 100);
  const contextUsageLabel = contextRatio === null
    ? '上下文用量暂不可用'
    : `上下文使用 ${contextPercent}%（${contextUsage?.usedTokens.toLocaleString('zh-CN')} / ${contextUsage?.contextWindow.toLocaleString('zh-CN')} tokens）`;
  const contextUsageTooltipId = useId();
  /**
   * 文稿侧的预填（B13）：字进来之后光标要跟过去，否则作者得先自己找到输入区。
   * 用递增的 token 而不是布尔值，所以连点同一个动作也能再聚焦一次。
   */
  const boxRef = useRef<HTMLTextAreaElement>(null);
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
    const nextValue = value.slice(0, triggerMatch.start) + value.slice(triggerMatch.end);
    const nextCursor = triggerMatch.start;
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
      input?.focus();
      input?.setSelectionRange(nextCursor, nextCursor);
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
    <div className="flex shrink-0 flex-col gap-2 rounded-window bg-surface p-2 shadow-card" data-testid="composer">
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
        className="max-h-40 min-h-[52px] w-full resize-y rounded-control bg-field px-3 py-2 text-body text-ink shadow-inset-field placeholder:text-ink-3"
      />
        {triggerMatch ? (
          <div className="absolute bottom-[calc(100%+0.5rem)] left-0 right-0 z-40">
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
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <div className="flex min-w-0 items-center gap-2">
            {leading}
            {onAttach && (
              <Button variant="quiet" size="xs" onClick={onAttach} disabled={attachDisabled} aria-label="上传文档">
              <Plus className="size-4" aria-hidden />
            </Button>
          )}
          {controls}
        </div>

        <span className="sr-only" id="composer-model-label">
          模型
        </span>
        <div className="ml-auto flex items-center gap-2">
        {/* 模型那一格是**一个控件**：值写在它身上，按下去打开模型设置。
            以前“值”与“按钮”是两格，输入区于是多出一格永远重复的“模型设置”。 */}
        <span className="group/context-ring relative mr-1 inline-grid size-4 shrink-0 place-items-center">
          <span
            role="progressbar"
            aria-label="上下文使用"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={contextPercent ?? undefined}
            aria-valuetext={contextPercent === null ? '暂不可用' : `${contextPercent}%`}
            aria-describedby={contextUsageTooltipId}
            tabIndex={0}
            className="grid size-4 place-items-center rounded-full outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <svg className="size-4 -rotate-90" viewBox="0 0 20 20" fill="none" aria-hidden="true">
              <circle
                cx="10"
                cy="10"
                r="8"
                strokeWidth="2"
                className="stroke-current text-ink-3"
              />
              <circle
                cx="10"
                cy="10"
                r="8"
                strokeWidth="2"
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
            className="pointer-events-none absolute bottom-full left-1/2 z-50 mb-2 w-max max-w-[min(80vw,24rem)] -translate-x-1/2 rounded-control bg-ink px-2.5 py-1.5 text-[11px] leading-snug text-surface opacity-0 shadow-raised transition-opacity duration-150 group-hover/context-ring:opacity-100 group-focus-within/context-ring:opacity-100"
          >
            {contextUsageLabel}
          </span>
        </span>
        <Button
          variant="quiet"
          size="xs"
          onClick={(event) => {
            if (onOpenModelPicker) onOpenModelPicker(event.currentTarget);
            else onOpenSettings();
          }}
          aria-haspopup={onOpenModelPicker ? 'dialog' : undefined}
          aria-expanded={onOpenModelPicker ? modelPickerOpen : undefined}
          aria-label={onOpenModelPicker ? `选择模型，当前模型 ${modelSummary.label}` : '打开模型设置'}
        >
          <span
            data-testid="model-summary"
            role="status"
            aria-labelledby="composer-model-label"
            className={cn('max-w-[min(44vw,30rem)] truncate', SUMMARY_TONE[modelSummary.tone])}
          >
            {modelSummary.label}
          </span>
          <NavArrowDown className="size-2.5" aria-hidden />
        </Button>

          <Button
            variant="accent"
            size="sm"
            className="rounded-full"
            onClick={submit}
            disabled={!canSend}
            aria-busy={submitting}
          >
            {submitting ? '提交中' : retryPending ? '核对并重试原请求' : '发送'}
          </Button>
        </div>
      </div>
    </div>
  );
}
