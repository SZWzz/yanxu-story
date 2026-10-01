import { type KeyboardEvent } from 'react';
import { Plus, Xmark } from 'iconoir-react';
import { Button } from './Button';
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
  onAttach?: () => void;
  /**
   * 服务端配置的只读摘要（F03 / G2）。这里**没有**模型选择器：provider、base_url、model
   * 与密钥都必须来自服务端那一份配置快照，而写它的那一格是安装级全局、不分项目
   * （`backend/main.py` 的 `get_global_story_store()`，`project_id` 收下不用）——
   * 所以在输入区放一个能改模型的控件，等于让一次点击跨项目改配置。
   */
  modelSummary: ModelSummary;
  onOpenSettings: () => void;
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
  onAttach,
  modelSummary,
  onOpenSettings,
  disabled = false,
  disabledReason = null,
  submitting = false,
  retryPending = false,
  error = null,
  placeholder = '说明这一章你想要什么',
}: PromptBarProps) {
  const canSend = !disabled && !submitting && (retryPending || value.trim().length > 0);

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
        readOnly={submitting || retryPending}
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
      {retryPending ? (
        <p role="status" className="px-1 text-[12px] text-orange">
          提交结果尚未核实，原始输入与上下文已保留；重试会核对同一请求，不会新建不同内容的请求。
        </p>
      ) : null}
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

        <span className="sr-only" id="composer-model-label">
          模型
        </span>
        <span
          data-testid="model-summary"
          role="status"
          aria-labelledby="composer-model-label"
          className={cn('max-w-[22ch] truncate text-[12px]', SUMMARY_TONE[modelSummary.tone])}
        >
          {modelSummary.label}
        </span>
        <Button variant="quiet" size="xs" onClick={onOpenSettings} aria-label="打开模型设置">
          模型设置
        </Button>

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
          {submitting ? '提交中' : retryPending ? '核对并重试原请求' : '发送'}
        </Button>
      </div>
    </div>
  );
}
