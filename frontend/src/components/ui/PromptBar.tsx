import { type KeyboardEvent } from 'react';
import { ArrowDown, Plus, Xmark } from 'iconoir-react';
import { Button } from './Button';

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

export interface ComposerModel {
  id: string;
  label: string;
}

export interface PromptBarProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: (value: string) => void;
  contexts: readonly ComposerContext[];
  onRemoveContext: (id: string) => void;
  onAttach?: () => void;
  models: readonly ComposerModel[];
  selectedModelId: string | null;
  onModelChange: (id: string) => void;
  /** `null` with `disabledReason` renders the "模型未配置" guidance, not a fake send. */
  disabled?: boolean;
  disabledReason?: string | null;
  submitting?: boolean;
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
  onAttach,
  models,
  selectedModelId,
  onModelChange,
  disabled = false,
  disabledReason = null,
  submitting = false,
  error = null,
  placeholder = '说明这一章你想要什么',
}: PromptBarProps) {
  const canSend = !disabled && !submitting && value.trim().length > 0;

  function submit() {
    if (!canSend) return;
    onSubmit(value.trim());
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // IME guard: Enter during CJK composition picks a candidate, it must not send.
    if (event.key !== 'Enter' || event.shiftKey) return;
    if (event.nativeEvent.isComposing || event.keyCode === 229) return;
    event.preventDefault();
    submit();
  }

  const selectedModel = models.find((model) => model.id === selectedModelId);

  return (
    <div className="flex shrink-0 flex-col gap-2 rounded-window bg-surface p-2 shadow-card" data-testid="composer">
      {contexts.length > 0 && (
        <ul className="flex flex-wrap gap-1.5" aria-label="本次请求的上下文">
          {contexts.map((context) => (
            <li key={context.id}>
              <span className="inline-flex items-center gap-1 rounded-chip bg-inset py-0.5 pr-1 pl-2 text-[12px] text-ink-2">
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

      <textarea
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={onKeyDown}
        placeholder={placeholder}
        rows={2}
        aria-label="创作要求"
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? 'composer-error' : undefined}
        className="max-h-40 min-h-[52px] w-full resize-y rounded-control bg-field px-3 py-2 text-[14px] leading-relaxed text-ink shadow-inset-field placeholder:text-ink-3"
      />

      {error && (
        <p id="composer-error" role="alert" className="px-1 text-[12px] text-red">
          {error}
        </p>
      )}
      {disabledReason && (
        <p role="status" className="px-1 text-[12px] text-ink-2">
          {disabledReason}
        </p>
      )}

      <div className="flex items-center gap-2">
        {onAttach && (
          <Button variant="quiet" size="xs" onClick={onAttach} aria-label="添加文件或选段">
            <Plus className="size-4" aria-hidden />
          </Button>
        )}

        <label className="sr-only" htmlFor="composer-model">
          模型
        </label>
        <div className="relative">
          <select
            id="composer-model"
            value={selectedModelId ?? ''}
            onChange={(event) => onModelChange(event.target.value)}
            disabled={models.length === 0}
            className="h-7 max-w-[180px] appearance-none rounded-full bg-inset pr-7 pl-2.5 text-[12px] text-ink-2 disabled:opacity-50"
          >
            {models.length === 0 && <option value="">未配置模型</option>}
            {models.map((model) => (
              <option key={model.id} value={model.id}>
                {model.label}
              </option>
            ))}
          </select>
          <ArrowDown
            className="pointer-events-none absolute top-1/2 right-2 size-3 -translate-y-1/2 text-ink-3"
            aria-hidden
          />
        </div>

        <span className="ml-auto text-[11px] text-ink-3" aria-hidden>
          {value.length} 字
        </span>

        <Button
          variant="accent"
          size="sm"
          onClick={submit}
          disabled={!canSend}
          aria-busy={submitting}
        >
          {submitting ? '提交中' : '发送'}
        </Button>
      </div>

      {!selectedModel && models.length > 0 && (
        <span className="sr-only">尚未选择模型，发送前请先选择一个模型。</span>
      )}
    </div>
  );
}
