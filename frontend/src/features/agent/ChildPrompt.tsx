import { useId } from 'react';
import { InlineNotice } from '../../components/ui/InlineNotice';
import { PromptAction, PromptFrame, PromptTextarea } from '../../components/ui/PromptBar';

const MAX_LENGTH = 4000;

export function ChildPrompt({
  value, onChange, onSubmit, submitting, canSend, placeholder, hint, error,
}: {
  value: string;
  onChange: (text: string) => void;
  onSubmit: () => void;
  submitting: boolean;
  canSend: boolean;
  placeholder: string;
  hint: string;
  error?: string;
}) {
  const id = useId();
  const disabled = !canSend || submitting || !value.trim() || value.length > MAX_LENGTH;

  function submit() {
    if (!disabled) onSubmit();
  }

  return (
    <div className="mx-auto w-full max-w-[var(--reading-max)] shrink-0 px-3 pt-1 pb-3">
      <PromptFrame data-testid="child-composer">
        <PromptTextarea
          aria-label="追问协作助手"
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${id}-error ${id}-hint` : `${id}-hint`}
          maxLength={MAX_LENGTH}
          value={value}
          readOnly={submitting}
          placeholder={placeholder}
          onChange={event => onChange(event.currentTarget.value)}
          onEnter={submit}
        />
        {error ? (
          <InlineNotice id={`${id}-error`} tone="error" role="alert" compact className="mx-1">
            {error}
          </InlineNotice>
        ) : null}
        <div className="flex min-w-0 items-center justify-between gap-2 px-1">
          <span id={`${id}-hint`} className="min-w-0 px-2 text-meta text-ink-2">
            {hint}
            {value.length >= 3600 ? (
              <span className="ml-2 tabular-nums">{value.length}/{MAX_LENGTH}</span>
            ) : null}
          </span>
          <PromptAction
            aria-label="发送追问"
            title="发送追问（Enter），Shift + Enter 换行"
            onClick={submit}
            disabled={disabled}
            aria-busy={submitting}
          >
            {submitting ? '提交中' : '发送'}
          </PromptAction>
        </div>
      </PromptFrame>
    </div>
  );
}
